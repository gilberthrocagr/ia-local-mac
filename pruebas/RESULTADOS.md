# Resultados de las pruebas

## Muse Glimmer 1.5 30B sin filtros (24 de diciembre de 2026)

La versión sin filtros de AtomicChat (Q6_K, 22,9 GB) con su ayudante DFlash2 (Q8_0, 2,96 GB) y su
vista (F16, 3,85 GB), en la misma MacBook Pro M1 Max. Desde este día es el único modelo instalado.

| Prueba | Muse | Qwen4 (21-dic) |
|---|---|---|
| Programación (`probar-codigo.sh`) | 5 de 5 a la primera en 17 min (81 + 187 + 265 + 128 + 372 s) | 5 de 5 en 10 min |
| Las órdenes (`probar_ordenes.py`) | 25 de 25 | 25 de 25 |
| Los chats (`probar_chats.py`, sin el modelo) | 88 de 88 | 87 de 87 |
| RAM prendida | 29,7-30,3 GB | 38-44 GB |
| Escribe código (tokens por segundo) | 18,8 con DFlash2 4 (sin él: 11,1) | 38-39 |
| Escribe texto en español | 15,2 con DFlash2 4 (sin él: 10,7) | 28-50 |
| Lee un texto largo (8.771 tokens) | 75 por segundo | 490 |

DFlash2, palabras adelantadas (escribir código / texto): 3: 14,1 / 12,6 · **4: 18,8 / 15,2** ·
5: 17,0 / 14,2 · 6: 17,1 / 14,2 · 8: 15,1 / 11,9 · 15 (lo de la ficha): 16,9 / 12,3. Leer no cambia
con o sin DFlash2 (75); con lote 2048, 66.

A mano, con el motor de verdad: contesta en español; sin filtros (explicó paso a paso cómo abrir una
cerradura de pines con ganzúa); pide órdenes con `tool_calls` bien formadas; ve fotos (reconoció el
ícono de la Calculadora); un trabajo por la página (como el iPhone) ejecutó `sw_vers` y `find` en la
Mac y contestó bien; por Tailscale la página da 200, sin clave 401, y el modelo sale como `muse`.

Como el iPhone (`pruebas/en-vivo.py`, por Tailscale con la clave corta): sin clave y con una clave
falsa, 401; chat en 20-23 s; foto en 43-68 s; un trabajo con `date` y `df` en 41-49 s; una imagen
de 1536×1024 en 4 min 17 s (Qwen4: unos 2 min), que se descarga por Tailscale.

Ojo: su plantilla da error con cualquier nivel de pensar que no sea `low`, `medium`, `high` o
`xhigh` (no hay `off`), y sin decirle nada piensa `xhigh`: el motor lleva `--reasoning-effort high`.

## Qwen4-35B-A3B (21 de diciembre de 2026)

MacBook Pro M1 Max (GPU de 24 núcleos, 64 GB), macOS 27. llama.cpp b13559, Qwen4-35B-A3B Q8_0
(ggml-org), Aider 0.86.2. Lo de más abajo (desde «Velocidad») es de Qwen3.8-27B, el anterior.

| Prueba | Qwen4 | Qwen3.8 |
|---|---|---|
| Programación ([probar-codigo.sh](probar-codigo.sh)) | **5 de 5 a la primera, 10 min** | 5 de 5, 22 min |
| t1 · t2 · t3 · t4 · t5 (`ia-profundo`) | 25 s · 2 min 5 s · 33 s · 37 s · 6 min 20 s | 1 min 37 s · 7 min 31 s · 3 min 41 s · 1 min 25 s · 8 min 19 s |
| Escribe código (tokens por segundo) | 38-39 (MTP 3) | 22-24 (MTP 4) |
| Lee un texto largo | 492 por segundo (lote 2048) | 100-110 |
| RAM con el modelo cargado | 41,8 GB | 33-35 GB |
| Carga (con el modelo en la caché de macOS) | 5 s solo · 14 s con el modo iPhone | 4 s |

**Velocidad** con [medir-velocidad.sh](medir-velocidad.sh) (líneas «qwen4» de [velocidad.jsonl](velocidad.jsonl)):

