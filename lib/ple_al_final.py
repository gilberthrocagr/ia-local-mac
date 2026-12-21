#!/usr/bin/python3
"""Pone la tabla grande de Qwen4 (per_layer_token_embd, 11,5 GB) al FINAL de su archivo GGUF.

Por qué: la IA arranca con --load-mode mmap+mlock, que fija el modelo en la RAM para que macOS no le quite
trozos (sin eso se congelaba minutos). El motor fija cada archivo desde el principio hasta el último trozo
que usa la tarjeta gráfica (llama_mlock::grow_to). Esa tabla no hace falta en la RAM: el motor la lee del
disco a demanda (--lazy-mode). Pero en la parte 2 de ggml-org va al principio (de 0,57 a 12,09 GB) con
30 GB de expertos detrás, así que quedaría fija igual: 49 GB en vez de 38. Al final del archivo, no.

Es el MISMO modelo: solo cambia el orden de los trozos dentro del archivo, en los datos y en la lista de la
cabecera (el motor exige que los dos vayan en el mismo orden, sin huecos). Antes de dar por bueno el archivo
se comprueba, como lo hace el motor al abrirlo, que cada trozo está justo donde debe, y que cada uno tiene
lo mismo que antes (su huella, leída otra vez del disco).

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
# Tipos de dato de ggml: (bytes por bloque, valores por bloque). Uno que no esté aquí: no se toca nada.
TIPOS = {0: (4, 1), 1: (2, 1), 2: (18, 32), 3: (20, 32), 6: (22, 32), 7: (24, 32), 8: (34, 32), 9: (36, 32),
         10: (84, 256), 11: (110, 256), 12: (144, 256), 13: (176, 256), 14: (210, 256), 15: (292, 256),
         16: (66, 256), 17: (74, 256), 18: (98, 256), 19: (50, 256), 20: (18, 32), 21: (110, 256),
         22: (82, 256), 23: (136, 256), 24: (1, 1), 25: (2, 1), 26: (4, 1), 27: (8, 1), 28: (8, 1),
         29: (56, 256), 30: (2, 1)}


class Trozo:
    def __init__(self, nombre, ini, fin, offset, tipo, dims, crudo):
        self.nombre, self.ini, self.fin = nombre, ini, fin
        self.offset, self.tipo, self.dims, self.crudo = offset, tipo, dims, crudo

    def bytes(self):
        if self.tipo not in TIPOS:
            raise SystemExit("tipo de dato %d desconocido en %s: no toco nada" % (self.tipo, self.nombre))
        tb, vb = TIPOS[self.tipo]
        n = self.dims[0] // vb * tb
        for d in self.dims[1:]:
            n *= d
        return n

    def con_offset(self, nuevo):
        """Su registro de la cabecera con otra posición (los últimos 8 bytes)."""
        return self.crudo[:-8] + struct.pack("<Q", nuevo)


def leer_cabecera(f):
    """Devuelve (alineación, inicio de los datos, [Trozo en el orden de la cabecera])."""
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
    trozos = []
    for _ in range(n_tensores):
        ini = f.tell()
        nombre = texto()
        n_dim = u32()
        dims = list(struct.unpack("<%dQ" % n_dim, f.read(8 * n_dim)))
        tipo = u32()
        offset = u64()
        fin = f.tell()
        f.seek(ini)
        crudo = f.read(fin - ini)
        trozos.append(Trozo(nombre, ini, fin, offset, tipo, dims, crudo))
    inicio = (f.tell() + alineacion - 1) // alineacion * alineacion
    return alineacion, inicio, trozos


def alinear(n, a):
    return (n + a - 1) // a * a


def posiciones(trozos, alineacion):
    """Dónde debe ir cada trozo, en ese orden, como lo exige el motor (gguf_init_from_reader): uno tras
    otro, cada uno ocupando su tamaño redondeado a la alineación."""
    pos, cur = [], 0
    for t in trozos:
        pos.append(cur)
        cur += alinear(t.bytes(), alineacion)
    return pos, cur


def como_el_motor(trozos, alineacion, tam_datos):
    """Vacío si el motor aceptaría esta lista: cada posición justo donde toca y todo dentro del archivo."""
    pos, _ = posiciones(trozos, alineacion)
    for t, p in zip(trozos, pos):
        if t.offset != p:
            return "posición inesperada en %s" % t.nombre
    if pos and pos[-1] + trozos[-1].bytes() > tam_datos:
        return "el último trozo se sale del archivo"
    return ""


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


def marcar(marca, **datos):
    with open(marca, "w") as m:
        json.dump(dict(hecho=time.strftime("%Y-%m-%d %H:%M:%S"), **datos), m)


def main(ruta, nombres):
    marca = ruta + ".ple-al-final"
    tam = os.path.getsize(ruta)
    with open(ruta, "rb") as src:
        alineacion, inicio, trozos = leer_cabecera(src)
        src.seek(0)
        cabecera = src.read(inicio)
    mover = [t for t in trozos if t.nombre in nombres]
    if not mover:
        print("este archivo no tiene", ", ".join(nombres), ": no hace falta nada")
        return 0
    deseado = [t for t in trozos if t.nombre not in nombres] + mover
    tam_datos = tam - inicio
    if [t.nombre for t in trozos] == [t.nombre for t in deseado] and not como_el_motor(trozos, alineacion, tam_datos):
        print("ya estaba hecho: la tabla va al final y el motor lo acepta")
        if not os.path.exists(marca):
            marcar(marca, ya_estaba=True)
        return 0
    pos, total = posiciones(deseado, alineacion)
    nueva_cab = (cabecera[:trozos[0].ini] + b"".join(t.con_offset(p) for t, p in zip(deseado, pos))
                 + cabecera[trozos[-1].fin:inicio])
    if len(nueva_cab) != inicio:
        raise SystemExit("la cabecera nueva no mide lo mismo: no toco nada")
    t0 = time.time()

    if all(t.offset == p for t, p in zip(deseado, pos)):
        # Los datos ya están en su sitio (los movió una versión anterior): solo falta la lista de la cabecera.
        print("los datos ya están en orden: solo reescribo la cabecera (%d bytes)…" % inicio, flush=True)
        with open(ruta, "r+b") as f:
            f.write(nueva_cab)
            f.flush()
            os.fsync(f.fileno())
        with open(ruta, "rb") as f:
            a2, i2, t2 = leer_cabecera(f)
        error = como_el_motor(t2, a2, os.path.getsize(ruta) - i2)
        if error or i2 != inicio or [t.nombre for t in t2] != [t.nombre for t in deseado]:
            with open(ruta, "r+b") as f:     # se deja como estaba
                f.write(cabecera)
            raise SystemExit("la cabecera nueva no quedó bien (%s): la dejé como estaba" % (error or "orden"))
        marcar(marca, movidos=[t.nombre for t in mover], tensores=len(trozos), bytes=os.path.getsize(ruta),
               ultimo=t2[-1].nombre, solo_cabecera=True)
        print("listo en %.1f s: %s va al final, en los datos y en la cabecera" % (time.time() - t0, t2[-1].nombre))
        return 0

    error = como_el_motor(trozos, alineacion, tam_datos)
    if error:
        raise SystemExit("el archivo de partida no es como espera el motor (%s): no toco nada" % error)
    tmp = ruta + ".reordenando"
    huellas = {}
    with open(ruta, "rb") as src, open(tmp, "wb") as dst:
        dst.write(nueva_cab)
        cur = 0
        for t, p in zip(deseado, pos):
            if p > cur:
                dst.write(b"\0" * (p - cur))
            h = hashlib.sha256()
            src.seek(inicio + t.offset)
            falta = t.bytes()
            while falta:
                d = src.read(min(TROZO, falta))
                if not d:
                    raise IOError("el archivo se acabó antes de tiempo")
                h.update(d)
                dst.write(d)
                falta -= len(d)
            huellas[t.nombre] = h.hexdigest()
            cur = p + t.bytes()
        if total > cur:
            dst.write(b"\0" * (total - cur))
        dst.flush()
        os.fsync(dst.fileno())
    print("escrito en %.0f s; compruebo trozo por trozo leyendo del disco…" % (time.time() - t0), flush=True)
    with open(tmp, "rb") as f:
        a2, i2, t2 = leer_cabecera(f)
        error = como_el_motor(t2, a2, os.path.getsize(tmp) - i2)
        if error or a2 != alineacion or i2 != inicio or [t.nombre for t in t2] != [t.nombre for t in deseado]:
            raise SystemExit("la cabecera nueva no es como espera el motor (%s): no cambio nada (%s queda aparte)"
                             % (error or "orden", tmp))
        for t in t2:
            if huella_de(f, inicio + t.offset, t.bytes()) != huellas[t.nombre]:
                raise SystemExit("el trozo %s no quedó igual: no cambio nada" % t.nombre)
    os.replace(tmp, ruta)
    marcar(marca, movidos=[t.nombre for t in mover], tensores=len(trozos), bytes=os.path.getsize(ruta),
           ultimo=t2[-1].nombre)
    print("listo en %.0f s: %s va al final (%d trozos comprobados)" % (time.time() - t0, t2[-1].nombre, len(t2)))
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    sys.exit(main(sys.argv[1], sys.argv[2:] or TABLAS))
