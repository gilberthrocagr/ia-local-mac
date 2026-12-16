# Ajustes de la IA local para programar (Mac con Apple Silicon).
# Lo cargan las órdenes de bin/. Cada ajuste se puede cambiar para una sola vez poniéndolo
# delante de la orden, por ejemplo:  IA_REPOSO_SEGUNDOS=60 ia
# Lo medido está en pruebas/RESULTADOS.md (MacBook Pro M1 Max, GPU de 24 núcleos, 64 GB).
# Cuánto piensa cada orden (ia / ia-profundo) se ajusta en aider/ajustes.yml.

IA_RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"

IA_MOTOR="$IA_RAIZ/motor/actual/llama-server"      # llama.cpp oficial (b12292)
IA_MODELO="$IA_RAIZ/modelos/Qwen3.8-27B-Q8_0.gguf"  # 29,1 GB, trae las capas MTP
IA_HOST="127.0.0.1"                                 # solo este equipo
IA_PUERTO="${IA_PUERTO:-18080}"
IA_CONTEXTO="${IA_CONTEXTO:-131072}"                # tokens que puede tener a la vista

# El Aider que instala instalar.sh con uv (lleva la scipy que funciona en macOS 27). Otro Aider
# que haya en el PATH (brew, pipx) se cae en las carpetas con git, así que se usa siempre este.
IA_AIDER="${UV_TOOL_BIN_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}/aider"

IA_ESTADO="$IA_RAIZ/estado"                         # pid, sesiones abiertas y la clave
IA_LOGS="$IA_RAIZ/logs"
IA_CLAVE="$IA_ESTADO/clave"

# Velocidad (medido con el modelo fijado en la RAM, tokens por segundo al escribir código):
#   sin MTP 10,4 · MTP 3: 20-23 · MTP 4: 22-24 · MTP 5: 23,4 · MTP 6: 22,3
#   Leer un texto largo (12.000 tokens): 100-110 por segundo; lote 2048 no lo mejora.
IA_MTP="${IA_MTP:-si}"                  # adelanta palabras con las capas MTP del modelo
IA_MTP_N="${IA_MTP_N:-4}"               # cuántas adelanta
IA_UBATCH="${IA_UBATCH:-512}"           # tamaño de lote al leer textos largos
IA_CACHE_K="${IA_CACHE_K:-q8_0}"
IA_CACHE_V="${IA_CACHE_V:-q8_0}"

# Si nadie le pide nada en este tiempo, el motor suelta el modelo de la RAM y lo vuelve a
# cargar solo con el siguiente pedido.
IA_REPOSO_SEGUNDOS="${IA_REPOSO_SEGUNDOS:-900}"

# Memoria que necesita libre para ir bien (modelo + contexto), en GB. Medido: 33-35.
IA_RAM_NECESARIA="${IA_RAM_NECESARIA:-36}"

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
# Fotos: la IA mira las imágenes que le mandas (la parte de vista del modelo, 0,93 GB). Cada foto
# se reduce a lo sumo a IA_VISTA_TOKENS (medido: una foto de 1024×1024 con su pregunta, 18 s). "no" = sin vista.
IA_VISTA="${IA_VISTA:-si}"
IA_VISTA_MMPROJ="$IA_RAIZ/modelos/mmproj-Qwen3.8-27B-f16.gguf"  # f16: el M1 no hace bf16 de forma nativa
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