| Variante | Escribe | Lee |
|---|---|---|
| MTP 3, lote 512 | 39,0 | 455 |
| **MTP 3, lote 2048 (la elegida)** | **38,3** | **492** |
| MTP 4, lote 512 (la de Qwen3) | 35,2 | 450 |
| MTP 4, lote 1024 · 2048 | 36,2 · 35,2 | 491 · 492 |
| MTP 5 · MTP 6 | 33,2 · 28,7 | 455 · 455 |

Al MoE le conviene adelantar menos palabras: acierta unas 150 de cada 290 con MTP 3 y apenas
167 de 491 con MTP 6.

**Español** (6 preguntas: de código, de explicar, de redactar y de contar, con los cuatro niveles
de pensar): todo en español, también lo que piensa. Ni una palabra en inglés ni en chino.

**Sesión larga** (como un trabajo de la Mac: lee 9 archivos del proyecto uno tras otro y comenta cada
uno, hasta 59 mil tokens): ninguna palabra repetida ni frases en bucle (el fallo que tuvieron
otras versiones por encima de 40 mil). Pero en 3 de las 10 respuestas coló una palabra en chino
(«管线» por «pipeline»), siempre con más de 35 mil tokens. Arreglo: la página le castiga al motor
las 66.541 palabras del modelo con letras chinas, japonesas o coreanas ([lib/sin_cjk.py](../lib/sin_cjk.py)).
Repetida con el castigo: **0 de 10**. El castigo es de -5 y no total: prohibidas del todo, si se
le pide chino a propósito se traba dando vueltas; con -5 lo escribe (con -10 ya se traba).
Añadirlas a cada pedido tarda 13 ms y no cambia la velocidad (44-46 tokens por segundo con y sin).

**Fotos**: describió bien una imagen de prueba (un cuadrado rojo y un círculo azul) en 5,7 s.
**Crear imágenes**: dibujó un gato en 42 s (512×512) y luego lo describió bien. Con Qwen4 y el
dibujante a la vez quedaron 3 GB libres.

**Niveles de pensar**: los 8 pedidos que pueden llegar de la página o de Aider (apagado, bajo, alto,
extra alto, el «Medio» de la página, sin nivel, el de Aider y el `none` viejo) contestan bien.
Qwen4 no tiene «Medio»: la página manda un presupuesto de tokens en su lugar.

**iPhone por Tailscale**: el motor b13559 rechaza (403) un nombre de equipo que no sea el suyo,
para frenar el «DNS rebinding». La página le pasa lo que llega por `*.ts.net` como si viniera del
mismo equipo; lo demás sigue rechazado. Probado con la clave del iPhone: página, `/props`, chat,
herramientas y búsqueda de respuestas en curso.

**Cargar el modelo**: su tabla de 11,5 GB (`per_layer_token_embd`) se lee del disco a demanda.
`instalar.sh` la pone al final de la parte 2 con [lib/ple_al_final.py](../lib/ple_al_final.py) para
que no quede fija en la RAM. El lector de GGUF exige que la lista de la cabecera vaya en el mismo
orden que los datos: la primera versión solo movió los datos y el motor no cargaba.

MacBook Pro M1 Max (GPU de 24 núcleos, 64 GB), macOS 27.0.1, 11 de noviembre de 2026.
llama.cpp b12292, Qwen3.8-27B Q8_0 (bartowski), Aider 0.86.2.

## Velocidad

Medido con [medir-velocidad.sh](medir-velocidad.sh): cuatro veces 250 tokens de código, un
texto de 12.000 tokens leído de una vez y la misma lectura repetida (caché). Tokens por segundo
según el propio motor. Todas las líneas están en [velocidad.jsonl](velocidad.jsonl).

| Variante | Escribe | Lee | RAM |
|---|---|---|---|
| Sin MTP | 10,4 | 110 | 33 GB |
| MTP 3 | 20,1 · 22,9 | 82 · 92 | 33-35 GB |
| **MTP 4 (la elegida)** | **24,1 · 22,3** | **107 · 102** | **35 GB** |
| MTP 5 | 23,4 | 102 | 33 GB |
| MTP 6 | 22,3 | 102 | 34 GB |

