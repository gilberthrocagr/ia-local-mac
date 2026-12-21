#!/usr/bin/python3
# La página del modo iPhone con los chats guardados en esta Mac.
#
# Va entre Tailscale y el motor:  Tailscale -> 127.0.0.1:IA_PUERTO_PAGINA (esto) -> 127.0.0.1:IA_PUERTO (motor)
#
#  - La página ("/", "/sw.js" y su código): la copia fija de pagina/b12292 (o, sin ella, la del motor),
#    con lib/ia-chats.js agregado, que copia los chats del navegador a esta Mac y trae los de tus otros
#    equipos (iPhone, Mac, otra computadora). Fija, para que sea la misma con cualquier motor y modelo.
#  - /ia-chats/...: guarda y entrega los chats (base SQLite en estado/chats/). Pide la misma clave que
#    el motor. Lo borrado se marca como borrado, pero su contenido se queda en la base (se puede
#    recuperar), y cada día se guarda una copia de la base (las últimas 7).
#  - Un mensaje con herramientas en un chat: el trabajo lo hace esta Mac (lib/trabajos.py), así sigue
#    aunque cierres Safari. /v1/stream y /v1/streams/lookup de esos chats los contesta esta página.
#  - Todo lo demás pasa tal cual al motor, también las respuestas que van llegando de a poco.
#
# Si el motor cambia de versión y no se encuentra dónde engancharse, se sirve la página de siempre
# (sin guardar los chats) y se anota en logs/pagina.log.
# Solo usa lo que trae Python. Escrito para el python3 de macOS (3.9).

import gzip
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import select
import signal
import socket
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import trabajos  # noqa: E402  (lib/trabajos.py, al lado de este archivo)
import imagenes  # noqa: E402  (lib/imagenes.py: crear imágenes en la Mac)
import sin_cjk  # noqa: E402  (lib/sin_cjk.py: las palabras con letras chinas que se le prohíben)

RAIZ = os.environ.get("IA_RAIZ") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESTADO = os.environ.get("IA_ESTADO") or os.path.join(RAIZ, "estado")
HOST = "127.0.0.1"
PUERTO_MOTOR = int(os.environ.get("IA_PUERTO") or "18080")
PUERTO = int(os.environ.get("IA_PUERTO_PAGINA") or "18081")
CLAVES = os.environ.get("IA_CLAVES_MOTOR") or os.path.join(ESTADO, "claves-motor")
CARPETA_CHATS = os.environ.get("IA_CHATS_CARPETA") or os.path.join(ESTADO, "chats")
JS = os.path.join(RAIZ, "lib", "ia-chats.js")
# La página fija (pagina/b12292): la que traía el motor b12292, con la que se probaron todos los arreglos.
# Se sirve del disco con cualquier motor (Qwen3 o Qwen4). Vacío o sin la carpeta: la del motor, como antes.
PAGINA_FIJA = os.environ.get("IA_PAGINA_FIJA", os.path.join(RAIZ, "pagina", "b12292"))
PREFIJO = "/ia-chats/"
TOPE_CUERPO = 200 * 1024 * 1024     # lo más que se acepta en un envío de chats
TOPE_BAJADA = 4 * 1024 * 1024       # lo que se manda, más o menos, en cada tanda de bajada
ESPERA_MAX = float(os.environ.get("IA_CHATS_ESPERA") or 25)   # lo que espera /ia-chats/esperar sin novedades
COPIAS = 7                          # copias diarias de la base que se guardan
TRABAJOS_EN_LA_MAC = (os.environ.get("IA_TRABAJOS") or "si") == "si"   # no: la página dirige, como antes
# Un mensaje que llega mientras la Mac trabaja en ese chat espera a que termine; «no»: lo para, como antes.
ESPERAR_AL_ANTERIOR = (os.environ.get("IA_TRABAJO_ESPERA") or "si") == "si"
# El modelo (su primer archivo): de su tabla salen las palabras con letras chinas, japonesas o coreanas,
# que se le prohíben al motor en cada respuesta (ver lib/sin_cjk.py). Vacío: no se prohíbe nada.
SIN_CJK_MODELO = os.environ.get("IA_SIN_CJK_MODELO") or ""
# Cuánto se les resta (en logits). -5: el chino que se cuela deja de salir y, si le pides chino a propósito,
# lo escribe. Prohibirlas del todo (-inf) lo deja dando vueltas cuando el chino es lo único que encaja.
SIN_CJK_CASTIGO = float(os.environ.get("IA_SIN_CJK_CASTIGO") or -5)
SIN_CJK = None      # [[id, castigo], ...] cuando esté lista

# Cabeceras que son de cada tramo de la conexión y no se pasan.
SALTO = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
         "trailer", "trailers", "transfer-encoding", "upgrade", "proxy-connection"}


def anfitrion_propio(host):
    """¿El pedido llegó por este equipo o por Tailscale (tu red, *.ts.net)? El motor nuevo (b13559) rechaza
    con 403 un Host que no sea el suyo (lo protege de páginas que se hacen pasar por él, «DNS rebinding»).
    A lo que llega por aquí se le pone el del motor; lo demás pasa tal cual y el motor lo sigue rechazando."""
    nombre = (host or "").strip().lower()
    if nombre.startswith("["):
        nombre = nombre[1:nombre.find("]")] if "]" in nombre else ""
    else:
        nombre = nombre.split(":")[0]
    return nombre in ("localhost", "127.0.0.1", "::1") or nombre.endswith(".ts.net")


def cabeceras_al_motor(cabeceras, cuerpo, puerto):
    """Las cabeceras del pedido tal como se pasan al motor (sin las de salto, con el Host y el Origin del motor
    si llegó por este equipo o por Tailscale)."""
    host = cabeceras.get("Host") or ""
    propio = anfitrion_propio(host)
    cab = {}
    for k, v in cabeceras.items():
        kl = k.lower()
        if kl in SALTO or kl == "content-length" or (propio and kl == "host"):
            continue        # sin Host, http.client pone el del motor
        if propio and kl == "origin" and v.split("://", 1)[-1].lower() == host.lower():
            v = "http://%s:%d" % (HOST, puerto)    # la misma página: para el motor, él mismo
        cab[k] = v
    if cuerpo is not None:
        cab["Content-Length"] = str(len(cuerpo))
    return cab


def log(*partes):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), "página:", *partes, flush=True)


# ---------------------------------------------------------------- clave

_claves_cache = {"mtime": None, "lista": []}


def claves():
    try:
        m = os.stat(CLAVES).st_mtime
    except OSError:
        return []
    if _claves_cache["mtime"] != m:
        try:
            with open(CLAVES, encoding="utf-8") as f:
                _claves_cache["lista"] = [l.strip().encode() for l in f if l.strip()]
            _claves_cache["mtime"] = m
        except OSError:
            return []
    return _claves_cache["lista"]


def autorizado(cabeceras):
    a = cabeceras.get("Authorization", "")
    if not a.startswith("Bearer "):
        return False
    dada = a[7:].strip().encode()
    ok = False
    for c in claves():   # sin cortar al acertar: mismo tiempo con cualquier clave
        ok = hmac.compare_digest(dada, c) or ok
    return ok


# ---------------------------------------------------------------- base de los chats

def _imul(a, b):
    return (a * b) & 0xFFFFFFFF


def huella_registro(obj):
    """La misma huella que calcula ia-chats.js (huellaYTam): cyrb53 del JSON y su largo. Así un
    registro que escribe la Mac no vuelve de la página como si ella lo hubiera cambiado."""
    s = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    u = s.encode("utf-16-le", "surrogatepass")
    h1, h2 = 0xDEADBEEF, 0x41C6CE57
    for i in range(0, len(u), 2):
        ch = u[i] | (u[i + 1] << 8)
        h1 = _imul(h1 ^ ch, 2654435761)
        h2 = _imul(h2 ^ ch, 1597334677)
    h1 = _imul(h1 ^ (h1 >> 16), 2246822507) ^ _imul(h2 ^ (h2 >> 13), 3266489909)
    h2 = _imul(h2 ^ (h2 >> 16), 2246822507) ^ _imul(h1 ^ (h1 >> 13), 3266489909)
    n, largo, d = len(u) // 2, "", "0123456789abcdefghijklmnopqrstuvwxyz"
    while True:
        n, r = divmod(n, 36)
        largo = d[r] + largo
        if not n:
            break
    return "%08x%08x.%s" % (h2, h1, largo)


