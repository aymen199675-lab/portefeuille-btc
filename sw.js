// Service worker : appli installable et utilisable hors ligne.
const CACHE='pfbtc-v5';
const SHELL=['./','./index.html','./manifest.webmanifest','./icon-192.png','./icon-512.png','./icon-maskable.png','./apple-touch-icon.png'];
self.addEventListener('install',e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()))});
self.addEventListener('activate',e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(x=>x!==CACHE).map(x=>caches.delete(x)))).then(()=>self.clients.claim()))});
self.addEventListener('fetch',e=>{
  const r=e.request;if(r.method!=='GET')return;
  const u=new URL(r.url);
  // Page : réseau d'abord (mises à jour immédiates), cache si hors ligne
  if(r.mode==='navigate'||(u.origin===location.origin&&u.pathname.endsWith('/index.html'))){
    e.respondWith(fetch(r.url,{cache:'no-store'}).then(res=>{const c=res.clone();caches.open(CACHE).then(x=>x.put('./index.html',c));return res}).catch(()=>caches.match('./index.html')));return}
  // Fiches (actualités) : réseau d'abord
  if(u.origin===location.origin&&u.pathname.includes('/data/')){e.respondWith(fetch(r).catch(()=>caches.match(r)));return}
  // Fichiers de l'appli et polices : cache d'abord, mis à jour en arrière-plan
  if(u.origin===location.origin||u.host==='fonts.googleapis.com'||u.host==='fonts.gstatic.com'||u.host==='cdnjs.cloudflare.com'||(u.host==='cdn.jsdelivr.net'&&u.pathname.startsWith('/npm/'))){
    e.respondWith(caches.match(r).then(hit=>{const net=fetch(r).then(res=>{if(res.ok){const c=res.clone();caches.open(CACHE).then(x=>x.put(r,c))}return res}).catch(()=>hit);return hit||net}))}
  // Prix (Binance, Twelve Data, OKX) et GitHub : toujours en direct
});
self.addEventListener('notificationclick',e=>{e.notification.close();e.waitUntil(self.clients.matchAll({type:'window'}).then(l=>l[0]?l[0].focus():self.clients.openWindow('./')))});
