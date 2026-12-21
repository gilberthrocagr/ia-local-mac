# Ajustes de la IA local para programar (Mac con Apple Silicon).
# Lo cargan las órdenes de bin/. Cada ajuste se puede cambiar para una sola vez poniéndolo
# delante de la orden, por ejemplo:  IA_REPOSO_SEGUNDOS=60 ia
# Lo medido está en pruebas/RESULTADOS.md (MacBook Pro M1 Max, GPU de 24 núcleos, 64 GB).
# Cuánto piensa cada orden (ia / ia-profundo) se ajusta en aider/ajustes-<modelo>.yml.

IA_RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

# ---------- Qué modelo usa (lo cambia «ia-modelo qwen3|qwen4»; queda en estado/modelo; si no, Qwen4) ----------
# Los dos no caben juntos en la RAM: nunca se prenden a la vez (ia-modelo apaga uno antes de prender
# el otro). La página del iPhone, los chats, los trabajos, las fotos y las imágenes son los mismos.
IA_MODELO_ELEGIDO="${IA_MODELO_ELEGIDO:-$(cat "$IA_RAIZ/estado/modelo" 2>/dev/null)}"
case "$IA_MODELO_ELEGIDO" in
  qwen3)   # el anterior (Qwen3.8-27B): solo si se instala a propósito
    IA_MOTOR="$IA_RAIZ/motor/llama-b12292/llama-server"   # llama.cpp oficial (b12292)
    IA_MODELO="$IA_RAIZ/modelos/Qwen3.8-27B-Q8_0.gguf"  # 29,1 GB, trae las capas MTP
    IA_MODELO_ARCHIVOS="$IA_MODELO"
    IA_ALIAS="qwen3.8"
    IA_MTP_MODELO=""                                    # sus capas MTP vienen dentro del modelo
    IA_MODELO_VISTA="$IA_RAIZ/modelos/mmproj-Qwen3.8-27B-f16.gguf"  # f16: el M1 no hace bf16 de forma nativa
    IA_AIDER_NOMBRE="qwen3.8"
    IA_RAM_DEL_MODELO=36
    IA_MTP_N_DEL_MODELO=4       # medido: ver «Velocidad» más abajo
    IA_UBATCH_DEL_MODELO=512
    IA_CONTEXTO_DEL_MODELO=131072
    ;;
  *)   # Qwen4: el de siempre desde el 21-dic-2026
    IA_MODELO_ELEGIDO="qwen4"
    # Qwen4-35B-A3B Q8_0 de ggml-org (MoE: 3B activos por palabra; ~4 veces más rápido que el 27B).
    # Tres partes (49 GB en disco), pero su tabla de 11,5 GB (per_layer_token_embd) se lee del disco
    # a demanda: en la RAM ocupa ~38 GB. instalar.sh la pone al final de la parte 2: si no, al fijar el
    # modelo en la RAM (mmap+mlock) quedaría fija también (ver lib/ple_al_final.py).
    IA_MOTOR="$IA_RAIZ/motor/llama-b13559/llama-server"   # llama.cpp oficial (b13559): Qwen4 pide ≥ b13077
    IA_MODELO="$IA_RAIZ/modelos/qwen4/Qwen4-35B-A3B-Q8_0-00001-of-00003.gguf"   # el motor busca las otras dos
    IA_MODELO_ARCHIVOS="$IA_MODELO ${IA_MODELO%-00001-of-00003.gguf}-00002-of-00003.gguf ${IA_MODELO%-00001-of-00003.gguf}-00003-of-00003.gguf"
    IA_ALIAS="qwen4"
    IA_MTP_MODELO="$IA_RAIZ/modelos/qwen4/mtp-Qwen4-35B-A3B-Q8_0.gguf"   # sus capas MTP vienen aparte
    IA_MODELO_VISTA="$IA_RAIZ/modelos/qwen4/mmproj-Qwen4-35B-A3B-Q8_0.gguf"
    IA_AIDER_NOMBRE="qwen4"
    IA_RAM_DEL_MODELO=44
    IA_MTP_N_DEL_MODELO=3       # medido el 21-dic: ver «Velocidad» más abajo
    IA_UBATCH_DEL_MODELO=2048
    # Lo que lee de una vez. El modelo aguanta 1.048.576, pero eso son unos 12 GB más de RAM: no cabe.
    # 262.144 = unos 1,7 GB más que 131.072 (calculado: 10 de sus 40 capas guardan cada token).
    IA_CONTEXTO_DEL_MODELO=262144
    ;;
