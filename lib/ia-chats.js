// Guarda en tu Mac los chats de esta página y trae los de tus otros equipos (iPhone, Mac u otra
// computadora): abres la página en cualquiera y están todos, y sigues donde te quedaste.
// Lo agrega lib/pagina.py a la página del motor.
//
// Cada navegador guarda sus chats en su propia base (IndexedDB «LlamaUi»). Este script:
//  - sube a la Mac lo que cambió en este navegador (al momento y, por si acaso, cada 30 s);
//  - trae lo que cambió en los otros equipos (la Mac avisa al instante por /ia-chats/esperar);
//  - si cambió el chat que tienes abierto y no está escribiendo, lo vuelve a cargar.
// Usa la misma clave que la página. Si no puede guardar, abajo sale un aviso corto.
(() => {
  "use strict";
  if (window.__iaChats) return;

  const API = new URL("./ia-chats/", document.baseURI).href;
  const LLAVE = "IaLocal.chats";        // localStorage: base de la Mac, último cambio visto y huellas
  const LLAVE_EQUIPO = "IaLocal.equipo";
  const TABLAS = { c: "conversations", g: "groups", m: "messages" };
  const LOTE = 3 * 1024 * 1024;         // bytes por envío, más o menos

  class SinClave extends Error {}
  class NoLista extends Error {}
  class OtraBase extends Error {
    constructor(base) { super("otra base"); this.base = base; }
  }

  const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
  const app = () => globalThis.__iaLocal;

  const equipo = (() => {
    let e = localStorage.getItem(LLAVE_EQUIPO);
    if (!e) {
      e = crypto.randomUUID ? crypto.randomUUID() : Date.now().toString(36) + Math.random().toString(36).slice(2);
      localStorage.setItem(LLAVE_EQUIPO, e);
    }
    return e;
  })();

  function clave() {
    try {
      const c = JSON.parse(localStorage.getItem("LlamaUi.config") || "{}");
      return ((c && c.apiKey) || "").toString().trim();
    } catch (_) {
      return "";
    }
  }

  // ---------------------------------------------------------------- estado

  function cargarEstado() {
    try {
      const e = JSON.parse(localStorage.getItem(LLAVE) || "null");
      if (e && typeof e.h === "object" && e.h) return e;
    } catch (_) { /* vacío */ }
    return { base: null, seq: 0, h: {} };
  }

  let estado = cargarEstado();

  function guardarEstado() {
    try {
      localStorage.setItem(LLAVE, JSON.stringify(estado));
    } catch (e) {
      console.warn("[ia-chats] no pude guardar el estado", e);
    }
  }

  // La base de la Mac es otra (se creó de nuevo): se empieza de cero y se sube todo lo de aquí.
  function reiniciar(base) {
    estado = { base, seq: 0, h: {} };
    guardarEstado();
  }

  // Huella del contenido de un registro (cyrb53 del JSON + largo) y su tamaño.
  function huellaYTam(obj) {
    const s = JSON.stringify(obj);
    let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
    for (let i = 0; i < s.length; i++) {
      const ch = s.charCodeAt(i);
      h1 = Math.imul(h1 ^ ch, 2654435761);
      h2 = Math.imul(h2 ^ ch, 1597334677);
    }
    h1 = Math.imul(h1 ^ (h1 >>> 16), 2246822507) ^ Math.imul(h2 ^ (h2 >>> 13), 3266489909);
    h2 = Math.imul(h2 ^ (h2 >>> 16), 2246822507) ^ Math.imul(h1 ^ (h1 >>> 13), 3266489909);
    const h = (h2 >>> 0).toString(16).padStart(8, "0") + (h1 >>> 0).toString(16).padStart(8, "0") + "." + s.length.toString(36);
    return [h, s.length];
  }

  // ---------------------------------------------------------------- hablar con la Mac

  async function api(ruta, op = {}) {
    const k = clave();
    if (!k) throw new SinClave();
    const cab = { Authorization: "Bearer " + k };
    if (op.body) cab["Content-Type"] = "application/json";
    const r = await fetch(API + ruta, { method: op.method || "GET", body: op.body, headers: cab, cache: "no-store" });
    if (r.status === 401) throw new SinClave();
    if (r.status === 409) {
      let b = null;
      try { b = (await r.json()).base; } catch (_) { /* vacío */ }
      throw new OtraBase(b);
    }
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }

  // ---------------------------------------------------------------- la base del navegador

  function tablasQueHay(db) {
    const hay = new Set(db.tables.map((t) => t.name));
    return Object.keys(TABLAS).filter((t) => hay.has(TABLAS[t]));
  }

  async function leerLocal(db) {
    const local = new Map();
    for (const t of tablasQueHay(db)) {
      const filas = await db.table(TABLAS[t]).toArray();
      for (const f of filas) if (f && f.id != null) local.set(t + ":" + f.id, f);
    }
    return local;
  }

  // ---------------------------------------------------------------- subir

  async function subir(db) {
    const local = await leerLocal(db);
    const cambios = [];
    for (const [k, fila] of local) {
      const [h, n] = huellaYTam(fila);
      if (estado.h[k] !== h) cambios.push({ k, h, n, fila });
    }
    for (const k of Object.keys(estado.h)) {
      if (!local.has(k)) cambios.push({ k, borrado: true, n: 64 });   // lo borraste aquí
    }
    let lote = [], tam = 0;
    for (const c of cambios) {
      if (lote.length && tam + c.n > LOTE) {
        await enviar(lote);
        lote = [];
        tam = 0;
      }
      lote.push(c);
      tam += c.n;
    }
    if (lote.length) await enviar(lote);
    return cambios.length;
  }

  async function enviar(lote) {
    const cambios = lote.map((c) => {
      const i = c.k.indexOf(":");
      const tipo = c.k.slice(0, i), id = c.k.slice(i + 1);
      return c.borrado ? { tipo, id, huella: "borrado", borrado: 1 } : { tipo, id, huella: c.h, borrado: 0, datos: c.fila };
    });
    await api("subir", { method: "POST", body: JSON.stringify({ base: estado.base, equipo, cambios }) });
    for (const c of lote) {
      if (c.borrado) delete estado.h[c.k];
      else estado.h[c.k] = c.h;
    }
    guardarEstado();
  }

  // ---------------------------------------------------------------- bajar

  async function bajar(db) {
    const vistos = { lista: false, grupos: false, convs: new Set(), borradas: new Set() };
    for (let vuelta = 0; vuelta < 10000; vuelta++) {
      const r = await api("bajar?desde=" + estado.seq + "&equipo=" + encodeURIComponent(equipo));
      if (r.base !== estado.base) throw new OtraBase(r.base);
      if (r.cambios.length) await aplicar(db, r.cambios, vistos);
      estado.seq = r.hasta;
      guardarEstado();
      if (!r.mas) break;
    }
    return vistos;
  }

  function marcar(t, fila, vistos, borrado) {
    if (!fila) return;
    if (t === "c") {
      vistos.lista = true;
      vistos.convs.add(fila.id);
      if (borrado) vistos.borradas.add(fila.id);
    } else if (t === "g") {
      vistos.grupos = true;
    } else if (fila.convId) {
      vistos.convs.add(fila.convId);
    }
  }

  async function aplicar(db, cambios, vistos) {
    const hay = tablasQueHay(db);
    const porTabla = {};
    for (const t of hay) porTabla[t] = [];
    for (const ch of cambios) if (porTabla[ch.tipo] && !ch.propio) porTabla[ch.tipo].push(ch);
    const nuevas = {}, quitadas = [];
    await db.transaction("rw", hay.map((t) => db.table(TABLAS[t])), async () => {
      for (const t of hay) {
        const lista = porTabla[t];
        if (!lista.length) continue;
        const tabla = db.table(TABLAS[t]);
        const actuales = await tabla.bulkGet(lista.map((ch) => ch.id));
        const poner = [], quitar = [];
        lista.forEach((ch, i) => {
          const k = t + ":" + ch.id, actual = actuales[i];
          const hActual = actual ? huellaYTam(actual)[0] : null;
          // Cambiado aquí y aún sin subir: gana lo de aquí (se sube en la próxima vuelta).
          if (actual && estado.h[k] !== hActual && hActual !== ch.huella) return;
          if (ch.borrado) {
            if (actual) {
              quitar.push(ch.id);
              marcar(t, actual, vistos, true);
            }
            quitadas.push(k);
          } else {
            if (hActual !== ch.huella) {
              poner.push(ch.datos);
              marcar(t, ch.datos, vistos, false);
            }
            nuevas[k] = ch.huella;
          }
        });
        if (poner.length) await tabla.bulkPut(poner);
        if (quitar.length) await tabla.bulkDelete(quitar);
      }
    });
    // Solo cuando la base del navegador ya lo guardó.
    Object.assign(estado.h, nuevas);
    for (const k of quitadas) delete estado.h[k];
  }

  // ---------------------------------------------------------------- la vista

  const recargarLuego = new Set();

  function ocupado(a, id) {
    try {
      return !!(a.chat && (a.chat.isChatLoadingInternal(id) || (a.chat.isEditing && a.chat.isEditing())));
    } catch (_) {
      return false;
    }
  }

  async function refrescar(a, vistos) {
    try {
      if (vistos.lista) await a.conv.loadConversations();
      if (vistos.grupos && a.grupos && a.grupos.reload) await a.grupos.reload();
      const activa = a.conv.activeConversation && a.conv.activeConversation.id;
      if (!activa) return;
      if (vistos.borradas.has(activa)) {
        location.hash = "#/";
        return;
      }
      if (vistos.convs.has(activa) || recargarLuego.has(activa)) {
        if (ocupado(a, activa)) {
          recargarLuego.add(activa);   // está escribiendo: se recarga al terminar
          return;
        }
        recargarLuego.delete(activa);
        await a.conv.loadConversation(activa);
      }
    } catch (e) {
      console.warn("[ia-chats] no pude refrescar la vista", e);
    }
  }

  // ---------------------------------------------------------------- aviso

  let avisoEl = null, fallos = 0;

  function aviso(texto) {
    if (!texto) {
      fallos = 0;
      if (avisoEl) avisoEl.style.display = "none";
      return;
    }
    if (!avisoEl) {
      avisoEl = document.createElement("div");
      avisoEl.setAttribute("role", "status");
      avisoEl.style.cssText = "position:fixed;left:50%;bottom:calc(env(safe-area-inset-bottom,0px) + 8px);" +
        "transform:translateX(-50%);z-index:2147483647;pointer-events:none;max-width:90vw;" +
        "background:rgba(24,24,27,.92);color:#fff;border:1px solid rgba(255,255,255,.28);" +
        "border-radius:999px;padding:6px 14px;font:13px/1.3 -apple-system,system-ui,sans-serif;" +
        "box-shadow:0 2px 10px rgba(0,0,0,.3)";
      document.body.appendChild(avisoEl);
    }
    avisoEl.textContent = texto;
    avisoEl.style.display = "block";
  }

  // ---------------------------------------------------------------- el ciclo

  function lista(a) {
    return !!(a && a.db && a.conv && a.conv.isInitialized);
  }

  async function unaVuelta() {
    const a = app();
    if (!lista(a)) throw new NoLista();
    if (!clave()) throw new SinClave();
    estado = cargarEstado();   // otra pestaña pudo avanzarlo
    if (!estado.base) {
      const r = await api("estado");
      reiniciar(r.base);
    }
    try {
      await subir(a.db);
      const vistos = await bajar(a.db);
      if (vistos.lista || vistos.grupos || vistos.convs.size || recargarLuego.size) await refrescar(a, vistos);
    } catch (e) {
      if (!(e instanceof OtraBase)) throw e;
      reiniciar(e.base || (await api("estado")).base);
      throw e;
    }
  }

  let corriendo = false, otraVez = false, reintento = null;

  function conCandado(fn) {
    // Una sola pestaña a la vez sincroniza este navegador.
    return navigator.locks ? navigator.locks.request("ia-local-chats", fn) : fn();
  }

  async function ciclo() {
    if (corriendo) {
      otraVez = true;
      return;
    }
    corriendo = true;
    clearTimeout(reintento);
    try {
      for (let i = 0; i < 5; i++) {
        otraVez = false;
        try {
          await conCandado(unaVuelta);
        } catch (e) {
          if (e instanceof OtraBase) {
            otraVez = true;   // la base se rehízo: se vuelve a empezar
          } else {
            throw e;
          }
        }
        if (!otraVez) break;
      }
      aviso(null);
    } catch (e) {
      if (e instanceof NoLista || e instanceof SinClave) {
        reintento = setTimeout(ciclo, 2000);   // la página aún carga o falta la clave
      } else {
        fallos++;
        console.warn("[ia-chats] no pude sincronizar", e);
        if (fallos >= 2) aviso("Tus chats no se están guardando en la Mac");
        reintento = setTimeout(ciclo, 15000);
      }
    } finally {
      corriendo = false;
    }
  }

  // La Mac avisa en cuanto otro equipo guarda algo.
  async function escuchar() {
    for (;;) {
      if (document.visibilityState !== "visible" || !clave() || !estado.base) {
        await dormir(3000);
        continue;
      }
      try {
        const r = await api("esperar?desde=" + estado.seq);
        if (r.base !== estado.base || r.seq > estado.seq) ciclo();
        await dormir(250);
      } catch (_) {
        await dormir(10000);
      }
    }
  }

  // Cada vez que la página guarda algo en su base (Dexie lo anuncia con este evento).
  let espera = null;
  addEventListener("x-storagemutated-1", () => {
    clearTimeout(espera);
    espera = setTimeout(ciclo, 1500);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") ciclo();
  });
  setInterval(() => {
    if (document.visibilityState === "visible") ciclo();
  }, 30000);

  // Si la Mac está trabajando en el chat que tienes abierto y esta página no lo está mirando (se
  // cortó al salir de Safari), se vuelve a conectar sola y lo ves en vivo. La página sabe hacerlo
  // (discoverActiveStream); solo lo intenta al abrir el chat, aquí se le recuerda cada pocos segundos.
  async function reconectar() {
    try {
      const a = app();
      if (!lista(a) || !a.chat || typeof a.chat.discoverActiveStream !== "function" || !clave()) return;
      const activa = a.conv.activeConversation && a.conv.activeConversation.id;
      if (!activa || ocupado(a, activa)) return;
      await a.chat.discoverActiveStream(activa);
      // Lo que escribiste mientras la página miraba un trabajo (al volver a Safari) queda en espera y
      // la página no lo manda sola al terminar: se manda aquí.
      if (typeof a.chat.flushPendingMessage === "function" && !ocupado(a, activa)) {
        await a.chat.flushPendingMessage(activa);
      }
    } catch (_) { /* se intenta en la próxima vuelta */ }
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") setTimeout(reconectar, 2000);
  });
  setInterval(() => {
    if (document.visibilityState === "visible") reconectar();
  }, 4000);

  // El service worker nuevo pregunta a cada página abierta si ya guarda los chats: la que no
  // contesta es una de antes y la recarga (ver SW_AGREGADO en lib/pagina.py).
  if (navigator.serviceWorker) {
    navigator.serviceWorker.addEventListener("message", (e) => {
      if (e.data && e.data.iaChats === "hola" && e.ports && e.ports[0]) e.ports[0].postMessage("si");
    });
    try { navigator.serviceWorker.startMessages(); } catch (_) { /* vacío */ }
  }

  // Un mensaje con herramientas lo trabaja la Mac (lib/trabajos.py). La página solo dice en qué carpeta
  // trabaja el chat al ejecutar cada orden: aquí se lo decimos a la Mac al pedir la respuesta. Y se
  // guarda el mensaje enseguida, por si cierras Safari justo después de mandarlo.
  const fetchOriginal = window.fetch.bind(window);
  window.fetch = async function (recurso, op) {
    try {
      const url = typeof recurso === "string" ? recurso : (recurso && recurso.url) || "";
      if (op && op.method === "POST" && /\/chat\/completions(\?|$)/.test(url) && op.headers && !Array.isArray(op.headers)) {
        const cab = new Headers(op.headers);
        const conv = (cab.get("X-Conversation-Id") || "").split("::")[0];
        const a = app();
        if (conv && !cab.has("x-tool-cwd") && a && a.db) {
          const c = await a.db.table("conversations").get(conv);
          if (c && typeof c.cwd === "string" && c.cwd) {
            cab.set("x-tool-cwd", c.cwd);
            op = Object.assign({}, op, { headers: cab });
          }
        }
        if (conv) setTimeout(ciclo, 300);
      }
    } catch (_) { /* si algo falla aquí, el pedido sale igual */ }
    return fetchOriginal(recurso, op);
  };

  window.__iaChats = { ciclo, estado: () => estado, equipo };
  ciclo();
  escuchar();
})();
