"""Crea imágenes en la Mac, sin internet: stable-diffusion.cpp (sd-cli) con FLUX 3 Image Klein.

La IA la pide con la orden «generar_imagen» (lib/trabajos.py). El programa se abre solo para cada
imagen y se cierra al terminar, así la memoria queda libre para la IA mientras no se dibuja nada.
Las imágenes quedan en estado/imagenes/ con un nombre imposible de adivinar, y lib/pagina.py las
sirve en /ia-imagenes/<nombre>.png (solo llega quien entra por Tailscale).

Licencia del modelo de imágenes: FLUX Kommunity License (uso personal, y comercial gratis por
debajo de 5 millones de dólares al año de facturación).
"""
import math
import os
import re
import secrets
import subprocess
import threading
import time

RAIZ = os.environ.get("IA_RAIZ") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESTADO = os.environ.get("IA_ESTADO") or os.path.join(RAIZ, "estado")
ACTIVAS = (os.environ.get("IA_IMAGENES") or "si") == "si"
SD = os.environ.get("IA_IMAGENES_SD") or os.path.join(RAIZ, "motor", "sd-master-c48ce01", "sd-cli")
MODELO = os.environ.get("IA_IMAGENES_MODELO") or os.path.join(RAIZ, "modelos", "imagenes", "flux3-image-klein-Q8_0.gguf")
TEXTO = os.environ.get("IA_IMAGENES_TEXTO") or os.path.join(RAIZ, "modelos", "imagenes", "Qwen3VL-4B-Instruct-Q8_0.gguf")
VAE = os.environ.get("IA_IMAGENES_VAE") or os.path.join(RAIZ, "modelos", "imagenes", "flux2-vae.safetensors")
PASOS = int(os.environ.get("IA_IMAGENES_PASOS") or 16)          # lo que pide FLUX 3 Image Klein
CARPETA = os.environ.get("IA_IMAGENES_CARPETA") or os.path.join(ESTADO, "imagenes")
REGISTRO = os.environ.get("IA_IMAGENES_LOG") or os.path.join(RAIZ, "logs", "imagenes.log")
TOPE_SEGUNDOS = int(os.environ.get("IA_IMAGENES_TOPE") or 1200)  # una imagen que tarda más, se corta
LADO_MIN, LADO_MAX, LADO = 512, 1536, 1024
NOMBRE = re.compile(r"^[A-Za-z0-9_-]{20,64}\.png$")
RUTA_WEB = "/ia-imagenes/"
CANDADO = threading.Lock()      # una imagen a la vez: dos juntas no caben bien en la memoria

HERRAMIENTA = {
    "type": "function",
    "function": {
        "name": "generar_imagen",
        "description": (
            "Crea una imagen nueva en la Mac (sin internet) y se la muestra al usuario en el chat. "
            "Úsala solo cuando el usuario pida crear, dibujar o generar una imagen, foto o ilustración. "
            "Escribe 'prompt' en inglés y bien detallado: qué se ve, estilo, luz, colores y encuadre. "
            "Si la imagen debe llevar un texto escrito, ponlo entre comillas tal cual lo pidió el usuario "
            "(por ejemplo en español, con sus acentos). Tarda unos 2 minutos y medio en 1024×1024 y unos 4 "
            "en 1024×1536 (vertical u horizontal)."),
        "parameters": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "description": "Descripción detallada en inglés de la imagen."},
                "width": {"type": "integer", "description": "Ancho en píxeles, de 512 a 1536 (normal: 1024)."},
                "height": {"type": "integer", "description": "Alto en píxeles, de 512 a 1536 (normal: 1024)."},
            },
            "required": ["prompt"],
        },
    },
}


class NoSePudo(Exception):
    pass


def lista():
    """¿Están el programa y los tres archivos del modelo?"""
    return ACTIVAS and all(os.path.isfile(f) for f in (SD, MODELO, TEXTO, VAE)) and os.access(SD, os.X_OK)


def lado(valor):
    try:
        n = int(valor)
    except (TypeError, ValueError):
        return LADO
    n = max(LADO_MIN, min(LADO_MAX, n))
    return n - n % 32


# Medido en un M1 Max con 16 pasos: 1024×1024, ~2 min 30 s; 1024×1536, ~4 min. Crece con los píxeles.
MIN_POR_MEGAPIXEL = 2.5


