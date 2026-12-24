#!/bin/bash
# instalar.sh  Monta la IA local para programar en una Mac con Apple Silicon.
# Sirve para instalar desde cero y para reparar: lo que ya está bien no lo vuelve a bajar.
#
#   1. Motor: llama.cpp oficial para macOS arm64 (con su huella comprobada)
#   2. Modelo, con su huella comprobada: el que diga ia-modelo (estado/modelo); si no, Muse:
#        ./instalar.sh                           Muse Glimmer 1.5 30B sin filtros, Q6_K de AtomicChat
#                                                (22,9 GB + su ayudante DFlash2 3 GB + su vista 3,9 GB)
#        IA_MODELO_ELEGIDO=qwen4 ./instalar.sh   Qwen4-35B-A3B Q8_0 de ggml-org (3 partes, 49 GB + 2,6 GB)
#        IA_MODELO_ELEGIDO=qwen3 ./instalar.sh   el anterior, Qwen3.8-27B Q8_0 de bartowski (29,1 GB)
#   3. Vista (fotos) y crear imágenes
#   4. Aider 0.86.2 con uv
#   5. La clave del motor y las órdenes ia, ia-profundo, ia-apagar, ia-estado, ia-iphone, ia-modelo en ~/.local/bin

set -e
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$RAIZ/config.sh"
source "$RAIZ/lib/comun.sh"

if [ "$IA_MODELO_ELEGIDO" = "qwen4" ] || [ "$IA_MODELO_ELEGIDO" = "muse" ]; then
  MOTOR_VERSION="b13559"        # Qwen4 pide ≥ b13077; b13559 ya trae Muse y DFlash2
  MOTOR_SHA256="59fdff6b7407771bbeb3cfe7122fcb908193905ff8b2046467a87391c9f19d44"
else
  MOTOR_VERSION="b12292"
  MOTOR_SHA256="94b860a529a64aecfe20c4b9ccb9ca6fb4cf9126b019f3380ee02d7951ca11ef"
fi
MOTOR_URL="https://github.com/ggml-org/llama.cpp/releases/download/$MOTOR_VERSION/llama-$MOTOR_VERSION-bin-macos-arm64.tar.gz"
# Qwen4: de ggml-org, fijado a la versión del repositorio que se probó. Huella, bytes y nombre.
QWEN4_COMMIT="3491e7cd686ae33d406931faf76db98fc6cb9c06"
QWEN4_ARCHIVOS="b03df4acf9c15005f646f0fe5800e08f6612d8e91542037c5efec740752afe97 10948032 Qwen4-35B-A3B-Q8_0-00001-of-00003.gguf
1711040e2f336c3772a028c25efd184327278ee07461ae4f2e913da883f15a8d 6373625248 Qwen4-35B-A3B-Q8_0-00003-of-00003.gguf
a9a7a9f782a7865bf7df063814d0c7914d4c726979c397f9bcad7bd8a79cc491 614194208 mmproj-Qwen4-35B-A3B-Q8_0.gguf
26cf4dec3de9cbca3ed3f5a72278b091f86ab90320d4eaffc2b1557b744f7eb2 2006806176 mtp-Qwen4-35B-A3B-Q8_0.gguf
3c4409015f3c39342f41797094ba5d0789c4001c8cf5ad0162292f9737146ff7 42619392576 Qwen4-35B-A3B-Q8_0-00002-of-00003.gguf"
# Muse: de AtomicChat (la versión sin filtros), fijado a la versión del repositorio que se probó.
MUSE_REPO="AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF"
MUSE_COMMIT="e7a89419e5ef0e888720dd2eca9c7e76fdbfb9a2"
MUSE_ARCHIVOS="b261158ba7a3944c723da189adaa5f0f92fefe71310b4e7ae4bdd96c02331235 2959526912 dflash-Muse-Glimmer-1.5-30B-Q8_0.gguf
c59b3318db3e93dda9c60a651b4fcbff81451540946b5ee46ea1dfe1a8d146c7 3849174048 mmproj-Muse-Glimmer-1.5-30B-Uncensored-F16.gguf
090ef24490baf0a13ce916e9e9f0144fe0bd451981b9f0e3cb3a27e76b498ef4 22867239904 Muse-Glimmer-1.5-30B-Uncensored-Q6_K.gguf"
# Fijado a la versión del repositorio que se probó (no a "main"): si el autor vuelve a subir el
# archivo, se sigue bajando este y su huella cuadra.
MODELO_COMMIT="87410e7b9a5c21e6ca70c0c9cc5237de909fe621"
MODELO_URL="https://huggingface.co/bartowski/Qwen3.8-27B-GGUF/resolve/$MODELO_COMMIT/Qwen3.8-27B-Q8_0.gguf"
MODELO_SHA256="a830e736efa71ce29589ff20b8713333a427e0d46ab774723be23800ad54362d"
MODELO_BYTES=29116388960
AIDER_VERSION="0.86.2"