esac
# Los ajustes de Aider de cada modelo (cada uno acepta niveles de pensar distintos).
IA_AIDER_AJUSTES="$IA_RAIZ/aider/ajustes-$IA_MODELO_ELEGIDO.yml"
[ -f "$IA_AIDER_AJUSTES" ] || IA_AIDER_AJUSTES="$IA_RAIZ/aider/ajustes-qwen3.yml"
# La página de chat del iPhone: una copia fija de la que traía el motor b12292, con la que se probaron
# todos los arreglos de lib/ia-chats.js. Así es la misma con cualquier motor. Vacío = la del motor.
IA_PAGINA_FIJA="${IA_PAGINA_FIJA-$IA_RAIZ/pagina/b12292}"

IA_HOST="127.0.0.1"                                 # solo este equipo
IA_PUERTO="${IA_PUERTO:-18080}"
IA_CONTEXTO="${IA_CONTEXTO:-$IA_CONTEXTO_DEL_MODELO}"   # tokens que puede tener a la vista

# El Aider que instala instalar.sh con uv (lleva la scipy que funciona en macOS 27). Otro Aider
# que haya en el PATH (brew, pipx) se cae en las carpetas con git, así que se usa siempre este.
IA_AIDER="${UV_TOOL_BIN_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}/aider"

IA_ESTADO="$IA_RAIZ/estado"                         # pid, sesiones abiertas y la clave
IA_LOGS="$IA_RAIZ/logs"
IA_CLAVE="$IA_ESTADO/clave"

# Velocidad (medido con el modelo fijado en la RAM, tokens por segundo al escribir código):
#   Qwen3.8: sin MTP 10,4 · MTP 3: 20-23 · MTP 4: 22-24 · MTP 5: 23,4 · MTP 6: 22,3
#            leer un texto largo (12.000 tokens): 100-110 por segundo; lote 2048 no lo mejora.
#   Qwen4:   MTP 3: 38-39 · MTP 4: 35-36 · MTP 5: 33,2 · MTP 6: 28,7
#            leer: lote 512: 450-455 por segundo · lote 1024 o 2048: 491-492 (la misma RAM).
IA_MTP="${IA_MTP:-si}"                  # adelanta palabras con las capas MTP del modelo
IA_MTP_N="${IA_MTP_N:-$IA_MTP_N_DEL_MODELO}"      # cuántas adelanta
IA_UBATCH="${IA_UBATCH:-$IA_UBATCH_DEL_MODELO}"   # tamaño de lote al leer textos largos
IA_CACHE_K="${IA_CACHE_K:-q8_0}"
IA_CACHE_V="${IA_CACHE_V:-q8_0}"

# Qwen4 a veces cuela una palabra en chino en una respuesta larga en español (3 de 10 con más de 35 mil
# tokens de conversación). «si»: la página le castiga al motor las ~66 mil palabras con letras chinas,
# japonesas o coreanas en cada respuesta del iPhone y de los trabajos (ver lib/sin_cjk.py).
# Castigo -5: ya no se cuela y, si le pides chino, lo escribe; con -10 o más (o -inf) se traba al pedírselo.
IA_SIN_CJK="${IA_SIN_CJK:-si}"
IA_SIN_CJK_CASTIGO="${IA_SIN_CJK_CASTIGO:--5}"

# Si nadie le pide nada en este tiempo, el motor suelta el modelo de la RAM y lo vuelve a
# cargar solo con el siguiente pedido.
IA_REPOSO_SEGUNDOS="${IA_REPOSO_SEGUNDOS:-900}"

# Memoria que necesita libre para ir bien (modelo + contexto), en GB. Medido con Qwen3: 33-35.
IA_RAM_NECESARIA="${IA_RAM_NECESARIA:-$IA_RAM_DEL_MODELO}"