def espera(ancho=None, alto=None):
    """Lo que tarda, para el aviso del chat: «unos 2 minutos y medio», «unos 4 minutos»…
    Redondea hacia arriba a medio minuto: mejor que termine antes de lo dicho que después."""
    w, h = lado(ancho), lado(alto)
    medios = max(2, math.ceil(2 * MIN_POR_MEGAPIXEL * (PASOS / 16) * w * h / (1024 * 1024) - 1e-9))
    enteros, medio = divmod(medios, 2)
    if enteros == 1:
        return "un minuto y medio" if medio else "como un minuto"
    return "unos %d minutos%s" % (enteros, " y medio" if medio else "")


def ruta_de(nombre):
    """La ruta de una imagen ya creada, o None si el nombre no es de los nuestros."""
    if not NOMBRE.match(nombre or ""):
        return None
    ruta = os.path.join(CARPETA, nombre)
    return ruta if os.path.isfile(ruta) else None


def anotar(texto):
    try:
        os.makedirs(os.path.dirname(REGISTRO), exist_ok=True)
        with open(REGISTRO, "a", encoding="utf-8", errors="replace") as f:
            f.write(texto if texto.endswith("\n") else texto + "\n")
    except OSError:
        pass


def copiar_registro(salida, prompt):
    """Lo que dice el programa va a logs/imagenes.log, menos las líneas con la descripción: lo que
    pediste dibujar es tuyo y no se guarda en los registros."""
    trozos = {prompt[:40], prompt[-40:]} - {""}
    try:
        with open(REGISTRO, "ab") as f:
            for linea in iter(salida.readline, b""):
                texto = linea.decode("utf-8", "replace")
                if "prompt" in texto.lower() or any(t in texto for t in trozos):
                    continue
                f.write(linea[-2000:])
    except OSError:
        for _ in iter(salida.readline, b""):
            pass


def crear(prompt, ancho=None, alto=None, cancelado=None):
    """Dibuja la imagen y devuelve (nombre, ancho, alto, segundos). cancelado: un threading.Event."""
    prompt = " ".join(str(prompt or "").split())[:4000]
    if not prompt:
        raise NoSePudo("falta la descripción de la imagen (prompt)")
    if not lista():
        raise NoSePudo("la Mac no tiene instalado el programa de imágenes")
    w, h = lado(ancho), lado(alto)
    os.makedirs(CARPETA, mode=0o700, exist_ok=True)
    nombre = secrets.token_urlsafe(24).replace("-", "a").replace("_", "b") + ".png"
    ruta = os.path.join(CARPETA, nombre)
    orden = [SD, "--diffusion-model", MODELO, "--llm", TEXTO, "--vae", VAE,
             "-p", prompt, "--cfg-scale", "1.0", "--steps", str(PASOS), "--sampling-method", "euler",
             "-W", str(w), "-H", str(h), "-s", "-1", "-o", ruta]
    with CANDADO:
        if cancelado is not None and cancelado.is_set():
            raise NoSePudo("se paró antes de empezar")
        empezo = time.time()
        anotar("===== %s imagen %dx%d (%d letras de descripción)" % (time.strftime("%Y-%m-%d %H:%M:%S"), w, h, len(prompt)))
        try:
            p = subprocess.Popen(orden, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 cwd=CARPETA, start_new_session=True)
        except OSError as e:
            raise NoSePudo("no se pudo abrir el programa de imágenes (%s)" % e)
        lector = threading.Thread(target=copiar_registro, args=(p.stdout, prompt), daemon=True)
        lector.start()
        try:
            while p.poll() is None:
                if cancelado is not None and cancelado.wait(0.5):
                    raise NoSePudo("se paró")
                if cancelado is None:
                    time.sleep(0.5)
                if time.time() - empezo > TOPE_SEGUNDOS:
                    raise NoSePudo("tardó más de %d minutos" % (TOPE_SEGUNDOS // 60))
        except BaseException:
            p.terminate()
            try:
                p.wait(10)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
            try:
                os.remove(ruta)
            except OSError:
                pass
            raise
        lector.join(5)
        segundos = time.time() - empezo
        anotar("----- terminó con código %s en %.0f s" % (p.returncode, segundos))
        try:
            with open(ruta, "rb") as f:
                bien = f.read(8) == b"\x89PNG\r\n\x1a\n"
        except OSError:
            bien = False
        if p.returncode != 0 or not bien:
            try:
                os.remove(ruta)
            except OSError:
                pass
            raise NoSePudo("el programa de imágenes falló (código %s; detalles en logs/imagenes.log)" % p.returncode)
        os.chmod(ruta, 0o600)
        return nombre, w, h, segundos