def es_trozo(antes, ahora):
    """¿«antes» es el principio de «ahora» (o está vacío)? Sin contar espacios de las puntas."""
    a = (antes or "").strip()
    return not a or (ahora or "").strip().startswith(a)


class Base:
    """Un registro por conversación (c), mensaje (m) o grupo (g), con una huella de su contenido y
    el número de cambio (seq) en que llegó. Los equipos piden «lo que cambió desde el número N»."""

    def __init__(self, carpeta):
        os.makedirs(carpeta, mode=0o700, exist_ok=True)
        os.chmod(carpeta, 0o700)
        self.carpeta = carpeta
        self.ruta = os.path.join(carpeta, "chats.sqlite")
        self.c = sqlite3.connect(self.ruta, check_same_thread=False, isolation_level=None)
        os.chmod(self.ruta, 0o600)
        self.c.execute("PRAGMA journal_mode=WAL")
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.c.execute("""CREATE TABLE IF NOT EXISTS registros (
            tipo TEXT NOT NULL, id TEXT NOT NULL, datos TEXT, huella TEXT NOT NULL,
            borrado INTEGER NOT NULL DEFAULT 0, seq INTEGER NOT NULL, cambiado REAL NOT NULL,
            equipo TEXT, PRIMARY KEY (tipo, id))""")
        self.c.execute("CREATE INDEX IF NOT EXISTS registros_seq ON registros (seq)")
        self.c.execute("CREATE TABLE IF NOT EXISTS ajustes (k TEXT PRIMARY KEY, v TEXT)")
        # Lo que hizo cada trabajo de la Mac, con sus órdenes de verdad, por la huella del texto que vio
        # la página. Con eso el siguiente mensaje le llega a la IA como si lo hubiera hecho la página.
        self.c.execute("""CREATE TABLE IF NOT EXISTS trabajos (
            huella TEXT PRIMARY KEY, conv TEXT NOT NULL, mensajes TEXT NOT NULL, creado REAL NOT NULL)""")
        fila = self.c.execute("SELECT v FROM ajustes WHERE k='id'").fetchone()
        if fila:
            self.id = fila[0]
        else:
            self.id = secrets.token_hex(8)
            self.c.execute("INSERT INTO ajustes (k, v) VALUES ('id', ?)", (self.id,))
        self.seq = self.c.execute("SELECT COALESCE(MAX(seq), 0) FROM registros").fetchone()[0]
        self.candado = threading.Lock()
        self.cambio = threading.Condition(self.candado)

    @staticmethod
    def huella_texto(texto):
        return hashlib.sha256(texto.strip().encode("utf-8", "surrogatepass")).hexdigest()

    def guardar_trabajo(self, conv, texto, mensajes):
        datos = json.dumps(mensajes, ensure_ascii=True, separators=(",", ":"))
        with self.candado:
            self.c.execute("INSERT OR REPLACE INTO trabajos (huella, conv, mensajes, creado) VALUES (?, ?, ?, ?)",
                           (self.huella_texto(texto), conv, datos, time.time()))

    def trabajo(self, texto):
        with self.candado:
            fila = self.c.execute("SELECT mensajes FROM trabajos WHERE huella=?", (self.huella_texto(texto),)).fetchone()
        return json.loads(fila[0]) if fila else None

    def mensaje_de_respuesta(self, conv, empezo, excepto=()):
        """El mensaje de la IA que creó la página justo antes de pedir la respuesta (o None). «excepto»:
        los de otros trabajos del chat (un mensaje que esperaba llega poco después del anterior)."""
        excepto = [x for x in excepto if x]
        with self.candado:
            fila = self.c.execute(
                "SELECT id FROM registros WHERE tipo='m' AND borrado=0"
                " AND json_extract(datos, '$.convId')=? AND json_extract(datos, '$.role')='assistant'"
                " AND json_extract(datos, '$.timestamp') BETWEEN ? AND ?" +
                "".join(" AND id<>?" for _ in excepto) +
                " ORDER BY json_extract(datos, '$.timestamp') DESC LIMIT 1",
                [conv, (empezo - 120) * 1000, (empezo + 10) * 1000] + excepto).fetchone()
        return fila[0] if fila else None

    def poner_respuesta(self, mid, contenido, razonamiento):
        """Deja en ese mensaje lo que lleva el trabajo, si lo que tiene es solo un trozo (o nada): así
        no se pisa lo que cambiaste a mano. Los equipos lo traen como cualquier cambio. ¿Cambió algo?"""
        with self.cambio:
            fila = self.c.execute("SELECT datos FROM registros WHERE tipo='m' AND id=? AND borrado=0",
                                  (mid,)).fetchone()
            if not fila or not fila[0]:
                return False
            datos = json.loads(fila[0])
            antes_c = datos.get("content") if isinstance(datos.get("content"), str) else ""
            antes_r = datos.get("reasoningContent") if isinstance(datos.get("reasoningContent"), str) else ""
            con_r = bool(razonamiento) or "reasoningContent" in datos
            if antes_c == contenido and (not con_r or antes_r == razonamiento):
                return False
            if not es_trozo(antes_c, contenido) or not es_trozo(antes_r, razonamiento):
                return False
            datos["content"] = contenido
            if con_r:
                datos["reasoningContent"] = razonamiento
            self.seq += 1
            self.c.execute("UPDATE registros SET datos=?, huella=?, seq=?, cambiado=?, equipo=? WHERE tipo='m' AND id=?",
                           (json.dumps(datos, ensure_ascii=True, separators=(",", ":")), huella_registro(datos),
                            self.seq, time.time(), "mac", mid))
            self.cambio.notify_all()
            return True

    def carpeta_del_chat(self, conv):
        """La carpeta de trabajo que eligió ese chat en la página (si la tiene)."""
        with self.candado:
            fila = self.c.execute("SELECT datos FROM registros WHERE tipo='c' AND id=?", (conv,)).fetchone()
        try:
            cwd = json.loads(fila[0]).get("cwd") if fila and fila[0] else None
            return cwd if isinstance(cwd, str) and cwd else None
        except (ValueError, AttributeError):
            return None

    def resumen(self):
        with self.candado:
            n = dict(self.c.execute(
                "SELECT tipo, COUNT(*) FROM registros WHERE borrado=0 GROUP BY tipo").fetchall())
        return {"base": self.id, "seq": self.seq, "conversaciones": n.get("c", 0),
                "mensajes": n.get("m", 0), "grupos": n.get("g", 0)}

    def subir(self, cambios, equipo):
        ahora = time.time()
        with self.cambio:
            nuevos = 0
            self.c.execute("BEGIN")
            try:
                for ch in cambios:
                    tipo, rid, huella = ch.get("tipo"), ch.get("id"), ch.get("huella")
                    borrado = 1 if ch.get("borrado") else 0
                    if tipo not in ("c", "m", "g") or not isinstance(rid, str) or not rid \
                            or len(rid) > 300 or not isinstance(huella, str) or len(huella) > 100:
                        raise ValueError("cambio mal formado")
                    fila = self.c.execute("SELECT huella, borrado FROM registros WHERE tipo=? AND id=?",
                                          (tipo, rid)).fetchone()
                    if fila and fila[0] == huella and fila[1] == borrado:
                        continue
                    self.seq += 1
                    nuevos += 1
                    if borrado:
                        # El contenido se queda (se puede recuperar); los equipos lo borran.
                        if fila:
                            self.c.execute("UPDATE registros SET borrado=1, huella=?, seq=?, cambiado=?, equipo=?"
                                           " WHERE tipo=? AND id=?", (huella, self.seq, ahora, equipo, tipo, rid))
                        else:
                            self.c.execute("INSERT INTO registros VALUES (?, ?, NULL, ?, 1, ?, ?, ?)",
                                           (tipo, rid, huella, self.seq, ahora, equipo))
                    else:
                        datos = ch.get("datos")
                        if not isinstance(datos, dict):
                            raise ValueError("cambio sin datos")
                        self.c.execute("INSERT OR REPLACE INTO registros VALUES (?, ?, ?, ?, 0, ?, ?, ?)",
                                       (tipo, rid, json.dumps(datos, ensure_ascii=True, separators=(",", ":")),
                                        huella, self.seq, ahora, equipo))
                self.c.execute("COMMIT")
            except Exception:
                self.c.execute("ROLLBACK")
                self.seq = self.c.execute("SELECT COALESCE(MAX(seq), 0) FROM registros").fetchone()[0]
                raise
            if nuevos:
                self.cambio.notify_all()
            return nuevos

    def bajar(self, desde, equipo):
        with self.candado:
            filas = self.c.execute(
                "SELECT tipo, id, huella, borrado, seq, equipo, CASE WHEN borrado=0 AND (equipo IS NULL OR equipo<>?)"
                " THEN datos END FROM registros WHERE seq>? ORDER BY seq LIMIT 5000",
                # Desde 0 (un equipo que empieza de cero) se manda todo, también lo que subió él mismo.
                (equipo if (equipo and desde > 0) else "", desde)).fetchall()
            seq = self.seq
        cambios, tam, hasta = [], 0, desde
        for tipo, rid, huella, borrado, s, eq, datos in filas:
            item = {"tipo": tipo, "id": rid, "huella": huella, "borrado": borrado}
            if datos is not None:
                item["datos"] = json.loads(datos)
                tam += len(datos)
            elif not borrado:
                item["propio"] = 1      # lo subió este mismo equipo: ya lo tiene
            cambios.append(item)
            hasta = s
            if tam >= TOPE_BAJADA:
                break
        return {"base": self.id, "cambios": cambios, "hasta": hasta, "mas": hasta < seq, "seq": seq}

    def esperar(self, desde, segundos):
        with self.cambio:
            self.cambio.wait_for(lambda: self.seq > desde, timeout=segundos)
            return {"base": self.id, "seq": self.seq}

    def copia_del_dia(self):
        """Una copia por día en estado/chats/copias/ (se quedan las últimas COPIAS)."""
        carpeta = os.path.join(self.carpeta, "copias")
        os.makedirs(carpeta, mode=0o700, exist_ok=True)
        destino = os.path.join(carpeta, "chats-%s.sqlite" % time.strftime("%Y-%m-%d"))
        if os.path.exists(destino):
            return
        temporal = destino + ".tmp"
        with self.candado:
            d = sqlite3.connect(temporal)
            try:
                self.c.backup(d)
            finally:
                d.close()
        os.chmod(temporal, 0o600)
        os.replace(temporal, destino)
        viejas = sorted(f for f in os.listdir(carpeta) if f.startswith("chats-") and f.endswith(".sqlite"))
        for f in viejas[:-COPIAS]:
            try:
                os.remove(os.path.join(carpeta, f))
            except OSError:
                pass
        log("copia del día guardada:", destino)


