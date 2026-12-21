#!/usr/bin/python3
"""Pone la tabla grande de Qwen4 (per_layer_token_embd, 11,5 GB) al FINAL de su archivo GGUF.

Por qué: la IA arranca con --load-mode mmap+mlock, que fija el modelo en la RAM para que macOS no le quite
trozos (sin eso se congelaba minutos). El motor fija cada archivo desde el principio hasta el último trozo
que usa la tarjeta gráfica (llama_mlock::grow_to). Esa tabla no hace falta en la RAM: el motor la lee del
disco a demanda (--lazy-mode). Pero en la parte 2 de ggml-org va al principio (de 0,57 a 12,09 GB) con
30 GB de expertos detrás, así que quedaría fija igual: 49 GB en vez de 38. Al final del archivo, no.

Es el MISMO modelo: solo cambia dónde está cada trozo dentro del archivo (y sus posiciones en la cabecera).
Se comprueba trozo por trozo, leyendo otra vez del disco, que todo quedó igual antes de cambiar el archivo.

Uso: python3 lib/ple_al_final.py <parte.gguf> [nombre_de_tabla ...]
Deja <parte.gguf>.ple-al-final al terminar. Si ya está hecho, no hace nada. Solo usa lo que trae Python.
"""
import hashlib
import json
import os
import struct
import sys
import time

TABLAS = ["per_layer_token_embd.weight"]
TROZO = 64 * 1024 * 1024
TAMANOS = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}   # tipos de valor de GGUF


def leer_cabecera(f):
    """Devuelve (alineación, inicio de los datos, [(nombre, posición del campo offset, offset)])."""
    def u32():
        return struct.unpack("<I", f.read(4))[0]

    def u64():
        return struct.unpack("<Q", f.read(8))[0]

    def texto():
        return f.read(u64()).decode("utf-8", "replace")

    def saltar(tipo):
        if tipo == 8:
            f.seek(u64(), 1)
        elif tipo == 9:
            sub, n = u32(), u64()
            if sub == 8:
                for _ in range(n):
                    f.seek(u64(), 1)
            elif sub == 9:
                raise ValueError("listas de listas: no se esperan en un modelo")
            else:
                f.seek(TAMANOS[sub] * n, 1)
        else:
            f.seek(TAMANOS[tipo], 1)

    f.seek(0)
    if f.read(4) != b"GGUF":
        raise ValueError("no es un archivo GGUF")
    version = u32()
    if version != 3:
        raise ValueError("GGUF versión %d (se espera la 3)" % version)
    n_tensores, n_kv = u64(), u64()
    alineacion = 32
    for _ in range(n_kv):
        clave = texto()
        tipo = u32()
        if clave == "general.alignment" and tipo == 4:
            alineacion = u32()
        else:
            saltar(tipo)
    tensores = []
    for _ in range(n_tensores):
        nombre = texto()
        n_dim = u32()
        f.seek(8 * n_dim, 1)
        u32()                      # tipo de dato
        pos = f.tell()
        tensores.append((nombre, pos, u64()))
    inicio = (f.tell() + alineacion - 1) // alineacion * alineacion
    return alineacion, inicio, tensores


def tramos(tensores, tam_datos):
    """Cada trozo, en el orden en que está en el archivo: (nombre, campo, offset, largo hasta el siguiente)."""
    orden = sorted(tensores, key=lambda t: t[2])
    salida = []
    for i, (nombre, campo, off) in enumerate(orden):
        fin = orden[i + 1][2] if i + 1 < len(orden) else tam_datos
        salida.append((nombre, campo, off, fin - off))
    return salida


def copiar(src, dst, desde, largo, huella):
    src.seek(desde)
    falta = largo
    while falta:
        d = src.read(min(TROZO, falta))
        if not d:
            raise IOError("el archivo se acabó antes de tiempo")
        huella.update(d)
        dst.write(d)
        falta -= len(d)


