# El trabajo en segundo plano: cuando la IA usa herramientas, lo dirige esta Mac, no la página.
#
# La página (llama-ui) hace el trabajo ella misma: la IA pide una orden, la página la manda a ejecutar
# y le devuelve el resultado. Si cierras Safari, nadie da el paso siguiente y todo se para.
# Aquí lo hace la Mac: con cada pedido que trae herramientas y un chat (X-Conversation-Id),
# lib/pagina.py arranca un Trabajo que habla con el motor, ejecuta las órdenes en el motor (/tools)
# y sigue hasta que la IA termina, esté la página abierta o no.
#
# A la página le llega UNA respuesta larga: lo que la IA piensa y escribe, y cada orden con un trozo
# de su resultado. Sin las órdenes en sí, para que la página no las ejecute otra vez. Si la página se
# va, el trabajo sigue; al volver la pide de nuevo (/v1/stream?conv_id=…&from=…) y recibe lo que le
# faltó. Para el siguiente mensaje, pagina.py cambia esa respuesta por las órdenes de verdad
# (desplegar), así la IA ve lo que hizo como si lo hubiera hecho la página.
#
# Solo usa lo que trae Python. Escrito para el python3 de macOS (3.9).

import http.client
import itertools
import json
import os
import socket
import subprocess
import threading
import time

import imagenes  # noqa: E402  (lib/imagenes.py: la orden «generar_imagen»)

# Pasos seguidos de un trabajo (cada paso: la IA piensa y pide órdenes). 0 = sin tope: sigue hasta
# terminar y solo se para con ■. Un número = se para al llegar ahí (antes eran 100).
MAX_PASOS = int(os.environ.get("IA_TRABAJO_PASOS") or 0)
GUARDAR_SEGUNDOS = 2 * 3600     # cuánto se guarda la respuesta de un trabajo terminado para retomarla
PING = b": ping\n\n"            # la página ignora estas líneas; mantienen viva la conexión
ESPERA = "⏳ Termino lo anterior y sigo con esto.\n\n"   # un mensaje que llegó mientras trabajaba
# Lo que le cabe a la IA (tokens del contexto): el chat que llega ocupa como mucho PARTE_HISTORIAL;
# si un trabajo largo pasa de PARTE_TRABAJO, se recortan sus resultados más viejos.
PARTE_HISTORIAL = float(os.environ.get("IA_HISTORIAL_PARTE") or 0.5)
PARTE_TRABAJO = float(os.environ.get("IA_TRABAJO_PARTE") or 0.8)
RECORTE = "\n… (recortado: era muy largo para lo que le cabe a la IA)"
# Lo que ocupa una foto para la IA (el tope por imagen que se le da al motor, ver IA_VISTA_TOKENS).
IMAGEN_TOKENS = int(os.environ.get("IA_VISTA_TOKENS") or 2048) + 16

# Cómo se ve cada orden en la respuesta: icono, verbo y qué argumento enseñar.
ORDENES = {
    "exec_shell_command": ("▶", "Ejecuta", "command"),
    "read_file": ("📄", "Lee", "path"),
    "write_file": ("✏️", "Escribe", "path"),
    "edit_file": ("✏️", "Edita", "path"),
    "file_glob_search": ("🔎", "Busca archivos en", "path"),
    "grep_search": ("🔎", "Busca", "pattern"),
    "get_info": ("ℹ️", "Mira la Mac", None),
    "get_datetime": ("🕐", "Mira la fecha y hora", None),
    "generar_imagen": ("🎨", "Crea una imagen", "prompt"),
}
CON_SALIDA = {"exec_shell_command", "grep_search", "file_glob_search"}


def conversacion(valor):
    """El chat de un X-Conversation-Id o de un conv_id («chat» o «chat::modelo»)."""
    return (valor or "").split("::")[0].strip()[:200]


def es_trabajo(cabeceras, cuerpo):
    """Un pedido de chat con herramientas, en un chat, que va contestando de a poco."""
    return (isinstance(cuerpo, dict) and cuerpo.get("stream") is True and bool(cuerpo.get("tools"))
            and isinstance(cuerpo.get("messages"), list) and bool(conversacion(cabeceras.get("X-Conversation-Id"))))