# ---------------------------------------------------------------- la página con el guardado

TIPOS = {".html": "text/html; charset=utf-8", ".js": "application/javascript", ".mjs": "application/javascript",
         ".css": "text/css", ".json": "application/json", ".webmanifest": "application/manifest+json",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


def archivo_fijo(ruta):
    """El archivo de la página fija para esa ruta («/» es index.html), o None si no hay página fija o no
    está. Nunca sale de su carpeta."""
    if not PAGINA_FIJA or not os.path.isdir(PAGINA_FIJA):
        return None
    rel = "index.html" if ruta in ("/", "/index.html") else ruta.lstrip("/")
    if not rel or "\x00" in rel:
        return None
    base = os.path.realpath(PAGINA_FIJA)
    p = os.path.realpath(os.path.join(base, rel))
    if not p.startswith(base + os.sep) or not os.path.isfile(p):
        return None
    return p


def tipo_de(ruta):
    return TIPOS.get(os.path.splitext(ruta)[1].lower(), "application/octet-stream")


def motor_get(ruta):
    """GET al motor (o a la página fija, si la hay). Devuelve (estado, cabeceras, cuerpo sin comprimir)."""
    fijo = archivo_fijo(ruta)
    if fijo:
        with open(fijo, "rb") as f:
            return 200, [("Content-Type", tipo_de(fijo))], f.read()
    c = http.client.HTTPConnection(HOST, PUERTO_MOTOR, timeout=30)
    try:
        # El motor sirve su página comprimida y la niega (415) a quien no acepte gzip.
        c.request("GET", ruta, headers={"Accept-Encoding": "gzip"})
        r = c.getresponse()
        cuerpo = r.read()
        if (r.getheader("Content-Encoding") or "").lower() == "gzip":
            cuerpo = gzip.decompress(cuerpo)
        return r.status, r.getheaders(), cuerpo
    finally:
        c.close()


def buscar_clase(js, marca):
    """Nombre de la clase en cuyo cuerpo está «marca» (la última clase que empieza antes)."""
    p = js.find(marca)
    if p < 0 or js.find(marca, p + 1) >= 0:
        raise LookupError("no encuentro una sola vez: " + marca)
    clases = list(re.finditer(r"class ([\w$]+)(?: extends [\w$.]+)?\{", js[:p]))
    if not clases:
        raise LookupError("sin clase para: " + marca)
    return clases[-1].group(1)


def exponer(js, clase, nombre):
    """Tras «const X=new Clase;» agrega globalThis.__iaLocal.<nombre>=X."""
    patron = re.compile(r"const ([\w$]+)=new " + re.escape(clase) + r"(\(\))?;")
    hallados = patron.findall(js)
    if len(hallados) != 1:
        raise LookupError("%s: %d instancias de %s" % (nombre, len(hallados), clase))
    m = patron.search(js)
    agregado = "(globalThis.__iaLocal||(globalThis.__iaLocal={})).%s=%s;" % (nombre, m.group(1))
    return js[:m.end()] + agregado + js[m.end():]


# Al volver a Safari (el iPhone lo congela al salir), la página pide a la Mac lo que le faltó de la respuesta.
# Pide UNA vez: si la red aún no está lista, se rinde y se queda con la orden a medias. Se cambia por
# hasta 8 intentos (1, 2, 4, 8… s), esperando a que la página esté a la vista.
REANUDAR = re.compile(r"const ([\w$]+)=await ([\w$]+)\.resumeStream\(([\w$]+),([\w$]+),([\w$]+)\)\.catch\(\(\)=>null\);")


def reanudar_con_paciencia(js):
    ms = list(REANUDAR.finditer(js))
    if len(ms) != 1:
        log("AVISO: no encuentro dónde la página retoma una respuesta cortada (%d sitios): se queda como viene" % len(ms))
        return js
    m = ms[0]
    r, clase, conv, senal, modelo = m.groups()
    nuevo = ("let %(r)s=null;for(let __iaN=0;__iaN<8;__iaN++){if(%(s)s?.aborted)break;"
             "if(typeof document<\"u\"&&document.visibilityState===\"hidden\")"
             "await new Promise(__iaR=>document.addEventListener(\"visibilitychange\",__iaR,{once:!0}));"
             "if(%(s)s?.aborted)break;"
             "%(r)s=await %(c)s.resumeStream(%(d)s,%(s)s,%(m)s).catch(()=>null);"
             "if(%(r)s&&%(r)s.status<500)break;"
             "await new Promise(__iaR=>setTimeout(__iaR,Math.min(1e3*2**__iaN,8e3)))}"
             % {"r": r, "c": clase, "d": conv, "s": senal, "m": modelo})
    return js[:m.start()] + nuevo + js[m.end():]


# Al abrir de nuevo la página (si el iPhone la cerró), la página pide la respuesta entera desde el
# principio, pero si ya tenía un trozo guardado lo pone delante: el texto sale dos veces. La respuesta
# de un trabajo de la Mac siempre viene entera, así que se usa solo lo que llega.
REPETIDO = re.compile(r'([\w$]+)=([\w$]+)\.content\?\?"",([\w$]+)=\2\.reasoningContent\?\?"",([\w$]+)=\1\.length>0,')


def retomar_sin_repetir(js):
    ms = list(REPETIDO.finditer(js))
    if len(ms) != 1:
        log("AVISO: no encuentro dónde la página junta una respuesta retomada (%d sitios): se queda como viene" % len(ms))
        return js
    m = ms[0]
    nuevo = '%s=%s.content??"",%s=%s.reasoningContent??"",%s=!1,' % (m.group(1), m.group(2), m.group(3), m.group(2), m.group(4))
    return js[:m.start()] + nuevo + js[m.end():]


# Al volver a Safari, si la respuesta retomada se corta otra vez antes de traer algo (la red del iPhone
# aún no está lista), la página se rinde y la deja a medias. Ahora lo vuelve a intentar unas veces.
SIN_NADA = re.compile(r'if\(!([\w$]+)\)\{([\w$]+)\?\.\(([\w$]+)\.LOST\),([\w$]+)\?\.\(new Error\('
                      r'"Stream resume produced no new bytes, giving up"\)\);break\}')


def no_rendirse(js):
    ms = list(SIN_NADA.finditer(js))
    if len(ms) != 1:
        log("AVISO: no encuentro dónde la página se rinde al retomar (%d sitios): se queda como viene" % len(ms))
        return js
    m = ms[0]
    s, f, lb, i = m.groups()
    nuevo = ("{const __iaC=globalThis.__iaSinNada||(globalThis.__iaSinNada={x:0});"
             "if(!%(s)s){if(++__iaC.x>6){__iaC.x=0;%(f)s?.(%(lb)s.LOST),%(i)s?.(new Error("
             "\"Stream resume produced no new bytes, giving up\"));break}"
             "await new Promise(__iaR=>setTimeout(__iaR,1500))}else __iaC.x=0}"
             % {"s": s, "f": f, "lb": lb, "i": i})
    return js[:m.start()] + nuevo + js[m.end():]


# Si la conexión se queda muda sin cerrarse (pasa al volver a Safari), la página espera para siempre.
# Las respuestas mandan algo cada segundo: con 12 s sin nada, se corta y se retoma.
ESCUCHA = re.compile(r'typeof document<"u"&&\(document\.addEventListener\("visibilitychange",([\w$]+)\),'
                     r'window\.addEventListener\("pagehide",([\w$]+)\)\);')
QUITA = re.compile(r'finally\{typeof document<"u"&&\(document\.removeEventListener\("visibilitychange",([\w$]+)\),'
                   r'window\.removeEventListener\("pagehide",([\w$]+)\)\);')
AL_VOLVER = re.compile(r'([\w$]+)=\(\)=>\{if\(!\(typeof document>"u"\)\)\{if\(document\.visibilityState==="hidden"\)'
                       r'\{([\w$]+)&&[\w$]+\.flushStreamState\(\2\);return\}([\w$]+)\|\|\2&&Date\.now\(\)-([\w$]+)>'
                       r'[\w$]+&&([\w$]+)\.cancel\(\)\.catch\(\(\)=>\{\}\)\}\}')


def vigia_de_lectura(js):
    a, b, c = list(ESCUCHA.finditer(js)), list(QUITA.finditer(js)), list(AL_VOLVER.finditer(js))
    if len(a) != 1 or len(b) != 1 or len(c) != 1 or a[0].start() > b[0].start():
        log("AVISO: no encuentro dónde la página lee la respuesta (%d, %d, %d): se queda como viene"
            % (len(a), len(b), len(c)))
        return js
    _, conv, listo, ultimo, lector = c[0].groups()
    vigia = ("const __iaVigia=setInterval(()=>{document.visibilityState===\"visible\"&&!%(l)s&&%(d)s&&"
             "Date.now()-%(e)s>12e3&&%(g)s.cancel().catch(()=>{})},4e3);"
             % {"l": listo, "d": conv, "e": ultimo, "g": lector})
    js = js[:b[0].start()] + "finally{clearInterval(__iaVigia);" + js[b[0].start() + len("finally{"):]
    return js[:a[0].end()] + vigia + js[a[0].end():]


CONTEXTO = {"n": int(os.environ.get("IA_CONTEXTO") or 0)}


def contexto(autorizacion):
    """Los tokens que le caben a la IA (lo dice el motor en /props; se guarda la primera vez)."""
    if CONTEXTO["n"]:
        return CONTEXTO["n"]
    c = http.client.HTTPConnection(HOST, PUERTO_MOTOR, timeout=15)
    try:
        c.request("GET", "/props", headers={"Authorization": autorizacion or ""})
        r = c.getresponse()
        d = json.loads(r.read()) if r.status == 200 else {}
        n = int((d.get("default_generation_settings") or {}).get("n_ctx") or d.get("n_ctx") or 0)
        if n > 0:
            CONTEXTO["n"] = n
            return n
    except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError):
        pass
    finally:
        c.close()
    return 131072


