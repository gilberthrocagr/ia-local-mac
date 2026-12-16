#!/bin/bash
# instalar.sh  Monta la IA local para programar en una Mac con Apple Silicon.
# Sirve para instalar desde cero y para reparar: lo que ya está bien no lo vuelve a bajar.
#
#   1. Motor: llama.cpp oficial para macOS arm64 (con su huella comprobada)
#   2. Modelo: Qwen3.8-27B Q8_0 de bartowski (29,1 GB, con su huella comprobada)
#   3. Aider 0.86.2 con uv
#   4. La clave del motor y las órdenes ia, ia-profundo, ia-apagar, ia-estado, ia-iphone en ~/.local/bin

set -e
RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
source "$RAIZ/config.sh"
source "$RAIZ/lib/comun.sh"

MOTOR_VERSION="b12292"
MOTOR_SHA256="94b860a529a64aecfe20c4b9ccb9ca6fb4cf9126b019f3380ee02d7951ca11ef"
MOTOR_URL="https://github.com/ggml-org/llama.cpp/releases/download/$MOTOR_VERSION/llama-$MOTOR_VERSION-bin-macos-arm64.tar.gz"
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
  TMP="$RAIZ/motor/llama-$MOTOR_VERSION.tar.gz"
  curl -L --fail -s -S -o "$TMP" "$MOTOR_URL"
  echo "$MOTOR_SHA256  $TMP" | shasum -a 256 -c -
  tar -xzf "$TMP" -C "$RAIZ/motor"
  rm -f "$TMP"
fi
ln -sfn "llama-$MOTOR_VERSION" "$RAIZ/motor/actual"
"$IA_MOTOR" --version 2>&1 | head -1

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
if [ "$IA_VISTA" = "si" ]; then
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
for o in ia ia-profundo ia-apagar ia-estado ia-iphone; do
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
