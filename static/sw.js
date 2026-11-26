/* ProFoot — service worker de la app instalable. Lo sirve app.py en /sw.js.

   Va en la raíz y no en /static/ porque un service worker solo controla las
   páginas que cuelgan de su carpeta: desde /static/sw.js no vería ninguna
   pantalla de la app.

   SOLO atiende las NAVEGACIONES (GET): las pide a la red, con la petición que el
   navegador adelanta mientras esto arranca (navigation preload) para no añadir
   espera, y sin conexión enseña static/offline.html en vez del dinosaurio del
   navegador. Todo lo demás (/api/, estáticos, fotos de Supabase) ni lo toca.

   NO guarda páginas en caché, a propósito: son fichas de jugadores, notas del
   entrenador y el semáforo de salud mental. Una pantalla vieja servida desde la
   caché enseñaría datos que ya cambiaron, y en un teléfono compartido dejaría
   ver lo de otro. Lo único que guarda es la página «Sin conexión».

   Al cambiar este archivo, sube VERSION: el teléfono instala el nuevo y borra
   la caché del anterior. */
'use strict';

const VERSION = 'profoot-v1';
const SIN_CONEXION = '/static/offline.html';

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(VERSION);
    //  `reload`: que la copia salga del servidor y no de la caché HTTP, o una
    //  página «Sin conexión» vieja sobreviviría a la versión nueva.
    await cache.add(new Request(SIN_CONEXION, { cache: 'reload' }));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const claves = await caches.keys();
    await Promise.all(claves.filter((k) => k.startsWith('profoot-') && k !== VERSION)
      .map((k) => caches.delete(k)));
    if (self.registration.navigationPreload) {
      try { await self.registration.navigationPreload.enable(); } catch (e) { /* sin preload también funciona */ }
    }
    await self.clients.claim();
  })());
});

self.addEventListener('fetch', (event) => {
  const pedido = event.request;
  //  Un POST (entrar, guardar una ficha) no se toca: reenviarlo desde aquí
  //  podría mandar dos veces lo mismo.
  if (pedido.mode !== 'navigate' || pedido.method !== 'GET') return;
  event.respondWith((async () => {
    try {
      const adelantada = await event.preloadResponse;
      if (adelantada) return adelantada;
      return await fetch(pedido);
    } catch (e) {
      const guardada = await caches.match(SIN_CONEXION, { cacheName: VERSION });
      return guardada || Response.error();
    }
  })());
});
