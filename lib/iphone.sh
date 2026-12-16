#!/bin/bash
# Guardián del modo iPhone. Lo abre macOS (launchd) al iniciar la sesión, o «ia-iphone prender».
#
# Deja el motor prendido, con su página de chat, para que el iPhone lo encuentre por Tailscale.
# Cuenta como una sesión más de ia, así el vigía no apaga el motor mientras él viva. Si nadie le
# pide nada en IA_REPOSO_SEGUNDOS, el motor suelta el modelo de la RAM (queda en ~1 GB) y lo
# vuelve a cargar solo con el siguiente mensaje. Si el motor se cae, lo vuelve a prender.
#
# Termina con 0 (y launchd no lo vuelve a abrir hasta el próximo inicio de sesión) cuando
# ia-apagar borra su sesión o cuando le llega TERM (ia-iphone apagar). Al terminar, si no queda
# ninguna ventana con ia abierta, apaga el motor y suelta la RAM.
# Escrito para el bash 3.2 que trae macOS.

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
source "$RAIZ/config.sh"
source "$RAIZ/lib/comun.sh"

INTERVALO="${IA_IPHONE_INTERVALO:-15}"
IA_REPOSO_SEGUNDOS="$IA_IPHONE_REPOSO_SEGUNDOS"   # el motor que prende este guardián suelta la RAM más tarde
MI_MARCA="$$|$(ia_arranque_de $$)"
DESPIERTA_PID=""

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') guardián $$: $*"; }

ia_preparar_carpetas
if ! ia_comprobar_instalacion; then
  # Con 0, launchd no lo reintenta cada minuto: hasta arreglarlo no tiene sentido.
  log "falta algo de la instalación (arriba): no prendo nada"
  exit 0
fi
ia_clave_iphone_crear || log "no pude crear la clave del iPhone ($IA_CLAVE_IPHONE)"

# Si el motor se cae al poco de prenderlo (poca RAM, por ejemplo), no se reintenta en bucle:
# la espera se dobla cada vez (15 s, 30 s, 1 min… hasta 30 min).
PRENDIDO_EN=0
FALLOS=0
PROXIMO=0
AVISO_PAGINA=""

terminar() {
  local codigo="$1"
  trap - EXIT
  trap '' HUP INT TERM
  [ -n "$DESPIERTA_PID" ] && kill "$DESPIERTA_PID" 2>/dev/null
  ia_pagina_parar
  if ia_candado_tomar; then
    ia_sesion_quitar
    [ "$(cat "$IA_PID_IPHONE" 2>/dev/null)" = "$MI_MARCA" ] && rm -f "$IA_PID_IPHONE"
    if [ "$(ia_sesiones_contar)" -eq 0 ]; then
      ia_servidor_parar
      [ -z "$(ia_motores_vivos)" ] && rm -f "$IA_PID_VIGIA"
      log "no queda ninguna ia abierta: motor apagado, RAM libre"
    else
      log "quedan ventanas con ia: el motor sigue prendido para ellas"
    fi
    ia_candado_soltar
  else
    ia_sesion_quitar
    [ "$(cat "$IA_PID_IPHONE" 2>/dev/null)" = "$MI_MARCA" ] && rm -f "$IA_PID_IPHONE"
  fi
  log "termina ($codigo)"
  exit "$codigo"
}

# Registrarse. Uno solo a la vez: si ya hay otro guardián vivo, este sobra.
ia_candado_tomar || exit 1
OTRO="$(ia_iphone_pid)"
if [ -n "$OTRO" ] && [ "$OTRO" != "$$" ]; then
  ia_candado_soltar
  log "ya hay otro guardián (pid $OTRO): este sobra"
  exit 0
fi
echo "$MI_MARCA" > "$IA_PID_IPHONE"
ia_sesion_registrar
ia_candado_soltar
trap 'terminar 0' HUP INT TERM
trap 'terminar 1' EXIT

