"""Motor de mentira para probar la página en el iPhone (ver COMO-PROBAR.md). Uso: python3 motor_falso.py 18097

- Sin herramientas: corta la 1.ª respuesta de cada chat a la mitad y falla las FALLAS (2) primeras veces
  que la página la pide de nuevo.
- Si el mensaje dice «dibuja», pide la orden generar_imagen (la página de prueba la hace con
  IA_IMAGENES_SD: el programa de verdad tarda ~2,5 min; uno de mentira que copie un PNG, al momento).
- Con herramientas: pide una orden (`ls ~/carpeta-de-prueba`) y contesta. Si el mensaje dice «largo»,
  pide 12 órdenes seguidas (~65 s de trabajo), para salir de Safari a mitad.
- Las órdenes (/tools) no se ejecutan: contesta siempre lo mismo.
- La página y lo que pide clave (/props, /v1/models…) lo saca del motor de verdad (18080), que debe
  estar prendido; para eso usa la clave del iPhone de estado/clave-iphone. La clave de prueba es CLAVE."""
import json, os, socket, sys, threading, time, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CLAVE = "clave-prueba-e2e-1"
REAL = "http://127.0.0.1:" + (os.environ.get("IA_PUERTO") or "18080")
PEDIDOS = os.environ.get("PEDIDOS")   # si se da, ahí se anotan los pedidos que llegan (sin la clave)
def clave_real():
    with open(os.path.join(RAIZ, "estado", "clave-iphone"), encoding="utf-8") as f:
        return f.read().strip()
FALLAS = int(os.environ.get("FALLAS", "2"))
PALABRAS = 60
flujos = {}          # conv -> {"datos": bytearray, "listo": bool, "cond": Condition}
cortados = set()
intentos = {}
cand = threading.Lock()
def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)
def generar(f):
    def ev(d):
        with f["cond"]:
            f["datos"] += b"data: " + json.dumps(d).encode() + b"\n\n"
            f["cond"].notify_all()
    base = {"id": "chatcmpl-falso", "model": "qwen3.8", "object": "chat.completion.chunk", "created": int(time.time())}
    ev(dict(base, choices=[{"index": 0, "finish_reason": None, "delta": {"role": "assistant", "content": None}}]))
    for i in range(PALABRAS):
        time.sleep(0.08)
        ev(dict(base, choices=[{"index": 0, "finish_reason": None, "delta": {"content": "palabra%d " % (i + 1)}}]))
    ev(dict(base, choices=[{"index": 0, "finish_reason": "stop", "delta": {}}],
            timings={"prompt_n": 5, "prompt_ms": 10.0, "predicted_n": PALABRAS, "predicted_ms": 4800.0}))
    with f["cond"]:
        f["datos"] += b"data: [DONE]\n\n"
        f["listo"] = True
        f["cond"].notify_all()