def sin_imagenes(objeto):
    """Una copia sin las fotos y cuántas tenía. Una foto va como texto en base64 (cientos de miles de
    letras), pero el motor la mira como una imagen: ocupa a lo sumo IMAGEN_TOKENS."""
    n = 0

    def limpiar(x):
        nonlocal n
        if isinstance(x, dict):
            if x.get("type") in ("image_url", "input_image", "image"):
                n += 1
                return {"type": "text", "text": "[imagen]"}
            return {k: limpiar(v) for k, v in x.items()}
        if isinstance(x, list):
            return [limpiar(v) for v in x]
        if isinstance(x, str) and x.startswith("data:") and ";base64," in x[:120]:
            n += 1
            return "[archivo]"
        return x

    return limpiar(objeto), n


def contar(host, puerto, autorizacion, objeto):
    """Cuántos tokens ocupa (los cuenta el motor; si no contesta, se estima por lo alto)."""
    fotos = 0
    if not isinstance(objeto, str):
        objeto, fotos = sin_imagenes(objeto)
    return contar_texto(host, puerto, autorizacion, objeto) + fotos * IMAGEN_TOKENS


def contar_texto(host, puerto, autorizacion, objeto):
    texto = objeto if isinstance(objeto, str) else json.dumps(objeto, ensure_ascii=False)
    try:
        c = http.client.HTTPConnection(host, puerto, timeout=60)
        try:
            c.request("POST", "/tokenize", body=json.dumps({"content": texto}).encode("ascii"),
                      headers={"Authorization": autorizacion or "", "Content-Type": "application/json"})
            r = c.getresponse()
            datos = r.read()
        finally:
            c.close()
        if r.status == 200:
            return len(json.loads(datos).get("tokens") or [])
    except (OSError, http.client.HTTPException, ValueError, AttributeError):
        pass
    return int(len(texto) / 2.5) + 1


def resultado_corto(texto, lineas=20, letras=1500):
    filas = str(texto).splitlines()
    corto_ = "\n".join(filas[:lineas])
    if len(corto_) > letras:
        corto_ = corto_[:letras]
    return corto_ + RECORTE


def corto(texto, n):
    texto = str(texto)
    return texto if len(texto) <= n else texto[:n] + "…"


def en_linea(texto):
    texto = corto(" ⏎ ".join(str(texto).splitlines()) or " ", 300)
    return "`` %s ``" % texto if "`" in texto else "`%s`" % texto


def bloque(texto, lineas=12, letras=1200):
    filas = str(texto).rstrip("\n").splitlines()
    resto = len(filas) - lineas
    texto = "\n".join(filas[:lineas])
    if len(texto) > letras:
        texto = texto[:letras] + "…"
    if resto > 0:
        texto += "\n… (%d líneas más)" % resto
    return "\n```\n%s\n```\n\n" % (texto.replace("```", "ˋˋˋ") or "(sin salida)")


def encabezado(nombre, args):
    icono, verbo, clave = ORDENES.get(nombre, ("🔧", nombre, None))
    if clave and isinstance(args, dict) and args.get(clave) not in (None, ""):
        que = args[clave]
        if nombre == "grep_search" and args.get("path"):
            return "\n\n%s **%s** %s en %s\n" % (icono, verbo, en_linea(que), en_linea(args["path"]))
        return "\n\n%s **%s** %s\n" % (icono, verbo, en_linea(que))
    if nombre not in ORDENES and args:
        return "\n\n%s **%s** %s\n" % (icono, verbo, en_linea(json.dumps(args, ensure_ascii=False)))
    return "\n\n%s **%s**\n" % (icono, verbo)


def pie(nombre, resultado, bien):
    if not bien:
        return "\n> ⚠️ %s\n\n" % corto(" ".join(str(resultado).split()), 400)
    if nombre in CON_SALIDA:
        return bloque(resultado)
    if nombre == "read_file":
        return "\n_(%d líneas)_\n\n" % len(str(resultado).splitlines())
    if nombre in ("write_file", "edit_file"):
        return "\n_listo_\n\n"
    return bloque(resultado, 6, 600)