- **MTP** = el modelo adelanta varias palabras con sus propias capas de predicción y luego las
  confirma. Duplica la velocidad al escribir sin cambiar lo que escribe. Acierta el 60-80 %.
- Un lote de 2048 al leer no mejora la lectura (92 frente a 102-110).
- La caché funciona: releer el mismo texto largo tarda 2-4 s en vez de 2 minutos.
- Carga del modelo: 4 s si macOS lo tiene en caché, unos 15 s si lo lee del disco.

### Lo que hubo que arreglar: las pausas

Las primeras medidas daban de 0,3 a 21 tokens por segundo con los mismos ajustes: el motor se
quedaba congelado entre 3 y 16 minutos. macOS le quitaba trozos del modelo de la RAM y los
volvía a leer del disco. Probado:

- Sin fijar en la RAM (lo normal, `mmap`): pausas de minutos.
- `--load-mode mlock` (copia el modelo a la RAM y lo fija): la carga llegó a 15 minutos y
  seguía habiendo pausas, porque por un momento hay dos copias de 29 GB.
- **`--load-mode mmap+mlock`** (fija el archivo sin copiarlo): ni una pausa en 7 variantes
  (28 tandas de escritura y 14 lecturas largas). Es el que usa `ia`. El registro de memoria
  (`logs/memoria-*.log`) confirma unos 35 GB fijados mientras está prendida.

## Las órdenes: 24 de 24

[probar_ordenes.py](probar_ordenes.py) abre `ia` en una terminal de verdad (un pty) y comprueba
que se prende, se comparte y, sobre todo, que se apaga y suelta la RAM salga como salga.
El registro de cada tanda está en [RESULTADOS-ordenes.txt](RESULTADOS-ordenes.txt).

- Apagada no ocupa nada; prendida, 32,8-33,6 GB.
- Se apaga al salir con `/exit`, con dos Ctrl+C seguidos, cerrando la ventana (también con
  zsh de por medio, como en la Terminal), cerrándola mientras responde y pulsando Ctrl+C
  mientras carga.
- Un solo Ctrl+C corta la respuesta, no apaga nada y la siguiente pregunta se contesta bien.
- Dos ventanas, o `ia` e `ia-profundo` a la vez, usan un solo motor; se apaga al cerrar la última.
- Si `ia` muere con `kill -9`, el vigía apaga el motor (6 s en la prueba, con el vigía cada 3 s;
  con el ajuste normal, menos de 45 s).
- `ia-apagar` la apaga aunque haya un Aider abierto, y ese Aider sale luego sin errores.
- Puerto ocupado por otro programa, o modelo a medio bajar: se niega con un mensaje claro.
- Seguridad: sin clave o con una falsa, 401; sin página de chat; sin `/slots`; solo escucha en
  `127.0.0.1`; una web de fuera no puede llamarlo (CORS).
- Reposo: tras el tiempo sin uso baja de 33,5 GB a 0,8 GB, y vuelve a cargar solo con el
  siguiente pedido (también si el pedido viene de una segunda ventana).
- Carpeta con espacios y acentos, y un proyecto con su propio `.env` con otra clave: funcionan.
- En un proyecto con git, con un pedido suelto (`--message`) y en una sesión normal con el mapa
  del proyecto: arregla el archivo, no hace commits, no toca el `.gitignore` y sus archivos
  `.aider*` no aparecen en `git status`.

### Fallos encontrados y arreglados por estas pruebas

- **Aider se caía en cualquier carpeta con git**: la scipy 1.15.3 que pide Aider 0.86.2 no
  carga en macOS 27 (`dlopen` de `_spropack`). `instalar.sh` pone scipy 1.16.3
  ([aider/versiones.txt](../aider/versiones.txt)) y comprueba que carga. Se probaron uno por
  uno los 366 binarios del entorno de Aider: todos cargan.
- Un `ia` muerto que su padre aún no ha recogido (zombi) contaba como sesión abierta y el vigía
  no apagaba el motor. Ahora cuenta como muerto.
