# Probar la página en el iPhone simulado

Sirve para ver, en el Safari del simulador de iPhone (Xcode), lo que pasa cuando sales de Safari a
mitad de un trabajo. No usa la IA de verdad ni tus chats: una IA de mentira y una carpeta de
chats nueva. El motor de verdad (18080) sí debe estar prendido, porque de él sale la página.

```
motor_falso.py (18097)  ←  lib/pagina.py de prueba (18098)  ←  relevo.py (18096)  ←  Safari del simulador
```

## Prender

```bash
cd ~/proyectos/ia-local-mac/pruebas/iphone
E=$(mktemp -d)
printf 'clave-prueba-e2e-1\nClave-prueba-e2e-1\n' > "$E/claves-motor"   # el simulador pone mayúscula a veces
python3 motor_falso.py 18097 > "$E/motor.log" 2>&1 &
IA_ESTADO="$E" IA_PUERTO=18097 IA_PUERTO_PAGINA=18098 python3 ../../lib/pagina.py > "$E/pagina.log" 2>&1 &
python3 relevo.py 18096 18098 > "$E/relevo.log" 2>&1 &
echo "$E"
```

## Probar

1. Pasa la clave al simulador: `printf clave-prueba-e2e-1 | xcrun simctl pbcopy booted`.
2. En Safari, abre `http://127.0.0.1:18096/`, toca «Enter API Key» y pégala (toca el campo dos veces
   para que salga «Pegar»). Escribirla a mano suele salir mal.
3. Copia y pega un mensaje que diga «trabajo largo de prueba»: son 12 órdenes, unos 65 s.
4. Sal de Safari (botón de inicio) y corta las conexiones: `pkill -USR1 -f relevo.py`.
5. Vuelve a Safari. En `$E/pagina.log` debe salir «la página mira el trabajo» y en la pantalla
   el trabajo sigue en vivo hasta «Listo», sin repetir nada.
6. Repite saliendo hasta que termine: al volver debe estar la respuesta entera.

## Apagar

```bash
pkill -f motor_falso.py; pkill -f relevo.py; lsof -ti tcp:18098 -sTCP:LISTEN | xargs kill
```

Las pruebas automáticas (sin simulador) son `pruebas/probar_chats.py`.