def huella_de(f, desde, largo):
    h = hashlib.sha256()
    f.seek(desde)
    falta = largo
    while falta:
        d = f.read(min(TROZO, falta))
        if not d:
            raise IOError("el archivo se acabó antes de tiempo")
        h.update(d)
        falta -= len(d)
    return h.hexdigest()


def main(ruta, nombres):
    marca = ruta + ".ple-al-final"
    if os.path.exists(marca):
        print("ya estaba hecho:", marca)
        return 0
    tam = os.path.getsize(ruta)
    with open(ruta, "rb") as src:
        alineacion, inicio, tensores = leer_cabecera(src)
        lista = tramos(tensores, tam - inicio)
        mover = [t for t in lista if t[0] in nombres]
        if not mover:
            print("este archivo no tiene", ", ".join(nombres), ": no hace falta nada")
            return 0
        resto = [t for t in lista if t[0] not in nombres]
        if lista[-len(mover):] == mover:
            print("la tabla ya está al final: solo dejo la marca")
            with open(marca, "w") as m:
                json.dump({"hecho": time.strftime("%Y-%m-%d %H:%M:%S"), "ya_estaba": True}, m)
            return 0
        tmp = ruta + ".reordenando"
        t0 = time.time()
        huellas, nuevos = {}, {}
        with open(tmp, "wb") as dst:
            src.seek(0)
            dst.write(src.read(inicio))                 # la cabecera, igual (las posiciones se cambian abajo)
            cur = 0
            for nombre, campo, off, largo in resto + mover:
                nuevo = (cur + alineacion - 1) // alineacion * alineacion
                if nuevo > cur:
                    dst.write(b"\0" * (nuevo - cur))
                h = hashlib.sha256()
                copiar(src, dst, inicio + off, largo, h)
                huellas[nombre] = h.hexdigest()
                nuevos[nombre] = (campo, nuevo, largo)
                cur = nuevo + largo
            for nombre, (campo, nuevo, _) in nuevos.items():
                dst.seek(campo)
                dst.write(struct.pack("<Q", nuevo))
            dst.flush()
            os.fsync(dst.fileno())
    print("escrito en %.0f s; compruebo trozo por trozo leyendo del disco…" % (time.time() - t0), flush=True)
    with open(tmp, "rb") as f:
        alin2, inicio2, tensores2 = leer_cabecera(f)
        if alin2 != alineacion or inicio2 != inicio or [t[0] for t in tensores2] != [t[0] for t in tensores]:
            raise SystemExit("la cabecera nueva no coincide: no cambio nada (%s queda aparte)" % tmp)
        for nombre, campo, off in tensores2:
            _, nuevo, largo = nuevos[nombre]
            if off != nuevo or off % alineacion:
                raise SystemExit("posición mal en %s: no cambio nada" % nombre)
            if huella_de(f, inicio + off, largo) != huellas[nombre]:
                raise SystemExit("el trozo %s no quedó igual: no cambio nada" % nombre)
        f.seek(0)
        with open(ruta, "rb") as g:   # la cabecera fuera de las posiciones, idéntica
            a, b = bytearray(f.read(inicio)), bytearray(g.read(inicio))
            for _, campo, _ in tensores:
                a[campo:campo + 8] = b[campo:campo + 8] = b"\0" * 8
            if a != b:
                raise SystemExit("la cabecera cambió más de lo debido: no cambio nada")
    ultimo = max(tensores2, key=lambda t: t[2])[0]
    os.replace(tmp, ruta)
    with open(marca, "w") as m:
        json.dump({"hecho": time.strftime("%Y-%m-%d %H:%M:%S"), "movidos": [t[0] for t in mover],
                   "tensores": len(tensores), "bytes": os.path.getsize(ruta), "ultimo": ultimo}, m)
    print("listo en %.0f s: %s va al final (%d trozos comprobados)" % (time.time() - t0, ultimo, len(tensores)))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1], sys.argv[2:] or TABLAS))
