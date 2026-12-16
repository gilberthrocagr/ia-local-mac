#!/usr/bin/python3
"""Pruebas de la página con los chats guardados en la Mac (lib/pagina.py), sin el modelo.

Prende un motor de mentira (sirve una página y un código con lo mismo que busca pagina.py, y
contesta de a poco como el de verdad) y lib/pagina.py delante, en puertos libres y con una carpeta
temporal. No toca la IA de verdad, ni sus chats, ni Tailscale.

Uso: /usr/bin/python3 pruebas/probar_chats.py
"""
import gzip
import http.client
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CLAVE = "clave-de-prueba-123"
RESULTADOS = []

INDICE = b"""<!doctype html><html><head><meta charset="utf-8" />
<link href="./_app/immutable/bundle.PRUEBA1.js" rel="modulepreload">
</head><body></body></html>"""
CODIGO = (b'var x=1;class MT{}const fn={conversations:"conversations"};'
          b'class QZt extends MT{[fn.conversations];[fn.groups];[fn.messages];constructor(){super("LlamaUi")}}'
          b'const En=new QZt;class Rlr{async loadConversations(){const e=1}}const dt=new Rlr;'
          b'class dcr{async reload(){this.groups=await 1}}const df=new dcr;'
          b'class ecr{isChatLoadingInternal(e){return!1}}const Cn=new ecr;'
          b'async function lee(d,h,p){const $=await Yn.resumeStream(d,h,p).catch(()=>null);return $}')
SW = (b'define(["./workbox-1"],function(e){e.precacheAndRoute([{url:"./",revision:"aaaa1111"},'
      b'{url:"_app/immutable/bundle.PRUEBA1.js",revision:null}],{})});')

desconexion_vista = threading.Event()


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
        self.enviar(200, b'{"ok":true}', "application/json")

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        cuerpo = json.loads(self.rfile.read(n) or b"{}")
        if self.headers.get("Authorization") != "Bearer " + CLAVE:
            return self.enviar(401, b'{"error":"Invalid API Key"}', "application/json")
        for m in cuerpo.get("messages") or []:    # como el de verdad: una orden a medias traba todo el chat
            for c in m.get("tool_calls") or []:
                try:
                    json.loads(c["function"]["arguments"])
                except ValueError:
                    return self.enviar(500, b'{"error":"Failed to parse tool call arguments as JSON"}', "application/json")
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


def main():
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
    env = dict(os.environ, IA_RAIZ=str(RAIZ), IA_ESTADO=estado, IA_PUERTO=str(pm), IA_PUERTO_PAGINA=str(pp),
               IA_CHATS_ESPERA="3")
    log = open(os.path.join(tmp, "pagina.log"), "w")
    pagina = subprocess.Popen(["/usr/bin/python3", "-I", str(RAIZ / "lib" / "pagina.py")], env=env, stdout=log, stderr=log)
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
        prueba("código: al volver a la página, reintenta traer la respuesta cortada",
               "for(let __iaN=0;__iaN<8;__iaN++)" in js and "const $=await Yn.resumeStream" not in js and "$=await Yn.resumeStream(d,h,p)" in js)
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