log "prendido (el modelo se suelta de la RAM a los $IA_REPOSO_SEGUNDOS s sin uso)"
if [ "$IA_IPHONE_DESPIERTA" = "si" ] && [ -x /usr/bin/caffeinate ]; then
  # -s: con la Mac enchufada no se duerme sola mientras viva este guardián (-w). Con batería
  # se duerme como siempre. La pantalla se apaga igual.
  /usr/bin/caffeinate -s -w $$ &
  DESPIERTA_PID=$!
fi

while :; do
  if ia_candado_tomar; then
    # ia-apagar borra todas las sesiones: entonces el modo iPhone se apaga con ella.
    # Se mira con el candado tomado, para no volver a prender lo que ia-apagar acaba de apagar.
    if [ ! -e "$IA_SESIONES/$$" ]; then
      ia_candado_soltar
      log "ia-apagar apagó la IA: el modo iPhone se apaga con ella"
      terminar 0
    fi
    AHORA=$(date +%s)
    if ia_servidor_vivo && ! ia_motor_al_dia "$(ia_pid_servidor)" && [ "$(ia_sesiones_de_aider)" -eq 0 ]; then
      # Un motor prendido con otros ajustes (sin página, sin la clave corta, otras herramientas) y que
      # ninguna ventana de Aider usa: se cambia por uno al día.
      log "el motor $(ia_pid_servidor) no está al día (página, claves o herramientas): lo cambio"
      ia_servidor_parar
      PRENDIDO_EN=0
    fi
    if ia_servidor_vivo; then
      ia_vigia_vivo || ia_vigia_lanzar "$(ia_pid_servidor)"
    elif [ "$AHORA" -ge "$PROXIMO" ]; then
      if [ "$PRENDIDO_EN" -gt 0 ]; then
        if [ $((AHORA - PRENDIDO_EN)) -lt 600 ]; then FALLOS=$((FALLOS + 1)); else FALLOS=0; fi
        log "el motor se cerró (fallos seguidos: $FALLOS). Últimas líneas del motor:"
        tail -5 "$IA_LOGS/servidor.log" 2>/dev/null
      fi
      ia_servidor_parar        # por si quedó un pid viejo
      ia_parar_huerfanos       # y motores sueltos de un fallo anterior
      OCUPA="$(ia_puerto_ocupado_por)"
      if [ -n "$OCUPA" ]; then
        log "el puerto $IA_PUERTO lo usa otro programa (pid $OCUPA): lo vuelvo a intentar en $INTERVALO s"
        PRENDIDO_EN=0
      elif [ "$FALLOS" -gt 0 ] && [ "$PROXIMO" -le "$AHORA" ] && [ "$PRENDIDO_EN" -gt 0 ]; then
        ESPERA=$((15 * (1 << (FALLOS > 7 ? 7 : FALLOS))))
        [ "$ESPERA" -gt 1800 ] && ESPERA=1800
        PROXIMO=$((AHORA + ESPERA))
        PRENDIDO_EN=0
        log "espero $ESPERA s antes de volver a prenderlo"
      else
        LIBRE="$(ia_ram_libre_gb)"
        ia_servidor_arrancar
        PRENDIDO_EN=$AHORA
        log "motor prendido (pid $(ia_pid_servidor)); había unos ${LIBRE:-?} GB de RAM libres"
      fi
    fi
    ia_candado_soltar
  fi
  # La página con los chats guardados en la Mac (lib/pagina.py): si se cae, se vuelve a prender.
  if [ "$IA_CHATS" = "si" ] && [ -z "$(ia_pagina_pid)" ]; then
    OCUPA="$(ia_pagina_ocupado_por)"
    if [ -n "$OCUPA" ]; then
      [ "$AVISO_PAGINA" = "$OCUPA" ] || log "el puerto $IA_PUERTO_PAGINA de la página lo usa otro programa (pid $OCUPA)"
      AVISO_PAGINA="$OCUPA"
    else
      ia_pagina_arrancar
      AVISO_PAGINA=""
      log "página con los chats prendida (pid $(ia_pagina_pid)); chats en $IA_ESTADO/chats/"
    fi
  fi
  sleep "$INTERVALO" &
  wait $!
done
