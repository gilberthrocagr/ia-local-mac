#!/usr/bin/python3
"""Pruebas de lib/ple_al_final.py con archivos GGUF chicos hechos aquí (sin el modelo de verdad).

Uso: python3 pruebas/probar_ple.py
"""
import os
import random
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "lib"))
import ple_al_final  # noqa: E402

RESULTADOS = []


def prueba(nombre, cond, detalle=""):
    RESULTADOS.append(bool(cond))
    print(("OK   " if cond else "FALLA") + " " + nombre + (("  (" + detalle + ")") if detalle else ""), flush=True)


def s(t):
    b = t.encode()
    return struct.pack("<Q", len(b)) + b


def hacer_gguf(ruta, tensores, alineacion=32, kv_extra=True, orden_cabecera=None):
    """tensores: [(nombre, bytes)] en el orden de los datos. orden_cabecera: otro orden para la lista de la
    cabecera (así quedaba con la primera versión, que el motor no acepta). Tipo I8: un byte por valor."""
    kv = [s("general.alignment") + struct.pack("<I", 4) + struct.pack("<I", alineacion)]
    if kv_extra:
        kv.append(s("general.name") + struct.pack("<I", 8) + s("prueba"))
        kv.append(s("tokenizer.ggml.tokens") + struct.pack("<I", 9) + struct.pack("<I", 8) + struct.pack("<Q", 2) + s("a") + s("bb"))
        kv.append(s("split.no") + struct.pack("<I", 2) + struct.pack("<H", 1))
    cab = b"GGUF" + struct.pack("<I", 3) + struct.pack("<Q", len(tensores)) + struct.pack("<Q", len(kv)) + b"".join(kv)
    infos, off = {}, 0
    for nombre, datos in tensores:
        off = (off + alineacion - 1) // alineacion * alineacion
        infos[nombre] = s(nombre) + struct.pack("<I", 1) + struct.pack("<Q", len(datos)) + struct.pack("<I", 24) + struct.pack("<Q", off)
        off += len(datos)
    cab += b"".join(infos[n] for n in (orden_cabecera or [n for n, _ in tensores]))
    inicio = (len(cab) + alineacion - 1) // alineacion * alineacion
    with open(ruta, "wb") as f:
        f.write(cab + b"\0" * (inicio - len(cab)))
        pos = 0
        for _, datos in tensores:
            nuevo = (pos + alineacion - 1) // alineacion * alineacion
            f.write(b"\0" * (nuevo - pos) + datos)
            pos = nuevo + len(datos)


def leer_todo(ruta):
    """{nombre: bytes de su trozo (hasta el siguiente)} y el nombre del último."""
    with open(ruta, "rb") as f:
        alin, inicio, ts = ple_al_final.leer_cabecera(f)
        tam = os.path.getsize(ruta)
        out = {}
        orden = sorted(ts, key=lambda t: t.offset)
        for i, t in enumerate(orden):
            fin = orden[i + 1].offset if i + 1 < len(orden) else tam - inicio
            f.seek(inicio + t.offset)
            out[t.nombre] = f.read(fin - t.offset)
        return out, orden[-1].nombre, [t.nombre for t in ts]