# ---------- Desde el iPhone (ia-iphone) ----------
# La página de chat que trae el motor. El motor sigue escuchando solo en este equipo (IA_HOST);
# al iPhone le llega por Tailscale («tailscale serve»), nunca por internet abierto. Para hablar
# pide la clave. Sin proxy: no llama a otros sitios.
IA_PAGINA="${IA_PAGINA:-si}"
# Herramientas que la página puede usar en esta Mac. "all" = TODAS: leer, buscar, escribir,
# editar y ejecutar comandos (también borrar), con los permisos de tu usuario. Ve y toca todo lo
# que ve tu usuario (también claves y .env): quien tenga la clave y esté en tu red de Tailscale,
# también. La página pregunta antes de usar cada una, salvo que elijas «Always allow».
# Solo leer: "read_file,file_glob_search,grep_search,get_info". Vacío ("") = solo chat.
IA_HERRAMIENTAS="${IA_HERRAMIENTAS-all}"
# Los chats de la página se guardan en esta Mac (estado/chats/) y salen en todos tus equipos: los
# abres en el iPhone, en la Mac o en otra computadora y están todos (lib/pagina.py + lib/ia-chats.js).
# "no" = cada navegador guarda los suyos y Tailscale va directo al motor.
IA_CHATS="${IA_CHATS:-si}"
IA_PUERTO_PAGINA="${IA_PUERTO_PAGINA:-18081}"     # la página con los chats (solo este equipo)
# Nombre del servicio de macOS (launchd) que la deja lista al encender la Mac.
IA_IPHONE_SERVICIO="${IA_IPHONE_SERVICIO:-local.ia-local-mac.iphone}"
# Mientras el modo iPhone esté activo y la Mac esté enchufada, que no se duerma sola (si se
# duerme, el iPhone no la encuentra). Con batería se duerme como siempre.
IA_IPHONE_DESPIERTA="${IA_IPHONE_DESPIERTA:-si}"
# Con el modo iPhone el modelo se queda en la RAM 2 h sin uso (no 15 min): al volver al chat no
# tiene que leer otra vez toda la conversación (con chats largos eso tarda minutos).
IA_IPHONE_REPOSO_SEGUNDOS="${IA_IPHONE_REPOSO_SEGUNDOS:-7200}"
# Cuando la IA usa herramientas, el trabajo lo hace esta Mac (lib/trabajos.py) y sigue aunque
# cierres la página. "no" = lo dirige la página, como antes (se para al cerrar Safari).
IA_TRABAJOS="${IA_TRABAJOS:-si}"
# Si le escribes mientras la Mac trabaja en ese chat, termina primero y después atiende tu mensaje.
# "no" = tu mensaje para lo que estaba haciendo, como antes.
IA_TRABAJO_ESPERA="${IA_TRABAJO_ESPERA:-si}"
# Cuántos pasos seguidos puede hacer un trabajo. 0 = sin tope: sigue hasta terminar (lo paras con ■).
# Un número = se para al llegar ahí y le escribes «sigue» (hasta el 21-dic-2026 eran 100).
IA_TRABAJO_PASOS="${IA_TRABAJO_PASOS:-0}"
# Fotos: la IA mira las imágenes que le mandas (la parte de vista del modelo, 0,93 GB). Cada foto
# se reduce a lo sumo a IA_VISTA_TOKENS (medido: una foto de 1024×1024 con su pregunta, 18 s). "no" = sin vista.
IA_VISTA="${IA_VISTA:-si}"
IA_VISTA_MMPROJ="$IA_MODELO_VISTA"                  # la de cada modelo (arriba)
IA_VISTA_TOKENS="${IA_VISTA_TOKENS:-2048}"
# Y al menos 1024 por imagen: lo pide el motor para los modelos Qwen-VL (si no, ve peor las fotos chicas).
IA_VISTA_TOKENS_MIN="${IA_VISTA_TOKENS_MIN:-1024}"
# Crear imágenes: la orden «generar_imagen» (lib/imagenes.py), con stable-diffusion.cpp y FLUX 3 Image
# Klein (licencia FLUX Kommunity: personal, y comercial gratis por debajo de 5 M$ al año). El programa
# se abre solo para cada imagen (~11 GB mientras dibuja) y tarda unos 2 min. "no" = sin imágenes.
IA_IMAGENES="${IA_IMAGENES:-si}"
IA_IMAGENES_SD="$IA_RAIZ/motor/sd-master-c48ce01/sd-cli"
IA_IMAGENES_MODELO="$IA_RAIZ/modelos/imagenes/flux3-image-klein-Q8_0.gguf"
IA_IMAGENES_TEXTO="$IA_RAIZ/modelos/imagenes/Qwen3VL-4B-Instruct-Q8_0.gguf"
IA_IMAGENES_VAE="$IA_RAIZ/modelos/imagenes/flux2-vae.safetensors"
