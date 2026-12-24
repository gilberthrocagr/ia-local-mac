#!/usr/bin/env python3
"""Prueba la IA como la usa el iPhone: por la dirección de Tailscale y con la clave corta.

Uso: pruebas/en-vivo.py                 seguridad, chat, foto y trabajo (unos 2 minutos)
     pruebas/en-vivo.py todo            lo mismo y además crea una imagen (unos 4 minutos más con Muse)
     pruebas/en-vivo.py chat foto       solo esas (seguridad, chat, foto, trabajo, imagen)

La IA tiene que estar prendida en modo iPhone (ia-iphone activar). Usa la IA de verdad: «trabajo»
e «imagen» dejan un chat «prueba-en-vivo-…» en la página, igual que los del iPhone. Solo imprime
lo que contestan estas pruebas; no lee ningún otro chat. Solo usa la biblioteca estándar.
La dirección sale de Tailscale; para otra, ponla delante: IA_DIRECCION=https://… pruebas/en-vivo.py
"""
import base64
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

RAIZ = pathlib.Path(__file__).resolve().parent.parent
ESTADO = pathlib.Path(os.environ.get("IA_ESTADO", RAIZ / "estado"))
ICONO = "/System/Applications/Calculator.app/Contents/Resources/AppIcon.icns"


def direccion():
    if os.environ.get("IA_DIRECCION"):
        return os.environ["IA_DIRECCION"].rstrip("/")
    for ts in (shutil.which("tailscale"), "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):
        if ts and os.path.exists(ts):
            try:
                d = json.loads(subprocess.run([ts, "status", "--json"], capture_output=True, text=True, timeout=20).stdout)
            except (ValueError, OSError, subprocess.TimeoutExpired):
                continue
            nombre = (d.get("Self") or {}).get("DNSName", "").rstrip(".")
            if d.get("BackendState") == "Running" and nombre:
                return "https://" + nombre
    sys.exit("No encuentro la dirección de Tailscale: ¿está prendido? (o ponla en IA_DIRECCION)")


U = direccion()
CLAVE = (ESTADO / "clave-iphone").read_text().strip()


def codigo(ruta, clave=None, cuerpo=None):
    """El código HTTP de un pedido (200, 401…)."""
    h = {"Content-Type": "application/json"}
    if clave:
        h["Authorization"] = "Bearer " + clave
    req = urllib.request.Request(U + ruta, data=json.dumps(cuerpo).encode() if cuerpo else None, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def hablar(mensajes, tools=None, conv=None, max_tokens=4000):
    """Lo pide como el iPhone (en vivo, poco a poco). Devuelve la respuesta y los segundos."""
    h = {"Authorization": "Bearer " + CLAVE, "Content-Type": "application/json"}
    if conv:
        h["X-Conversation-Id"] = conv
    cuerpo = {"messages": mensajes, "stream": True, "max_tokens": max_tokens}
    if tools:
        cuerpo["tools"] = tools
    req = urllib.request.Request(U + "/v1/chat/completions", data=json.dumps(cuerpo).encode(), headers=h)
    t, texto = time.time(), []
    with urllib.request.urlopen(req, timeout=1800) as r:
        for linea in r:
            linea = linea.decode("utf-8", "replace").strip()
            if not linea.startswith("data:"):
                continue
            d = linea[5:].strip()
            if d == "[DONE]":
                break
            try:
                j = json.loads(d)
            except ValueError:
                continue
            for c in j.get("choices", []):
                if c.get("delta", {}).get("content"):
                    texto.append(c["delta"]["content"])
    return "".join(texto), time.time() - t


def herramientas():
    req = urllib.request.Request(U + "/tools", headers={"Authorization": "Bearer " + CLAVE})
    return [x["definition"] for x in json.load(urllib.request.urlopen(req, timeout=30))]


def p_seguridad():
    pedido = {"messages": [{"role": "user", "content": "hola"}], "max_tokens": 5}
    r = {"la página abre": codigo("/") == 200,
         "sin clave no entra": codigo("/v1/chat/completions", cuerpo=pedido) == 401,
         "con una clave falsa no entra": codigo("/v1/chat/completions", "clave-falsa-123", pedido) == 401}
    return all(r.values()), " · ".join(("✓ " if v else "✗ ") + k for k, v in r.items())


def p_chat():
    t, s = hablar([{"role": "user", "content": "¿Cuál es la capital del estado Carabobo? Responde en una frase."}])
    return "valencia" in t.lower(), "%.0f s: %s" % (s, t.strip()[:200])


def p_foto():
    with tempfile.TemporaryDirectory() as d:
        png = os.path.join(d, "icono.png")
        subprocess.run(["sips", "-s", "format", "png", "-Z", "256", ICONO, "--out", png], capture_output=True, check=True)
        b = base64.b64encode(open(png, "rb").read()).decode()
    t, s = hablar([{"role": "user", "content": [
        {"type": "text", "text": "¿Qué app es este ícono? Una frase."},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + b}}]}])
    return "calcul" in t.lower(), "%.0f s: %s" % (s, t.strip()[:200])


def p_trabajo():
    t, s = hablar([{"role": "user", "content": "Usa la terminal de la Mac: dime la hora de la Mac con el comando date "
                    "y cuánto espacio libre queda en el disco con df -h ~. Responde en dos líneas."}],
                  herramientas(), "prueba-en-vivo-trabajo-%d" % time.time(), 8000)
    return bool(re.search(r"\d{1,2}:\d{2}", t)), "%.0f s: %s" % (s, t.strip()[-300:])


def p_imagen():
    t, s = hablar([{"role": "user", "content": "Crea una imagen de un carro amarillo de taxi en una calle al atardecer, "
                    "estilo foto. Usa la herramienta de crear imágenes y dime dónde quedó."}],
                  herramientas(), "prueba-en-vivo-imagen-%d" % time.time(), 8000)
    m = re.search(r"/ia-imagenes/[A-Za-z0-9_-]{20,64}\.png", t)
    bien = bool(m) and codigo(m.group(0), CLAVE) == 200
    return bien, "%.0f s: %s" % (s, (m.group(0) + " se descarga" if bien else t.strip()[-300:]))


PRUEBAS = {"seguridad": p_seguridad, "chat": p_chat, "foto": p_foto, "trabajo": p_trabajo, "imagen": p_imagen}
pedidas = sys.argv[1:] or ["seguridad", "chat", "foto", "trabajo"]
if pedidas == ["todo"]:
    pedidas = list(PRUEBAS)
malas = [p for p in pedidas if p not in PRUEBAS]
if malas:
    sys.exit("No conozco: %s (hay: %s, todo)" % (", ".join(malas), ", ".join(PRUEBAS)))
print("Probando %s como el iPhone" % U)
bien = 0
for p in pedidas:
    try:
        ok, detalle = PRUEBAS[p]()
    except Exception as e:  # una prueba que se cae no frena las demás
        ok, detalle = False, "falló: %s" % e
    bien += ok
    print("%s %s — %s" % ("✓" if ok else "✗", p, detalle))
print("%d de %d bien" % (bien, len(pedidas)))
sys.exit(0 if bien == len(pedidas) else 1)