class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def json(self, st, obj):
        b = json.dumps(obj).encode()
        self.send_response(st); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def ok_clave(self):
        if (self.headers.get("Authorization") or "").lower() != ("Bearer " + CLAVE).lower():
            self.json(401, {"error": {"code": 401, "message": "Invalid API Key", "type": "authentication_error"}}); return False
        return True
    def enviar_flujo(self, f, desde, cortar_en=None):
        self.send_response(200); self.send_header("Content-Type", "text/event-stream")
        self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
        pos = desde
        while True:
            with f["cond"]:
                while len(f["datos"]) <= pos and not f["listo"]:
                    f["cond"].wait(1)
                trozo = bytes(f["datos"][pos:]); listo = f["listo"]
            if trozo:
                if cortar_en is not None and pos + len(trozo) >= cortar_en:
                    self.wfile.write(b"%x\r\n%s\r\n" % (cortar_en - pos, trozo[:cortar_en - pos])); self.wfile.flush()
                    log("CORTO la conexión en el byte", cortar_en)
                    self.connection.shutdown(socket.SHUT_RDWR); self.close_connection = True
                    return
                self.wfile.write(b"%x\r\n%s\r\n" % (len(trozo), trozo)); self.wfile.flush(); pos += len(trozo)
            elif listo:
                self.wfile.write(b"0\r\n\r\n"); return
    def do_GET(self):
        ruta = self.path.split("?")[0]
        if ruta == "/v1/stream":
            if not self.ok_clave(): return
            q = dict(x.split("=", 1) for x in self.path.split("?", 1)[1].split("&"))
            conv = urllib.request.unquote(q.get("conv_id", "")); desde = int(q.get("from", "0"))
            with cand:
                intentos[conv] = intentos.get(conv, 0) + 1; n = intentos[conv]
            f = flujos.get(conv)
            if not f:
                return self.json(404, {"error": {"code": 404, "message": "File Not Found"}})
            if n <= FALLAS:
                log("pedido de retomar #%d desde %d: FALLA a propósito" % (n, desde))
                self.connection.shutdown(socket.SHUT_RDWR); self.close_connection = True; return
            log("pedido de retomar #%d desde el byte %d: lo doy" % (n, desde))
            return self.enviar_flujo(f, desde)
        cab = {k: v for k, v in self.headers.items() if k.lower() not in ("host", "authorization", "connection")}
        if self.headers.get("Authorization"):
            if not self.ok_clave(): return
            cab["Authorization"] = "Bearer " + clave_real()   # /props, /v1/models, /slots, /tools…
        req = urllib.request.Request(REAL + self.path, headers=cab)
        try:
            r = urllib.request.urlopen(req, timeout=10); st, cab, b = r.status, r.getheaders(), r.read()
        except urllib.error.HTTPError as e:
            st, cab, b = e.code, e.headers.items(), e.read()
        self.send_response(st)
        for k, v in cab:
            if k.lower() not in ("transfer-encoding", "connection", "content-length"): self.send_header(k, v)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_DELETE(self):
        self.json(200, {"ok": True})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0); cuerpo = self.rfile.read(n)
        if not self.ok_clave(): return
        ruta = self.path.split("?")[0]
        if ruta == "/v1/streams/lookup":
            return self.json(200, [])
        if ruta == "/tools":
            log("orden ejecutada:", cuerpo.decode()[:120], "carpeta:", self.headers.get("x-tool-cwd"))
            time.sleep(3)
            return self.json(200, {"plain_text_response": "archivo1.txt\narchivo2.txt\n[exit code: 0]"})
        if ruta.endswith("/chat/completions"):
            d = json.loads(cuerpo or b"{}")
            if PEDIDOS:
                with open(PEDIDOS, "a") as fo:
                    fo.write(json.dumps({"cab": {k: v for k, v in self.headers.items() if k.lower() not in ("authorization",)}, "cuerpo": d}) + "\n")
            for m in d.get("messages", []):
                for c in m.get("tool_calls") or []:
                    try: json.loads(c["function"]["arguments"])
                    except ValueError: return self.json(500, {"error": {"code": 500, "message": "Failed to parse tool call arguments as JSON"}})
            if d.get("tools"):
                return self.con_ordenes(d)
            conv = self.headers.get("X-Conversation-Id")
            f = {"datos": bytearray(), "listo": False, "cond": threading.Condition()}
            if conv: flujos[conv] = f
            threading.Thread(target=generar, args=(f,), daemon=True).start()
            cortar = None
            if conv and conv not in cortados:
                cortados.add(conv); cortar = 1600
                log("respuesta nueva del chat; la corto a la mitad")
            return self.enviar_flujo(f, 0, cortar)
        self.json(200, {})
def sse(obj):
    return b"data: " + json.dumps(obj).encode() + b"\n\n"
def trozo(delta, fin=None, **extra):
    return sse(dict({"id": "chatcmpl-x", "model": "qwen3.8", "object": "chat.completion.chunk", "created": int(time.time()),
                     "choices": [{"index": 0, "delta": delta, "finish_reason": fin}]}, **extra))
