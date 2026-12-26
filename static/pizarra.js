/* ============================================================================
   pizarra.js — La pizarra táctica: jugadas, rondos y ruedas de pases.

   Va en un archivo propio y no dentro de la plantilla porque son 600 líneas de
   dibujo: metidas en el HTML no se pueden leer, no las cachea el navegador y
   cualquier cambio obliga a recargar la página entera.

   CÓMO ESTÁ PENSADA
   ─────────────────
   Es un `<canvas>`, no SVG. La animación que ya funcionaba está escrita sobre
   canvas —interpola entre «momentos» con requestAnimationFrame— y rehacerla en
   SVG habría sido tocar justo lo único que no había que tocar. Así que el
   motor de reproducción es el mismo de siempre: mismo suavizado, misma
   duración por tramo y misma regla de dejar el tablero como estaba al acabar,
   porque reproducir no es editar.

   Lo único que cambió ahí: antes interpolaba `jugadores` y `rivales` por
   POSICIÓN en el array; ahora interpola cualquier elemento por su `id`. Sin
   eso, añadir un cono a mitad de una jugada descolocaba a todo el mundo.

   EL MODELO
   ─────────
     estado = {
       cancha:    'completa' | 'media' | 'tercio' | 'rondo' | 'vacia',
       elementos: [{id, tipo, x, y, n}]      // x,y en 0..1 sobre el lienzo
       trazos:    [{id, tipo, x1, y1, x2, y2}]
       momentos:  [{elementos: [{id, x, y}]}],
       zonas:     [{id, x1, y1, x2, y2, color}]   // espacios sombreados
       libres:    [{id, puntos: [[x, y], …], color}]  // el lápiz
     }

   EL PARTIDO
   ──────────
   Con `modo: 'partido'` hay además FASES: con balón, sin balón y las dos
   transiciones. Los jugadores son los MISMOS en todas —el once no cambia
   porque se pierda la pelota—; lo que cambia es dónde están y qué se dibuja.
   Por eso las fichas viven una sola vez en `elementos` y cada fase guarda solo
   posiciones y dibujos. La fase «con balón» se guarda en el sitio de siempre
   (elementos, trazos, momentos): así la miniatura y la vista previa, que no
   saben nada de fases, enseñan esa sin tocar una línea.

   Las coordenadas son relativas (0..1) a propósito: la misma jugada se ve
   igual en un teléfono de 360 px y en un portátil, y se puede cambiar de
   cancha sin recolocar nada.
   ============================================================================ */
