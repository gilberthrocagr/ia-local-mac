#!/usr/bin/python3
"""Pruebas de la página con los chats guardados en la Mac (lib/pagina.py), sin el modelo.

Prende un motor de mentira (sirve una página y un código con lo mismo que busca pagina.py, y
contesta de a poco como el de verdad) y lib/pagina.py delante, en puertos libres y con una carpeta
temporal. No toca la IA de verdad, ni sus chats, ni Tailscale.

Uso: /usr/bin/python3 pruebas/probar_chats.py   (o cualquier python3)
"""
import gzip
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "lib"))
CLAVE = "clave-de-prueba-123"
RESULTADOS = []
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")
CONTEXTO = 20000      # tokens que «le caben» a la IA de mentira
GRANDE = "".join("línea %05d de un resultado largo\n" % i for i in range(400))   # ~13 mil letras

INDICE = b"""<!doctype html><html><head><meta charset="utf-8" />
<link href="./_app/immutable/bundle.PRUEBA1.js" rel="modulepreload">
</head><body></body></html>"""
CODIGO = (b'var x=1;class MT{}const fn={conversations:"conversations"};'
          b'class QZt extends MT{[fn.conversations];[fn.groups];[fn.messages];constructor(){super("LlamaUi")}}'
          b'const En=new QZt;class Rlr{async loadConversations(){const e=1}}const dt=new Rlr;'
          b'class dcr{async reload(){this.groups=await 1}}const df=new dcr;'
          b'class ecr{isChatLoadingInternal(e){return!1}}const Cn=new ecr;'
          b'async function lee(d,h,p){const $=await Yn.resumeStream(d,h,p).catch(()=>null);return $}'
          b'function junta(l){const d=l.content??"",h=l.reasoningContent??"",f=d.length>0,p=1;return f}'
          # cómo lee la página una respuesta que llega de a poco (lo mismo que el código de verdad)
          b'async function leer(e){let g=e,E=Date.now(),I=!1,S=!0;const d="c",f=null,i=null,lb={LOST:1},k$t=3e3;'
          b'const P=()=>{if(!(typeof document>"u")){if(document.visibilityState==="hidden"){d&&Yn.flushStreamState(d);return}'
          b'I||d&&Date.now()-E>k$t&&g.cancel().catch(()=>{})}},q=()=>{};'
          b'typeof document<"u"&&(document.addEventListener("visibilitychange",P),window.addEventListener("pagehide",q));'
          b'try{for(;;){if(!S){f?.(lb.LOST),i?.(new Error("Stream resume produced no new bytes, giving up"));break}break}}'
          b'finally{typeof document<"u"&&(document.removeEventListener("visibilitychange",P),window.removeEventListener("pagehide",q));}}')
SW = (b'define(["./workbox-1"],function(e){e.precacheAndRoute([{url:"./",revision:"aaaa1111"},'
      b'{url:"_app/immutable/bundle.PRUEBA1.js",revision:null}],{})});')

desconexion_vista = threading.Event()
PEDIDOS = []          # lo que el motor de mentira recibió en /v1/chat/completions
ORDENES = []          # lo que recibió en /tools


