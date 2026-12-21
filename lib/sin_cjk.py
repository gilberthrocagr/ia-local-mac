"""Las «palabras» (tokens) del modelo con letras chinas, japonesas o coreanas, para castigárselas.

Qwen4 a veces mete una palabra en chino en medio de una respuesta en español (medido el 21-dic-2026:
3 de 10 respuestas con más de 35 mil tokens de conversación, por ejemplo «管线» en vez de «pipeline»).
La página se las castiga al motor en cada pedido (logit_bias, -5 por defecto: ver IA_SIN_CJK_CASTIGO en
config.sh). Prohibirlas del todo lo traba cuando le pides chino a propósito. Son unas 66 mil: no caben
en la orden del motor (--logit-bias va de una en una y la orden tiene un tope de 1 MB).

Se sacan de la propia tabla de tokens del modelo (en la cabecera de su primer archivo GGUF) y se guardan
en estado/ para no leerla cada vez. Funciona con Python 3.9 (el de la Mac) y sin nada instalado.

Uso suelto:  python3 lib/sin_cjk.py modelo.gguf     (dice cuántas y enseña unas cuantas)
"""
import json
import os
import struct
import sys

# Bytes que empiezan una letra entre U+3000 y U+DFFF en UTF-8 (0xE3..0xED): signos chinos (「」、。),
# hiragana y katakana, los ideogramas chinos y el coreano (hangul). Ninguna hace falta en español ni en código.
PRIMEROS = range(0xE3, 0xEE)
# Y los signos de ancho completo (U+FF00..U+FFBF: «，», «：», «（»), que van con el chino.
ANCHOS = (b"\xef\xbc", b"\xef\xbd", b"\xef\xbe")

TAM = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}   # tipos fijos del GGUF
NORMAL = 1                                                                      # tipo de token normal


def leer_tabla(ruta):
    """(tipo de tokenizador, lista de tokens en bytes, lista de tipos) de la cabecera de un GGUF."""
    with open(ruta, "rb") as f:
        def u32():
            return struct.unpack("<I", f.read(4))[0]

        def u64():
            return struct.unpack("<Q", f.read(8))[0]

        def cadena():
            return f.read(u64())

        def saltar(t):
            if t == 8:
                f.seek(u64(), 1)
            elif t == 9:
                st, n = u32(), u64()
                if st == 8:
                    for _ in range(n):
                        f.seek(u64(), 1)
                elif st in TAM:
                    f.seek(TAM[st] * n, 1)
                else:
                    raise ValueError("arreglo de tipo %d" % st)
            elif t in TAM:
                f.seek(TAM[t], 1)
            else:
                raise ValueError("tipo %d" % t)

        if f.read(4) != b"GGUF":
            raise ValueError("no es un GGUF")
        u32()                 # versión
        u64()                 # cuántas piezas
        tipo, tokens, tipos = None, None, None
        for _ in range(u64()):
            clave, t = cadena(), u32()
            if clave == b"tokenizer.ggml.model" and t == 8:
                tipo = cadena().decode()
            elif clave == b"tokenizer.ggml.tokens" and t == 9:
                st, n = u32(), u64()
                if st != 8:
                    raise ValueError("tokens de tipo %d" % st)
                tokens = [cadena() for _ in range(n)]
            elif clave == b"tokenizer.ggml.token_type" and t == 9:
                st, n = u32(), u64()
                if st != 5:
                    raise ValueError("tipos de tokens de tipo %d" % st)
                tipos = struct.unpack("<%di" % n, f.read(4 * n))
            else:
                saltar(t)
            if tipo is not None and tokens is not None and tipos is not None:
                break
    if tokens is None:
        raise ValueError("el modelo no trae su tabla de tokens")
    return tipo, tokens, tipos or [NORMAL] * len(tokens)


def a_bytes_gpt2():
    """La tabla del tokenizador «gpt2» (el de Qwen): cada byte se guarda como una letra visible."""
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs, n = bs[:], 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def es_cjk(crudo):
    return any(b in PRIMEROS for b in crudo) or any(a in crudo for a in ANCHOS)


def calcular(ruta):
    tipo, tokens, tipos = leer_tabla(ruta)
    if tipo != "gpt2":
        return []     # otro tokenizador: no se sabe leer; sin lista (nada cambia)
    tabla = a_bytes_gpt2()
    ids = []
    for i, t in enumerate(tokens):
        if tipos[i] != NORMAL:
            continue                     # los de control (<think>, <tool_call>…) no se tocan nunca
        try:
            crudo = bytes(tabla[c] for c in t.decode("utf-8"))
        except (KeyError, UnicodeDecodeError):
            continue
        if es_cjk(crudo):
            ids.append(i)
    return ids


def prohibidas(ruta_modelo, guardado):
    """La lista de ids, guardada en `guardado` (se recalcula si cambia el modelo)."""
    st = os.stat(ruta_modelo)
    huella = "%s|%d|%d" % (os.path.realpath(ruta_modelo), st.st_size, int(st.st_mtime))
    try:
        with open(guardado) as f:
            d = json.load(f)
        if d.get("huella") == huella and isinstance(d.get("ids"), list):
            return d["ids"]
    except (OSError, ValueError):
        pass
    ids = calcular(ruta_modelo)
    tmp = "%s.%d" % (guardado, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"huella": huella, "ids": ids}, f, separators=(",", ":"))
    os.replace(tmp, guardado)
    return ids


if __name__ == "__main__":
    tipo, tokens, tipos = leer_tabla(sys.argv[1])
    ids = calcular(sys.argv[1])
    tabla = a_bytes_gpt2()
    print("tokenizador %s, %d tokens, %d con letras chinas, japonesas o coreanas" % (tipo, len(tokens), len(ids)))
    vistos = [bytes(tabla[c] for c in tokens[i].decode()).decode("utf-8", "replace") for i in ids]
    print("unos cuantos:", " ".join(v for v in vistos if "\ufffd" not in v)[:300])