def tokens(objeto, autorizacion):
    return trabajos.contar(HOST, PUERTO_MOTOR, autorizacion, objeto)


def desplegar(pedido, autorizacion=None, conv=""):
    """Cambia cada respuesta de un trabajo de la Mac por los mensajes de verdad, con sus órdenes y
    resultados enteros, del más nuevo al más viejo mientras el chat ocupe a lo sumo la mitad de lo que le
    cabe a la IA (trabajos.PARTE_HISTORIAL). Los que no caben van como los ves en la página: cada orden
    con un trozo de su resultado. Así un chat con trabajos largos no se llena. Devuelve cuántos cambió."""
    mensajes = pedido.get("messages")
    if not isinstance(mensajes, list):
        return 0
    candidatos = []
    for i, m in enumerate(mensajes):
        if isinstance(m, dict) and m.get("role") == "assistant" and not m.get("tool_calls") \
                and isinstance(m.get("content"), str) and "**" in m["content"]:
            guardado = BASE.trabajo(m["content"])
            if guardado:
                if "reasoning_content" not in m:   # la página está puesta para no mandar lo que pensó
                    guardado = [{k: v for k, v in x.items() if k != "reasoning_content"} for x in guardado]
                candidatos.append((i, guardado))
    if not candidatos:
        return 0
    tope = int(contexto(autorizacion) * trabajos.PARTE_HISTORIAL)
    usados = tokens(mensajes, autorizacion)
    elegidos = {}
    for i, guardado in reversed(candidatos):
        extra = tokens(guardado, autorizacion) - tokens([mensajes[i]], autorizacion)
        if usados + extra > tope:
            break                              # este y los más viejos, resumidos
        usados += extra
        elegidos[i] = guardado
    if len(elegidos) < len(candidatos):
        log("chat %s…: %d trabajo(s) viejo(s) van resumidos a la IA (el chat ocupa ~%d tokens; le caben %d)" % (
            (conv or "?")[:8], len(candidatos) - len(elegidos), usados, contexto(autorizacion)))
    if elegidos:
        nuevos = []
        for i, m in enumerate(mensajes):
            if i in elegidos:
                nuevos.extend(elegidos[i])
            else:
                nuevos.append(m)
        pedido["messages"] = nuevos
    return len(elegidos)