paso() { printf '\n== %s\n' "$*"; }

[ "$(uname -s)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ] || { echo "Esto es para Mac con Apple Silicon."; exit 1; }
ia_preparar_carpetas
mkdir -p "$RAIZ/motor" "$RAIZ/modelos" "$HOME/.local/bin"

paso "1/5 Motor llama.cpp $MOTOR_VERSION"
if [ -x "$RAIZ/motor/llama-$MOTOR_VERSION/llama-server" ]; then
  echo "Ya está."
else
  TMP="$(mktemp -d "$RAIZ/motor/.bajando-XXXXXX")"
  curl -L --fail -s -S -o "$TMP/motor.tar.gz" "$MOTOR_URL"
  echo "$MOTOR_SHA256  $TMP/motor.tar.gz" | shasum -a 256 -c -
  mkdir "$TMP/x" && tar -xzf "$TMP/motor.tar.gz" -C "$TMP/x"
  D="$(dirname "$(find "$TMP/x" -name llama-server -type f | head -1)")"
  mv "$D" "$RAIZ/motor/llama-$MOTOR_VERSION"
  rm -rf "$TMP"
fi
ln -sfn "llama-$MOTOR_VERSION" "$RAIZ/motor/actual"
"$IA_MOTOR" --version 2>&1 | head -1

if [ "$IA_MODELO_ELEGIDO" = "muse" ]; then
paso "2/5 Modelo Muse Glimmer 1.5 30B sin filtros (Q6_K, 22,9 GB) con su DFlash2 y su vista (6,8 GB)"
mkdir -p "$(dirname "$IA_MODELO")"
echo "$MUSE_ARCHIVOS" | while read -r SHA BYTES NOMBRE; do
  F="$(dirname "$IA_MODELO")/$NOMBRE"
  echo "$SHA $BYTES" > "$F.sha256-esperado"
  if [ -f "$F.verificado" ] && [ "$(stat -f %z "$F" 2>/dev/null)" = "$BYTES" ]; then
    echo "  ya está: $NOMBRE"; continue
  fi
  rm -f "$F.verificado"
  [ "$(stat -f %z "$F" 2>/dev/null || echo 0)" -gt "$BYTES" ] && mv -f "$F" "$F.corrupto"
  until [ "$(stat -f %z "$F" 2>/dev/null || echo 0)" = "$BYTES" ]; do
    echo "  bajando $NOMBRE (si se corta, vuelve a ejecutar instalar.sh y sigue donde iba)..."
    curl -L --fail -C - --retry 5 --retry-delay 10 -# -o "$F" \
      "https://huggingface.co/$MUSE_REPO/resolve/$MUSE_COMMIT/$NOMBRE" || sleep 10
  done
  echo "  comprobando la huella de $NOMBRE..."
  if ! echo "$SHA  $F" | shasum -a 256 -c - >/dev/null; then
    mv -f "$F" "$F.corrupto"
    echo "$NOMBRE bajó dañado (lo dejé como $F.corrupto). Vuelve a ejecutar instalar.sh"
    exit 1
  fi
  date '+%Y-%m-%d %H:%M' > "$F.verificado"
done
elif [ "$IA_MODELO_ELEGIDO" = "qwen4" ]; then
paso "2/5 Modelo Qwen4-35B-A3B Q8_0 (3 partes, 49 GB) con su MTP y su vista (2,6 GB)"
mkdir -p "$(dirname "$IA_MODELO")"
echo "$QWEN4_ARCHIVOS" | while read -r SHA BYTES NOMBRE; do
  F="$(dirname "$IA_MODELO")/$NOMBRE"
  echo "$SHA $BYTES" > "$F.sha256-esperado"
  if [ -f "$F.ple-al-final" ]; then
    # Ya se le movió la tabla grande al final (abajo): su huella es otra, la comprobó ese paso.
    echo "  ya está: $NOMBRE (con la tabla al final)"
    stat -f %z "$F" | awk -v s="$SHA" '{print s, $1}' > "$F.sha256-esperado"
    continue
  fi
  if [ -f "$F.verificado" ] && [ "$(stat -f %z "$F" 2>/dev/null)" = "$BYTES" ]; then
    echo "  ya está: $NOMBRE"; continue
  fi
  rm -f "$F.verificado"
  [ "$(stat -f %z "$F" 2>/dev/null || echo 0)" -gt "$BYTES" ] && mv -f "$F" "$F.corrupto"
  until [ "$(stat -f %z "$F" 2>/dev/null || echo 0)" = "$BYTES" ]; do
    echo "  bajando $NOMBRE (si se corta, vuelve a ejecutar instalar.sh y sigue donde iba)..."
    curl -L --fail -C - --retry 5 --retry-delay 10 -# -o "$F" \
      "https://huggingface.co/ggml-org/Qwen4-35B-A3B-GGUF/resolve/$QWEN4_COMMIT/$NOMBRE" || sleep 10
  done
  echo "  comprobando la huella de $NOMBRE..."
  if ! echo "$SHA  $F" | shasum -a 256 -c - >/dev/null; then
    mv -f "$F" "$F.corrupto"
    echo "$NOMBRE bajó dañado (lo dejé como $F.corrupto). Vuelve a ejecutar instalar.sh"
    exit 1
  fi
  date '+%Y-%m-%d %H:%M' > "$F.verificado"
done
# Su tabla grande (11,5 GB, se lee del disco a demanda) al final de la parte 2: si no, al fijar el
# modelo en la RAM quedaría fija también (49 GB en vez de 38). Mismo modelo; se comprueba trozo por trozo.
# Si ya está hecho no hace nada (lo comprueba como el motor); si no, necesita 43 GB libres un rato (~2 min).
P2="${IA_MODELO%-00001-of-00003.gguf}-00002-of-00003.gguf"
echo "  su tabla grande, al final de la parte 2..."
/usr/bin/python3 -I "$RAIZ/lib/ple_al_final.py" "$P2"
stat -f %z "$P2" | awk -v s="$(awk '{print $1}' "$P2.sha256-esperado")" '{print s, $1}' > "$P2.sha256-esperado"
else
paso "2/5 Modelo Qwen3.8-27B Q8_0 (29,1 GB)"
echo "$MODELO_SHA256 $MODELO_BYTES" > "$IA_MODELO.sha256-esperado"
MARCA="$IA_MODELO.verificado"
if [ -f "$MARCA" ] && [ "$(stat -f %z "$IA_MODELO" 2>/dev/null)" = "$MODELO_BYTES" ]; then
  echo "Ya está (huella comprobada el $(cat "$MARCA"))."
else
  rm -f "$MARCA"
  if [ "$(stat -f %z "$IA_MODELO" 2>/dev/null || echo 0)" -gt "$MODELO_BYTES" ]; then
    mv -f "$IA_MODELO" "$IA_MODELO.corrupto"   # más grande de la cuenta: no se puede seguir
  fi
  until [ "$(stat -f %z "$IA_MODELO" 2>/dev/null || echo 0)" = "$MODELO_BYTES" ]; do
    echo "Bajando (si se corta, vuelve a ejecutar instalar.sh y sigue donde iba)..."
    curl -L --fail -C - --retry 5 --retry-delay 10 -# -o "$IA_MODELO" "$MODELO_URL" || sleep 10
  done
  echo "Comprobando la huella (1-2 min)..."
  if ! echo "$MODELO_SHA256  $IA_MODELO" | shasum -a 256 -c -; then
    mv -f "$IA_MODELO" "$IA_MODELO.corrupto"
    echo "El modelo bajó dañado (lo dejé como $IA_MODELO.corrupto). Vuelve a ejecutar instalar.sh"
    exit 1
  fi
  date '+%Y-%m-%d %H:%M' > "$MARCA"
fi
fi

paso "3/5 Vista (fotos) y crear imágenes (12 GB)"
# Cada archivo con su huella: si ya está bien no se baja otra vez; si se corta, sigue donde iba.
bajar_comprobado() {
  local url=$1 dest=$2 sha=$3
  if [ -f "$dest" ] && [ "$(shasum -a 256 "$dest" | cut -d' ' -f1)" = "$sha" ]; then
    echo "  ya está: ${dest##*/}"; return 0
  fi
  mkdir -p "$(dirname "$dest")"
  echo "  bajando ${dest##*/}..."
  curl -L --fail -C - --retry 5 --retry-delay 10 -# -o "$dest.parte" "$url" || return 1
  if [ "$(shasum -a 256 "$dest.parte" | cut -d' ' -f1)" = "$sha" ]; then
    mv -f "$dest.parte" "$dest"
  else
    mv -f "$dest.parte" "$dest.corrupto"; echo "  ${dest##*/} bajó dañado: vuelve a ejecutar instalar.sh"; return 1
  fi
}
if [ "$IA_VISTA" = "si" ] && [ "$IA_MODELO_ELEGIDO" = "qwen3" ]; then   # la de Muse y la de Qwen4 vienen en el paso 2
  bajar_comprobado "https://huggingface.co/bartowski/Qwen3.8-27B-GGUF/resolve/$MODELO_COMMIT/mmproj-Qwen3.8-27B-f16.gguf" \
    "$IA_VISTA_MMPROJ" cb0a71fe9b84af2552fc6260acf8e9773a29d115c683aba01c72a7ac537b212b || exit 1
fi
if [ "$IA_IMAGENES" = "si" ]; then
  # stable-diffusion.cpp (el programa) y FLUX 3 Image Klein: licencia FLUX Kommunity (uso personal,
  # y comercial gratis por debajo de 5 millones de dólares al año).
  SD_ZIP="$RAIZ/motor/sd-master-c48ce01-bin-Darwin-macOS-26.7.3-arm64.zip"
  if [ ! -x "$IA_IMAGENES_SD" ]; then
    bajar_comprobado "https://github.com/leejet/stable-diffusion.cpp/releases/download/master-1248-c48ce01/${SD_ZIP##*/}" \
      "$SD_ZIP" 433e0b33288585e8db454cf8800b99713cc50ce34ced434c72a74e81e8070e55 || exit 1
    mkdir -p "$(dirname "$IA_IMAGENES_SD")" && unzip -q -o "$SD_ZIP" -d "$(dirname "$IA_IMAGENES_SD")" && rm -f "$SD_ZIP"
  fi
  bajar_comprobado "https://huggingface.co/leejet/flux-3-image-klein-GGUF/resolve/57dfa91df2284f4985a4107c399d05d12e0f9b63/flux3-image-klein-Q8_0.gguf" \
    "$IA_IMAGENES_MODELO" 8b71ffd749bcacbd50cc0acca4f2d31a044c94412743e1e780db99bf13f89752 || exit 1
  bajar_comprobado "https://huggingface.co/Qwen/Qwen3-VL-4B-Instruct-GGUF/resolve/1cd86afb9a95c410a6038ab3b40d8b578c892266/Qwen3VL-4B-Instruct-Q8_0.gguf" \
    "$IA_IMAGENES_TEXTO" 054721f478bc5fa6beffb7f38eae575d45298f88cbb8d2f83ef675a727863eb1 || exit 1
  bajar_comprobado "https://huggingface.co/Comfy-Org/Flux-2-Klein-4B/resolve/5b3abca5c0dc1ecd4eaf3340868d09063fc1c965/split_files/vae/flux2-vae.safetensors" \
    "$IA_IMAGENES_VAE" 868fe7b343cc8f3a19dbcfcafbc3d5f888802be3f89bd81b65b3621a066ce8f3 || exit 1
fi

paso "4/5 Aider $AIDER_VERSION"
# aider/versiones.txt cambia lo que no funciona en macOS 27 (scipy). La prueba de que está
# bien: que Aider sea esa versión y que su scipy cargue (sin ella se cae en carpetas con git).
AIDER_PY="${UV_TOOL_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/uv/tools}/aider-chat/bin/python"
if [ -x "$IA_AIDER" ] && "$IA_AIDER" --version 2>/dev/null | /usr/bin/grep -qF "$AIDER_VERSION" \
   && "$AIDER_PY" -c "import scipy.sparse.linalg" >/dev/null 2>&1; then
  echo "Ya está."
else
  command -v uv >/dev/null 2>&1 || { echo "Falta uv: instálalo con  brew install uv  y repite."; exit 1; }
  uv tool install --force --python 3.12 --overrides "$RAIZ/aider/versiones.txt" "aider-chat==$AIDER_VERSION"
  "$AIDER_PY" -c "import scipy.sparse.linalg" || { echo "Aider quedó instalado pero su scipy no carga."; exit 1; }
fi

paso "5/5 Clave y órdenes"
if [ ! -s "$IA_CLAVE" ]; then
  ( umask 077; openssl rand -hex 24 > "$IA_CLAVE" )
  echo "Clave nueva en $IA_CLAVE"
fi
for o in ia ia-profundo ia-apagar ia-estado ia-iphone ia-modelo; do
  ln -sfn "$RAIZ/bin/$o" "$HOME/.local/bin/$o"
  echo "  $HOME/.local/bin/$o"
done
case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) echo "Ojo: ~/.local/bin no está en tu PATH. Añade esta línea a ~/.zprofile:"
     echo '  export PATH="$HOME/.local/bin:$PATH"' ;;
esac

echo
echo "Listo. Abre la Terminal en tu proyecto y escribe: ia   (o ia-profundo para pensar a fondo)"
