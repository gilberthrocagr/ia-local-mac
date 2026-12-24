# IA local para programar — macOS

Una IA que escribe y arregla código **en tu Mac, sin internet y sin pagar nada**. Nada de
imágenes ni vídeo. Se usa desde la Terminal con [Aider](https://aider.chat) y, si quieres,
desde el iPhone con su página de chat ([Desde el iPhone](#desde-el-iphone)).

> Para Mac con **Apple Silicon** (M1 o posterior) y 64 GB de RAM. ¿Tienes un PC con **Windows**
> y una GPU **NVIDIA**? La versión hermana está en
> [ia-local-all-in-one](https://github.com/gilberthrocagr/ia-local-all-in-one).

- **Modelo (desde el 24-dic-2026):** [Muse Glimmer 1.5 30B](https://huggingface.co/meta-models/Muse-Glimmer-1.5-30B)
  (Meta, diciembre de 2026, licencia Apache 2.0) en su versión **sin filtros** de
  [AtomicChat](https://huggingface.co/AtomicChat/Muse-Glimmer-1.5-30B-Uncensored-GGUF), Q6_K
  (22,9 GB, más su ayudante DFlash2 de 3 GB y su vista de 3,9 GB; 30 GB en la RAM). Según las
  pruebas de Meta resuelve más tareas sola que Qwen4 (Terminal-Bench 34,9 contra 21,2) y gasta unas
  3 veces menos palabras en cada una. Todo el modelo trabaja en cada palabra, así que escribe más
  lento que Qwen4: de 15 a 19 tokens por segundo (Qwen4: 28 a 50) y lee unos 75 (Qwen4: 490). **Sin filtros** quiere decir que casi nunca se niega: tampoco a
  un comando peligroso en tu Mac, así que revisa lo que te pide ejecutar.
- Antes: [Qwen4-35B-A3B](https://huggingface.co/Qwen/Qwen4-35B-A3B) (21 al 24-dic) y Qwen3.8-27B.
  Se borraron el 24-dic para liberar disco (78 GB); `IA_MODELO_ELEGIDO=qwen4 ./instalar.sh` vuelve a bajar Qwen4.
- **Motor:** [llama.cpp](https://github.com/ggml-org/llama.cpp) oficial para Mac (b13559), en la GPU.
- **Programa:** Aider 0.86.2, en la Terminal.
- Probado en una MacBook Pro M1 Max (GPU de 24 núcleos, 64 GB) con macOS 27: con Muse, 5 de 5 tareas de
  programación a la primera en 17 minutos (con Qwen4, 10; con Qwen3.8, 22). Con Qwen4: sus respuestas largas en español sin
  repetir palabras (hasta 59 mil tokens de conversación) y las pruebas de las órdenes y de los chats.
  Todo en [pruebas/RESULTADOS.md](pruebas/RESULTADOS.md).

## Cómo se usa

```bash
cd ~/la/carpeta/de/tu/proyecto
ia
```

Se carga el modelo (unos segundos) y se abre Aider. Le escribes en español lo que quieres y
cambia tus archivos. Para salir: `/exit`.

| Orden | Para qué |
|---|---|
| `ia` | El día a día: piensa lo justo y responde. |
| `ia-profundo` | Problemas difíciles: piensa a fondo antes de responder. Puede tardar varios minutos. |
| `ia-estado` | Dice si está prendida, cuánta RAM ocupa y cuántas ventanas la usan. |
| `ia-apagar` | La apaga a la fuerza si algo se quedó trabado. |
| `ia-iphone` | Para usarla desde el iPhone: `activar`, `aqui`, `desactivar`, `clave`. Ver abajo. |
| `ia-modelo` | Cambia de modelo: `ia-modelo muse`, `ia-modelo qwen4` o `ia-modelo qwen3` (si lo instalaste). Espera a que no esté trabajando. |

Lo que pongas después de `ia` va a Aider. Por ejemplo `ia tarifa.py` abre Aider con ese
archivo ya añadido. Dentro de Aider: `/add archivo` añade uno, `/run pytest` ejecuta algo y
le enseña el resultado, `/undo` deshace el último cambio y `/help` lo explica todo.

Dos consejos que salen de las pruebas:

- **Dale los tests para leer:** `ia tarifa.py --read test_tarifa.py` (o, dentro,
  `/read-only test_tarifa.py`). Así los tiene en cuenta y no los puede cambiar.
- Si después de proponer un cambio pregunta **«Add file to the chat?»** por un archivo que no
  hace falta (casi siempre el de tests), contesta **N**. Si contestas que sí, Aider descarta el
  cambio que acababa de proponer y se lo vuelve a pedir; a veces el modelo se lía y no lo repite.
- A veces propone ejecutar algo (**«Run shell command?»**, por ejemplo `pytest`). **Y** lo
  ejecuta y le enseña el resultado para que siga arreglando; **N** no ejecuta nada. Hasta que
  contestes no acepta otra cosa, ni `/exit`.

## Desde el iPhone

Chateas con ella desde el iPhone, **directo con tu Mac**: la conversación no pasa por ninguna
empresa de IA ni queda abierta a internet. El camino es [Tailscale](https://tailscale.com), una
red privada y cifrada entre tus aparatos.

1. **Tailscale con la misma cuenta en los dos:** en la Mac (icono arriba → iniciar sesión) y en
   el iPhone (app Tailscale del App Store).
2. **En la Mac, una vez:** `ia-iphone activar`. Deja la IA lista ahora y cada vez que inicies
   sesión en la Mac, y la publica solo en tu red de Tailscale (`tailscale serve`, no `funnel`).
   La primera vez Tailscale pide activar Serve: abre el enlace que sale, deja marcado solo
   «HTTPS certificates» (Funnel abriría a internet) y la orden sigue sola.
3. **En el iPhone:** abre en Safari la dirección que da `ia-iphone` (algo como
   `https://tu-mac.tu-red.ts.net`). La primera vez sale «Server Connection Error»: es normal,
   toca **Enter API Key** y escribe la clave, que ves con `ia-iphone clave`
   (doce letras y números en tres grupos; no es la larga de Aider). Con «Compartir → Añadir a
   pantalla de inicio» queda como una app.

Cómo se porta:

- **La Mac tiene que estar prendida y despierta.** Mientras el modo iPhone esté activo y la Mac
  enchufada, no se duerme sola (la pantalla sí se apaga). Con batería o con la tapa cerrada se
  duerme como siempre. Se cambia con `IA_IPHONE_DESPIERTA` en `config.sh`.
- **La RAM:** al activarla (y al iniciar sesión) carga el modelo; a las 2 horas sin mensajes
  lo suelta (el motor queda en menos de 1 GB) y con tu siguiente mensaje lo recarga en unos
  segundos (medido con Qwen4: 14), pero tiene que leer otra vez la conversación (lee unos 490 tokens
  por segundo: un chat de 40 mil, algo más de un minuto).
  Que la página esté abierta no la mantiene cargada. Se cambia con `IA_IPHONE_REPOSO_SEGUNDOS`.
- **Comparte el motor con `ia`:** si abres Aider, usa el mismo modelo. Si los dos le piden algo
  a la vez, uno espera al otro.
- Si el motor se cae, el guardián (`lib/iphone.sh`) lo vuelve a prender; si se cae seguido,
  espera cada vez más (hasta 30 min). Lo que pasa queda en `logs/iphone.log`.
- Si tu carpeta `~/Library/LaunchAgents` es de root (algún instalador la deja así), funciona
  igual pero no vuelve sola tras reiniciar la Mac: `ia-iphone activar` te dice cómo arreglarlo.
- `ia-apagar` también la para hasta el próximo inicio de sesión (o `ia-iphone activar`).
  `ia-iphone desactivar` la quita del todo.
- **Puede hacer todo en tu Mac:** si le pides «mira la carpeta X» o «arregla este archivo», usa
  las herramientas del motor (`IA_HERRAMIENTAS="all"` en `config.sh`): leer, buscar, escribir,
  editar y ejecutar comandos (también borrar), con los permisos de tu usuario. Antes de usar
  cada una, la página pregunta: «Allow once», «Deny» o, en la flechita, «Always allow all tools
  from Server Tools» (ya no vuelve a preguntar en ese navegador). Parte de tu carpeta personal.
  Para dejarla solo leyendo: `IA_HERRAMIENTAS="read_file,file_glob_search,grep_search,get_info"`.
- **Documentos, Escritorio y Descargas** los protege macOS. Prendida con `ia-iphone activar`
  (launchd) no entra: macOS pide permiso con un aviso en la pantalla de la Mac. Con
  `ia-iphone aqui` desde la Terminal entra donde la Terminal tenga permiso. Dura hasta reiniciar
  la Mac o hasta `ia-apagar`.
- **Seguridad:** el motor sigue escuchando solo en `127.0.0.1`; al iPhone le llega por
  Tailscale. La página se abre sin clave, pero hablar con el modelo la pide. Ojo: con la clave,
  cualquier aparato de tu red de Tailscale puede hacer en la Mac lo que puede tu usuario (leer
  claves y `.env`, borrar, ejecutar). Cuida la clave. Para dejarla solo como chat:
  `IA_HERRAMIENTAS=""` en `config.sh` y `ia-iphone activar`.
- Piensa antes de responder: en la página se elige cuánto (o nada, para respuestas rápidas).

### Tus chats, en todos tus equipos

Los chats se guardan en la Mac: abres la misma dirección en el iPhone, en la Mac o en otra
computadora con Tailscale y salen todos, y sigues donde te quedaste. Lo que escribes en uno
aparece en los otros en unos segundos (si tienes abierto ese chat, se actualiza solo).

- Cómo: Tailscale manda a `lib/pagina.py` (puerto `IA_PUERTO_PAGINA`, 18081), que va delante del
  motor. Sirve la página del motor con `lib/ia-chats.js` agregado, guarda los chats en
  `estado/chats/chats.sqlite` (pide la misma clave) y pasa todo lo demás al motor tal cual.
  Cada navegador sigue teniendo su copia: sin conexión con la Mac, ves lo que ya tenía.
- La primera vez que abres la página en un equipo que ya la usaba, se recarga sola una vez y
  sube los chats que tenía.
- Lo borrado se borra en todos los equipos, pero se queda en la base de la Mac (se puede
  recuperar). Cada día se guarda una copia en `estado/chats/copias/` (las últimas 7).
- Si escribes en el mismo chat desde dos equipos a la vez, gana lo último que se guardó.
- Si sales de Safari mientras te contesta, el iPhone congela la página; la IA sigue en la Mac y, al
  volver, la página trae lo que le faltó (lo reintenta hasta 8 veces si la red aún no está lista).
  Si una orden de la IA llegó a medias, la página de la Mac la arregla para que el chat no se trabe.
- Sin herramientas (si las apagas en la página), cerrar la página corta esa respuesta.

### Trabaja sola en la Mac

Cuando la IA usa herramientas (leer, buscar, editar, ejecutar), el trabajo lo hace la Mac, no la
página: le das una tarea, cierras el iPhone y la Mac sigue hasta terminar. Al volver ves en el
mismo chat todo lo que hizo y le das la siguiente orden.

- La respuesta sale como un solo mensaje: lo que la IA escribe y cada orden con un trozo de su
  resultado (▶ Ejecuta, 📄 Lee, ✏️ Edita…). Lo que piensa va en «Reasoning».
- No pregunta antes de cada orden («Allow»): hace todo sola, también borrar o cambiar archivos.
- El botón de parar de la página también para el trabajo en la Mac.
- No tiene tope de pasos: sigue hasta terminar, aunque haga cientos de órdenes, y solo se para
  con ese botón. Para ponerle uno: `IA_TRABAJO_PASOS=100` en `config.sh` y `ia-iphone activar`
  (al llegar ahí se para y le escribes «sigue»).
- Si le escribes mientras trabaja, no se corta: termina primero y después atiende tu mensaje.
  Si la página está mirando el trabajo, tu mensaje queda en gris y se manda solo al terminar; si
  no, la respuesta empieza con «⏳ Termino lo anterior y sigo con esto». Para que tu mensaje pare
  lo anterior, como antes: `IA_TRABAJO_ESPERA=no` en `config.sh` y `ia-iphone activar`.
- En el siguiente mensaje, la IA ve lo que hizo con sus órdenes y resultados completos. Si el
  chat es largo, solo los trabajos más recientes van completos: el chat que recibe ocupa a lo sumo
  la mitad de lo que le cabe, y los trabajos viejos van como los ves tú (cada orden con un trozo
  de su resultado). Si un trabajo muy largo se acerca al límite, se recortan sus resultados más
  viejos para que pueda seguir.
- Lo ves en vivo: al volver a Safari, la página se vuelve a conectar sola en unos segundos.
  Además, la Mac guarda en el chat lo que lleva cada 3 s: si abres la página después, o desde
  otro equipo, ves hasta donde llegó, y al terminar, la respuesta entera.
- Mientras trabaja, la Mac no se duerme sola (también con batería). Con la tapa cerrada, sí:
  déjala abierta.
- Cómo: `lib/trabajos.py`, lo arranca `lib/pagina.py`. Para que lo dirija la página, como antes:
  `IA_TRABAJOS=no` en `config.sh` y `ia-iphone activar`.
- Para que cada navegador guarde solo lo suyo, como antes: `IA_CHATS=no` en `config.sh` y
  `ia-iphone activar`. Lo que pasa queda en `logs/pagina.log`.

### Fotos e imágenes

- **Mira tus fotos.** En el chat, toca **+** y elige una foto o captura: la IA la mira con la parte
  de vista del modelo (0,6 GB). Medido en un M1 Max con Qwen4: describir una foto, unos 6 s. Cada foto se reduce a lo sumo a 2048 tokens (`IA_VISTA_TOKENS`); sin ese
  tope, una foto del iPhone de 12 MP serían unos 12 mil (~2 min).
- **Crea imágenes.** Pídele «dibújame…», «hazme una imagen de…»: la IA usa la orden
  `generar_imagen` y la imagen sale en la respuesta (🎨 Crea una imagen). La hace esta Mac, sin
  internet, con [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp) y
  FLUX 3 Image Klein. Medido en un M1 Max: unos 2 min 30 s por imagen de 1024×1024 y unos
  4 min en vertical para fondo de pantalla (1024×1536). Si le pasas una foto y le pides «algo
  parecido», la describe y dibuja una nueva (no retoca la tuya). Escribe bien
  textos en español dentro de la imagen («¡Hola, señora!», con ¡ y ñ).
- Las imágenes quedan en `estado/imagenes/` con un nombre imposible de adivinar. La página las da
  sin clave (una imagen no puede mandarla), pero solo llega quien entra por tu Tailscale.
- Lo que pides dibujar no se guarda en el registro (`logs/imagenes.log`), solo cuánto tardó.
- Mientras dibuja usa unos 11 GB más de RAM, y al terminar los suelta. Con Qwen4 prendido quedan
  unos 3 GB libres (medido): si la Mac va justa, las otras apps se vuelven lentas esos minutos.
- Licencia de FLUX 3 Image Klein (FLUX Kommunity): uso personal, y comercial gratis si tu empresa
  factura menos de 5 millones de dólares al año.
- Para quitarlas: `IA_VISTA=no` o `IA_IMAGENES=no` en `config.sh` y `ia-iphone activar`.

## La RAM

- **Abierta ocupa unos 30 GB** de los 64 (queda fijada en la RAM para que no se congele). Cerrada, **nada**.
- Lee de una vez hasta **262 mil tokens** (`IA_CONTEXTO` en `config.sh`). El modelo aguanta un
  millón, pero serían unos 5,5 GB más de RAM y leerlo entero tardaría horas. Por respuesta no hay tope: ni en lo que escribe ni
  en lo que piensa.
- Se apaga sola al salir de Aider de cualquier forma: `/exit`, Ctrl+C dos veces seguidas, o cerrando la
  ventana de la Terminal. Si tienes dos ventanas con `ia`, las dos usan el mismo modelo (no
  ocupa el doble) y se apaga al cerrar la última.
- Si la dejas abierta **15 minutos sin pedirle nada**, suelta la RAM sola y vuelve a cargar el
  modelo (unos segundos) con tu siguiente pedido.
- Si algo falla y se queda prendida, un vigía la apaga en menos de un minuto. Y siempre está
  `ia-apagar`.
- Para verlo con tus ojos: Monitor de Actividad → Memoria.

## Lo que no hace

- **No guarda nada en git por su cuenta.** Tú decides qué se queda (`git diff`, `git commit`).
- No toca el `.gitignore` de tus proyectos. Sus archivos (`.aider*`) los esconde de git en
  `.git/info/exclude`, que es local y no se sube.
- No se conecta a internet: el motor solo escucha en `127.0.0.1`, con clave. Su página de chat
  solo sale de la Mac si activas el modo iPhone, y entonces solo por tu red de Tailscale.

## Avisos

- **Va más lenta que una IA en la nube:** con Muse escribe de 15 a 19 tokens por segundo (un token
  es un trozo de palabra) y lee unos 75 por segundo: un chat de 30 mil tokens que tenga que leer
  de nuevo tarda unos 7 minutos (lo normal es que lo recuerde y solo lea lo nuevo). Antes de
  responder piensa. En las pruebas, un arreglo pequeño tardó 81 s, uno con muchas reglas 3 minutos
  y el problema más difícil con `ia-profundo` unos 6. Cuando termina, la Mac te avisa.
- **Palabras en chino** (solo con Qwen4; con Muse va apagado): Qwen4 a veces colaba una palabra en chino en una respuesta larga en español
  (3 de 10 con más de 35 mil tokens de conversación). La página le castiga las letras chinas,
  japonesas y coreanas (`IA_SIN_CJK` en `config.sh`): ya no se cuelan (0 de 10), y si le pides
  chino a propósito lo escribe. En Aider (la Terminal) no va: ahí cargaría 2 s más lento.
- **Revisa lo que hace.** Estos modelos a veces dicen que comprobaron algo que no comprobaron.
  Pídele que ejecute los tests (`/run pytest`) y míralos tú.
- Las cifras de calidad del modelo son del fabricante, no independientes.

## Instalar desde cero (otra Mac con Apple Silicon y 64 GB)

```bash
git clone https://github.com/gilberthrocagr/ia-local-mac.git ~/proyectos/ia-local-mac
~/proyectos/ia-local-mac/instalar.sh
```

Baja el motor y el modelo (~30 GB), la vista y lo de crear imágenes (~12 GB) comprobando sus huellas, instala Aider con
[uv](https://docs.astral.sh/uv/) (`brew install uv` si no lo tienes) y deja las órdenes en
`~/.local/bin`. Si la descarga se corta, vuelve a ejecutarlo y sigue donde iba.

## Ajustes

Están en [config.sh](config.sh), con lo medido al lado. Cualquiera se puede cambiar para una
sola vez poniéndolo delante de la orden, por ejemplo `IA_REPOSO_SEGUNDOS=60 ia`. Los de Aider
(cuánto piensa cada orden, el muestreo de la ficha oficial) están en [aider/ajustes-muse.yml](aider/ajustes-muse.yml) (Muse), [aider/ajustes-qwen4.yml](aider/ajustes-qwen4.yml) (Qwen4) y [aider/ajustes-qwen3.yml](aider/ajustes-qwen3.yml) (Qwen3).

## Pruebas

```bash
python3 pruebas/probar_ordenes.py   # las órdenes: prender, compartir, apagar, seguridad...
python3 pruebas/probar_chats.py    # los chats, fotos e imágenes en la Mac (sin el modelo)
pruebas/probar-codigo.sh            # 5 tareas de programación con sus tests
pruebas/medir-velocidad.sh          # velocidad con distintos ajustes
python3 pruebas/en-vivo.py          # como el iPhone, por Tailscale: seguridad, chat, foto y trabajo
```

## Licencias

Este repositorio: MIT. Lo que instala tiene la suya: llama.cpp (MIT), Muse Glimmer 1.5 30B (Apache 2.0),
Aider (Apache 2.0), stable-diffusion.cpp (MIT), FLUX 3 Image Klein (FLUX Kommunity License),
Qwen3-VL-4B (Apache 2.0) y el VAE de FLUX.2 (Apache 2.0).