def reparar_ordenes(cuerpo):
    """Una orden que llegó a medias (la respuesta se cortó) deja el chat trabado: el motor rechaza todo el
    historial con un 500. Se cambia por una orden vacía, sin mirar lo demás. Devuelve (cuerpo, cuántas)."""
    if not cuerpo or b'"tool_calls"' not in cuerpo:
        return cuerpo, 0
    try:
        d = json.loads(cuerpo)
    except ValueError:
        return cuerpo, 0
    n = 0
    for m in (d.get("messages") or []) if isinstance(d, dict) else []:
        for c in (m.get("tool_calls") or []) if isinstance(m, dict) else []:
            f = c.get("function") if isinstance(c, dict) else None
            a = f.get("arguments") if isinstance(f, dict) else None
            if not isinstance(a, str):
                continue
            try:
                json.loads(a)
                continue
            except ValueError:
                f["arguments"] = "{}"
                n += 1
    if not n:
        return cuerpo, 0
    return json.dumps(d, ensure_ascii=True, separators=(",", ":")).encode("ascii"), n


def parchear_codigo(js):
    """Deja a mano de ia-chats.js la base del navegador y los almacenes de conversaciones, grupos y chat."""
    m = re.search(r"class ([\w$]+) extends [\w$]+\{\[[\w$]+\.conversations\];", js)
    if not m:
        raise LookupError("no encuentro la base del navegador (Dexie)")
    js = exponer(js, m.group(1), "db")
    js = exponer(js, buscar_clase(js, "async loadConversations(){"), "conv")
    js = exponer(js, buscar_clase(js, "async reload(){this.groups=await"), "grupos")
    js = exponer(js, buscar_clase(js, "isChatLoadingInternal(e){"), "chat")
    return vigia_de_lectura(no_rendirse(retomar_sin_repetir(reanudar_con_paciencia(js))))


class Pagina:
    def __init__(self):
        self.candado = threading.Lock()
        self.codigos = {}     # nombre original -> (nombre nuevo, js, js comprimido) o None si no se pudo
        self.fijos = {}       # archivo de la página fija -> (fecha, cuerpo, comprimido o None)

    def fijo(self, archivo):
        """(cuerpo, comprimido) de un archivo de la página fija; lo de texto va comprimido (el código pesa 10 MB)."""
        fecha = os.stat(archivo).st_mtime
        with self.candado:
            guardado = self.fijos.get(archivo)
        if guardado and guardado[0] == fecha:
            return guardado[1], guardado[2]
        with open(archivo, "rb") as f:
            cuerpo = f.read()
        texto = os.path.splitext(archivo)[1].lower() in (".html", ".js", ".mjs", ".css", ".json", ".webmanifest", ".svg")
        comprimido = gzip.compress(cuerpo, 6) if texto and len(cuerpo) > 1024 else None
        with self.candado:
            self.fijos[archivo] = (fecha, cuerpo, comprimido)
        return cuerpo, comprimido

    def huella_js(self):
        try:
            with open(JS, "rb") as f:
                return hashlib.sha256(f.read()).hexdigest()[:12]
        except OSError:
            return None

    def codigo(self, original):
        with self.candado:
            if original in self.codigos:
                return self.codigos[original]
        st, _, cuerpo = motor_get("/_app/immutable/" + original)
        if st != 200:
            return None   # sin guardar en la caché: se reintenta en la próxima visita
        try:
            nuevo_js = parchear_codigo(cuerpo.decode("utf-8")).encode("utf-8")
            base = original[:-3] if original.endswith(".js") else original
            nombre = "%s.ia-chats-%s.js" % (base, hashlib.sha256(nuevo_js).hexdigest()[:8])
            res = (nombre, nuevo_js, gzip.compress(nuevo_js, 6))
            log("código de la página preparado:", nombre)
        except LookupError as e:
            log("AVISO: no pude engancharme en el código de la página (%s): se sirve sin guardar los chats" % e)
            res = None
        with self.candado:
            self.codigos[original] = res
        return res

    def por_nombre(self, nombre):
        with self.candado:
            for res in self.codigos.values():
                if res and res[0] == nombre:
                    return res
        return None

    def indice(self):
        """La página del motor con el código cambiado y ia-chats.js. Devuelve (estado, html, info)."""
        st, cab, html = motor_get("/")
        if st != 200:
            return st, cab, html, None
        texto = html.decode("utf-8")
        m = re.search(r"\./_app/immutable/(bundle\.[\w-]+\.js)", texto)
        hj = self.huella_js()
        res = self.codigo(m.group(1)) if m else None
        if not m or not res or not hj:
            if not m:
                log("AVISO: la página del motor no tiene el código donde lo espero: se sirve sin guardar los chats")
            return st, cab, html, None
        texto = texto.replace("./_app/immutable/" + m.group(1), "./_app/immutable/" + res[0])
        etiqueta = '<script src="./ia-chats.js?v=%s" defer></script>' % hj
        if "</head>" in texto:
            texto = texto.replace("</head>", "\t" + etiqueta + "\n\t</head>", 1)
        else:
            texto += etiqueta
        return st, cab, texto.encode("utf-8"), (m.group(1), res[0], hj)

    def sw(self):
        """El service worker del motor: guarda en el teléfono la página nueva en vez de la de siempre."""
        st, cab, js = motor_get("/sw.js")
        if st != 200:
            return st, cab, js
        try:
            _, _, html, info = self.indice()
        except OSError:
            info = None
        if not info:
            return st, cab, js
        texto = js.decode("utf-8")
        original, nuevo, _ = info
        revision = hashlib.md5(html).hexdigest()
        texto2, n = re.subn(r'\{url:"\./",revision:"[0-9a-f]+"\}', '{url:"./",revision:"%s"}' % revision, texto)
        if n != 1:
            log("AVISO: no encuentro la página en sw.js: el teléfono podría seguir con la de antes")
            return st, cab, js
        texto2 = texto2.replace("_app/immutable/" + original, "_app/immutable/" + nuevo)
        return st, cab, (SW_AGREGADO + texto2).encode("utf-8")


# Va delante del service worker del motor. Sin esto, un teléfono que ya tenía guardada la página de
# antes la sigue enseñando y solo cambia si tocas «Update available › Reload». Así: la copia nueva
# se pone al momento y recarga una vez las páginas abiertas que aún no guardan los chats (las que
# ya lo hacen contestan «sí» y no se tocan, para no cortar una respuesta a medias).
# La recarga va FUERA de la activación: dentro, la página nueva espera a que termine la activación
# y la activación a la página nueva (se traba; pasó en la prueba del 15-dic).
SW_AGREGADO = """self.addEventListener("install",()=>self.skipWaiting());
self.addEventListener("activate",e=>{e.waitUntil(self.clients.claim());setTimeout(async()=>{
for(const c of await self.clients.matchAll({type:"window"})){new Promise(r=>{const m=new MessageChannel(),
t=setTimeout(()=>r(!1),2000);m.port1.onmessage=()=>{clearTimeout(t);r(!0)};try{c.postMessage({iaChats:"hola"},[m.port2])}catch(_){r(!1)}})
.then(ok=>{if(!ok&&c.navigate)c.navigate(c.url).catch(()=>{})})}},500)});
"""


# ---------------------------------------------------------------- servidor

def acepta_gzip(cabeceras):
    return "gzip" in (cabeceras.get("Accept-Encoding") or "").lower()


