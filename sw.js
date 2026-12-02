// Garde une copie de la page et des vignettes sur le téléphone.
// Page : réseau d'abord (le programme le plus récent), copie enregistrée si le réseau ne répond pas en 4 s.
// Vignettes : copie enregistrée d'abord (elles ne changent jamais : leur nom dépend de l'affiche).
const CACHE = "cine-v1";

self.addEventListener("install", e => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(
  caches.keys().then(k => Promise.all(k.filter(n => n !== CACHE).map(n => caches.delete(n)))).then(() => self.clients.claim())
));

// Feuille commune et polices de zimb (autre origine) : copie enregistrée d'abord, mise à jour en arrière-plan,
// pour que la page hors connexion garde sa mise en forme.
const DESIGN = "https://api.zimb.app/design/";

self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  if (e.request.method === "GET" && url.href.startsWith(DESIGN)) {
    e.respondWith(caches.open(CACHE).then(async c => {
      const copie = await c.match(e.request);
      const reseau = fetch(e.request).then(rep => { if (rep.ok || rep.type === "opaque") c.put(e.request, rep.clone()); return rep; });
      if (copie) { e.waitUntil(reseau.catch(() => {})); return copie; }
      return reseau;
    }));
    return;
  }
  if (e.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.includes("/affiches/")) {
    e.respondWith(caches.open(CACHE).then(c => c.match(e.request).then(r => r || fetch(e.request).then(rep => { if (rep.ok) c.put(e.request, rep.clone()); return rep; }))));
    return;
  }
  if (e.request.mode === "navigate" || url.pathname.endsWith("/") || url.pathname.endsWith(".html")) {
    e.respondWith(caches.open(CACHE).then(async c => {
      const reseau = fetch(e.request).then(rep => { if (rep.ok) c.put("/", rep.clone()); return rep; });
      const delai = new Promise(res => setTimeout(res, 4000));
      try {
        const rep = await Promise.race([reseau, delai.then(() => { throw new Error("lent"); })]);
        return rep;
      } catch (err) {
        return (await c.match("/")) || reseau;
      }
    }));
  }
});