def main():
    rnd = random.Random(7)
    tmp = tempfile.mkdtemp(prefix="ple-prueba-")
    datos = [("blk.0.a", bytes(rnd.getrandbits(8) for _ in range(100))),
             ("per_layer_token_embd.weight", bytes(rnd.getrandbits(8) for _ in range(5000))),
             ("blk.0.b", bytes(rnd.getrandbits(8) for _ in range(333))),
             ("blk.1.c", bytes(rnd.getrandbits(8) for _ in range(77)))]
    ruta = os.path.join(tmp, "m-00002-of-00003.gguf")
    hacer_gguf(ruta, datos)
    antes, _, nombres_antes = leer_todo(ruta)
    r = subprocess.run([sys.executable, "-I", str(RAIZ / "lib" / "ple_al_final.py"), ruta], capture_output=True, text=True)
    prueba("termina bien", r.returncode == 0, (r.stdout + r.stderr).strip()[-200:])
    despues, ultimo, nombres_despues = leer_todo(ruta)
    prueba("la tabla queda al final", ultimo == "per_layer_token_embd.weight", ultimo)
    prueba("la lista de la cabecera va en el orden de los datos, con la tabla al final",
           nombres_despues == [n for n, _ in datos if n != "per_layer_token_embd.weight"] + ["per_layer_token_embd.weight"]
           and sorted(nombres_antes) == sorted(nombres_despues))
    with open(ruta, "rb") as f:
        a, i, ts = ple_al_final.leer_cabecera(f)
    prueba("el motor lo aceptaría (cada trozo justo donde toca)", ple_al_final.como_el_motor(ts, a, os.path.getsize(ruta) - i) == "")
    prueba("cada trozo tiene lo mismo que antes",
           all(despues[n].startswith(d) and set(despues[n][len(d):]) <= {0} for n, d in datos))
    with open(ruta, "rb") as f:
        alin, inicio, ts = ple_al_final.leer_cabecera(f)
    prueba("todas las posiciones alineadas", all(t.offset % alin == 0 for t in ts))
    prueba("deja la marca", os.path.exists(ruta + ".ple-al-final"))
    prueba("no quedan archivos a medias", not os.path.exists(ruta + ".reordenando"))
    r2 = subprocess.run([sys.executable, "-I", str(RAIZ / "lib" / "ple_al_final.py"), ruta], capture_output=True, text=True)
    prueba("la segunda vez no hace nada", r2.returncode == 0 and "ya estaba" in r2.stdout)

    # Como lo dejó la primera versión: los datos ya en orden, pero la lista de la cabecera en el orden viejo.
    medio = os.path.join(tmp, "medio.gguf")
    orden_datos = [datos[0], datos[2], datos[3], datos[1]]
    hacer_gguf(medio, orden_datos, orden_cabecera=[n for n, _ in datos])
    with open(medio, "rb") as f:
        a, i, ts = ple_al_final.leer_cabecera(f)
    malo_antes = ple_al_final.como_el_motor(ts, a, os.path.getsize(medio) - i) != ""
    datos_antes = open(medio, "rb").read()[i:]
    r5 = subprocess.run([sys.executable, "-I", str(RAIZ / "lib" / "ple_al_final.py"), medio], capture_output=True, text=True)
    with open(medio, "rb") as f:
        a, i, ts = ple_al_final.leer_cabecera(f)
    prueba("con solo la cabecera mal: la arregla sin mover los datos",
           malo_antes and r5.returncode == 0 and "solo reescribo la cabecera" in r5.stdout
           and ple_al_final.como_el_motor(ts, a, os.path.getsize(medio) - i) == ""
           and ts[-1].nombre == "per_layer_token_embd.weight" and open(medio, "rb").read()[i:] == datos_antes,
           (r5.stdout + r5.stderr).strip()[-150:])

    sin = os.path.join(tmp, "m-00003-of-00003.gguf")
    hacer_gguf(sin, datos[:1] + datos[2:])
    r3 = subprocess.run([sys.executable, "-I", str(RAIZ / "lib" / "ple_al_final.py"), sin], capture_output=True, text=True)
    prueba("un archivo sin la tabla no se toca", r3.returncode == 0 and "no hace falta" in r3.stdout
           and not os.path.exists(sin + ".ple-al-final"))

    malo = os.path.join(tmp, "malo.gguf")
    with open(malo, "wb") as f:
        f.write(b"NOPE" + b"\0" * 100)
    r4 = subprocess.run([sys.executable, "-I", str(RAIZ / "lib" / "ple_al_final.py"), malo], capture_output=True, text=True)
    prueba("un archivo que no es GGUF da error y no se toca", r4.returncode != 0 and open(malo, "rb").read(4) == b"NOPE")
    print("\n%d de %d bien" % (sum(RESULTADOS), len(RESULTADOS)))
    return 0 if all(RESULTADOS) else 1


if __name__ == "__main__":
    sys.exit(main())