class Manejador(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ia-local-pagina"
    sys_version = ""

    def log_message(self, formato, *args):
        pass

    def do_GET(self):
        self.atender()

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = do_GET

    # -- respuestas

    def responder(self, estado, cuerpo, tipo, extra=None, comprimido=None):
        self.send_response(estado)
        self.send_header("Content-Type", tipo)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if comprimido is not None and acepta_gzip(self.headers):
            cuerpo = comprimido
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(cuerpo)

    def json(self, estado, obj):
        cuerpo = json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("utf-8")
        comprimido = gzip.compress(cuerpo, 5) if len(cuerpo) > 4096 else None
        self.responder(estado, cuerpo, "application/json; charset=utf-8", {"Cache-Control": "no-store"}, comprimido)

    def leer_cuerpo(self):
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            partes, total = [], 0
            while True:
                linea = self.rfile.readline(1024)
                n = int(linea.split(b";")[0].strip() or b"0", 16)
                if n == 0:
                    while self.rfile.readline(1024) not in (b"\r\n", b"\n", b""):
                        pass
                    break
                total += n
                if total > TOPE_CUERPO:
                    raise ValueError("demasiado grande")
                partes.append(self.rfile.read(n))
                self.rfile.readline(1024)
            return b"".join(partes)
        n = int(self.headers.get("Content-Length") or 0)
        if n > TOPE_CUERPO:
            raise ValueError("demasiado grande")
        return self.rfile.read(n) if n > 0 else None

    # -- reparto

    def atender(self):
        ruta = urlsplit(self.path).path
        self.cabeceras_enviadas = False
        try:
            if ruta.startswith(PREFIJO):
                return self.chats(ruta[len(PREFIJO):])
            if self.command in ("GET", "HEAD"):
                if ruta in ("/", "/index.html"):
                    return self.servir_indice()
                if ruta == "/sw.js":
                    return self.servir_sw()
                if ruta == "/ia-chats.js":
                    return self.servir_js()
                if ruta.startswith("/_app/immutable/") and ".ia-chats-" in ruta:
                    return self.servir_codigo(ruta[len("/_app/immutable/"):])
                if ruta.startswith(imagenes.RUTA_WEB):
                    return self.servir_imagen(ruta[len(imagenes.RUTA_WEB):])
                fijo = archivo_fijo(ruta)
                if fijo:
                    return self.servir_fijo(fijo, ruta)
            if ruta == "/v1/stream" and self.command in ("GET", "DELETE"):
                t = trabajo_de(parse_qs(urlsplit(self.path).query).get("conv_id", [""])[0])
                if t is not None:
                    return self.retomar_trabajo(t)
            if ruta == "/v1/streams/lookup" and self.command == "POST" and TRABAJOS:
                return self.buscar_trabajos()
            return self.pasar()
        except (BrokenPipeError, ConnectionResetError, socket.timeout):
            self.close_connection = True
        except (ConnectionRefusedError, http.client.HTTPException, OSError) as e:
            self.close_connection = True
            if getattr(self, "cabeceras_enviadas", False):
                return   # se cortó a media respuesta: solo se cierra
            log("el motor no contesta (%s %s): %s" % (self.command, ruta, e))
            try:
                self.json(502, {"error": {"message": "La IA no contesta: ¿está prendida?", "code": 502}})
            except OSError:
                self.close_connection = True

    def servir_indice(self):
        st, cab, html, _ = PAGINA.indice()
        if st != 200:
            return self.responder(st, html, dict(cab).get("Content-Type", "text/plain"))
        self.responder(200, html, "text/html; charset=utf-8", {"Cache-Control": "no-cache"})

    def servir_sw(self):
        st, cab, js = PAGINA.sw()
        self.responder(st, js, "application/javascript", {"Cache-Control": "no-cache"})

    def servir_js(self):
        try:
            with open(JS, "rb") as f:
                js = f.read()
        except OSError:
            return self.json(404, {"error": {"message": "falta ia-chats.js", "code": 404}})
        self.responder(200, js, "application/javascript; charset=utf-8", {"Cache-Control": "no-cache"})

    def servir_imagen(self, nombre):
        """Una imagen que creó la Mac. Sin clave (una <img> no puede mandarla): el nombre es imposible
        de adivinar y solo llega quien entra por Tailscale."""
        ruta = imagenes.ruta_de(nombre)
        if not ruta:
            return self.json(404, {"error": {"message": "no existe", "code": 404}})
        with open(ruta, "rb") as f:
            datos = f.read()
        self.responder(200, datos, "image/png", {"Cache-Control": "private, max-age=31536000, immutable",
                                                 "X-Content-Type-Options": "nosniff"})

    def servir_fijo(self, archivo, ruta):
        """Un archivo de la página fija (iconos, estilos, el código original…). Sin clave, como los servía
        el motor. Lo de /_app/immutable/ no cambia nunca; lo demás se revisa en cada visita."""
        cuerpo, comprimido = PAGINA.fijo(archivo)
        cache = "public, max-age=31536000, immutable" if ruta.startswith("/_app/immutable/") else "no-cache"
        self.responder(200, cuerpo, tipo_de(archivo), {"Cache-Control": cache}, comprimido)

    def servir_codigo(self, nombre):
        res = PAGINA.por_nombre(nombre)
        if not res:
            # Aún no se preparó (la Mac se reinició, por ejemplo): se prepara mirando la página.
            PAGINA.indice()
            res = PAGINA.por_nombre(nombre)
        if not res:
            return self.json(404, {"error": {"message": "no existe", "code": 404}})
        self.responder(200, res[1], "application/javascript",
                       {"Cache-Control": "public, max-age=31536000, immutable"}, res[2])

    # -- chats

    def chats(self, que):
        if not autorizado(self.headers):
            # el cuerpo de un envío sin clave no se lee: se cierra la conexión
            self.close_connection = True
            return self.json(401, {"error": {"message": "Falta la clave", "code": 401}})
        args = parse_qs(urlsplit(self.path).query)

        def num(nombre):
            try:
                return max(0, int(args.get(nombre, ["0"])[0]))
            except ValueError:
                return 0

        equipo = (args.get("equipo", [""])[0])[:80]
        if que == "estado" and self.command == "GET":
            r = BASE.resumen()
            with TRABAJOS_CANDADO:   # trabajos de la Mac en marcha (ia-modelo no cambia de modelo con uno vivo)
                r["trabajos"] = sum(1 for t in TRABAJOS.values() if not t.listo)
            r["respondiendo"] = RESPONDIENDO.n   # respuestas normales que pasan ahora mismo al motor
            return self.json(200, r)
        if que == "bajar" and self.command == "GET":
            return self.json(200, BASE.bajar(num("desde"), equipo))
        if que == "esperar" and self.command == "GET":
            return self.json(200, BASE.esperar(num("desde"), ESPERA_MAX))
        if que == "subir" and self.command == "POST":
            try:
                cuerpo = json.loads(self.leer_cuerpo() or b"{}")
                if not isinstance(cuerpo, dict) or not isinstance(cuerpo.get("cambios"), list):
                    raise ValueError("sin cambios")
            except ValueError as e:
                self.close_connection = True
                return self.json(400, {"error": {"message": str(e), "code": 400}})
            if cuerpo.get("base") and cuerpo.get("base") != BASE.id:
                return self.json(409, {"error": {"message": "otra base", "code": 409}, "base": BASE.id})
            try:
                nuevos = BASE.subir(cuerpo["cambios"], str(cuerpo.get("equipo") or equipo)[:80])
            except ValueError as e:
                return self.json(400, {"error": {"message": str(e), "code": 400}})
            return self.json(200, {"base": BASE.id, "seq": BASE.seq, "nuevos": nuevos})
        return self.json(404, {"error": {"message": "no existe", "code": 404}})

    # -- todo lo demás, al motor

    def pasar(self):
        cuerpo = self.leer_cuerpo()
        respuesta = self.command == "POST" and self.path.split("?")[0].endswith("/chat/completions")
        if respuesta:
            cuerpo, n = reparar_ordenes(cuerpo)
            if n:
                log("arreglé %d orden(es) que llegaron a medias (la respuesta se había cortado)" % n)
            try:
                pedido = json.loads(cuerpo) if cuerpo else None
            except ValueError:
                pedido = None
            if isinstance(pedido, dict):
                k = desplegar(pedido, self.headers.get("Authorization"),
                              trabajos.conversacion(self.headers.get("X-Conversation-Id")))
                if SIN_CJK and "logit_bias" not in pedido:   # si trae la suya, manda la suya
                    pedido["logit_bias"] = SIN_CJK
                    k = True
                if k:
                    cuerpo = json.dumps(pedido, ensure_ascii=True, separators=(",", ":")).encode("ascii")
                if TRABAJOS_EN_LA_MAC and trabajos.es_trabajo(self.headers, pedido):
                    return self.empezar_trabajo(pedido)
        cab = cabeceras_al_motor(self.headers, cuerpo, PUERTO_MOTOR)
        motor = http.client.HTTPConnection(HOST, PUERTO_MOTOR)   # sin tiempo límite: leer puede tardar minutos
        vigia = threading.Event()
        if respuesta:
            RESPONDIENDO.mas()
        try:
            motor.request(self.command, self.path, body=cuerpo, headers=cab)
            # Si quien pidió se va (cerró la página o tocó «parar»), se corta también con el motor,
            # para que deje de trabajar. Se mira mientras el motor piensa y mientras contesta.
            threading.Thread(target=self.vigilar_cliente, args=(motor, vigia), daemon=True).start()
            r = motor.getresponse()
            self.cabeceras_enviadas = True
            self.send_response(r.status, r.reason)
            for k, v in r.getheaders():
                if k.lower() not in SALTO and k.lower() != "content-length":
                    self.send_header(k, v)
            largo = r.getheader("Content-Length")
            if self.command == "HEAD" or r.status in (204, 304) or r.status < 200:
                if largo is not None:
                    self.send_header("Content-Length", largo)
                self.end_headers()
                return
            if largo is not None and not r.chunked:
                self.send_header("Content-Length", largo)
                self.end_headers()
                while True:
                    d = r.read(65536)
                    if not d:
                        break
                    self.wfile.write(d)
            else:
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                while True:
                    d = r.read1(65536)
                    if not d:
                        break
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(d), d))
                self.wfile.write(b"0\r\n\r\n")
        finally:
            vigia.set()
            motor.close()
            if respuesta:
                RESPONDIENDO.menos()

    # -- trabajos de la Mac

    def empezar_trabajo(self, pedido):
        if not autorizado(self.headers):
            return self.json(401, {"error": {"code": 401, "message": "Invalid API Key", "type": "authentication_error"}})
        conv = trabajos.conversacion(self.headers.get("X-Conversation-Id"))
        cwd = self.headers.get("x-tool-cwd") or BASE.carpeta_del_chat(conv)
        try:
            cwd.encode("latin-1") if cwd else None
        except UnicodeEncodeError:
            cwd = None
        herramientas = pedido.get("tools")
        if imagenes.lista() and isinstance(herramientas, list) and not any(
                isinstance(h, dict) and (h.get("function") or {}).get("name") == "generar_imagen" for h in herramientas):
            pedido["tools"] = herramientas + [imagenes.HERRAMIENTA]   # la Mac también dibuja
        t = trabajos.Trabajo(conv, pedido, self.headers.get("Authorization"), cwd, HOST, PUERTO_MOTOR, log, trabajo_terminado)
        t.contexto = contexto(self.headers.get("Authorization"))
        with TRABAJOS_CANDADO:
            viejo = TRABAJOS.get(conv)
            TRABAJOS[conv] = t
        if viejo is not None and not viejo.listo and ESPERAR_AL_ANTERIOR:
            log("chat %s…: llegó otro mensaje; espera a que la Mac termine lo anterior" % conv[:8])
            t.anterior, t.preparar = viejo, tras_el_anterior
        elif viejo is not None and not viejo.listo:
            log("chat %s…: llegó otro mensaje, paro el trabajo anterior" % conv[:8])
            viejo.cancelar()
            with viejo.cond:
                viejo.cond.wait_for(lambda: viejo.listo, 15)
        log("chat %s…: la Mac empieza a trabajar" % conv[:8])
        t.empezar()
        self.seguir_trabajo(t, -1)   # el pedido mismo: sin aviso

    def seguir_trabajo(self, t, desde):
        """Manda a la página lo que el trabajo lleva desde el byte «desde» y lo que vaya saliendo."""
        self.cabeceras_enviadas = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        pos = max(0, desde)
        if desde >= 0:
            log("chat %s…: la página mira el trabajo (desde el byte %d de %d)" % (t.conv[:8], desde, len(t.buf)))
        if t.esperando():
            # Este mensaje espera a lo anterior: la página se lleva el aviso «⏳ Termino lo anterior…» y deja
            # de mirar. Así ve en el chat, en vivo, lo que la Mac hace con lo anterior (ver fin_de_espera).
            with t.cond:
                t.cond.wait_for(lambda: t.aviso_puesto or not t.esperando(), 5)
            if t.esperando():
                with t.cond:
                    trozo = bytes(t.buf[pos:]).replace(trabajos.PING, b"")
                fin = trozo + t.fin_de_espera()
                self.wfile.write(b"%x\r\n%s\r\n" % (len(fin), fin))
                self.wfile.write(b"0\r\n\r\n")
                log("chat %s…: este mensaje espera a lo anterior; la página ve en el chat cómo avanza" % t.conv[:8])
                return
        try:
            while True:
                with t.cond:
                    t.cond.wait_for(lambda: len(t.buf) > pos or t.listo, 15)
                    trozo = bytes(t.buf[pos:]) if len(t.buf) > pos else b""
                    listo = t.listo
                if trozo:
                    self.wfile.write(b"%x\r\n%s\r\n" % (len(trozo), trozo))
                    pos += len(trozo)
                elif listo:
                    self.wfile.write(b"0\r\n\r\n")
                    return
        except (ConnectionResetError, BrokenPipeError, socket.timeout):
            if not t.listo:
                log("chat %s…: la página dejó de mirar el trabajo (sigue en la Mac)" % t.conv[:8])
            raise

    def retomar_trabajo(self, t):
        if not autorizado(self.headers):
            return self.json(401, {"error": {"code": 401, "message": "Invalid API Key", "type": "authentication_error"}})
        if self.command == "DELETE":
            if not t.listo:
                log("chat %s…: lo paraste desde la página" % t.conv[:8])
                t.cancelar()
            return self.json(200, {"ok": True})
        try:
            desde = int(parse_qs(urlsplit(self.path).query).get("from", ["0"])[0] or 0)
        except ValueError:
            desde = 0
        self.seguir_trabajo(t, desde)

    def buscar_trabajos(self):
        """Qué chats tienen una respuesta en marcha: lo que dice el motor, más los trabajos de la Mac."""
        cuerpo = self.leer_cuerpo() or b"{}"
        if not autorizado(self.headers):
            return self.json(401, {"error": {"code": 401, "message": "Invalid API Key", "type": "authentication_error"}})
        try:
            pedidos = json.loads(cuerpo).get("conversation_ids") or []
        except (ValueError, AttributeError):
            pedidos = []
        lista = []
        c = http.client.HTTPConnection(HOST, PUERTO_MOTOR, timeout=15)
        try:
            c.request("POST", self.path, body=cuerpo, headers={
                "Authorization": self.headers.get("Authorization", ""), "Content-Type": "application/json"})
            r = c.getresponse()
            datos = r.read()
            if r.status == 200:
                lista = [x for x in json.loads(datos) if isinstance(x, dict)]
        except (OSError, http.client.HTTPException, ValueError, TypeError):
            pass
        finally:
            c.close()
        por_id = {x.get("conversation_id"): x for x in lista}
        for pedido in pedidos if isinstance(pedidos, list) else []:
            t = trabajo_de(pedido) if isinstance(pedido, str) else None
            if t is not None:
                por_id[pedido] = t.resumen(pedido)
        return self.json(200, list(por_id.values()))

    def vigilar_cliente(self, motor, fin):
        s = self.connection
        while not fin.is_set():
            try:
                listo, _, _ = select.select([s], [], [], 1.0)
                if listo:
                    if s.recv(1, socket.MSG_PEEK) == b"":
                        break
                    fin.wait(1.0)   # llegó otra cosa por la misma conexión: no es un cierre
            except (OSError, ValueError):
                break
        else:
            return
        if not fin.is_set():
            try:
                if motor.sock:
                    motor.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        # Una página que se cierra de golpe no es un fallo: no se anota.
        e = sys.exc_info()[1]
        if isinstance(e, (ConnectionResetError, BrokenPipeError, socket.timeout)):
            return
        log("fallo atendiendo a %s: %r" % (client_address[0], e))