(function (global) {
  'use strict';

  // ── Qué se puede poner en el campo ────────────────────────────────────────
  //  El `r` es el radio en píxeles de lienzo; `mueve` distingue lo que se
  //  arrastra de lo que es decorado fijo (ninguno, de momento: todo se mueve).
  var TIPOS = {
    jugador:      { r: 15, color: '#047857', texto: '#fff', etiqueta: 'Jugador' },
    rival:        { r: 15, color: '#dc2626', texto: '#fff', etiqueta: 'Rival' },
    neutro:       { r: 15, color: '#f59e0b', texto: '#1f2937', etiqueta: 'Comodín' },
    portero:      { r: 15, color: '#7e6acb', texto: '#fff', etiqueta: 'Portero' },
    balon:        { r: 10, color: '#ffffff', texto: '#111', etiqueta: 'Balón' },
    cono:         { r: 11, color: '#f97316', texto: '#fff', etiqueta: 'Cono' },
    pica:         { r: 10, color: '#eab308', texto: '#111', etiqueta: 'Pica' },
    miniporteria: { r: 16, color: '#e5e7eb', texto: '#111', etiqueta: 'Miniportería' },
    aro:          { r: 13, color: '#38bdf8', texto: '#111', etiqueta: 'Aro' },
    texto:        { r: 12, color: '#ffffff', texto: '#111', etiqueta: 'Texto' }
  };

  //  Los cuatro trazos del lenguaje del fútbol. No son adorno: un entrenador
  //  lee «pase» y «conducción» por la forma de la línea sin leer la leyenda.
  var TRAZOS = {
    pase:       { etiqueta: 'Pase',       color: '#ffffff', ancho: 2.5, guion: [9, 6] },
    //  Entrecortada y SIN punta. Se distingue del pase por dos cosas: el
    //  ritmo del guion —el pase son rayas largas, esto puntos cortos— y que
    //  no lleva flecha. Un pase va a alguien; una conducción es un recorrido.
    conduccion: { etiqueta: 'Conducción', color: '#ffffff', ancho: 2.5,
                  guion: [3, 4], sinPunta: true },
    desmarque:  { etiqueta: 'Desmarque',  color: '#fde047', ancho: 2.5 },
    tiro:       { etiqueta: 'Tiro',       color: '#ef4444', ancho: 4 }
  };

  //  Proporción del lienzo de cada cancha. Un rondo en un campo entero se ve
  //  como cuatro hormigas en una esquina: cada ejercicio pide su encuadre.
  var CANCHAS = {
    completa: { alto: 1.42, etiqueta: 'Campo entero' },
    media:    { alto: 0.95, etiqueta: 'Medio campo' },
    tercio:   { alto: 0.72, etiqueta: 'Último tercio' },
    rondo:    { alto: 1.00, etiqueta: 'Cuadro (rondo)' },
    vacia:    { alto: 1.00, etiqueta: 'Libre' }
  };

  var FORMACIONES = {
    '4-4-2':   [[.5, .08], [.18, .26], [.38, .24], [.62, .24], [.82, .26],
                [.18, .52], [.38, .50], [.62, .50], [.82, .52], [.40, .78], [.60, .78]],
    '4-3-3':   [[.5, .08], [.18, .26], [.38, .24], [.62, .24], [.82, .26],
                [.30, .48], [.50, .52], [.70, .48], [.18, .76], [.50, .80], [.82, .76]],
    '4-2-3-1': [[.5, .08], [.18, .26], [.38, .24], [.62, .24], [.82, .26],
                [.38, .44], [.62, .44], [.20, .64], [.50, .62], [.80, .64], [.50, .82]],
    '3-5-2':   [[.5, .08], [.28, .24], [.50, .22], [.72, .24],
                [.12, .48], [.34, .50], [.50, .46], [.66, .50], [.88, .48], [.38, .78], [.62, .78]],
    '5-3-2':   [[.5, .08], [.12, .28], [.30, .24], [.50, .22], [.70, .24], [.88, .28],
                [.32, .52], [.50, .50], [.68, .52], [.38, .78], [.62, .78]],
    '4-1-4-1': [[.5, .08], [.18, .26], [.38, .24], [.62, .24], [.82, .26],
                [.50, .42], [.18, .60], [.40, .58], [.60, .58], [.82, .60], [.50, .82]],

    //  Fútbol 9 y fútbol 7. El nombre cuenta las líneas SIN el portero, igual
    //  que en el 11: `lineasDe` lee de ahí quién es defensa y quién delantero.
    '3-3-2':   [[.5, .08], [.22, .27], [.50, .24], [.78, .27],
                [.22, .52], [.50, .50], [.78, .52], [.36, .79], [.64, .79]],
    '3-2-3':   [[.5, .08], [.22, .27], [.50, .24], [.78, .27],
                [.35, .50], [.65, .50], [.20, .76], [.50, .81], [.80, .76]],
    '2-4-2':   [[.5, .08], [.33, .25], [.67, .25],
                [.14, .52], [.38, .49], [.62, .49], [.86, .52], [.36, .79], [.64, .79]],
    '3-4-1':   [[.5, .08], [.22, .27], [.50, .24], [.78, .27],
                [.14, .53], [.38, .50], [.62, .50], [.86, .53], [.50, .80]],
    '2-3-1':   [[.5, .08], [.30, .28], [.70, .28],
                [.18, .54], [.50, .52], [.82, .54], [.50, .81]],
    '3-2-1':   [[.5, .08], [.20, .30], [.50, .26], [.80, .30],
                [.33, .55], [.67, .55], [.50, .81]],
    '3-1-2':   [[.5, .08], [.20, .30], [.50, .26], [.80, .30],
                [.50, .53], [.34, .79], [.66, .79]],
    '2-2-2':   [[.5, .08], [.30, .28], [.70, .28],
                [.30, .54], [.70, .54], [.34, .80], [.66, .80]]
  };

  //  Por tamaño de equipo, que es como las busca el entrenador.
  var POR_FORMATO = {
    '11': ['4-4-2', '4-3-3', '4-2-3-1', '3-5-2', '5-3-2', '4-1-4-1'],
    '9':  ['3-3-2', '3-2-3', '2-4-2', '3-4-1'],
    '7':  ['2-3-1', '3-2-1', '3-1-2', '2-2-2']
  };

  //  Los nombres son los del vestuario: «transición ofensiva» se entiende en
  //  un curso; «al robar» se entiende en el descanso.
  var FASES = {
    con:     { etiqueta: 'Con balón' },
    sin:     { etiqueta: 'Sin balón' },
    robar:   { etiqueta: 'Al robar' },
    perder:  { etiqueta: 'Al perder' }
  };

  var COLORES = ['#fde047', '#ef4444', '#38bdf8', '#ffffff'];

  function copia(x) { return JSON.parse(JSON.stringify(x)); }
  function acotar(v) { return Math.round(Math.max(0, Math.min(1, v)) * 1000) / 1000; }

  var _n = 0;
  function nuevoId() { return 'e' + (Date.now() % 100000) + (_n++); }

  function elemento(tipo, x, y, n) {
    return { id: nuevoId(), tipo: tipo, x: x, y: y, n: (n === undefined ? '' : n) };
  }

  // ══════════════════════════════════════════════════════════════════════════
  //  LA PIZARRA
  // ══════════════════════════════════════════════════════════════════════════
  function Pizarra(lienzo, opciones) {
    this.c = lienzo;
    this.ctx = lienzo.getContext('2d');
    this.op = opciones || {};
    this.estado = { cancha: 'completa', elementos: [], trazos: [], momentos: [],
                    zonas: [], libres: [], modo: '', fase: 'con', fases: {} };
    this.herramienta = 'mover';
    this.trazoActual = 'pase';
    this.colorActual = COLORES[0];
    this.k = 1;                  // escala de fichas y letra
    this.grande = false;         // pantalla completa
    this.girado = false;         // campo tumbado, solo en pantalla completa
    this._corte = 0;
    this.historial = [];
    this.reproduciendo = false;
    this.arrastrando = null;
    this.dibujando = null;
    //  En solo lectura NO se atan los eventos. Es la pantalla del jugador: no
    //  puede mover a nadie ni por accidente ni a propósito, y sin listeners no
    //  hay forma de que ocurra — mejor que confiar en esconder los botones.
    if (!this.op.soloLectura) { this._atar(); }
    else { global.addEventListener('resize', this.redimensionar.bind(this)); }
  }

  Pizarra.prototype.TIPOS = TIPOS;
  Pizarra.prototype.TRAZOS = TRAZOS;
  Pizarra.prototype.CANCHAS = CANCHAS;
  Pizarra.prototype.FORMACIONES = FORMACIONES;
  Pizarra.prototype.POR_FORMATO = POR_FORMATO;
  Pizarra.prototype.FASES = FASES;
  Pizarra.prototype.COLORES = COLORES;
  Pizarra.prototype.esPartido = function () { return this.estado.modo === 'partido'; };

  // ── Carga y compatibilidad ────────────────────────────────────────────────
  /*  Las jugadas guardadas antes de esta pizarra tienen otra forma:
      {jugadores, rivales, flechas}. Se traducen al vuelo — nadie va a abrir
      su jugada de hace tres meses para encontrarse el campo vacío.          */
  Pizarra.prototype.cargar = function (datos) {
    datos = datos || {};
    if (datos.elementos) {
      this.estado = {
        cancha: datos.cancha || 'completa',
        elementos: datos.elementos.map(function (e) {
          var f = { id: e.id || nuevoId(), tipo: e.tipo || 'jugador',
                    x: +e.x, y: +e.y, n: e.n === undefined ? '' : e.n };
          //  Quién es de verdad. Solo lo llevan las fichas con nombre puesto.
          if (e.nombre) { f.nombre = e.nombre; f.ref = e.ref; }
          return f;
        }),
        trazos: (datos.trazos || []).map(function (t) {
          return { id: t.id || nuevoId(), tipo: t.tipo || 'pase',
                   x1: +t.x1, y1: +t.y1, x2: +t.x2, y2: +t.y2 };
        }),
        momentos: datos.momentos || [],
        zonas: datos.zonas || [],
        libres: datos.libres || [],
        formacion: datos.formacion || '',
        formacionRival: datos.formacionRival || '',
        modo: datos.modo || '',
        fase: 'con',
        fases: copia(datos.fases || {})
      };
    } else {
      var e = [];
      (datos.jugadores || []).forEach(function (j) {
        e.push({ id: nuevoId(), tipo: 'jugador', x: +j.x, y: +j.y, n: j.n });
      });
      (datos.rivales || []).forEach(function (r) {
        e.push({ id: nuevoId(), tipo: 'rival', x: +r.x, y: +r.y, n: '' });
      });
      this.estado = {
        cancha: 'completa',
        elementos: e,
        trazos: (datos.flechas || []).map(function (f) {
          return { id: nuevoId(), tipo: 'pase', x1: +f.x1, y1: +f.y1, x2: +f.x2, y2: +f.y2 };
        }),
        //  Los momentos viejos guardaban jugadores y rivales por separado; se
        //  descartan porque sin ids no hay forma de saber quién era quién.
        momentos: [],
        zonas: [], libres: [],
        formacion: datos.formacion || '',
        formacionRival: '', modo: datos.modo || '', fase: 'con', fases: {}
      };
    }
    //  Al MIRAR una jugada se quiere ver la salida, no el desenlace: el
    //  final ya lo cuenta la animación. Al editarla, en cambio, hay que
    //  encontrarla como se dejó — por eso es una opción y no la norma.
    if (this.op.desdeElPrincipio) { this.alPrimerMomento(); }
    this.redimensionar();
  };

  /*  Devuelve las fichas al primer momento capturado. No toca el historial ni
      guarda nada: es una forma de mirar, no un cambio.
      Solo mueve a los que ya estaban en ese primer momento; el que se añadió
      a mitad de la jugada se queda donde está, igual que en la animación.  */
  Pizarra.prototype.alPrimerMomento = function () {
    var m = (this.estado.momentos || [])[0];
    if (!m) { return false; }
    var por = {};
    (m.elementos || []).forEach(function (e) { por[e.id] = e; });
    this.estado.elementos.forEach(function (e) {
      if (por[e.id]) { e.x = por[e.id].x; e.y = por[e.id].y; }
    });
    return true;
  };

  Pizarra.prototype.volcar = function () {
    this.detener();
    var e = this.estado;
    var salida = {
      version: 2,
      cancha: e.cancha,
      elementos: e.elementos,
      trazos: e.trazos,
      momentos: e.momentos,
      zonas: e.zonas,
      libres: e.libres,
      formacion: e.formacion || ''
    };
    if (!this.esPartido()) return salida;

    var fases = copia(e.fases);
    if (this._faseTocada()) { fases[e.fase] = copia(this._contenido()); }
    //  Arriba va siempre «con balón», esté mirando el entrenador la que esté:
    //  es lo que leen la miniatura y la vista previa.
    var con = fases.con;
    delete fases.con;
    salida.elementos = e.elementos.map(function (x) {
      var f = copia(x), p = con.pos[x.id];
      if (p) { f.x = p.x; f.y = p.y; }
      return f;
    });
    ['trazos', 'momentos', 'zonas', 'libres', 'formacion', 'formacionRival']
      .forEach(function (k) { salida[k] = con[k]; });
    salida.modo = 'partido';
    salida.fases = fases;
    return salida;
  };

  // ── Las fases del partido ─────────────────────────────────────────────────
  Pizarra.prototype._contenido = function () {
    var e = this.estado, pos = {};
    e.elementos.forEach(function (x) { pos[x.id] = { x: x.x, y: x.y }; });
    return { pos: pos, trazos: e.trazos, momentos: e.momentos, zonas: e.zonas,
             libres: e.libres, formacion: e.formacion || '',
             formacionRival: e.formacionRival || '' };
  };

  /*  Pasar por una fase para mirarla no es prepararla. Sin esto, tocar las
      cuatro pestañas dejaba cuatro fases iguales, y al jugador le salían tres
      pantallas repetidas como si dijeran algo.  */
  Pizarra.prototype._faseTocada = function () {
    var e = this.estado;
    return e.fase === 'con' || !!e.fases[e.fase] ||
           JSON.stringify(this._contenido()) !== e._entrada;
  };

  Pizarra.prototype.tieneFase = function (k) {
    if (k === 'con' || this.estado.fases[k]) return true;
    return k === this.estado.fase && this._faseTocada();
  };

  Pizarra.prototype.cambiarFase = function (k) {
    var e = this.estado;
    if (!FASES[k] || k === e.fase) return false;
    this.detener();
    if (this._faseTocada()) { e.fases[e.fase] = copia(this._contenido()); }

    var f = e.fases[k];
    e.fase = k;
    if (f) {
      f = copia(f);
      e.elementos.forEach(function (x) {
        var p = f.pos[x.id];
        if (p) { x.x = p.x; x.y = p.y; }     // el que llegó después, donde esté
      });
      ['trazos', 'momentos', 'zonas', 'libres'].forEach(function (c) { e[c] = f[c] || []; });
      e.formacion = f.formacion || '';
      e.formacionRival = f.formacionRival || '';
    } else {
      //  Fase nueva: la gente sale de donde estaba y el campo sin rayas. Las
      //  flechas de atacar no dicen nada de cómo se defiende.
      e.trazos = []; e.momentos = []; e.zonas = []; e.libres = [];
      e._entrada = JSON.stringify(this._contenido());
    }
    if (this.op.desdeElPrincipio) { this.alPrimerMomento(); }
    this.pintar();
    return true;
  };

  // ── Pantalla completa: la charla ──────────────────────────────────────────
  /*  Lo que se mueve durante la charla NO cambia el plan. El entrenador arrastra
      a uno para explicar una duda y raya encima; al salir, el plan está como lo
      preparó. Se guarda aparte y se devuelve entero, historial incluido.  */
  Pizarra.prototype.entrarCharla = function () {
    if (this.grande) return;
    this.detener();
    this._plan = { estado: JSON.stringify(this.estado), historial: this.historial,
                   herramienta: this.herramienta };
    //  Vacío: deshacer en la charla llega hasta el plan y no más atrás.
    this.historial = [];
    this.grande = true;
    this.herramienta = 'mover';
    this.redimensionar();
  };

  Pizarra.prototype.salirCharla = function () {
    if (!this.grande) return;
    this.detener();
    this._soltar();
    this.grande = false;
    this.estado = JSON.parse(this._plan.estado);
    this.historial = this._plan.historial;
    this.herramienta = this._plan.herramienta;
    this._plan = null;
    this.redimensionar();
  };

  // ── Medidas ───────────────────────────────────────────────────────────────
  Pizarra.prototype.redimensionar = function () {
    var ratio = (CANCHAS[this.estado.cancha] || CANCHAS.completa).alto;
    var ancho = Math.min(this.c.parentNode.clientWidth || 520, 560);
    var alto = Math.round(ancho * ratio);

    //  El campo se encoge para que quepa en la pantalla. Sin esto, en un
    //  teléfono de 667 px el campo entero llegaba hasta abajo y los botones de
    //  la animación quedaban fuera: para capturar un momento había que bajar,
    //  capturar y volver a subir, en cada paso de la jugada.
    var tope = this.op.altoMaximo ? this.op.altoMaximo() : 0;
    if (tope && alto > tope) {
      alto = Math.round(tope);
      ancho = Math.round(alto / ratio);
    }

    //  En pantalla completa manda el hueco que haya. Y si la pantalla está
    //  tumbada —un proyector, una tele, un portátil— el campo se tumba con
    //  ella: de pie ocuparía un tercio y los de atrás no leerían un nombre.
    this.girado = false;
    if (this.grande) {
      var cw = this.c.parentNode.clientWidth, ch = this.c.parentNode.clientHeight;
      this.girado = cw > ch && ratio > 1;
      ancho = Math.floor(this.girado ? Math.min(ch, cw / ratio) : Math.min(cw, ch / ratio));
      alto = Math.floor(ancho * ratio);
    }
    //  Con nombres y dos equipos, en un teléfono las fichas de siempre se
    //  pisan; en un proyector se quedan en nada. Crecen con el campo.
    this.k = (this.grande || this.esPartido())
      ? Math.max(0.74, Math.min(2.6, ancho / 400)) : 1;
    //  Se dibuja al doble en pantallas densas: si no, las líneas del campo y
    //  los números salen borrosos justo en el móvil, que es donde se usa.
    var dpr = Math.min(global.devicePixelRatio || 1, 2);
    var pw = this.girado ? alto : ancho, ph = this.girado ? ancho : alto;
    this.c.width = pw * dpr;
    this.c.height = ph * dpr;
    this.c.style.width = pw + 'px';
    this.c.style.height = ph + 'px';
    //  Tumbado, lo que era arriba queda a la derecha. Solo cambia el lienzo:
    //  las coordenadas de la jugada son las mismas de pie que tumbada.
    if (this.girado) { this.ctx.setTransform(0, dpr, -dpr, 0, alto * dpr, 0); }
    else { this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0); }
    this.W = ancho;
    this.H = alto;
    this.pintar();
  };

  // ── Dibujo del campo ──────────────────────────────────────────────────────
  Pizarra.prototype.cancha = function () {
    var ctx = this.ctx, W = this.W, H = this.H, tipo = this.estado.cancha;

    ctx.fillStyle = '#15803d';
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = 'rgba(255,255,255,.035)';
    for (var i = 0; i < 10; i += 2) ctx.fillRect(0, i * H / 10, W, H / 10);

    ctx.strokeStyle = 'rgba(255,255,255,.85)';
    var u = this.grande ? Math.max(1, W / 400) : 1;
    ctx.lineWidth = 2 * u;
    var m = 12 * u;

    if (tipo === 'vacia') return;

    if (tipo === 'rondo') {
      //  Un cuadro con rejilla: ni áreas ni círculo central, que en un rondo
      //  solo estorban. La rejilla ayuda a repartir a la gente a ojo.
      ctx.strokeRect(m, m, W - 2 * m, H - 2 * m);
      ctx.strokeStyle = 'rgba(255,255,255,.18)';
      ctx.lineWidth = 1;
      for (var g = 1; g < 4; g++) {
        ctx.beginPath();
        ctx.moveTo(m + (W - 2 * m) * g / 4, m);
        ctx.lineTo(m + (W - 2 * m) * g / 4, H - m);
        ctx.moveTo(m, m + (H - 2 * m) * g / 4);
        ctx.lineTo(W - m, m + (H - 2 * m) * g / 4);
        ctx.stroke();
      }
      return;
    }

    ctx.strokeRect(m, m, W - 2 * m, H - 2 * m);

    var areaW = (W - 2 * m) * 0.58, areaH = H * 0.16;
    var chicaW = (W - 2 * m) * 0.26, chicaH = H * 0.06;

    //  Portería de arriba: la hay en las tres canchas con marcas.
    ctx.strokeRect((W - areaW) / 2, m, areaW, areaH);
    ctx.strokeRect((W - chicaW) / 2, m, chicaW, chicaH);
    ctx.beginPath();
    ctx.arc(W / 2, m + areaH + 10 * u, 22 * u, 0.15 * Math.PI, 0.85 * Math.PI);
    ctx.stroke();
    this._punto(W / 2, m + areaH * 0.62);

    if (tipo === 'completa') {
      ctx.beginPath();
      ctx.moveTo(m, H / 2); ctx.lineTo(W - m, H / 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(W / 2, H / 2, Math.min(W, H) * 0.11, 0, 2 * Math.PI);
      ctx.stroke();
      this._punto(W / 2, H / 2);

      ctx.strokeRect((W - areaW) / 2, H - m - areaH, areaW, areaH);
      ctx.strokeRect((W - chicaW) / 2, H - m - chicaH, chicaW, chicaH);
      ctx.beginPath();
      ctx.arc(W / 2, H - m - areaH - 10 * u, 22 * u, 1.15 * Math.PI, 1.85 * Math.PI);
      ctx.stroke();
      this._punto(W / 2, H - m - areaH * 0.62);
    } else {
      //  Media y tercio: la línea de abajo es de puntos, para que se entienda
      //  que el campo sigue y no que el equipo juega en una caja.
      ctx.save();
      ctx.setLineDash([7, 7]);
      ctx.strokeStyle = 'rgba(255,255,255,.45)';
      ctx.beginPath();
      ctx.moveTo(m, H - m); ctx.lineTo(W - m, H - m);
      ctx.stroke();
      ctx.restore();
    }
  };

  Pizarra.prototype._punto = function (x, y) {
    var ctx = this.ctx;
    ctx.beginPath();
    ctx.arc(x, y, 2.5, 0, 2 * Math.PI);
    ctx.fillStyle = 'rgba(255,255,255,.85)';
    ctx.fill();
  };

  // ── Dibujo de los elementos ───────────────────────────────────────────────
  Pizarra.prototype.pintarElemento = function (e) {
    var ctx = this.ctx, meta = TIPOS[e.tipo] || TIPOS.jugador;
    //  Se dibuja alrededor del cero y se mueve el lienzo: así, con el campo
    //  tumbado, basta girar aquí para que dorsales y nombres salgan derechos.
    var x = 0, y = 0, r = meta.r;

    ctx.save();
    ctx.translate(e.x * this.W, e.y * this.H);
    if (this.girado) { ctx.rotate(-Math.PI / 2); }
    ctx.scale(this.k, this.k);
    ctx.shadowColor = 'rgba(0,0,0,.35)';
    ctx.shadowBlur = 4;
    ctx.shadowOffsetY = 2;

    if (e.tipo === 'cono') {
      ctx.beginPath();
      ctx.moveTo(x, y - r);
      ctx.lineTo(x + r * 0.85, y + r * 0.7);
      ctx.lineTo(x - r * 0.85, y + r * 0.7);
      ctx.closePath();
      ctx.fillStyle = meta.color;
      ctx.fill();
    } else if (e.tipo === 'pica') {
      ctx.fillStyle = meta.color;
      ctx.fillRect(x - 2, y - r, 4, r * 2);
      ctx.beginPath();
      ctx.ellipse(x, y + r, 7, 3, 0, 0, 2 * Math.PI);
      ctx.fillStyle = 'rgba(0,0,0,.25)';
      ctx.fill();
    } else if (e.tipo === 'miniporteria') {
      ctx.strokeStyle = meta.color;
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      ctx.moveTo(x - r, y + 5); ctx.lineTo(x - r, y - 5);
      ctx.lineTo(x + r, y - 5); ctx.lineTo(x + r, y + 5);
      ctx.stroke();
    } else if (e.tipo === 'aro') {
      ctx.strokeStyle = meta.color;
      ctx.lineWidth = 3;
      ctx.beginPath();
      ctx.ellipse(x, y, r, r * 0.55, 0, 0, 2 * Math.PI);
      ctx.stroke();
    } else if (e.tipo === 'balon') {
      //  Blanco con borde y un pentágono dentro. Antes era un círculo blanco
      //  con un punto: sobre el césped se leía como una mancha, y encima de
      //  una ficha clara desaparecía del todo.
      ctx.beginPath();
      ctx.arc(x, y, r, 0, 2 * Math.PI);
      ctx.fillStyle = '#fff';
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.lineWidth = 1.6;
      ctx.strokeStyle = '#111827';
      ctx.stroke();
      ctx.beginPath();
      for (var p = 0; p < 5; p++) {
        var ang = -Math.PI / 2 + p * 2 * Math.PI / 5;
        var px = x + r * 0.52 * Math.cos(ang), py = y + r * 0.52 * Math.sin(ang);
        if (p === 0) { ctx.moveTo(px, py); } else { ctx.lineTo(px, py); }
      }
      ctx.closePath();
      ctx.fillStyle = '#111827';
      ctx.fill();
    } else if (e.tipo === 'texto') {
      ctx.shadowColor = 'transparent';
      var txt = String(e.n || 'Texto');
      ctx.font = '700 13px -apple-system, Segoe UI, Roboto, sans-serif';
      var an = ctx.measureText(txt).width + 14;
      ctx.fillStyle = 'rgba(17,24,39,.82)';
      ctx.beginPath();
      //  `roundRect` es de Safari 16 en adelante. En uno anterior lanza, y
      //  como esto corre dentro del bucle de pintado, un throw aquí deja el
      //  campo entero en blanco. La esquina cuadrada se nota mucho menos.
      if (ctx.roundRect) {
        ctx.roundRect(x - an / 2, y - 11, an, 22, 6);
      } else {
        ctx.rect(x - an / 2, y - 11, an, 22);
      }
      ctx.fill();
      ctx.fillStyle = '#fff';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(txt, x, y + 1);
      ctx.restore();
      return;
    } else {
      ctx.beginPath();
      ctx.arc(x, y, r, 0, 2 * Math.PI);
      ctx.fillStyle = meta.color;
      ctx.fill();
      ctx.shadowColor = 'transparent';
      ctx.lineWidth = 2;
      ctx.strokeStyle = 'rgba(255,255,255,.9)';
      ctx.stroke();
    }

    ctx.shadowColor = 'transparent';
    if (e.n !== '' && e.n !== undefined && e.n !== null &&
        ['jugador', 'rival', 'neutro', 'portero'].indexOf(e.tipo) >= 0) {
      ctx.fillStyle = meta.texto;
      ctx.font = '700 13px -apple-system, Segoe UI, Roboto, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(String(e.n), x, y + 1);
    }
    if (e.nombre) {
      //  Blanco con filo oscuro y sin caja: once cajas tapan medio campo, y
      //  solo blanco se pierde al cruzar una línea.
      ctx.font = '700 11.5px -apple-system, Segoe UI, Roboto, sans-serif';
      ctx.textAlign = 'center';
      ctx.textBaseline = 'top';
      ctx.lineJoin = 'round';
      ctx.lineWidth = 3;
      ctx.strokeStyle = 'rgba(6,40,22,.9)';
      ctx.strokeText(e.nombre, x, y + r + 3);
      ctx.fillStyle = '#fff';
      ctx.fillText(e.nombre, x, y + r + 3);
    }
    ctx.restore();
  };

  // ── Dibujo de los trazos ──────────────────────────────────────────────────
  Pizarra.prototype.pintarTrazo = function (t) {
    var ctx = this.ctx, meta = TRAZOS[t.tipo] || TRAZOS.pase;
    var x1 = t.x1 * this.W, y1 = t.y1 * this.H;
    var x2 = t.x2 * this.W, y2 = t.y2 * this.H;
    var ang = Math.atan2(y2 - y1, x2 - x1);
    var largo = Math.hypot(x2 - x1, y2 - y1);
    if (largo < 4) return;

    ctx.save();
    ctx.strokeStyle = meta.color;
    var g = this.grande ? this.k : 1;      // en el proyector, la raya también crece
    ctx.lineWidth = meta.ancho * g;
    ctx.lineCap = 'round';
    ctx.shadowColor = 'rgba(0,0,0,.4)';
    ctx.shadowBlur = 3;

    //  Se deja hueco para la cabeza de la flecha: si la línea llegara hasta
    //  el final, la cabeza quedaría montada encima y se vería un borrón. Sin
    //  flecha no hay que dejar nada y la línea llega hasta el punto.
    var fin = meta.sinPunta ? largo : largo - 11 * g;

    {
      ctx.setLineDash((meta.guion || []).map(function (v) { return v * g; }));
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x1 + Math.cos(ang) * fin, y1 + Math.sin(ang) * fin);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    if (!meta.sinPunta) {
      ctx.fillStyle = meta.color;
      ctx.beginPath();
      ctx.moveTo(x2, y2);
      ctx.lineTo(x2 - 12 * g * Math.cos(ang - 0.42), y2 - 12 * g * Math.sin(ang - 0.42));
      ctx.lineTo(x2 - 12 * g * Math.cos(ang + 0.42), y2 - 12 * g * Math.sin(ang + 0.42));
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
  };

  Pizarra.prototype.pintarZona = function (z) {
    var ctx = this.ctx;
    var x = Math.min(z.x1, z.x2) * this.W, y = Math.min(z.y1, z.y2) * this.H;
    var w = Math.abs(z.x2 - z.x1) * this.W, h = Math.abs(z.y2 - z.y1) * this.H;
    ctx.save();
    ctx.fillStyle = ctx.strokeStyle = z.color || COLORES[0];
    ctx.globalAlpha = 0.28;
    ctx.fillRect(x, y, w, h);
    ctx.globalAlpha = 0.85;
    ctx.lineWidth = 1.5;
    ctx.setLineDash([6, 5]);
    ctx.strokeRect(x, y, w, h);
    ctx.restore();
  };

  Pizarra.prototype.pintarLibre = function (l) {
    var ctx = this.ctx, W = this.W, H = this.H;
    if (l.puntos.length < 2) return;
    ctx.save();
    ctx.strokeStyle = l.color || COLORES[0];
    ctx.lineWidth = 3 * (this.grande ? this.k : 1);
    ctx.lineCap = ctx.lineJoin = 'round';
    ctx.beginPath();
    l.puntos.forEach(function (p, i) {
      if (i) { ctx.lineTo(p[0] * W, p[1] * H); } else { ctx.moveTo(p[0] * W, p[1] * H); }
    });
    ctx.stroke();
    ctx.restore();
  };

  Pizarra.prototype.pintar = function () {
    this.cancha();
    var self = this;
    //  Las zonas, debajo de todo: sombrean el césped, no a la gente.
    this.estado.zonas.forEach(function (z) { self.pintarZona(z); });
    if (this.sombreando) this.pintarZona(this.sombreando);
    this.estado.libres.forEach(function (l) { self.pintarLibre(l); });
    if (this.rayando) this.pintarLibre(this.rayando);
    this.estado.trazos.forEach(function (t) { self.pintarTrazo(t); });
    this.estado.elementos.forEach(function (e) { self.pintarElemento(e); });
    if (this.dibujando) this.pintarTrazo(this.dibujando);
  };

  // ── Interacción ───────────────────────────────────────────────────────────
  Pizarra.prototype._pos = function (ev) {
    var caja = this.c.getBoundingClientRect();
    var p = (ev.touches && ev.touches[0]) || ev;
    var sx = (p.clientX - caja.left) / caja.width;
    var sy = (p.clientY - caja.top) / caja.height;
    return this.girado ? { x: sy, y: 1 - sx } : { x: sx, y: sy };
  };

  Pizarra.prototype._elementoEn = function (p) {
    //  De arriba abajo: se coge lo último dibujado, que es lo que el dedo ve.
    for (var i = this.estado.elementos.length - 1; i >= 0; i--) {
      var e = this.estado.elementos[i];
      var meta = TIPOS[e.tipo] || TIPOS.jugador;
      var dx = (e.x - p.x) * this.W, dy = (e.y - p.y) * this.H;
      //  18 px de margen: el radio real es pequeño y un dedo no es un ratón.
      if (Math.hypot(dx, dy) <= Math.max(meta.r * this.k, 18)) return e;
    }
    return null;
  };

  Pizarra.prototype.guardarHistorial = function () {
    //  Todo lo que cambia el tablero pasa por aquí. Si está reproduciendo se
    //  corta antes: si no, se guardaban las fichas a mitad de su carrera.
    this.detener();
    this.historial.push(JSON.stringify(this.estado));
    if (this.historial.length > 40) this.historial.shift();
    if (this.op.alCambiar) this.op.alCambiar();
  };

  Pizarra.prototype.deshacer = function () {
    this.detener();
    if (!this.historial.length) return false;
    this.estado = JSON.parse(this.historial.pop());
    this.redimensionar();
    return true;
  };

  //  Suelta lo que haya a medias: al salir de la charla con el dedo puesto, la
  //  ficha cogida ya no es de este tablero.
  Pizarra.prototype._soltar = function () {
    if (this._pulsacion) { clearTimeout(this._pulsacion); this._pulsacion = null; }
    this.arrastrando = this.dibujando = this.sombreando = this.rayando = null;
  };

  Pizarra.prototype._atar = function () {
    var self = this;

    function abajo(ev) {
      if (self.reproduciendo) return;
      ev.preventDefault();
      var p = self._pos(ev);
      var h = self.herramienta;

      if (h === 'mover') {
        var e = self._elementoEn(p);
        if (e) {
          self.guardarHistorial();
          self.arrastrando = e;
          self._salida = { x: e.x, y: e.y, px: p.x, py: p.y };
          //  Pulsación larga sobre una ficha: cambiarle el dorsal o el texto.
          //  Sin esto los números eran los que salieran y un rótulo no se
          //  podía corregir nunca. En el móvil no hay doble clic ni menú.
          self._pulsacion = setTimeout(function () {
            //  En la charla no: la ventana del dorsal saca al navegador de la
            //  pantalla completa delante de todo el equipo.
            if (self.grande) return;
            self.arrastrando = null;
            self._pulsacion = null;
            e.x = self._salida.x; e.y = self._salida.y;
            self.historial.pop();        // no se ha movido: nada que deshacer
            self.renombrar(e);
          }, 620);
        }
        return;
      }
      if (h === 'borrar') {
        var v = self._elementoEn(p);
        self.guardarHistorial();
        if (v) {
          self.estado.elementos = self.estado.elementos.filter(function (x) { return x !== v; });
        } else {
          //  Sin elemento debajo se borra el trazo más cercano: si no, la
          //  goma solo serviría para la mitad de lo que hay en el campo.
          var cerca = self._trazoCercaDe(p);
          var raya = cerca ? null : self._libreCercaDe(p);
          var zona = (cerca || raya) ? null : self._zonaEn(p);
          if (cerca) {
            self.estado.trazos = self.estado.trazos.filter(function (x) { return x !== cerca; });
          } else if (raya) {
            self.estado.libres = self.estado.libres.filter(function (x) { return x !== raya; });
          } else if (zona) {
            self.estado.zonas = self.estado.zonas.filter(function (x) { return x !== zona; });
          }
        }
        self.pintar();
        return;
      }
      if (h === 'trazo') {
        self.dibujando = { id: nuevoId(), tipo: self.trazoActual,
                           x1: p.x, y1: p.y, x2: p.x, y2: p.y };
        return;
      }
      if (h === 'zona') {
        self.sombreando = { id: nuevoId(), color: self.colorActual,
                            x1: acotar(p.x), y1: acotar(p.y), x2: acotar(p.x), y2: acotar(p.y) };
        return;
      }
      if (h === 'lapiz') {
        self.rayando = { id: nuevoId(), color: self.colorActual,
                         puntos: [[acotar(p.x), acotar(p.y)]] };
        return;
      }
      //  Cualquier otra herramienta es un elemento que se pone donde se toca.
      self.guardarHistorial();
      var puesto = elemento(h, p.x, p.y, self._siguienteNumero(h));
      //  Un rótulo sin texto es un rectángulo que pone «Texto» y no hay forma
      //  de cambiarlo: se pregunta al ponerlo. Si no escribe nada, no se pone
      //  —mejor eso que dejarle basura en el campo.
      if (h === 'texto') {
        var escrito = (global.prompt('¿Qué pone el rótulo?', '') || '').trim();
        if (!escrito) { self.historial.pop(); return; }
        puesto.n = escrito.slice(0, 24);
      }
      self.estado.elementos.push(puesto);
      self.pintar();
      if (self.op.alPoner) self.op.alPoner(h);
    }

    function mueve(ev) {
      if (self.reproduciendo) return;
      if (self.arrastrando) {
        ev.preventDefault();
        var p = self._pos(ev);
        //  Si el dedo se movió, ya no es una pulsación larga: es un arrastre.
        //  Se mide desde donde se POSÓ el dedo. Midiendo desde la ficha, que
        //  lo va siguiendo, un arrastre lento nunca sumaba 7 px y a mitad de
        //  camino saltaba la pregunta del dorsal.
        if (self._pulsacion) {
          if (Math.hypot((p.x - self._salida.px) * self.W,
                         (p.y - self._salida.py) * self.H) <= 7) return;
          clearTimeout(self._pulsacion);
          self._pulsacion = null;
        }
        self.arrastrando.x = Math.max(0.02, Math.min(0.98, p.x));
        self.arrastrando.y = Math.max(0.02, Math.min(0.98, p.y));
        self.pintar();
      } else if (self.dibujando) {
        ev.preventDefault();
        var q = self._pos(ev);
        self.dibujando.x2 = q.x;
        self.dibujando.y2 = q.y;
        self.pintar();
      } else if (self.sombreando) {
        ev.preventDefault();
        var z = self._pos(ev);
        self.sombreando.x2 = acotar(z.x);
        self.sombreando.y2 = acotar(z.y);
        self.pintar();
      } else if (self.rayando) {
        ev.preventDefault();
        var l = self._pos(ev), ps = self.rayando.puntos, u = ps[ps.length - 1];
        //  Un punto cada 4 px: el dedo manda cientos y todos acaban en la base.
        if (Math.hypot((l.x - u[0]) * self.W, (l.y - u[1]) * self.H) >= 4) {
          ps.push([acotar(l.x), acotar(l.y)]);
          self.pintar();
        }
      }
    }

    function arriba() {
      if (self._pulsacion) {
        //  Ni se movió ni se esperó: fue un toque. No ha cambiado nada, así
        //  que la entrada del historial sobra.
        clearTimeout(self._pulsacion);
        self._pulsacion = null;
        var tocada = self.arrastrando;
        self.arrastrando = null;
        self.historial.pop();
        if (tocada && self.op.alTocar && !self.grande) { self.op.alTocar(tocada); }
        return;
      }
      if (self.sombreando) {
        var z = self.sombreando;
        self.sombreando = null;
        if (Math.abs(z.x2 - z.x1) * self.W > 12 && Math.abs(z.y2 - z.y1) * self.H > 12) {
          self.guardarHistorial();
          self.estado.zonas.push(z);
        }
        self.pintar();
      }
      if (self.rayando) {
        var l = self.rayando;
        self.rayando = null;
        if (l.puntos.length > 1) {
          self.guardarHistorial();
          self.estado.libres.push(l);
        }
        self.pintar();
      }
      if (self.dibujando) {
        var t = self.dibujando;
        self.dibujando = null;
        if (Math.hypot((t.x2 - t.x1) * self.W, (t.y2 - t.y1) * self.H) > 14) {
          self.guardarHistorial();
          self.estado.trazos.push(t);
        }
        self.pintar();
      }
      self.arrastrando = null;
    }

    this.c.addEventListener('mousedown', abajo);
    this.c.addEventListener('touchstart', abajo, { passive: false });
    global.addEventListener('mousemove', mueve);
    global.addEventListener('touchmove', mueve, { passive: false });
    global.addEventListener('mouseup', arriba);
    global.addEventListener('touchend', arriba);
    global.addEventListener('resize', function () { self.redimensionar(); });
  };

  /*  Cambiarle el dorsal a una ficha o el texto a un rótulo. Es un `prompt`
      y no una ventana propia a posta: en el campo, con una mano y el sol de
      frente, el teclado del sistema es lo más rápido que hay.  */
  Pizarra.prototype.renombrar = function (e) {
    var esRotulo = e.tipo === 'texto';
    var actual = (e.n === undefined || e.n === null) ? '' : String(e.n);
    var puesto = global.prompt(
      esRotulo ? '¿Qué pone el rótulo?' : 'Dorsal o inicial de la ficha:', actual);
    if (puesto === null) return;
    this.guardarHistorial();
    e.n = puesto.trim().slice(0, esRotulo ? 24 : 3);
    this.pintar();
    if (this.op.alRenombrar) this.op.alRenombrar(e);
  };


  Pizarra.prototype._trazoCercaDe = function (p) {
    var mejor = null, mejorD = 0.05;
    this.estado.trazos.forEach(function (t) {
      //  Distancia del punto al segmento, en coordenadas relativas.
      var vx = t.x2 - t.x1, vy = t.y2 - t.y1;
      var largo2 = vx * vx + vy * vy;
      var u = largo2 ? Math.max(0, Math.min(1, ((p.x - t.x1) * vx + (p.y - t.y1) * vy) / largo2)) : 0;
      var d = Math.hypot(p.x - (t.x1 + u * vx), p.y - (t.y1 + u * vy));
      if (d < mejorD) { mejorD = d; mejor = t; }
    });
    return mejor;
  };

  Pizarra.prototype._libreCercaDe = function (p) {
    var self = this, mejor = null, mejorD = 16;
    this.estado.libres.forEach(function (l) {
      l.puntos.forEach(function (q) {
        var d = Math.hypot((q[0] - p.x) * self.W, (q[1] - p.y) * self.H);
        if (d < mejorD) { mejorD = d; mejor = l; }
      });
    });
    return mejor;
  };

  Pizarra.prototype._zonaEn = function (p) {
    for (var i = this.estado.zonas.length - 1; i >= 0; i--) {
      var z = this.estado.zonas[i];
      if (p.x >= Math.min(z.x1, z.x2) && p.x <= Math.max(z.x1, z.x2) &&
          p.y >= Math.min(z.y1, z.y2) && p.y <= Math.max(z.y1, z.y2)) return z;
    }
    return null;
  };

  Pizarra.prototype._siguienteNumero = function (tipo) {
    if (['jugador', 'rival', 'neutro', 'portero'].indexOf(tipo) < 0) return '';
    //  El siguiente al MAYOR, no «cuántos hay». Contando, al borrar al 2 y
    //  añadir otro salía un segundo 3: dos fichas con el mismo dorsal en el
    //  campo, que es justo lo que una pizarra no puede permitirse.
    var alto = 0;
    this.estado.elementos.forEach(function (e) {
      if (e.tipo !== tipo) return;
      var n = parseInt(e.n, 10);
      if (!isNaN(n) && n > alto) alto = n;
    });
    return alto + 1;
  };

  // ── Acciones ──────────────────────────────────────────────────────────────
  Pizarra.prototype.aplicarFormacion = function (nombre) {
    var puntos = FORMACIONES[nombre] || FORMACIONES['4-4-2'];
    this.guardarHistorial();
    //  Se quitan solo los propios: los rivales, conos y balones que ya estaban
    //  puestos no tienen por qué desaparecer al probar otra formación.
    this.estado.elementos = this.estado.elementos.filter(function (e) {
      return e.tipo !== 'jugador' && e.tipo !== 'portero';
    });
    var self = this;
    puntos.forEach(function (p, i) {
      self.estado.elementos.push(elemento(i === 0 ? 'portero' : 'jugador', p[0], p[1], i + 1));
    });
    this.estado.formacion = nombre;
    this.estado.cancha = 'completa';
    this.redimensionar();
  };

  // ── El once y el rival ────────────────────────────────────────────────────
  /*  Coloca a uno de los dos equipos en su mitad: el propio abajo, atacando
      hacia arriba, y el rival enfrente.

      Las fichas que ya están se MUEVEN, no se cambian por otras nuevas: así se
      defiende en 4-4-2 y se ataca en 4-3-3 con los mismos once nombres, y las
      demás fases siguen sabiendo quién es cada uno.  */
  Pizarra.prototype.colocarEquipo = function (bando, nombre) {
    var puntos = FORMACIONES[nombre];
    if (!puntos) return;
    this.guardarHistorial();
    var e = this.estado, rival = bando === 'rival';

    var suyos = e.elementos.filter(function (x) {
      return rival ? x.tipo === 'rival' : (x.tipo === 'jugador' || x.tipo === 'portero');
    });
    var otros = e.elementos.filter(function (x) { return suyos.indexOf(x) < 0; });
    if (!rival) {
      var meta = suyos.filter(function (x) { return x.tipo === 'portero'; })[0] ||
                 elemento('portero', 0, 0, 1);
      suyos = [meta].concat(suyos.filter(function (x) { return x.tipo === 'jugador'; }));
    }
    suyos = suyos.slice(0, puntos.length);
    var usados = {};
    suyos.forEach(function (x) { usados[x.n] = true; });
    for (var n = 1; suyos.length < puntos.length; n++) {
      if (!usados[n]) { suyos.push(elemento(rival ? 'rival' : 'jugador', 0, 0, n)); }
    }
    suyos.forEach(function (x, i) {
      //  La formación va de .08 (portero) a .82 (punta) y ocupa el campo
      //  entero; con dos equipos, cada uno cabe en su mitad.
      var d = (puntos[i][1] - .08) / .74 * .38;
      x.x = rival ? 1 - puntos[i][0] : puntos[i][0];
      x.y = rival ? .06 + d : .93 - d;
    });
    e.elementos = rival ? suyos.concat(otros) : otros.concat(suyos);
    if (rival) { e.formacionRival = nombre; } else { e.formacion = nombre; }
    e.cancha = 'completa';
    this.redimensionar();
  };

  Pizarra.prototype.quitarRival = function () {
    this.guardarHistorial();
    this.estado.elementos = this.estado.elementos.filter(function (x) { return x.tipo !== 'rival'; });
    this.estado.formacionRival = '';
    this.pintar();
  };

  Pizarra.prototype.propios = function () {
    return this.estado.elementos.filter(function (x) {
      return x.tipo === 'jugador' || x.tipo === 'portero';
    });
  };

  /*  Cómo se lee cada uno en el campo: el nombre de pila, y con la inicial del
      apellido si hay dos iguales. El completo no cabe con cinco en el medio.  */
  function nombreCorto(j, plantilla) {
    var partes = String(j.nombre).trim().split(/\s+/);
    var pila = partes[0];
    var repetido = plantilla.some(function (o) {
      return o.id !== j.id &&
             String(o.nombre).trim().split(/\s+/)[0].toLowerCase() === pila.toLowerCase();
    });
    if (pila.length > 10) { pila = pila.slice(0, 9) + '…'; }
    return repetido && partes[1] ? pila + ' ' + partes[1].charAt(0) + '.' : pila;
  }

  function vestir(ficha, j, plantilla) {
    ficha.nombre = nombreCorto(j, plantilla);
    ficha.ref = j.id;
    ficha.n = j.dorsal || '';
  }

  /*  Pone a un jugador en una ficha. Si ya estaba en otra, se cambian el sitio:
      nadie juega en dos posiciones a la vez.  */
  Pizarra.prototype.ponerJugador = function (ficha, j, plantilla) {
    this.guardarHistorial();
    var donde = this.propios().filter(function (x) { return x.ref === j.id && x !== ficha; })[0];
    if (donde) {
      if (ficha.nombre) {
        donde.nombre = ficha.nombre; donde.ref = ficha.ref; donde.n = ficha.n;
      } else {
        delete donde.nombre; delete donde.ref; donde.n = '';
      }
    }
    vestir(ficha, j, plantilla);
    this.pintar();
  };

  Pizarra.prototype.quitarJugador = function (ficha) {
    this.guardarHistorial();
    delete ficha.nombre; delete ficha.ref;
    ficha.n = '';
    this.pintar();
  };

  /*  Reparte la plantilla por posición. Es un punto de partida, no una
      alineación: por eso no pone a un portero de lateral ni a un delantero en
      la portería — ese hueco se queda sin nombre, que es lo que hay que ver.
      Devuelve cuántos ha colocado.  */
  Pizarra.prototype.repartirPlantilla = function (plantilla) {
    var fichas = this.propios();
    var lineas = String(this.estado.formacion || '').split('-').map(Number);
    var familias = [];
    lineas.forEach(function (n, i) {
      for (var k = 0; k < n; k++) {
        familias.push(i === 0 ? 'Defensa' :
                      (i === lineas.length - 1 ? 'Delantero' : 'Mediocampista'));
      }
    });
    var portero = fichas.filter(function (x) { return x.tipo === 'portero'; });
    var campo = fichas.filter(function (x) { return x.tipo !== 'portero'; });

    var pares = [];
    function anotar(f, familia) {
      plantilla.forEach(function (j, orden) {
        var pos = String(j.posicion || '').toLowerCase(), v = 0;
        if ((familia === 'Portero') !== (j.familia === 'Portero')) return;
        if (j.familia === familia) { v += 10; }
        //  Sin delanteros abiertos, el extremo juega en la banda del medio: en un
        //  4-4-2 no es el segundo punta.
        else if (familia === 'Mediocampista' && pos.indexOf('extremo') >= 0 &&
                 (f.x > .7 || f.x < .3)) { v += 10; }
        var der = pos.indexOf('derech') >= 0, izq = pos.indexOf('izquierd') >= 0;
        var banda = der || izq || /lateral|extremo/.test(pos);
        if (f.x > .7) { v += der ? 4 : (izq ? -3 : (banda ? 2 : 0)); }
        else if (f.x < .3) { v += izq ? 4 : (der ? -3 : (banda ? 2 : 0)); }
        else { v += banda ? -2 : 2; }
        pares.push({ f: f, j: j, v: v, orden: orden });
      });
    }
    portero.forEach(function (f) { anotar(f, 'Portero'); });
    campo.forEach(function (f, i) { anotar(f, familias[i] || 'Mediocampista'); });
    pares.sort(function (a, b) { return b.v - a.v || a.orden - b.orden; });

    this.guardarHistorial();
    fichas.forEach(function (f) { delete f.nombre; delete f.ref; f.n = ''; });
    var puestos = {}, n = 0;
    pares.forEach(function (p) {
      if (p.f.ref || puestos[p.j.id]) return;
      vestir(p.f, p.j, plantilla);
      puestos[p.j.id] = true;
      n++;
    });
    this.pintar();
    return n;
  };

  Pizarra.prototype.limpiar = function () {
    this.guardarHistorial();
    this.estado.elementos = [];
    this.estado.trazos = [];
    this.estado.momentos = [];
    this.estado.zonas = [];
    this.estado.libres = [];
    this.estado.fases = {};
    this.pintar();
  };

  Pizarra.prototype.borrarTrazos = function () {
    this.guardarHistorial();
    this.estado.trazos = [];
    this.estado.zonas = [];
    this.estado.libres = [];
    this.pintar();
  };

  Pizarra.prototype.cambiarCancha = function (clave) {
    if (!CANCHAS[clave]) return;
    this.guardarHistorial();
    this.estado.cancha = clave;
    this.redimensionar();
  };

  // ══════════════════════════════════════════════════════════════════════════
  //  ANIMACIÓN — el motor de siempre
  //
  //  Mismo suavizado, misma duración por tramo y misma regla de dejar el
  //  tablero como estaba al acabar. Lo ÚNICO que cambió: antes emparejaba los
  //  elementos por su posición en el array y ahora los empareja por `id`, para
  //  que añadir un cono a mitad de la jugada no descoloque a todo el mundo.
  // ══════════════════════════════════════════════════════════════════════════
  Pizarra.prototype.capturarMomento = function () {
    this.estado.momentos = this.estado.momentos || [];
    if (this.estado.momentos.length >= 20) return false;
    this.guardarHistorial();       // si no, deshacer lo anterior se llevaba el momento
    this.estado.momentos.push({
      elementos: this.estado.elementos.map(function (e) {
        return { id: e.id, x: e.x, y: e.y };
      })
    });
    return true;
  };

  Pizarra.prototype.irAMomento = function (i) {
    var m = (this.estado.momentos || [])[i];
    if (!m) return;
    this.guardarHistorial();
    var por = {};
    m.elementos.forEach(function (e) { por[e.id] = e; });
    this.estado.elementos.forEach(function (e) {
      if (por[e.id]) { e.x = por[e.id].x; e.y = por[e.id].y; }
    });
    this.pintar();
  };

  Pizarra.prototype.borrarMomento = function (i) {
    this.guardarHistorial();
    this.estado.momentos.splice(i, 1);
  };

  Pizarra.prototype.reproducir = function (alTerminar) {
    var self = this;
    var ms = this.estado.momentos || [];
    if (ms.length < 2 || this.reproduciendo) return false;

    this.reproduciendo = true;
    //  Se guardan solo las POSICIONES, no los objetos. Devolver el array
    //  entero cambiaba la identidad de cada elemento al acabar, y cualquier
    //  cosa que tuviera cogida una ficha —la que se está arrastrando, sin ir
    //  más lejos— se quedaba apuntando a un objeto que ya no está en el
    //  tablero. Se mueven los mismos de siempre y punto.
    var antes = {};
    this.estado.elementos.forEach(function (e) { antes[e.id] = { x: e.x, y: e.y }; });

    //  Lo necesita `detener`, para cortar a mitad y dejarlo todo en su sitio.
    var corte = this._corte;
    this._alCortar = function () {
      self.reproduciendo = false;
      self.estado.elementos.forEach(function (e) {
        if (antes[e.id]) { e.x = antes[e.id].x; e.y = antes[e.id].y; }
      });
      if (alTerminar) alTerminar();
    };

    var DURACION = 1100;                 // ms por tramo
    var tramo = 0;
    var inicio = performance.now();

    function paso(ahora) {
      if (corte !== self._corte) return;
      var t = Math.min(1, (ahora - inicio) / DURACION);
      // Suavizado: arranca y frena despacio, como se mueve un jugador.
      var e = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;

      var a = {}, b = {};
      ms[tramo].elementos.forEach(function (x) { a[x.id] = x; });
      ms[tramo + 1].elementos.forEach(function (x) { b[x.id] = x; });

      self.estado.elementos.forEach(function (el) {
        var de = a[el.id], hacia = b[el.id] || de;
        if (!de) return;               // apareció después: se queda quieto
        el.x = de.x + (hacia.x - de.x) * e;
        el.y = de.y + (hacia.y - de.y) * e;
      });
      self.pintar();

      if (t < 1) {
        requestAnimationFrame(paso);
      } else if (tramo + 2 < ms.length) {
        tramo++;
        inicio = performance.now();
        requestAnimationFrame(paso);
      } else {
        self.reproduciendo = false;
        // Se deja como estaba antes de reproducir: reproducir no es editar.
        self.estado.elementos.forEach(function (e) {
          if (antes[e.id]) { e.x = antes[e.id].x; e.y = antes[e.id].y; }
        });
        self.pintar();
        if (alTerminar) alTerminar();
      }
    }
    requestAnimationFrame(paso);
    return true;
  };

  Pizarra.prototype.detener = function () {
    if (!this.reproduciendo) return;
    this._corte++;
    this._alCortar();
  };

  global.Pizarra = Pizarra;
})(window);