def sse(obj):
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def trozo(delta, fin=None, **extra):
    return sse(dict({"id": "chatcmpl-x", "model": "falso", "object": "chat.completion.chunk",
                     "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}, **extra))


class Motor(BaseHTTPRequestHandler):
    """Hace de llama-server: página comprimida (415 sin gzip), clave en la API y respuestas de a poco."""
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def enviar(self, estado, cuerpo, tipo="text/plain", gz=False):
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        if gz:
            cuerpo = gzip.compress(cuerpo)
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        archivos = {"/": (INDICE, "text/html"), "/_app/immutable/bundle.PRUEBA1.js": (CODIGO, "application/javascript"),
                    "/sw.js": (SW, "application/javascript")}
        ruta = self.path.split("?")[0]
        if ruta in archivos:
            if "gzip" not in (self.headers.get("Accept-Encoding") or ""):
                return self.enviar(415, b"Unsupported Media Type")
            return self.enviar(200, archivos[ruta][0], archivos[ruta][1], gz=True)
        if self.headers.get("Authorization") != "Bearer " + CLAVE:
            return self.enviar(401, b'{"error":"Invalid API Key"}', "application/json")
        if ruta == "/cabeceras":   # lo que le llega al motor de Host y Origin
            return self.enviar(200, json.dumps({"host": self.headers.get("Host"), "origin": self.headers.get("Origin")}).encode(),
                               "application/json")
        if ruta == "/props":     # un contexto chico, para probar que un chat largo no se llena
            return self.enviar(200, json.dumps({"default_generation_settings": {"n_ctx": CONTEXTO}}).encode(),
                               "application/json")
        self.enviar(200, b'{"ok":true}', "application/json")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        cuerpo = json.loads(self.rfile.read(n) or b"{}")
        if self.headers.get("Authorization") != "Bearer " + CLAVE:
            return self.enviar(401, b'{"error":"Invalid API Key"}', "application/json")
        if self.path == "/tokenize":    # 1 token cada 3 letras
            return self.enviar(200, json.dumps({"tokens": [0] * (len(cuerpo.get("content") or "") // 3)}).encode(),
                               "application/json")
        if self.path == "/tools" and "grande" in json.dumps(cuerpo):
            ORDENES.append({"cuerpo": cuerpo, "cwd": self.headers.get("x-tool-cwd")})
            return self.enviar(200, json.dumps({"plain_text_response": GRANDE}).encode(), "application/json")
        if self.path == "/tools":
            ORDENES.append({"cuerpo": cuerpo, "cwd": self.headers.get("x-tool-cwd")})
            if "sleep" in json.dumps(cuerpo):
                time.sleep(4)
            return self.enviar(200, json.dumps({"plain_text_response": "hola-desde-la-mac\n[exit code: 0]"}).encode(),
                               "application/json")
        if self.path == "/v1/streams/lookup":
            return self.enviar(200, b"[]", "application/json")
        PEDIDOS.append(cuerpo)
        for m in cuerpo.get("messages") or []:    # como el de verdad: una orden a medias traba todo el chat
            for c in m.get("tool_calls") or []:
                try:
                    json.loads(c["function"]["arguments"])
                except ValueError:
                    return self.enviar(500, b'{"error":"Failed to parse tool call arguments as JSON"}', "application/json")
        if cuerpo.get("tools"):
            return self.con_ordenes(cuerpo)
        trozos, pausa = (5, 0.3) if not cuerpo.get("lento") else (60, 0.5)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        try:
            for i in range(trozos):
                d = b"data: {\"trozo\": %d}\n\n" % i
                self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d))
                self.wfile.flush()
                time.sleep(pausa)
            self.wfile.write(b"0\r\n\r\n")
        except (BrokenPipeError, ConnectionResetError):
            desconexion_vista.set()


    def con_ordenes(self, cuerpo):
        """Como la IA de verdad con herramientas: primero pide una orden, con el resultado contesta."""
        ultimo = cuerpo["messages"][-1]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        u = max(i for i, m in enumerate(cuerpo["messages"]) if m["role"] == "user")
        hechas = sum(1 for m in cuerpo["messages"][u:] if m["role"] == "tool")
        pedido_u = cuerpo["messages"][u].get("content") or ""
        if isinstance(pedido_u, str) and "dibuja" in pedido_u and hechas == 0:
            args = json.dumps({"prompt": ("a red sign with the text 'falla'" if "falla" in pedido_u
                                          else "a red sign with the text '¡Señal!'"), "width": 640, "height": 700})
            partes = [trozo({"role": "assistant", "content": None}),
                      trozo({"tool_calls": [{"index": 0, "id": "i-1", "type": "function",
                                             "function": {"name": "generar_imagen", "arguments": args}}]}),
                      trozo({}, "tool_calls")]
        elif "grandes" in pedido_u and hechas < 6:
            args = json.dumps({"command": "cat grande-%d" % (hechas + 1)})
            partes = [trozo({"role": "assistant", "content": None}), trozo({"reasoning_content": "sigo"}),
                      trozo({"tool_calls": [{"index": 0, "id": "g-%d" % hechas, "type": "function",
                                             "function": {"name": "exec_shell_command", "arguments": args}}]}),
                      trozo({}, "tool_calls")]
        elif "muchos pasos" in pedido_u and hechas < 105:   # más que el tope viejo de 100
            args = json.dumps({"command": "echo paso-%d" % (hechas + 1)})
            partes = [trozo({"role": "assistant", "content": None}),
                      trozo({"tool_calls": [{"index": 0, "id": "p-%d" % hechas, "type": "function",
                                             "function": {"name": "exec_shell_command", "arguments": args}}]}),
                      trozo({}, "tool_calls")]
        elif ultimo["role"] == "tool":
            partes = [trozo({"role": "assistant", "content": None}), trozo({"reasoning_content": "ya tengo el resultado"}),
                      trozo({"content": "Listo: "}), trozo({"content": ultimo["content"].splitlines()[0]}),
                      trozo({}, "stop", timings={"predicted_n": 3, "predicted_ms": 30.0})]
        else:
            orden = "sleep 4; echo hola" if "lenta" in str(ultimo["content"]) else "echo hola"
            args = json.dumps({"command": orden})
            partes = [trozo({"role": "assistant", "content": None}), trozo({"reasoning_content": "voy a mirar"}),
                      trozo({"tool_calls": [{"index": 0, "id": "t-1", "type": "function",
                                             "function": {"name": "exec_shell_command", "arguments": ""}}]})]
            partes += [trozo({"tool_calls": [{"index": 0, "function": {"arguments": args[i:i + 7]}}]})
                       for i in range(0, len(args), 7)]
            partes.append(trozo({}, "tool_calls"))
        partes.append(b"data: [DONE]\n\n")
        for p in partes:
            self.wfile.write(b"%x\r\n%s\r\n" % (len(p), p))
            self.wfile.flush()
            time.sleep(0.05)
        self.wfile.write(b"0\r\n\r\n")


def leer_sse(datos):
    """Los objetos «data:» de una respuesta, y si terminó con [DONE]."""
    objs, fin = [], False
    for linea in datos.split(b"\n"):
        if linea.startswith(b"data: "):
            if linea[6:].strip() == b"[DONE]":
                fin = True
            else:
                objs.append(json.loads(linea[6:]))
    return objs, fin


def texto_de(objs, clave="content"):
    return "".join((o["choices"][0]["delta"].get(clave) or "") for o in objs if o.get("choices"))


def puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def prueba(nombre, cond, detalle=""):
    RESULTADOS.append((nombre, bool(cond), detalle))
    print(("OK   " if cond else "FALLA") + " " + nombre + (("  (" + detalle + ")") if detalle else ""), flush=True)


def pedir(puerto, metodo, ruta, cuerpo=None, clave=CLAVE, cab=None):
    c = http.client.HTTPConnection("127.0.0.1", puerto, timeout=60)
    h = dict(cab or {})
    if clave:
        h["Authorization"] = "Bearer " + clave
    if cuerpo is not None:
        cuerpo = json.dumps(cuerpo).encode()
        h["Content-Type"] = "application/json"
    c.request(metodo, ruta, body=cuerpo, headers=h)
    r = c.getresponse()
    datos = r.read()
    if (r.getheader("Content-Encoding") or "") == "gzip":
        datos = gzip.decompress(datos)
    c.close()
    return r.status, datos


def gguf_de_mentira(ruta):
    """Un GGUF con solo su tabla de tokens: «a», «ñ», «管» (chino), «，» (coma china) y «<think>» (de control).
    Para la lista de palabras prohibidas (lib/sin_cjk.py): deben salir la 2 y la 3."""
    sys.path.insert(0, str(RAIZ / "lib"))
    import sin_cjk
    a_letra = {b: c for c, b in sin_cjk.a_bytes_gpt2().items()}
    tokens = [("".join(a_letra[b] for b in t.encode())).encode() for t in ("a", "ñ", "管", "，")] + [b"<think>"]
    tipos = [1, 1, 1, 1, 3]

    def cad(b):
        return struct.pack("<Q", len(b)) + b
    kv = [(b"general.architecture", 8, cad(b"falso")), (b"tokenizer.ggml.model", 8, cad(b"gpt2")),
          (b"tokenizer.ggml.tokens", 9, struct.pack("<IQ", 8, len(tokens)) + b"".join(cad(t) for t in tokens)),
          (b"tokenizer.ggml.token_type", 9, struct.pack("<IQ", 5, len(tipos)) + struct.pack("<%di" % len(tipos), *tipos))]
    with open(ruta, "wb") as f:
        f.write(b"GGUF" + struct.pack("<IQQ", 3, 0, len(kv)) + b"".join(cad(k) + struct.pack("<I", t) + v for k, t, v in kv))


def probar_pagina_fija():
    """La página fija (pagina/b12292): se sirve del disco con cualquier motor, con TODOS los arreglos puestos
    en su código de verdad (no en uno de mentira)."""
    fija = RAIZ / "pagina" / "b12292"
    if not (fija / "index.html").is_file():
        prueba("página fija: está en pagina/b12292", False, "falta")
        return
    tmp = tempfile.mkdtemp(prefix="ia-chats-fija-")
    estado = os.path.join(tmp, "estado")
    os.makedirs(estado, mode=0o700)
    with open(os.path.join(estado, "claves-motor"), "w") as f:
        f.write(CLAVE + "\n")
    pm, pp = puerto_libre(), puerto_libre()
    motor = ThreadingHTTPServer(("127.0.0.1", pm), Motor)
    motor.daemon_threads = True
    threading.Thread(target=motor.serve_forever, daemon=True).start()
    gguf_de_mentira(os.path.join(tmp, "modelo.gguf"))
    env = dict(os.environ, IA_RAIZ=str(RAIZ), IA_ESTADO=estado, IA_PUERTO=str(pm), IA_PUERTO_PAGINA=str(pp),
               IA_IMAGENES="no", IA_PAGINA_FIJA=str(fija), IA_SIN_CJK_MODELO=os.path.join(tmp, "modelo.gguf"))
    ruta_log = os.path.join(tmp, "pagina.log")
    log = open(ruta_log, "w")
    pagina = subprocess.Popen([sys.executable, "-I", str(RAIZ / "lib" / "pagina.py")], env=env, stdout=log, stderr=log)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", pp), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)
        st, html = pedir(pp, "GET", "/", clave=None)
        html = html.decode()
        nombre = html.split("./_app/immutable/bundle.")[1].split('"')[0] if "./_app/immutable/bundle." in html else ""
        prueba("página fija: la sirve del disco, con ia-chats.js", st == 200 and 'src="./ia-chats.js?v=' in html, str(st))
        prueba("página fija: su código va con los arreglos (otro nombre)",
               nombre.startswith("CAGuONUg.ia-chats-") and nombre.endswith(".js"), nombre)
        st, js = pedir(pp, "GET", "/_app/immutable/bundle." + nombre, clave=None, cab={"Accept-Encoding": "gzip"})
        js = js.decode()
        expuestos = [n for n in ("db", "conv", "grupos", "chat") if "(globalThis.__iaLocal||(globalThis.__iaLocal={})).%s=" % n in js]
        prueba("página fija: deja a mano base, conversaciones, grupos y chat", st == 200 and len(expuestos) == 4, ",".join(expuestos))
        prueba("página fija: los 4 arreglos de retomar están puestos",
               "for(let __iaN=0;__iaN<8;__iaN++)" in js and "globalThis.__iaSinNada" in js
               and "const __iaVigia=setInterval" in js and "finally{clearInterval(__iaVigia);" in js)
        with open(ruta_log) as f:
            avisos = [l.strip() for l in f if "AVISO" in l]
        prueba("página fija: ningún aviso de «no encuentro dónde engancharme»", not avisos, "; ".join(avisos)[:300])
        if shutil.which("node"):
            ruta_js = os.path.join(tmp, "codigo.mjs")
            with open(ruta_js, "w", encoding="utf-8") as f:
                f.write(js)
            chequeo = subprocess.run(["node", "--check", ruta_js], capture_output=True, text=True)
            prueba("página fija: con los cambios sigue siendo JavaScript válido", chequeo.returncode == 0, chequeo.stderr[-200:])
        st, sw = pedir(pp, "GET", "/sw.js", clave=None)
        sw = sw.decode()
        prueba("página fija: sw.js se pone solo y guarda el código con arreglos",
               st == 200 and sw.startswith('self.addEventListener("install"') and ("bundle." + nombre) in sw
               and "bundle.CAGuONUg.js" not in sw)
        st, ico = pedir(pp, "GET", "/favicon.svg", clave=None)
        prueba("página fija: iconos sin clave", st == 200 and ico == (fija / "favicon.svg").read_bytes(), str(st))
        c = http.client.HTTPConnection("127.0.0.1", pp, timeout=30)
        c.request("GET", "/_app/immutable/assets/bundle.T5LmKmrW.css", headers={"Accept-Encoding": "gzip"})
        r = c.getresponse()
        css = r.read()
        prueba("página fija: los estilos van comprimidos y se guardan para siempre",
               r.status == 200 and r.getheader("Content-Encoding") == "gzip" and "immutable" in (r.getheader("Cache-Control") or "")
               and gzip.decompress(css) == (fija / "_app/immutable/assets/bundle.T5LmKmrW.css").read_bytes())
        c.close()
        st, b = pedir(pp, "GET", "/build.json", clave=None)
        prueba("página fija: build.json dice b12292", st == 200 and b"b12292" in b)
        fuera = [pedir(pp, "GET", r, clave=None)[1] for r in ("/../config.sh", "/%2e%2e/config.sh", "/..%2fconfig.sh",
                                                               "/_app/../../config.sh")]
        prueba("página fija: no sirve nada de fuera de su carpeta", all(b"IA_RAIZ" not in x for x in fuera))
        st, _ = pedir(pp, "GET", "/props")
        prueba("página fija: lo que no es de la página va al motor (/props)", st == 200, str(st))
        ts = "mi-mac.tail1234.ts.net"
        _, c1 = pedir(pp, "GET", "/cabeceras", cab={"Host": ts, "Origin": "https://" + ts})
        _, c2 = pedir(pp, "GET", "/cabeceras", cab={"Host": "malo.example", "Origin": "https://malo.example"})
        _, c3 = pedir(pp, "GET", "/cabeceras", cab={"Host": ts, "Origin": "https://otra.example"})
        c1, c2, c3 = json.loads(c1), json.loads(c2), json.loads(c3)
        prueba("Tailscale: al motor le llega como si fuera él mismo (el motor nuevo rechaza otro Host)",
               c1 == {"host": "127.0.0.1:%d" % pm, "origin": "http://127.0.0.1:%d" % pm}, str(c1))
        prueba("Tailscale: otro nombre u otro origen pasan tal cual (el motor los sigue rechazando)",
               c2 == {"host": "malo.example", "origin": "https://malo.example"} and c3["origin"] == "https://otra.example",
               "%s %s" % (c2, c3))
        st, e = pedir(pp, "GET", "/ia-chats/estado")
        prueba("estado: dice cuántos trabajos y respuestas hay en marcha",
               st == 200 and json.loads(e).get("trabajos") == 0 and json.loads(e).get("respondiendo") == 0, e[:200].decode())
        hilo = threading.Thread(target=pedir, args=(pp, "POST", "/v1/chat/completions",
                                                    {"stream": True, "messages": [{"role": "user", "content": "hola"}]}),
                                daemon=True)
        hilo.start()           # el motor de mentira tarda 1,5 s en contestar
        time.sleep(0.7)
        durante = json.loads(pedir(pp, "GET", "/ia-chats/estado")[1]).get("respondiendo")
        hilo.join(10)          # que termine aquí: si no, se cruza con las pruebas de abajo
        despues = json.loads(pedir(pp, "GET", "/ia-chats/estado")[1]).get("respondiendo")
        prueba("estado: mientras contesta, lo cuenta (para no cortarla al cambiar de modelo)",
               durante == 1 and despues == 0, "%s y %s" % (durante, despues))
        prueba("sin chino: al motor le llegan castigadas (-5) las palabras con letras chinas (y nada más)",
               PEDIDOS[-1].get("logit_bias") == [[2, -5.0], [3, -5.0]], str(PEDIDOS[-1].get("logit_bias")))
        pedir(pp, "POST", "/v1/chat/completions", {"messages": [{"role": "user", "content": "hola"}], "logit_bias": {"0": 5}})
        prueba("sin chino: si el pedido trae su propia lista, manda la suya", PEDIDOS[-1].get("logit_bias") == {"0": 5},
               str(PEDIDOS[-1].get("logit_bias")))
        guardada = json.load(open(os.path.join(estado, "sin-cjk.json")))
        prueba("sin chino: la lista queda guardada (no se lee el modelo cada vez)",
               guardada.get("ids") == [2, 3] and "castigan (-5.0) 2 palabras" in open(ruta_log).read(), str(guardada)[:120])
    finally:
        pagina.terminate()
        try:
            pagina.wait(10)
        except subprocess.TimeoutExpired:
            pagina.kill()
        log.close()
        motor.shutdown()
        motor.server_close()
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    probar_pagina_fija()
    tmp = tempfile.mkdtemp(prefix="ia-chats-prueba-")
    estado = os.path.join(tmp, "estado")
    os.makedirs(estado, mode=0o700)
    with open(os.path.join(estado, "claves-motor"), "w") as f:
        f.write("otra-clave-larga\n" + CLAVE + "\n")
    pm, pp = puerto_libre(), puerto_libre()
    motor = ThreadingHTTPServer(("127.0.0.1", pm), Motor)
    motor.daemon_threads = True
    motor.handle_error = lambda *a: None   # la desconexión a propósito no es un fallo
    threading.Thread(target=motor.serve_forever, daemon=True).start()
    sd = os.path.join(tmp, "sd-falso")      # hace de sd-cli: escribe un PNG chico (o falla si se le pide)
    with open(sd, "w") as f:
        f.write("#!%s\nimport sys\na = sys.argv\n"
                "if 'falla' in a[a.index('-p') + 1]:\n    print('ERROR: algo salió mal'); sys.exit(3)\n"
                "print('prompt: ' + a[a.index('-p') + 1]); print('sampling completed, taking 0.1s')\n"
                "open(a[a.index('-o') + 1], 'wb').write(%r)\n" % (sys.executable, PNG))
    os.chmod(sd, 0o755)
    for n in ("modelo", "texto", "vae"):
        open(os.path.join(tmp, n), "w").close()
    env = dict(os.environ, IA_RAIZ=str(RAIZ), IA_ESTADO=estado, IA_PUERTO=str(pm), IA_PUERTO_PAGINA=str(pp),
               IA_CHATS_ESPERA="3", IA_AVANCE_SEGUNDOS="0.3", IA_IMAGENES="si", IA_IMAGENES_SD=sd,
               IA_IMAGENES_MODELO=os.path.join(tmp, "modelo"), IA_IMAGENES_TEXTO=os.path.join(tmp, "texto"),
               IA_IMAGENES_VAE=os.path.join(tmp, "vae"), IA_IMAGENES_LOG=os.path.join(tmp, "imagenes.log"),
               IA_PAGINA_FIJA="",   # estas pruebas usan la página del motor de mentira; la fija va aparte
               IA_SIN_CJK_MODELO=os.path.join(tmp, "modelo.gguf"))
    gguf_de_mentira(os.path.join(tmp, "modelo.gguf"))
    log = open(os.path.join(tmp, "pagina.log"), "w")
    pagina = subprocess.Popen([sys.executable, "-I", str(RAIZ / "lib" / "pagina.py")], env=env, stdout=log, stderr=log)
    try:
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", pp), 0.2).close()
                break
            except OSError:
                time.sleep(0.1)

        # --- la página
        st, html = pedir(pp, "GET", "/", clave=None)
        html = html.decode()
        prueba("página: 200 sin clave y sin gzip", st == 200, str(st))
        prueba("página: lleva ia-chats.js", 'src="./ia-chats.js?v=' in html)
        nombre = html.split("./_app/immutable/")[1].split('"')[0]
        prueba("página: código con otro nombre", nombre.startswith("bundle.PRUEBA1.ia-chats-") and nombre.endswith(".js"), nombre)
        st, js = pedir(pp, "GET", "/_app/immutable/" + nombre, clave=None, cab={"Accept-Encoding": "gzip"})
        js = js.decode()
        expuestos = [n for n in ("db=En", "conv=dt", "grupos=df", "chat=Cn") if ").%s;" % n in js]
        prueba("código: deja a mano base, conversaciones, grupos y chat", st == 200 and len(expuestos) == 4, ",".join(expuestos))
        prueba("código: al abrir de nuevo la página, la respuesta retomada no sale dos veces",
               'f=!1,p=1' in js and 'f=d.length>0' not in js)
        prueba("código: al volver a la página, reintenta traer la respuesta cortada",
               "for(let __iaN=0;__iaN<8;__iaN++)" in js and "const $=await Yn.resumeStream" not in js and "$=await Yn.resumeStream(d,h,p)" in js)
        prueba("código: si al volver la respuesta no trae nada, reintenta en vez de rendirse",
               "globalThis.__iaSinNada" in js and "if(++__iaC.x>6)" in js and "await new Promise(__iaR=>setTimeout(__iaR,1500))" in js)
        prueba("código: si la conexión se queda muda 12 s, la corta y la retoma",
               "const __iaVigia=setInterval(()=>{document.visibilityState===\"visible\"&&!I&&d&&Date.now()-E>12e3&&g.cancel()" in js
               and "finally{clearInterval(__iaVigia);" in js)
        if shutil.which("node"):
            ruta_js = os.path.join(tmp, "codigo.mjs")
            with open(ruta_js, "w", encoding="utf-8") as f:
                f.write(js)
            chequeo = subprocess.run(["node", "--check", ruta_js], capture_output=True, text=True)
            prueba("código: con los cambios sigue siendo JavaScript válido", chequeo.returncode == 0, chequeo.stderr[-200:])
        st, sw = pedir(pp, "GET", "/sw.js", clave=None)
        sw = sw.decode()
        prueba("sw.js: se pone solo y recarga las páginas viejas", sw.startswith('self.addEventListener("install"') and "navigate" in sw)
        prueba("sw.js: guarda la página nueva", 'revision:"aaaa1111"' not in sw and nombre in sw and "bundle.PRUEBA1.js" not in sw)
        st, _ = pedir(pp, "GET", "/ia-chats.js", clave=None)
        prueba("ia-chats.js se sirve", st == 200)

        # --- pasar al motor
        st, _ = pedir(pp, "GET", "/props", clave=None)
        st2, _ = pedir(pp, "GET", "/props")
        prueba("API del motor: sin clave 401, con clave 200", st == 401 and st2 == 200, "%s/%s" % (st, st2))
        c = http.client.HTTPConnection("127.0.0.1", pp, timeout=30)
        t0 = time.time()
        c.request("POST", "/v1/chat/completions", body=b"{}", headers={"Authorization": "Bearer " + CLAVE, "Content-Type": "application/json"})
        r = c.getresponse()
        primero = r.read1(100)
        t_primero = time.time() - t0
        resto = r.read()
        t_total = time.time() - t0
        c.close()
        trozos = (primero + resto).count(b"data:")
        prueba("respuesta de a poco: el primer trozo llega antes del final", trozos == 5 and t_primero < 0.6 and t_total > 1.0,
               "%d trozos, primero %.2f s, todo %.2f s" % (trozos, t_primero, t_total))
        rota = {"messages": [{"role": "user", "content": "mira"},
                             {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "type": "function", "function": {
                                 "name": "exec_shell_command", "arguments": "{\"command\":\"ls ~/Docu"}}]},
                             {"role": "tool", "tool_call_id": "t1", "content": "Error"}, {"role": "user", "content": "sigue"}]}
        st, _ = pedir(pm, "POST", "/v1/chat/completions", rota)
        st2, _ = pedir(pp, "POST", "/v1/chat/completions", rota)
        sana = dict(rota, messages=rota["messages"][:1])
        st3, _ = pedir(pp, "POST", "/v1/chat/completions", sana)
        prueba("una orden a medias ya no traba el chat (directo 500, por la página 200)", st == 500 and st2 == 200 and st3 == 200,
               "%s/%s/%s" % (st, st2, st3))
        s = socket.create_connection(("127.0.0.1", pp))
        cuerpo = b'{"lento": true}'
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + CLAVE.encode() +
                  b"\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(cuerpo), cuerpo))
        s.recv(200)
        s.close()
        prueba("si la página se va, el motor deja de contestar", desconexion_vista.wait(6))

        # --- chats
        st, _ = pedir(pp, "GET", "/ia-chats/estado", clave=None)
        st2, _ = pedir(pp, "GET", "/ia-chats/estado", clave="falsa")
        prueba("chats: sin clave o con clave falsa, 401", st == 401 and st2 == 401, "%s/%s" % (st, st2))
        st, e = pedir(pp, "GET", "/ia-chats/estado")
        base = json.loads(e)["base"]
        prueba("chats: estado con la clave corta", st == 200 and base)
        cambios = [{"tipo": "c", "id": "c1", "huella": "h1", "datos": {"id": "c1", "name": "Hola ñandú 😀"}},
                   {"tipo": "m", "id": "m1", "huella": "h2", "datos": {"id": "m1", "convId": "c1", "content": "uno"}},
                   {"tipo": "m", "id": "m2", "huella": "h3", "datos": {"id": "m2", "convId": "c1", "content": "dos \ud83d"}}]
        st, r = pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "A", "cambios": cambios})
        prueba("chats: el equipo A sube 3 (con acentos, emoji y un medio emoji)", st == 200 and json.loads(r)["nuevos"] == 3, r.decode()[:80])
        st, r = pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "A", "cambios": cambios})
        prueba("chats: lo mismo otra vez no cuenta como cambio", json.loads(r)["nuevos"] == 0)
        st, r = pedir(pp, "GET", "/ia-chats/bajar?desde=0&equipo=B")
        b = json.loads(r)
        prueba("chats: el equipo B baja los 3 con su contenido",
               len(b["cambios"]) == 3 and all("datos" in x for x in b["cambios"]) and b["cambios"][0]["datos"]["name"] == "Hola ñandú 😀")
        st, r = pedir(pp, "GET", "/ia-chats/bajar?desde=0&equipo=A")
        prueba("chats: el equipo A desde cero también los baja enteros", all("datos" in x for x in json.loads(r)["cambios"]))
        seq = b["hasta"]
        pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "A", "cambios": [
            {"tipo": "m", "id": "m3", "huella": "h4", "datos": {"id": "m3", "convId": "c1", "content": "tres"}}]})
        st, r = pedir(pp, "GET", "/ia-chats/bajar?desde=%d&equipo=A" % seq)
        x = json.loads(r)["cambios"]
        prueba("chats: lo que subió A, A no lo vuelve a bajar", len(x) == 1 and x[0].get("propio") == 1 and "datos" not in x[0])
        resultado = {}

        def esperar():
            t = time.time()
            resultado["r"] = json.loads(pedir(pp, "GET", "/ia-chats/esperar?desde=%d" % (seq + 1))[1])
            resultado["t"] = time.time() - t

        h = threading.Thread(target=esperar)
        h.start()
        time.sleep(0.5)
        pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "B", "cambios": [
            {"tipo": "c", "id": "c1", "huella": "", "borrado": 1}]})
        h.join(10)
        prueba("chats: el aviso llega al momento cuando otro equipo guarda", resultado.get("t", 99) < 1.5,
               "%.2f s" % resultado.get("t", 99))
        t = time.time()
        pedir(pp, "GET", "/ia-chats/esperar?desde=%d" % (seq + 10))
        prueba("chats: sin novedades, el aviso espera y contesta", 2.5 < time.time() - t < 6, "%.1f s" % (time.time() - t))
        st, r = pedir(pp, "GET", "/ia-chats/bajar?desde=%d&equipo=A" % (seq + 1))
        x = json.loads(r)["cambios"]
        prueba("chats: el borrado llega a los otros", len(x) == 1 and x[0]["borrado"] == 1 and "datos" not in x[0])
        db = sqlite3.connect(os.path.join(estado, "chats", "chats.sqlite"))
        fila = db.execute("SELECT borrado, datos FROM registros WHERE tipo='c' AND id='c1'").fetchone()
        db.close()
        prueba("chats: lo borrado se puede recuperar (el contenido sigue en la base)", fila and fila[0] == 1 and "ñandú" in json.loads(fila[1])["name"])
        st, r = pedir(pp, "POST", "/ia-chats/subir", {"base": "otra", "equipo": "A", "cambios": []})
        prueba("chats: si la base de la Mac es otra, 409", st == 409 and json.loads(r)["base"] == base)
        st, _ = pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "A", "cambios": [{"tipo": "x", "id": "1", "huella": "h"}]})
        prueba("chats: un cambio mal formado se rechaza", st == 400)
        copias = os.listdir(os.path.join(estado, "chats", "copias"))
        prueba("chats: copia del día", len(copias) == 1, ",".join(copias))
        permisos = oct(os.stat(os.path.join(estado, "chats", "chats.sqlite")).st_mode & 0o777)
        prueba("chats: la base solo la lee tu usuario", permisos == "0o600", permisos)

        # --- trabajos de la Mac (la IA con herramientas)
        HERR = [{"type": "function", "function": {"name": "exec_shell_command", "parameters": {}}}]
        st, datos = pedir(pp, "POST", "/v1/chat/completions",
                          {"stream": True, "tools": HERR, "messages": [{"role": "user", "content": "haz una orden"}]},
                          cab={"X-Conversation-Id": "chat-t1::falso", "x-tool-cwd": "/tmp"})
        objs, fin = leer_sse(datos)
        escrito, pensado = texto_de(objs), texto_de(objs, "reasoning_content")
        prueba("trabajo: la Mac ejecuta la orden y sigue sola hasta la respuesta",
               st == 200 and fin and "Ejecuta" in escrito and "echo hola" in escrito and "Listo: hola-desde-la-mac" in escrito,
               escrito.replace("\n", " ")[:120])
        prueba("trabajo: a la página no le llega ninguna orden (no la ejecuta otra vez)",
               not any(o["choices"][0]["delta"].get("tool_calls") for o in objs if o.get("choices"))
               and [o["choices"][0]["finish_reason"] for o in objs if o.get("choices") and o["choices"][0]["finish_reason"]] == ["stop"])
        prueba("trabajo: lo que pensó llega en los dos turnos", "voy a mirar" in pensado and "ya tengo el resultado" in pensado)
        prueba("trabajo: la orden va al motor con su carpeta", len(ORDENES) == 1 and ORDENES[0]["cwd"] == "/tmp"
               and ORDENES[0]["cuerpo"] == {"tool": "exec_shell_command", "params": {"command": "echo hola"}})
        roles = [m["role"] for m in PEDIDOS[-1]["messages"]]
        prueba("trabajo: al motor le llega la orden de verdad con su resultado", roles == ["user", "assistant", "tool"]
               and PEDIDOS[-1]["messages"][1]["tool_calls"][0]["function"]["arguments"] == '{"command": "echo hola"}', str(roles))
        prueba("trabajo: cada turno le castiga al motor las palabras con letras chinas",
               PEDIDOS[-1].get("logit_bias") == [[2, -5.0], [3, -5.0]] and PEDIDOS[-2].get("logit_bias") == [[2, -5.0], [3, -5.0]],
               str(PEDIDOS[-1].get("logit_bias")))
        st, r = pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t1::falso", "otro"]})
        lista = json.loads(r)
        prueba("trabajo: la página sabe que ese chat terminó", st == 200 and len(lista) == 1
               and lista[0]["conversation_id"] == "chat-t1::falso" and lista[0]["is_done"] is True, r.decode()[:120])
        st, otra = pedir(pp, "GET", "/v1/stream?conv_id=chat-t1&from=0")
        st2, cola = pedir(pp, "GET", "/v1/stream?conv_id=chat-t1&from=%d" % (len(datos) - 40))
        prueba("trabajo: se puede pedir otra vez, entera o desde un punto", st == 200 and otra == datos and cola == datos[-40:])
        st, _ = pedir(pp, "GET", "/v1/stream?conv_id=chat-t1&from=0", clave=None)
        st2, _ = pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "tools": HERR, "messages": [{"role": "user", "content": "x"}]},
                       clave=None, cab={"X-Conversation-Id": "chat-t9"})
        prueba("trabajo: sin clave, nada (401)", st == 401 and st2 == 401, "%s/%s" % (st, st2))
        antes = len(PEDIDOS)
        pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "messages": [
            {"role": "user", "content": "haz una orden"},
            {"role": "assistant", "content": escrito, "reasoning_content": pensado},
            {"role": "user", "content": "¿y ahora?"}]}, cab={"X-Conversation-Id": "chat-t1"})
        roles = [m["role"] for m in PEDIDOS[antes]["messages"]] if len(PEDIDOS) > antes else []
        prueba("trabajo: en el siguiente mensaje la IA ve lo que hizo, con sus órdenes",
               roles == ["user", "assistant", "tool", "assistant", "user"]
               and PEDIDOS[antes]["messages"][1].get("tool_calls") and "reasoning_content" in PEDIDOS[antes]["messages"][1], str(roles))

        # sigue aunque la página se vaya
        n_ordenes = len(ORDENES)
        s = socket.create_connection(("127.0.0.1", pp))
        cuerpo = json.dumps({"stream": True, "tools": HERR, "messages": [{"role": "user", "content": "orden lenta"}]}).encode()
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + CLAVE.encode() +
                  b"\r\nX-Conversation-Id: chat-t2\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(cuerpo), cuerpo))
        s.recv(300)
        s.close()
        time.sleep(1)
        st, r = pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t2"]})
        en_marcha = json.loads(r)[0]["is_done"] is False
        time.sleep(5)
        st, datos2 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t2&from=0")
        objs2, fin2 = leer_sse(datos2)
        prueba("trabajo: si la página se va, la Mac sigue y al volver está todo",
               en_marcha and fin2 and "Listo: hola-desde-la-mac" in texto_de(objs2) and len(ORDENES) == n_ordenes + 1)

        # parar
        s = socket.create_connection(("127.0.0.1", pp))
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + CLAVE.encode() +
                  b"\r\nX-Conversation-Id: chat-t3\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(cuerpo), cuerpo))
        s.recv(300)
        time.sleep(1)
        t0 = time.time()
        st, _ = pedir(pp, "DELETE", "/v1/stream?conv_id=chat-t3::falso")
        for _ in range(30):
            r = json.loads(pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t3"]})[1])
            if r and r[0]["is_done"]:
                break
            time.sleep(0.1)
        s.close()
        st3, datos3 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t3&from=0")
        prueba("trabajo: «parar» en la página para el trabajo en la Mac",
               st == 200 and r and r[0]["is_done"] and time.time() - t0 < 3 and "Lo paraste" in texto_de(leer_sse(datos3)[0]),
               "%.1f s" % (time.time() - t0))

        # lo que lleva el trabajo queda en el chat (para la página que no lo está mirando en vivo)
        st, e = pedir(pp, "GET", "/ia-chats/estado")
        base = json.loads(e)["base"]
        seq0 = json.loads(e)["seq"]
        msj = {"id": "m-t5", "convId": "chat-t5", "type": "text", "timestamp": int(time.time() * 1000),
               "role": "assistant", "content": "", "parent": "u-t5", "children": [], "toolCalls": "", "model": "falso"}
        pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "iphone", "cambios": [
            {"tipo": "m", "id": "m-t5", "huella": "h-vacio", "borrado": 0, "datos": msj}]})
        s = socket.create_connection(("127.0.0.1", pp))
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + CLAVE.encode() +
                  b"\r\nX-Conversation-Id: chat-t5\r\nContent-Type: application/json\r\nContent-Length: %d\r\n\r\n%s" % (len(cuerpo), cuerpo))
        s.recv(300)
        s.close()      # la página se fue (Safari en segundo plano)

        def mensaje_en_la_mac():
            r = json.loads(pedir(pp, "GET", "/ia-chats/bajar?desde=%d&equipo=iphone" % seq0)[1])
            x = [c for c in r["cambios"] if c["id"] == "m-t5" and "datos" in c]
            return x[-1] if x else None

        time.sleep(2)
        a_medias = mensaje_en_la_mac()
        en_marcha = json.loads(pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t5"]})[1])[0]["is_done"] is False
        prueba("avance: mientras trabaja, lo que lleva ya está en el chat",
               en_marcha and a_medias and "Ejecuta" in a_medias["datos"]["content"] and "Listo" not in a_medias["datos"]["content"]
               and a_medias["datos"].get("reasoningContent") == "voy a mirar")
        time.sleep(4)
        st, datos5 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t5&from=0")
        objs5, _ = leer_sse(datos5)
        final = mensaje_en_la_mac()
        prueba("avance: al terminar, la respuesta entera queda en el chat (igual a la de la página)",
               final and final["datos"]["content"] == texto_de(objs5) and "Listo: hola-desde-la-mac" in texto_de(objs5)
               and final["datos"]["reasoningContent"] == texto_de(objs5, "reasoning_content")
               and final["datos"]["model"] == "falso" and list(final["datos"])[:5] == list(msj)[:5])
        if shutil.which("node") and final:
            fuente = open(RAIZ / "lib" / "ia-chats.js", encoding="utf-8").read()
            funcion = fuente[fuente.index("  function huellaYTam(obj) {"):fuente.index("  // ---------------------------------------------------------------- hablar con la Mac")]
            h = subprocess.run(["node", "-e", funcion + "process.stdout.write(huellaYTam(JSON.parse(process.argv[1]))[0])",
                                json.dumps(final["datos"], ensure_ascii=False)], capture_output=True, text=True).stdout
            prueba("avance: la huella de la Mac es la misma que calcula la página", h == final["huella"], "%s / %s" % (h, final["huella"]))
        trozo_pagina = dict(final["datos"], content=final["datos"]["content"][:12]) if final else msj
        pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "iphone", "cambios": [
            {"tipo": "m", "id": "m-t5", "huella": "h-trozo", "borrado": 0, "datos": trozo_pagina}]})
        time.sleep(1)
        otra_vez = mensaje_en_la_mac()
        prueba("avance: si la página guarda encima solo un trozo, la Mac vuelve a poner la entera",
               otra_vez and final and otra_vez["datos"]["content"] == final["datos"]["content"])
        a_mano = dict(final["datos"], content="Esto lo escribí yo") if final else msj
        pedir(pp, "POST", "/ia-chats/subir", {"base": base, "equipo": "iphone", "cambios": [
            {"tipo": "m", "id": "m-t5", "huella": "h-mano", "borrado": 0, "datos": a_mano}]})
        time.sleep(1)
        fila = sqlite3.connect(os.path.join(estado, "chats", "chats.sqlite")).execute(
            "SELECT datos FROM registros WHERE tipo='m' AND id='m-t5'").fetchone()
        prueba("avance: lo que cambias a mano no se pisa", fila and json.loads(fila[0])["content"] == "Esto lo escribí yo")

        # un mensaje que llega mientras la Mac trabaja en ese chat: espera, no para lo anterior
        def mandar(conv, mensajes):
            c = json.dumps({"stream": True, "tools": HERR, "messages": mensajes}).encode()
            s = socket.create_connection(("127.0.0.1", pp))
            s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + CLAVE.encode() +
                      b"\r\nX-Conversation-Id: " + conv.encode() + b"::falso\r\nContent-Type: application/json"
                      b"\r\nContent-Length: %d\r\n\r\n%s" % (len(c), c))
            return s

        def leer_todo(s):
            datos = b""
            s.settimeout(30)
            while not datos.endswith(b"0\r\n\r\n"):
                d = s.recv(65536)
                if not d:
                    break
                datos += d
            s.close()
            return datos

        antes = len(PEDIDOS)
        primero = [{"role": "user", "content": "orden lenta seis"}]
        s1 = mandar("chat-t6", primero)
        s1.recv(300)
        s1.close()                         # la página se fue a mitad
        time.sleep(1)
        s2 = mandar("chat-t6", primero + [{"role": "assistant", "content": "\n\n▶ **Ejecuta** `sleep 4; e",
                                           "reasoning_content": "voy a mirar"},
                                          {"role": "user", "content": "y otra cosa"}])
        t0 = time.time()
        datos6a = leer_todo(s2)               # mientras espera: se lleva el aviso y deja de mirar
        rapido6 = time.time() - t0
        texto6a = texto_de(leer_sse(datos6a.replace(b"\r\n", b"\n"))[0])
        st, lk = pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t6::falso"]})
        en_espera = [x for x in json.loads(lk) if x.get("conversation_id") == "chat-t6::falso"]
        st, re6 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t6::falso&from=0")
        texto6r = texto_de(leer_sse(re6)[0])
        prueba("espera: la página se lleva el aviso y deja de mirar (así ve en el chat cómo avanza lo anterior)",
               rapido6 < 7 and texto6a.startswith("⏳ Termino lo anterior") and "Listo:" not in texto6a
               and en_espera and en_espera[0]["is_done"] and texto6r.startswith("⏳ Termino lo anterior")
               and "Listo:" not in texto6r, "%.1f s %s" % (rapido6, en_espera))
        for _ in range(60):                   # cuando lo anterior termina, este empieza y la página lo retoma
            st, lk = pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t6::falso"]})
            x = [y for y in json.loads(lk) if y.get("conversation_id") == "chat-t6::falso"]
            if x and x[0].get("completed_at"):
                break
            time.sleep(0.5)
        st, datos6 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t6::falso&from=0")
        texto6 = texto_de(leer_sse(datos6)[0])
        nuevos = PEDIDOS[antes:]
        donde = lambda f: next((i for i, x in enumerate(nuevos) if f(x["messages"])), None)
        fin_1 = donde(lambda m: m[0]["content"] == "orden lenta seis" and m[-1]["role"] == "tool" and len(m) == 3)
        empieza_2 = donde(lambda m: m[-1].get("content") == "y otra cosa")
        roles = [x["role"] for x in nuevos[empieza_2]["messages"]] if empieza_2 is not None else []
        prueba("espera: un mensaje nuevo no para lo que la Mac estaba haciendo",
               fin_1 is not None and empieza_2 is not None and fin_1 < empieza_2, "%s, %s" % (fin_1, empieza_2))
        prueba("espera: al retomarlo, la página ve el aviso y luego la respuesta",
               texto6.startswith("⏳ Termino lo anterior") and "Listo: hola-desde-la-mac" in texto6, texto6[:60])
        prueba("espera: la IA recibe lo anterior entero, con sus órdenes (no el trozo de la página)",
               roles == ["user", "assistant", "tool", "assistant", "user"]
               and nuevos[empieza_2]["messages"][1].get("tool_calls")
               and "reasoning_content" in nuevos[empieza_2]["messages"][1], str(roles))
        registro = open(os.path.join(tmp, "pagina.log"), encoding="utf-8").read()
        prueba("espera: lo anota el registro", "espera a que la Mac termine lo anterior" in registro
               and "sigue con el mensaje que esperaba" in registro)

        # «parar» mientras espera: para los dos
        antes = len(PEDIDOS)
        s1 = mandar("chat-t7", [{"role": "user", "content": "orden lenta siete"}])
        s1.recv(300)
        time.sleep(1)
        s2 = mandar("chat-t7", [{"role": "user", "content": "orden lenta siete"}, {"role": "user", "content": "otra"}])
        leer_todo(s2)
        t0 = time.time()
        st, _ = pedir(pp, "DELETE", "/v1/stream?conv_id=chat-t7::falso")
        for _ in range(20):
            st7, lk = pedir(pp, "POST", "/v1/streams/lookup", {"conversation_ids": ["chat-t7::falso"]})
            x = [y for y in json.loads(lk) if y.get("conversation_id") == "chat-t7::falso"]
            if x and x[0].get("completed_at"):
                break
            time.sleep(0.2)
        rapido = time.time() - t0
        _, datos7 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t7::falso&from=0")
        s1.close()
        time.sleep(4.5)
        siguio = [x for x in PEDIDOS[antes:] if x["messages"][-1]["role"] == "tool" or x["messages"][-1].get("content") == "otra"]
        prueba("espera: «parar» para lo anterior y lo que esperaba",
               st == 200 and rapido < 3 and "Lo paraste" in texto_de(leer_sse(datos7)[0])
               and not siguio, "%.1f s, %d pedidos de más" % (rapido, len(siguio)))

        # un trabajo largo que se acerca a lo que le cabe a la IA: se recortan sus resultados más viejos
        antes = len(PEDIDOS)
        st, datos8 = pedir(pp, "POST", "/v1/chat/completions",
                           {"stream": True, "tools": HERR, "messages": [{"role": "user", "content": "seis órdenes grandes"}]},
                           cab={"X-Conversation-Id": "chat-t8::falso"})
        texto8 = texto_de(leer_sse(datos8)[0])
        recortados = [x for x in PEDIDOS[antes:] for m in x["messages"]
                      if m.get("role") == "tool" and m["content"].endswith("(recortado: era muy largo para lo que le cabe a la IA)")]
        ultimo8 = PEDIDOS[-1]["messages"] if len(PEDIDOS) > antes else []
        registro = open(os.path.join(tmp, "pagina.log"), encoding="utf-8").read()
        prueba("largo: un trabajo que se llena recorta sus resultados viejos y termina",
               st == 200 and texto8.count("Ejecuta") == 6 and "Listo:" in texto8 and recortados
               and len([m for m in ultimo8 if m.get("role") == "tool"]) == 6
               and ultimo8[-1]["content"] == GRANDE and "recorté" in registro, "%d pedidos con recorte" % len(recortados))

        # sin tope de pasos (por defecto): un trabajo de 105 pasos seguidos llega al final
        antes = len(PEDIDOS)
        st, datos10 = pedir(pp, "POST", "/v1/chat/completions",
                            {"stream": True, "tools": HERR, "messages": [{"role": "user", "content": "muchos pasos"}]},
                            cab={"X-Conversation-Id": "chat-t10::falso"})
        texto10 = texto_de(leer_sse(datos10)[0])
        prueba("sin tope: un trabajo de 105 pasos seguidos termina (antes se paraba en 100)",
               st == 200 and texto10.count("Ejecuta") == 105 and "Listo:" in texto10 and "Paré" not in texto10
               and len(PEDIDOS) - antes == 106, "%d órdenes, %d pedidos" % (texto10.count("Ejecuta"), len(PEDIDOS) - antes))

        # el chat siguiente: ese trabajo va resumido (no cabe entero); uno chico, entero
        st, d1 = pedir(pp, "GET", "/v1/stream?conv_id=chat-t1&from=0")
        texto1 = texto_de(leer_sse(d1)[0])
        antes = len(PEDIDOS)
        pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "tools": HERR, "messages": [
            {"role": "user", "content": "seis órdenes grandes"}, {"role": "assistant", "content": texto8},
            {"role": "user", "content": "haz una orden"}, {"role": "assistant", "content": texto1},
            {"role": "user", "content": "¿y ahora?"}]}, cab={"X-Conversation-Id": "chat-t9::falso"})
        llego = PEDIDOS[antes]["messages"] if len(PEDIDOS) > antes else []
        roles = [m["role"] for m in llego]
        registro = open(os.path.join(tmp, "pagina.log"), encoding="utf-8").read()
        prueba("largo: en un chat largo, el trabajo viejo va resumido y el reciente entero",
               roles == ["user", "assistant", "user", "assistant", "tool", "assistant", "user"]
               and llego[1]["content"] == texto8 and not llego[1].get("tool_calls") and llego[3].get("tool_calls")
               and "van resumidos" in registro, str(roles))

        # una orden sin resultado (el trabajo se cortó a mitad) se completa, si no el motor rechaza el chat
        spec = importlib.util.spec_from_file_location("pagina_prueba", str(RAIZ / "lib" / "pagina.py"))
        pn = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pn)
        cortado = [{"role": "assistant", "content": "", "tool_calls": [{"id": "a"}, {"id": "b"}]},
                   {"role": "tool", "tool_call_id": "a", "content": "ok"}]
        hecho = pn.completar_ordenes(cortado)
        prueba("espera: una orden que no llegó a ejecutarse lleva su resultado",
               [m.get("tool_call_id") for m in hecho] == [None, "a", "b"] and "no llegó" in hecho[-1]["content"])

        # --- fotos: una foto cuenta como imagen, no como su texto en base64
        import trabajos as tb
        foto = "data:image/jpeg;base64," + "A" * 300000
        con_foto = [{"role": "user", "content": [{"type": "text", "text": "¿qué ves?"},
                                                 {"type": "image_url", "image_url": {"url": foto}}]}]
        n_foto = tb.contar("127.0.0.1", pm, "Bearer " + CLAVE, con_foto)
        prueba("fotos: una foto cuenta como imagen (~2 mil), no como 100 mil de texto",
               tb.IMAGEN_TOKENS <= n_foto < tb.IMAGEN_TOKENS + 200, str(n_foto))
        antes = len(PEDIDOS)
        st, d10 = pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "tools": HERR, "messages": [
            {"role": "user", "content": [{"type": "text", "text": "haz una orden"},
                                         {"type": "image_url", "image_url": {"url": foto}}]}]},
            cab={"X-Conversation-Id": "chat-t10::falso"})
        llego = PEDIDOS[antes]["messages"][0]["content"] if len(PEDIDOS) > antes else []
        prueba("fotos: la foto llega entera a la IA y el trabajo termina",
               st == 200 and "Listo:" in texto_de(leer_sse(d10)[0]) and isinstance(llego, list)
               and llego[1]["image_url"]["url"] == foto, str(st))

        # --- crear imágenes: la IA tiene la orden, la Mac dibuja y la imagen se ve en la respuesta
        antes = len(PEDIDOS)
        st, d11 = pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "tools": HERR, "messages": [
            {"role": "user", "content": "dibuja un letrero"}]}, cab={"X-Conversation-Id": "chat-t11::falso"})
        texto11 = texto_de(leer_sse(d11)[0])
        nombres = [((h.get("function") or {}).get("name")) for h in (PEDIDOS[antes].get("tools") if len(PEDIDOS) > antes else [])]
        m = re.search(r"!\[Imagen creada\]\(/ia-imagenes/([A-Za-z0-9]+\.png)\)", texto11)
        st_img, png = pedir(pp, "GET", "/ia-imagenes/" + m.group(1), clave=None) if m else (0, b"")
        resultado = [x for x in PEDIDOS[-1]["messages"] if x.get("role") == "tool"]
        registro_img = open(os.path.join(tmp, "imagenes.log"), encoding="utf-8").read()
        prueba("imágenes: la IA recibe la orden generar_imagen", "generar_imagen" in nombres, str(nombres))
        prueba("imágenes: la imagen sale en la respuesta y se puede abrir sin clave",
               st == 200 and m and st_img == 200 and png == PNG and "Crea una imagen" in texto11 and "640×672" in texto11,
               "%s %s" % (st, st_img))
        esperas = [tb.imagenes.espera(a, b) for a, b in ((1024, 1024), (1024, 1536), (1536, 1024), (512, 512), (1536, 1536), (None, None))]
        prueba("imágenes: el aviso dice lo que tarda según el tamaño",
               esperas == ["unos 2 minutos y medio", "unos 4 minutos", "unos 4 minutos", "como un minuto",
                           "unos 6 minutos", "unos 2 minutos y medio"]
               and "Dibujando: tarda un minuto y medio" in texto11, str(esperas))
        prueba("imágenes: la IA sabe que ya se mostró (no repite el enlace)",
               resultado and resultado[-1]["content"].startswith("Listo: la imagen") and "Listo: Listo" in texto11)
        prueba("imágenes: el registro no guarda lo que pediste dibujar",
               "sampling completed" in registro_img and "Señal" not in registro_img and "prompt" not in registro_img.lower())
        st, d12 = pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "tools": HERR, "messages": [
            {"role": "user", "content": "dibuja algo que falla"}]}, cab={"X-Conversation-Id": "chat-t12::falso"})
        texto12 = texto_de(leer_sse(d12)[0])
        prueba("imágenes: si el programa falla, se ve el aviso y el trabajo termina",
               st == 200 and "⚠️" in texto12 and "no se pudo crear la imagen" in texto12 and "/ia-imagenes/" not in texto12)
        malos = ["/ia-imagenes/../estado/claves-motor", "/ia-imagenes/x.png", "/ia-imagenes/" + "a" * 30 + ".PNG",
                 "/ia-imagenes/%2e%2e%2fclaves-motor"]
        prueba("imágenes: un nombre que no es de una imagen creada da 404",
               all(pedir(pp, "GET", r, clave=None)[0] == 404 for r in malos))

        # sin herramientas o sin chat: pasa al motor como antes
        antes = len(PEDIDOS)
        st, _ = pedir(pp, "POST", "/v1/chat/completions", {"stream": True, "messages": [{"role": "user", "content": "hola"}]},
                      cab={"X-Conversation-Id": "chat-t4"})
        prueba("sin herramientas: pasa al motor como antes", st == 200 and len(PEDIDOS) == antes + 1
               and not PEDIDOS[-1].get("tools"))

        # --- motor apagado
        motor.shutdown()
        motor.server_close()
        st, r = pedir(pp, "GET", "/props")
        prueba("motor apagado: 502 con un mensaje claro", st == 502 and "prendida" in r.decode(), str(st))
    finally:
        pagina.terminate()
        try:
            pagina.wait(10)
        except subprocess.TimeoutExpired:
            pagina.kill()
        log.close()
    fallas = [r for r in RESULTADOS if not r[1]]
    print("\n%d de %d bien" % (len(RESULTADOS) - len(fallas), len(RESULTADOS)))
    if fallas:
        print("Registro de la página:", os.path.join(tmp, "pagina.log"))
    else:
        subprocess.run(["rm", "-rf", tmp])
    return 1 if fallas else 0


if __name__ == "__main__":
    sys.exit(main())