TRABAJOS = {}
TRABAJOS_CANDADO = threading.Lock()


class Contador:
    """Cuántas respuestas normales (sin trabajo de la Mac) están pasando ahora al motor."""
    def __init__(self):
        self.n = 0
        self.candado = threading.Lock()

    def mas(self):
        with self.candado:
            self.n += 1

    def menos(self):
        with self.candado:
            self.n = max(0, self.n - 1)


RESPONDIENDO = Contador()


def trabajo_de(valor):
    with TRABAJOS_CANDADO:
        return TRABAJOS.get(trabajos.conversacion(valor))


def completar_ordenes(mensajes):
    """Cada orden con su resultado: si falta alguno (el trabajo se cortó), el motor rechazaría el chat."""
    salida, faltan = [], []
    for m in mensajes:
        if faltan and m.get("role") != "tool":
            salida += [{"role": "tool", "tool_call_id": i, "content": "(no llegó a ejecutarse)"} for i in faltan]
            faltan = []
        salida.append(m)
        if m.get("role") == "assistant":
            faltan = [c.get("id") for c in m.get("tool_calls") or [] if isinstance(c, dict)]
        elif m.get("role") == "tool" and m.get("tool_call_id") in faltan:
            faltan.remove(m["tool_call_id"])
    salida += [{"role": "tool", "tool_call_id": i, "content": "(no llegó a ejecutarse)"} for i in faltan]
    return salida