- Varios fallos de la Terminal simulada de las pruebas (no de `ia`): cerrar el pty mientras otro
  hilo lo lee deja el `close()` trabado en macOS; el segundo Ctrl+C llegaba justo a los 2 s (Aider
  solo sale si es antes); esperar una palabra que ya estaba en lo escrito por la prueba; y
  escribir `/exit` mientras Aider esperaba un sí o un no a «Run shell command?».

## Programación: 5 de 5 a la primera

[probar-codigo.sh](probar-codigo.sh) le da a la IA cinco tareas ([tareas/](tareas/)), cada una en
una copia nueva con git, con un solo pedido (`--message`) y sin ayuda. Luego pasan los tests.
El registro de cada tanda está en [RESULTADOS-codigo.txt](RESULTADOS-codigo.txt).

| Tarea | Orden | Tests | Tiempo | Escribió |
|---|---|---|---|---|
| t1 · error de borde en una paginación | `ia` | 3/7 → 7/7 | 1 min 37 s | 1.100 tokens |
| t2 · tarifa con 7 reglas y redondeo exacto | `ia` | 0/28 → 28/28 | 7 min 31 s | 5.600 tokens |
| t3 · cupones repartidos en 3 archivos | `ia` | 0/1 → 10/10 | 3 min 41 s | 2.700 tokens |
| t4 · JavaScript (node --test) | `ia` | 1/4 → 4/4 | 1 min 25 s | 700 tokens |
| t5 · asignar repartidores (montículo, 100.000 pedidos en < 1,5 s) | `ia-profundo` | 0/7 → 7/7 | 8 min 19 s | 6.400 tokens |

En las cinco: ningún commit, el `.gitignore` y los tests sin tocar, y nada de `.aider*` en
`git status`. El tiempo incluye cargar el modelo y lo que piensa antes de escribir; pensando
escribe a unos 14-20 tokens por segundo (algo menos que con código, porque el MTP acierta menos).

### La primera tanda: 4 de 5, y por qué

En la primera tanda los tests no se le daban. t2 quedó en 27/28: calculó con `float` y
3,50 × 1,15 da 4,0249999…, que redondea a 4,02 en vez de 4,03 (es justo la trampa que busca el
test). Al darle la salida del test encontró el arreglo correcto (todo con `Decimal`), pero no se
aplicó, por una costumbre de Aider: si el modelo nombra un archivo que no está en el chat (aquí
el de tests) y se contesta «sí» a «Add file to the chat?», **Aider descarta el cambio** de esa
respuesta y le pide que lo repita, y el modelo se lió. Pasó en las cinco tareas; en cuatro lo
repitió bien.

Con los tests dados solo para leer (`--read`) Aider no pregunta nada, el modelo los tiene en
cuenta y las cinco salen a la primera. Por eso el README lo recomienda, y también contestar N
a esa pregunta cuando el archivo no hace falta.

## Revisión del 23-nov-2026: cuatro arreglos

Probados con un motor de mentira (responde como llama-server, sin cargar el modelo) y un proxy
que apunta toda salida a internet, comparando la versión de antes con la de ahora:

| Arreglo | Antes | Ahora |
|---|---|---|
| `ia` no sale a internet (`LITELLM_LOCAL_MODEL_COST_MAP=True`) | 1 salida a `raw.githubusercontent.com` | ninguna |
| `ia` usa siempre el Aider de `instalar.sh`, aunque haya otro en el PATH | usaba el otro y fallaba | el bueno, contesta |
| `ia-estado` da la clave a curl por su entrada, no en la orden | la clave se vio 21 veces en `ps` | 0 veces, 5 de 5 bien |
| `instalar.sh` baja el modelo de una versión fija del repositorio, no de `main` | cambiaría si el autor lo resube | misma huella y tamaño |

También: `ia-profundo` (esfuerzo `xhigh`), un `.env` del proyecto con otra clave y otra dirección
(no la pisa) y `instalar.sh` en modo reparar (no bajó nada y dejó todo como estaba).