def fecha_y_hora():
    """Lo mismo que da la página con get_datetime."""
    t = time.time()
    local = time.localtime(t)
    desfase = local.tm_gmtoff
    signo = "+" if desfase >= 0 else "-"
    desfase = abs(desfase) // 60
    zona = "UTC"
    try:
        zona = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
    except (IndexError, OSError):
        pass
    return json.dumps({"result": time.strftime("%Y-%m-%dT%H:%M:%S", local) + "%s%02d:%02d" % (signo, desfase // 60, desfase % 60),
                       "timezone": zona})


class Despierta:
    """Mientras haya trabajos, la Mac no se duerme sola (también con batería; con la tapa cerrada, sí)."""

    def __init__(self):
        self.n = 0
        self.proceso = None
        self.candado = threading.Lock()

    def mas(self):
        with self.candado:
            self.n += 1
            if self.n == 1 and self.proceso is None and os.path.exists("/usr/bin/caffeinate"):
                try:
                    self.proceso = subprocess.Popen(["/usr/bin/caffeinate", "-i", "-w", str(os.getpid())],
                                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                    stderr=subprocess.DEVNULL)
                except OSError:
                    self.proceso = None

    def menos(self):
        with self.candado:
            self.n = max(0, self.n - 1)
            if self.n == 0 and self.proceso is not None:
                self.proceso.terminate()
                try:
                    self.proceso.wait(5)
                except subprocess.TimeoutExpired:
                    self.proceso.kill()
                self.proceso = None


DESPIERTA = Despierta()


class Cancelado(Exception):
    pass


class Trabajo:
    def __init__(self, conv, cuerpo, autorizacion, cwd, host, puerto, log, al_terminar):
        self.conv = conv
        self.cuerpo = cuerpo
        self.autorizacion = autorizacion
        self.cwd = cwd
        self.host = host
        self.puerto = puerto
        self.log = log
        self.al_terminar = al_terminar
        self.buf = bytearray()
        self.cond = threading.Condition()
        self.listo = False
        self.empezo = time.time()
        self.termino = None
        self.ultimo = time.time()
        self.cancelado = threading.Event()
        self.conexion = None
        self.contenido = []      # lo que la página va juntando como texto de la respuesta
        self.razonamiento = []   # y como lo que piensa la IA («Reasoning»)
        self.mensaje = None      # el mensaje de la página donde va la respuesta (si ya llegó a la Mac)
        self.nuevos = []         # los mensajes de verdad (con las órdenes) que agregó el trabajo
        mensajes = cuerpo.get("messages") or []
        self.roles = [m.get("role") if isinstance(m, dict) else None for m in mensajes]   # lo que mandó la página
        self.ultimo_pedido = mensajes[-1] if mensajes else None
        self.anterior = None     # otro trabajo del mismo chat que seguía: este espera a que termine
        self.aviso_puesto = False   # ya va en el buf el «⏳ Termino lo anterior…»
        self.contexto = 0        # tokens que le caben a la IA (lo pone pagina.py; 0 = no se mira)
        self.preparar = None     # lo llama al terminar el anterior (pagina.py junta los mensajes)
        self.ordenes = 0
        self.razono = False
        self.id = None
        self.modelo = None
        self.creado = int(time.time())

    # -- lo que va recibiendo la página

    def poner(self, datos):
        with self.cond:
            self.buf += datos
            self.ultimo = time.time()
            self.cond.notify_all()

    def emitir(self, obj):
        self.poner(b"data: " + json.dumps(obj, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n\n")

    def trozo(self, delta, fin=None, extra=None):
        obj = {"choices": [{"finish_reason": fin, "index": 0, "delta": delta}], "created": self.creado,
               "id": self.id or "chatcmpl-mac", "model": self.modelo or "", "object": "chat.completion.chunk"}
        if extra:
            obj.update(extra)
        self.emitir(obj)

    def texto(self, s):
        if s:
            self.contenido.append(s)
            self.trozo({"content": s})

    def latir(self):
        while True:
            time.sleep(1)
            with self.cond:
                if self.listo:
                    return
                if time.time() - self.ultimo >= 1:
                    self.buf += PING
                    self.ultimo = time.time()
                    self.cond.notify_all()

    # -- arrancar y parar

    def empezar(self):
        threading.Thread(target=self.correr, daemon=True).start()
        threading.Thread(target=self.latir, daemon=True).start()

    def cancelar(self):
        a = self.anterior
        if a is not None and not a.listo:
            a.cancelar()         # «parar» también para lo que este esperaba
        if self.listo:
            return
        self.cancelado.set()
        c = self.conexion
        try:
            if c is not None and c.sock is not None:
                c.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def esperando(self):
        """¿Este mensaje aún espera a que la Mac termine lo anterior del chat? (el suyo no ha empezado)"""
        a = self.anterior
        return a is not None and not a.listo and not self.listo and not self.cancelado.is_set()

    def fin_de_espera(self):
        """Cierre solo para la página mientras este mensaje espera: su respuesta queda en «⏳ Termino lo
        anterior…» y la página deja de mirarla. Si se quedara mirándola, solo vería ese aviso (y latidos)
        durante todo lo anterior, como trabada. Sin mirar nada, trae el chat de la Mac, donde lo anterior
        avanza en vivo, y cuando este mensaje empiece de verdad se vuelve a conectar sola (lo pide a
        /v1/streams/lookup cada pocos segundos). No va al buf: quien lo retome después lo ve entero."""
        obj = {"choices": [{"finish_reason": "stop", "index": 0, "delta": {}}], "created": self.creado,
               "id": self.id or "chatcmpl-mac", "model": self.modelo or "", "object": "chat.completion.chunk"}
        return b"data: " + json.dumps(obj, separators=(",", ":")).encode("ascii") + b"\n\ndata: [DONE]\n\n"

    def resumen(self, pedido):
        # Mientras espera, «terminado» para la página: así no se conecta a mirar solo el aviso.
        return {"conversation_id": pedido, "is_done": self.listo or self.esperando(), "total_bytes": len(self.buf),
                "started_at": int(self.empezo), "completed_at": int(self.termino) if self.termino else None}

    # -- el motor

    def motor(self, ruta, cuerpo, extra=None):
        if self.cancelado.is_set():
            raise Cancelado()
        c = http.client.HTTPConnection(self.host, self.puerto)   # sin tiempo límite: puede tardar minutos
        self.conexion = c
        cab = {"Authorization": self.autorizacion, "Content-Type": "application/json",
               "Content-Length": str(len(cuerpo))}
        cab.update(extra or {})
        try:
            c.request("POST", ruta, body=cuerpo, headers=cab)
            return c, c.getresponse()
        except (OSError, http.client.HTTPException):
            c.close()
            if self.cancelado.is_set():
                raise Cancelado()
            raise

    def turno(self, mensajes, paso):
        """Un turno de la IA: pasa a la página lo que piensa y escribe; devuelve su mensaje y sus órdenes."""
        cuerpo = dict(self.cuerpo, messages=mensajes, stream=True)
        c, r = self.motor("/v1/chat/completions", json.dumps(cuerpo, ensure_ascii=True).encode("ascii"))
        try:
            if r.status != 200:
                msg = r.read(8000).decode("utf-8", "replace")
                try:
                    msg = json.loads(msg)["error"]["message"]
                except (ValueError, KeyError, TypeError):
                    pass
                self.texto("\n\n⚠️ La IA dio un error (%d): %s\n" % (r.status, corto(msg, 500)))
                return None, None, None
            escrito, pensado, llamadas, final = [], [], {}, None
            primero_pensado = True
            while True:
                try:
                    linea = r.readline()
                except (OSError, http.client.HTTPException, ValueError):
                    if self.cancelado.is_set():
                        raise Cancelado()
                    raise
                if not linea:
                    if self.cancelado.is_set():
                        raise Cancelado()
                    break
                linea = linea.strip()
                if not linea.startswith(b"data:"):
                    continue
                dato = linea[5:].strip()
                if dato == b"[DONE]":
                    break
                try:
                    obj = json.loads(dato)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                if self.id is None and obj.get("id"):
                    self.id = obj.get("id")
                if obj.get("model"):
                    self.modelo = obj["model"]
                elecciones = obj.get("choices")
                if not elecciones:
                    self.emitir(obj)    # tiempos o avance de lectura
                    continue
                ch = elecciones[0]
                delta = ch.get("delta")
                if not isinstance(delta, dict):
                    delta = ch["delta"] = {}
                tenia_ordenes = bool(delta.get("tool_calls"))
                for ll in delta.pop("tool_calls", None) or []:
                    i = ll.get("index", len(llamadas))
                    a = llamadas.setdefault(i, {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    if ll.get("id"):
                        a["id"] = ll["id"]
                    f = ll.get("function") or {}
                    if f.get("name"):
                        a["function"]["name"] = f["name"]
                    if f.get("arguments"):
                        a["function"]["arguments"] += f["arguments"]
                if delta.get("content"):
                    escrito.append(delta["content"])
                    self.contenido.append(delta["content"])
                if delta.get("reasoning_content"):
                    pensado.append(delta["reasoning_content"])
                    if primero_pensado and self.razono:
                        delta["reasoning_content"] = "\n\n" + delta["reasoning_content"]
                    primero_pensado = False
                    self.razono = True
                    self.razonamiento.append(delta["reasoning_content"])
                hay_texto = any(delta.get(k) for k in ("content", "reasoning_content"))
                fin = ch.get("finish_reason")
                if fin:
                    if llamadas or fin == "tool_calls":
                        ch["finish_reason"] = None
                    else:
                        # el último trozo (con «stop» y los tiempos) se manda al terminar todo
                        final = json.loads(json.dumps(obj))
                        final["choices"][0]["delta"] = {}
                        if not hay_texto:
                            continue
                        ch["finish_reason"] = None
                if not hay_texto and not any(k in obj for k in ("timings", "prompt_progress")) \
                        and (paso > 0 or tenia_ordenes):
                    continue          # nada que enseñar: «empieza la respuesta» de otro turno, o solo órdenes
                self.emitir(obj)
        finally:
            c.close()
            self.conexion = None
        mensaje = {"role": "assistant", "content": "".join(escrito)}
        if pensado:
            mensaje["reasoning_content"] = "".join(pensado)
        ordenes = [llamadas[i] for i in sorted(llamadas)]
        for n, ll in enumerate(ordenes):
            if not ll["id"]:
                ll["id"] = "mac-%d-%d-%d" % (self.creado, paso, n)
        if ordenes:
            mensaje["tool_calls"] = ordenes
        return mensaje, ordenes, final

    def herramienta(self, ll):
        nombre = ll["function"]["name"]
        try:
            args = json.loads(ll["function"]["arguments"] or "{}")
            if not isinstance(args, dict):
                raise ValueError("no es un objeto")
        except ValueError as e:
            self.texto(encabezado(nombre, None))
            res = "Error: los argumentos de la orden no son JSON válido (%s)" % e
            self.texto(pie(nombre, res, False))
            return res
        self.texto(encabezado(nombre, args))
        self.ordenes += 1
        if nombre == "get_datetime":
            res, bien = fecha_y_hora(), True
        elif nombre == "generar_imagen":
            return self.imagen(args)
        else:
            extra = {"x-tool-cwd": self.cwd} if self.cwd else None
            c, r = self.motor("/tools", json.dumps({"tool": nombre, "params": args}, ensure_ascii=True).encode("ascii"), extra)
            try:
                datos = r.read()
            except (OSError, http.client.HTTPException):
                if self.cancelado.is_set():
                    raise Cancelado()
                raise
            finally:
                c.close()
                self.conexion = None
            try:
                d = json.loads(datos or b"{}")
            except ValueError:
                d = {"error": datos.decode("utf-8", "replace")[:2000] or "respuesta vacía"}
            if r.status != 200 and not (isinstance(d, dict) and "error" in d):
                d = {"error": "el motor contestó %d" % r.status}
            if isinstance(d, dict) and "error" in d:
                e = d["error"]
                res = str(e.get("message", e) if isinstance(e, dict) else e)
                bien = False
            elif isinstance(d, dict) and "plain_text_response" in d:
                res, bien = str(d["plain_text_response"]), True
            else:
                res, bien = json.dumps(d, ensure_ascii=False), True
        self.texto(pie(nombre, res, bien))
        return res

    def imagen(self, args):
        """La orden «generar_imagen»: la dibuja la Mac y se ve en la respuesta, debajo de la orden."""
        self.texto("\n_⏳ Dibujando: tarda %s…_\n" % imagenes.espera(args.get("width"), args.get("height")))
        try:
            nombre, w, h, seg = imagenes.crear(args.get("prompt"), args.get("width"), args.get("height"),
                                               self.cancelado)
        except imagenes.NoSePudo as e:
            if self.cancelado.is_set():
                raise Cancelado()
            res = "Error: no se pudo crear la imagen: %s" % e
            self.texto(pie("generar_imagen", res, False))
            return res
        self.log("chat %s…: la Mac creó una imagen de %dx%d en %.0f s" % (self.conv[:8], w, h, seg))
        self.texto("\n![Imagen creada](%s%s)\n\n_%d×%d · %d min %02d s_\n\n"
                   % (imagenes.RUTA_WEB, nombre, w, h, seg // 60, seg % 60))
        return ("Listo: la imagen de %d×%d ya se le está mostrando al usuario en el chat, justo debajo de "
                "esta orden. No repitas el enlace ni pongas la imagen otra vez en tu respuesta." % (w, h))

    def esperar_anterior(self):
        """Llegó un mensaje mientras la Mac trabajaba en este chat: primero termina lo anterior."""
        a = self.anterior
        if a is None:
            return
        self.texto(ESPERA)
        with self.cond:
            self.aviso_puesto = True
            self.cond.notify_all()
        while not a.listo:
            if self.cancelado.is_set():
                raise Cancelado()
            with a.cond:
                a.cond.wait_for(lambda: a.listo, 1)
        if self.cancelado.is_set():
            raise Cancelado()
        self.log("chat %s…: la Mac sigue con el mensaje que esperaba" % self.conv[:8])
        if self.preparar is not None:
            self.preparar(self)

    def caber(self, mensajes):
        """Si el trabajo se acerca a lo que le cabe a la IA, se recortan los resultados más viejos (y lo
        que pensó entonces), para que pueda seguir. Lo guardado para el próximo mensaje queda entero."""
        if not self.contexto:
            return mensajes
        limite = int(self.contexto * PARTE_TRABAJO)
        if len(json.dumps(sin_imagenes(mensajes)[0], ensure_ascii=False)) / 2 < limite:
            return mensajes                    # cabe de sobra: ni se cuenta
        total = contar(self.host, self.puerto, self.autorizacion, mensajes)
        if total <= limite:
            return mensajes
        sobra = total - int(self.contexto * PARTE_HISTORIAL)
        nuevos = [dict(m) if isinstance(m, dict) else m for m in mensajes]
        ahorro, n, r = 0, 0, 0
        for m in nuevos[:-6]:                  # lo último, entero
            if ahorro >= sobra:
                break
            if not isinstance(m, dict):
                continue
            if m.get("role") == "assistant" and m.get("reasoning_content"):
                ahorro += len(m.pop("reasoning_content")) / 2.7
                r += 1
            c = m.get("content")
            if m.get("role") == "tool" and isinstance(c, str) and len(c) > 1600 and not c.endswith(RECORTE):
                m["content"] = resultado_corto(c)
                ahorro += (len(c) - len(m["content"])) / 2.7
                n += 1
        if n or r:
            self.log("chat %s…: el trabajo se acercaba a lo que le cabe a la IA (%d de %d tokens): recorté %d "
                     "resultados viejos" % (self.conv[:8], total, self.contexto, n))
        return nuevos

    def correr(self):
        DESPIERTA.mas()
        final = None
        try:
            self.esperar_anterior()
            mensajes = list(self.cuerpo.get("messages") or [])
            for paso in (range(MAX_PASOS) if MAX_PASOS > 0 else itertools.count()):
                mensajes = self.caber(mensajes)
                mensaje, ordenes, final = self.turno(mensajes, paso)
                if mensaje is None:
                    break
                mensajes.append(mensaje)
                self.nuevos.append(mensaje)
                if not ordenes:
                    break
                for ll in ordenes:
                    res = self.herramienta(ll)
                    m = {"role": "tool", "tool_call_id": ll["id"], "content": res}
                    mensajes.append(m)
                    self.nuevos.append(m)
            else:
                self.texto("\n\n⚠️ Paré: llegué a %d pasos seguidos sin terminar.\n" % MAX_PASOS)
        except Cancelado:
            self.texto("\n\n⏹ Lo paraste.\n")
            final = None
        except Exception as e:   # lo que sea: se cuenta en la respuesta y se termina bien
            self.log("trabajo del chat %s…: se cortó (%r)" % (self.conv[:8], e))
            self.texto("\n\n⚠️ Se cortó el trabajo en la Mac: %s\n" % corto(e, 300))
            final = None
        finally:
            self.terminar(final)
            DESPIERTA.menos()
            try:
                self.al_terminar(self)
            except Exception as e:
                self.log("no pude guardar el trabajo del chat %s…: %r" % (self.conv[:8], e))

    def terminar(self, final):
        if final is not None:
            self.emitir(final)
        else:
            self.trozo({}, "stop")
        with self.cond:
            self.buf += b"data: [DONE]\n\n"
            self.listo = True
            self.termino = time.time()
            self.ultimo = self.termino
            self.cond.notify_all()