def tras_el_anterior(t):
    """El mensaje esperó a que terminara el trabajo anterior del chat. La página mandó esa respuesta como
    la tenía (a medias, o nada): se cambia por lo que la Mac hizo de verdad, con sus órdenes."""
    a = t.anterior
    mensajes = t.cuerpo.get("messages") or []
    k = len(a.roles)
    previos = [m.get("role") if isinstance(m, dict) else None for m in mensajes[:k]]
    if k == 0 or len(mensajes) <= k or previos != a.roles or mensajes[k - 1] != a.ultimo_pedido:
        log("chat %s…: el mensaje nuevo no sigue al anterior; va como lo tenía la página" % t.conv[:8])
        return
    resto = mensajes[k:]
    con_razon = any(isinstance(m, dict) and m.get("role") == "assistant" and "reasoning_content" in m for m in mensajes)
    if isinstance(resto[0], dict) and resto[0].get("role") == "assistant" and not resto[0].get("tool_calls"):
        con_razon = "reasoning_content" in resto[0]
        resto = resto[1:]                     # la respuesta a medias que tenía la página
    resumen = [{"role": "assistant", "content": "".join(a.contenido)}]   # lo que se ve en la página
    hecho = completar_ordenes(a.nuevos) if a.nuevos else resumen
    if not con_razon:                         # la página está puesta para no mandar lo que pensó
        hecho = [{k2: v for k2, v in m.items() if k2 != "reasoning_content"} for m in hecho]
    previos = list(a.cuerpo.get("messages") or [])
    if hecho is not resumen and tokens(previos + hecho + resto, t.autorizacion) > \
            int(contexto(t.autorizacion) * trabajos.PARTE_HISTORIAL):
        log("chat %s…: lo anterior fue largo: va resumido a la IA" % t.conv[:8])
        hecho = resumen
    t.cuerpo["messages"] = previos + hecho + resto


def trabajo_terminado(t):
    como = "paró" if t.cancelado.is_set() else "terminó"
    log("chat %s…: la Mac %s el trabajo (%d órdenes, %d s)" % (t.conv[:8], como, t.ordenes, time.time() - t.empezo))
    texto = "".join(t.contenido)
    if t.ordenes and texto.strip():
        BASE.guardar_trabajo(t.conv, texto, t.nuevos)
    poner_avance(t)


AVANCE_SEGUNDOS = float(os.environ.get("IA_AVANCE_SEGUNDOS") or 3)


def poner_avance(t):
    """Lo que lleva el trabajo queda en su chat, como si la página lo hubiera guardado."""
    try:
        if t.mensaje is None:
            otros, a = [], t.anterior
            while a is not None:
                otros.append(a.mensaje)
                a = a.anterior
            if t.anterior is not None and t.anterior.mensaje is None and not t.anterior.listo:
                return               # primero que el anterior encuentre el suyo
            t.mensaje = BASE.mensaje_de_respuesta(t.conv, t.empezo, otros)   # la página aún no lo subió
            if t.mensaje is None:
                return
        BASE.poner_respuesta(t.mensaje, "".join(t.contenido), "".join(t.razonamiento))
    except Exception as e:  # el trabajo sigue aunque esto falle
        log("no pude guardar en el chat %s… lo que lleva el trabajo: %r" % (t.conv[:8], e))


def avances_de_trabajos():
    """Cada pocos segundos, lo que lleva cada trabajo va a su chat. Si la página no lo está mirando en
    vivo (se cortó al salir de Safari, o la abres después), lo trae con los chats y lo ves igual. Un
    trabajo terminado se vuelve a poner si la página guardó encima solo un trozo."""
    while True:
        time.sleep(AVANCE_SEGUNDOS)
        with TRABAJOS_CANDADO:
            lista = list(TRABAJOS.values())
        for t in lista:
            cadena = []
            while t is not None:      # y los anteriores, si un mensaje nuevo espera detrás
                cadena.append(t)
                t = t.anterior
            for t in reversed(cadena):   # del más viejo al más nuevo
                poner_avance(t)


def limpiar_trabajos():
    """Lo que un trabajo terminado mandó a la página se guarda 2 horas, para retomarlo; luego se suelta."""
    while True:
        time.sleep(300)
        ahora = time.time()
        with TRABAJOS_CANDADO:
            for conv, t in list(TRABAJOS.items()):
                if t.listo and t.termino and ahora - t.termino > trabajos.GUARDAR_SEGUNDOS:
                    del TRABAJOS[conv]


def copias_cada_hora():
    while True:
        try:
            BASE.copia_del_dia()
        except Exception as e:  # una copia fallida no para la página
            log("no pude guardar la copia del día:", e)
        time.sleep(3600)


def cargar_sin_cjk():
    """La lista de palabras castigadas (la primera vez se saca del modelo: ~1 s; luego, de estado/)."""
    global SIN_CJK
    if not SIN_CJK_MODELO:
        return
    try:
        ids = sin_cjk.prohibidas(SIN_CJK_MODELO, os.path.join(ESTADO, "sin-cjk.json"))
    except Exception as e:     # sin lista la IA funciona igual, solo que puede colar alguna palabra en chino
        log("no pude sacar del modelo las palabras con letras chinas: %r" % e)
        return
    castigo = False if SIN_CJK_CASTIGO == float("-inf") else SIN_CJK_CASTIGO    # false = nunca (JSON no tiene -inf)
    SIN_CJK = [[i, castigo] for i in ids]
    log("al motor se le castigan (%s) %d palabras con letras chinas, japonesas o coreanas" % (castigo, len(ids)))


def main():
    global BASE, PAGINA
    BASE = Base(CARPETA_CHATS)
    PAGINA = Pagina()
    srv = Servidor((HOST, PUERTO), Manejador)

    def parar(*_):
        threading.Thread(target=srv.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, parar)
    signal.signal(signal.SIGINT, parar)
    threading.Thread(target=copias_cada_hora, daemon=True).start()
    threading.Thread(target=limpiar_trabajos, daemon=True).start()
    threading.Thread(target=avances_de_trabajos, daemon=True).start()
    threading.Thread(target=cargar_sin_cjk, daemon=True).start()
    r = BASE.resumen()
    log("escucha en %s:%d -> motor %d; chats en %s (%d conversaciones)" % (
        HOST, PUERTO, PUERTO_MOTOR, BASE.ruta, r["conversaciones"]))
    try:
        srv.serve_forever(poll_interval=0.5)
    finally:
        srv.server_close()
        with BASE.candado:
            BASE.c.close()
        log("apagada")


if __name__ == "__main__":
    sys.exit(main())
