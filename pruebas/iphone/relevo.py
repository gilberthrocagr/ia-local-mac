"""Relevo TCP: python3 relevo.py 18096 18098. Con la señal USR1 (kill -USR1 <pid>) corta todas las
conexiones abiertas, como hace el iPhone de verdad con las de Safari cuando está en segundo plano
(el simulador no las corta)."""
import signal, socket, sys, threading, time
DE, A = int(sys.argv[1]), int(sys.argv[2])
abiertas, cand = set(), threading.Lock()
def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def bomba(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d: break
            b.sendall(d)
    except OSError:
        pass
    finally:
        for s in (a, b):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            s.close()
        with cand: abiertas.discard(a); abiertas.discard(b)
def cortar(*_):
    with cand: lista = list(abiertas)
    for s in lista:
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass
    log("CORTÉ %d conexiones" % (len(lista) // 2))
signal.signal(signal.SIGUSR1, cortar)
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", DE)); srv.listen(64)
while True:
    try: c, _ = srv.accept()
    except InterruptedError: continue
    d = socket.create_connection(("127.0.0.1", A))
    with cand: abiertas.update((c, d))
    threading.Thread(target=bomba, args=(c, d), daemon=True).start()
    threading.Thread(target=bomba, args=(d, c), daemon=True).start()