def _con_ordenes(self, d):
    ultimo = d["messages"][-1]
    roles = [m["role"] for m in d["messages"]]
    log("pedido con herramientas; mensajes:", roles)
    self.send_response(200); self.send_header("Content-Type", "text/event-stream")
    self.send_header("Transfer-Encoding", "chunked"); self.end_headers()
    ultimo_usuario = max(i for i, m in enumerate(d["messages"]) if m["role"] == "user")
    hechas = sum(1 for m in d["messages"][ultimo_usuario:] if m["role"] == "tool")
    pedido = d["messages"][ultimo_usuario].get("content") or ""
    fotos = sum(1 for x in pedido if isinstance(x, dict) and x.get("type") == "image_url") if isinstance(pedido, list) else 0
    texto = pedido if isinstance(pedido, str) else " ".join(x.get("text", "") for x in pedido if isinstance(x, dict))
    if fotos:
        log("el mensaje trae %d foto(s)" % fotos)
    largo = "largo" in texto
    dibujo = "dibuja" in texto.lower()
    if dibujo and hechas == 0:      # como la IA de verdad: pide la orden de crear una imagen
        args = json.dumps({"prompt": "an orange cat sleeping on a laptop keyboard, a small sign that says 'Hecho en la Mac'"})
        partes = [trozo({"role": "assistant", "content": None}), trozo({"reasoning_content": "voy a dibujar"}),
                  trozo({"tool_calls": [{"index": 0, "id": "t-%d" % int(time.time()*1000), "type": "function", "function": {"name": "generar_imagen", "arguments": args}}]}),
                  trozo({}, "tool_calls")]
    elif ultimo["role"] == "tool" and dibujo:
        partes = [trozo({"role": "assistant", "content": None}), trozo({"content": "¡Listo! Ahí tienes el gato."}),
                  trozo({}, "stop", timings={"predicted_n": 8, "predicted_ms": 400.0, "prompt_n": 20, "prompt_ms": 50.0})]
    elif ultimo["role"] == "tool" and largo and hechas < int(os.environ.get("ORDENES_LARGO") or 12):
        args = json.dumps({"command": "ls ~/carpeta-%d" % (hechas + 1)})
        partes = [trozo({"role": "assistant", "content": None})] + [trozo({"reasoning_content": "paso %d " % (hechas + 1)}) for i in range(5)]
        partes += [trozo({"content": "\n\nSigo con la carpeta %d." % (hechas + 1)}),
                   trozo({"tool_calls": [{"index": 0, "id": "t-%d" % int(time.time()*1000), "type": "function", "function": {"name": "exec_shell_command", "arguments": ""}}]})]
        partes += [trozo({"tool_calls": [{"index": 0, "function": {"arguments": args[i:i+6]}}]}) for i in range(0, len(args), 6)]
        partes.append(trozo({}, "tool_calls"))
    elif ultimo["role"] == "tool":
        partes = [trozo({"role": "assistant", "content": None})] + [trozo({"reasoning_content": "reviso %d " % i}) for i in range(10)]
        partes += [trozo({"content": "Listo: encontré "}), trozo({"content": "archivo1.txt y archivo2.txt."}),
                   trozo({}, "stop", timings={"predicted_n": 14, "predicted_ms": 700.0, "prompt_n": 20, "prompt_ms": 50.0})]
    else:
        args = json.dumps({"command": "ls ~/carpeta-de-prueba"})
        partes = [trozo({"role": "assistant", "content": None})] + [trozo({"reasoning_content": "pienso %d " % i}) for i in range(10)]
        partes += [trozo({"content": "Voy a mirar la carpeta."}),
                   trozo({"tool_calls": [{"index": 0, "id": "t-%d" % int(time.time()*1000), "type": "function", "function": {"name": "exec_shell_command", "arguments": ""}}]})]
        partes += [trozo({"tool_calls": [{"index": 0, "function": {"arguments": args[i:i+6]}}]}) for i in range(0, len(args), 6)]
        partes.append(trozo({}, "tool_calls"))
    partes.append(b"data: [DONE]\n\n")
    try:
        for p in partes:
            self.wfile.write(b"%x\r\n%s\r\n" % (len(p), p)); self.wfile.flush(); time.sleep(0.15)
        self.wfile.write(b"0\r\n\r\n")
    except (BrokenPipeError, ConnectionResetError):
        log("el que pidió se fue")
H.con_ordenes = _con_ordenes
class S(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, *a): pass
S(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
