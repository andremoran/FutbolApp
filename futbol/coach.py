# -*- coding: utf-8 -*-
"""
futbol/coach.py — Las 5 pestañas del ENTRENADOR.

Inicio · Equipo · Agenda · Táctica · IA, en el orden de
navigation/CoachTabNavigator.tsx.

La plantilla del equipo vive en `fut_plantilla` (entrenador ↔ jugador). El
código con el que un jugador se une es el `codigo_equipo` del entrenador, que
se genera al darse de alta.
"""
import base64
import logging
from datetime import date, timedelta
from functools import wraps

from flask import render_template, redirect, url_for, abort, request, Response
from flask_login import login_required, current_user

import roles

from . import bp, charla, db

logger = logging.getLogger(__name__)


def solo_entrenador(f):
    @wraps(f)
    @login_required
    def wrapper(*a, **kw):
        if getattr(current_user, 'role', '') != 'especialista':
            return redirect(url_for('futbol.inicio'))
        return f(*a, **kw)
    return wrapper


def _hay_perfil_dinamico(player_ids, manual_ids):
    """¿Hay alguien del equipo con el Perfil Dinámico ya cargado?

    Vale para marcar «evaluá a un jugador»: un jugador dado de alta con sus
    18 atributos está evaluado, aunque nunca se le haya tomado una prueba.
    """
    for columna, ids in (('player_id', player_ids), ('manual_player_id', manual_ids)):
        if not ids:
            continue
        filas = db.q(
            lambda c=columna, i=ids: db.sb().table('fut_attributes').select('id')
            .in_(c, i).not_.is_('overall', 'null').limit(1).execute().data or [],
            [], 'perfil dinamico')
        if filas:
            return True
    return False


# ═══════════════════════ 1. INICIO (dashboard) ═══════════════════════
@bp.route('/coach')
@solo_entrenador
def c_inicio():
    """El tablero del entrenador, con la misma estructura que CoachDashboardScreen.

    Orden de la app original, de arriba abajo: código de equipo · tres cifras
    (Plantel, Activos, Partidos) · solicitudes pendientes si las hay ·
    Evaluaciones · Salud mental · Estado físico promedio · Cuerpo técnico.
    """
    import roles

    uid = db.equipo_id(current_user.id)
    equipo = db.equipo_del_entrenador(uid)
    jugadores = db.jugadores_del_entrenador(uid)
    hoy = date.today()
    ids = [j['id'] for j in jugadores]

    # ── Activos hoy: quien marcó al menos un hábito ──
    activos = 0
    if ids:
        marcas = db.q(
            lambda: db.sb().table('fut_habit_completions').select('player_id')
            .in_('player_id', ids).eq('fecha', hoy.isoformat())
            .eq('hecho', True).execute().data or [], [], 'activos hoy')
        activos = len({m['player_id'] for m in marcas})

    n_partidos = len(db.rows('fut_matches', 'partidos', coach_id=uid) or [])

    # ── Primeros pasos (onboarding) ──
    #  Se marcan con datos reales, nunca a mano: igual que SetupChecklist.tsx
    #  de la app original. Basta con saber si existe al menos uno, de ahi el
    #  _limit=1 en vez de traerse la tabla entera para contarla.
    #
    #  Cuentan los jugadores SIN CUENTA: son jugadores del equipo igual, y con
    #  la plantilla llena de ellos el paso seguia sin marcarse.
    manuales = db.rows('fut_manual_players', 'manuales inicio',
                       coach_id=uid, activo=True) or []
    n_plantilla = len(jugadores) + len(manuales)

    #  «Evaluado» es cualquiera de las tres formas de evaluar que tiene la app,
    #  no solo las pruebas fisicas con baremo: tambien la evaluacion de los 18
    #  atributos (que es la que se hace desde la ficha del jugador) y el alta
    #  con Perfil Dinamico de un jugador sin cuenta.
    hay_evaluacion = bool(
        db.rows('fut_eval_results', 'primeros pasos', coach_id=uid, _limit=1)
        or db.rows('fut_evaluations', 'primeros pasos', coach_id=uid, _limit=1)
        or _hay_perfil_dinamico(ids, [m['id'] for m in manuales]))

    hay_evento = bool(db.rows('fut_events', 'primeros pasos',
                              coach_id=uid, _limit=1))

    #  Los primeros pasos son OTROS en cada segmento, porque el destino es otro:
    #  el semipro no llega a ninguna parte sin decir antes contra qué se mide, y
    #  el colegio necesita la talla para saber cuánta carga aguanta cada chico.
    #  Ver futbol/segmentos.py › PASOS.
    #
    #  Cada señal se calcula SOLO si el segmento la pide: son consultas a
    #  Supabase y ninguna vale para los tres.
    from . import segmentos as seg
    segmento = seg.del_entrenador(uid)
    pasos = seg.pasos(segmento)
    piden = {p['clave'] for p in pasos}

    señales = {'plantilla': n_plantilla > 0,
               'evaluacion': hay_evaluacion,
               'evento': hay_evento}
    if 'nivel' in piden:
        eq_ctx = db.one('fut_teams', 'ctx pasos', coach_id=uid) or {}
        señales['nivel'] = ((eq_ctx.get('categoria_edad') or 'general') != 'general'
                            or (eq_ctx.get('nivel') or 'general') != 'general')
    if 'talla' in piden:
        señales['talla'] = bool(db.rows('fut_eval_results', 'talla pasos',
                                        coach_id=uid, test_clave='antropometria',
                                        _limit=1))
    if 'microciclo' in piden:
        señales['microciclo'] = bool(db.rows('fut_microcycles', 'micro pasos',
                                             coach_id=uid, _limit=1))

    pasos = [dict(p, hecho=bool(señales.get(p['clave'])), url=url_for(p['ruta']))
             for p in pasos]

    # ── Estado físico promedio ──
    #  Sale del AUTOINFORME del jugador (fut_player_profile), igual que en la
    #  app original. NO tiene nada que ver con las respuestas del check-in de
    #  bienestar, que el entrenador no ve nunca.
    estado, n_reportan = [], 0
    if ids:
        perfiles = db.q(
            lambda: db.sb().table('fut_player_profile')
            .select('user_id, energia, motivacion, estado_fisico')
            .in_('user_id', ids).execute().data or [], [], 'estado equipo')
        for etiqueta, campo, icono, color in (
                ('Energía', 'energia', '⚡', '#f59e0b'),
                ('Motivación', 'motivacion', '💗', '#ec4899'),
                ('Estado físico', 'estado_fisico', '📈', '#10b981')):
            valores = [p[campo] for p in perfiles if p.get(campo) is not None]
            if valores:
                estado.append({'etiqueta': etiqueta, 'icono': icono, 'color': color,
                               'valor': round(sum(valores) / len(valores))})
        n_reportan = len([p for p in perfiles
                          if any(p.get(c) is not None
                                 for c in ('energia', 'motivacion', 'estado_fisico'))])

    # ── Solicitudes pendientes ──
    from .equipo import solicitudes_pendientes
    solicitudes = solicitudes_pendientes(uid)

    # ── Cuerpo técnico ──
    cuerpo = db.cuerpo_tecnico(uid)
    for m in cuerpo:
        m['yo'] = str(m['id']) == str(current_user.id)

    proximos = db.eventos_equipo(uid, desde=hoy.isoformat(),
                                 hasta=(hoy + timedelta(days=14)).isoformat())
    for e in proximos:
        e['_fecha'] = db.parse_fecha(e.get('fecha'))

    return render_template('c_inicio.html',
                           tab_activa='inicio',
                           equipo=equipo,
                           codigo=db.codigo_equipo(uid),
                           jugadores=jugadores,
                           # La cifra «Plantel» y el primer paso cuentan a todos,
                           # tengan cuenta o no: son la plantilla del equipo.
                           n_jugadores=n_plantilla,
                           activos=activos,
                           n_partidos=n_partidos,
                           estado=estado,
                           n_reportan=n_reportan,
                           solicitudes=solicitudes,
                           cuerpo=cuerpo,
                           eventos=proximos[:3],
                           hay_evaluacion=hay_evaluacion,
                           hay_evento=hay_evento,
                           pasos=pasos,
                           segmento=seg.meta(segmento),
                           objetivos=seg.objetivos(segmento),
                           es_pro=roles.es_pro(current_user),
                           es_principal=roles.es_principal(current_user))


@bp.route('/coach/equipo/editar')
@solo_entrenador
def c_equipo_editar():
    """Segmento + datos del equipo + nivel competitivo (TeamLevelConfigModal.tsx).

    Las tres cosas que definen a un equipo, en una sola pantalla y en orden de
    importancia:

      · el SEGMENTO decide la periodización, el vocabulario y los objetivos
        de toda la cuenta (ver futbol/segmentos.py);
      · el nivel y la categoría de edad deciden contra qué baremo se puntúan
        las pruebas físicas (ver tests_catalogo.py).
    """
    from . import segmentos as seg
    from . import tests_catalogo as cat
    from .evaluaciones import contexto_equipo

    uid = db.equipo_id(current_user.id)
    edad, nivel = contexto_equipo(uid)
    actual = seg.del_entrenador(uid)
    #  La realidad y los objetivos van al navegador para poder pintarlos al
    #  vuelo mientras el entrenador compara los tres, antes de guardar nada.
    resumen = {s['clave']: {'realidad': s['realidad'],
                            'objetivos': [list(o) for o in seg.objetivos(s['clave'])]}
               for s in seg.SEGMENTOS}
    return render_template('c_equipo_editar.html',
                           hide_tabbar=True,
                           equipo=db.equipo_del_entrenador(uid),
                           segmentos=seg.SEGMENTOS,
                           segmento_actual=actual,
                           segmento_meta=seg.meta(actual),
                           segmentos_json=resumen,
                           #  La etiqueta bonita del baremo que se aplica solo,
                           #  para poder decirlo en pantalla sin que el
                           #  entrenador tenga que configurar nada.
                           nivel_sugerido_etiqueta=dict(
                               (c, e) for c, e, _ in cat.NIVELES_COMPETITIVOS
                           ).get(seg.nivel_sugerido(actual), 'General'),
                           categorias=cat.CATEGORIAS_EDAD,
                           niveles=cat.NIVELES_COMPETITIVOS,
                           ctx_edad=edad, ctx_nivel=nivel)


# ═══════════════════════ 2. EQUIPO ═══════════════════════
def _edad_de(anio_nacimiento):
    if not anio_nacimiento:
        return None
    return max(0, date.today().year - int(anio_nacimiento))


def _ficha_equipo(coach_id, semana_actual, alertas_por_dueno, *, player_id=None,
                  manual_player_id=None, nombre, posicion, dorsal, anio_nacimiento,
                  foto=None, activo=True, subida=None, fila=None, historial=None):
    """Arma la tarjeta de un jugador (con o sin cuenta) para la pantalla
    Equipo: overall/potencial, cambio semanal y alerta principal — mismos
    datos que TeamPlayersScreen.tsx, calculados en futbol/db.py.

    `fila` e `historial` los trae quien pinta la lista entera, de una vez
    (`db.atributos_de_varios` / `db.historial_de_varios`). Si no llegan, se
    piden aquí: así esta función sigue valiendo para una tarjeta suelta.
    """
    if fila is None or historial is None:
        fila = db.fila_atributos(player_id, manual_player_id) or {}
        historial = db.rows('fut_attribute_history', 'historial equipo',
                            _order='semana', _desc=True,
                            **db.dueno_filtro(player_id, manual_player_id))
    ficha = db.ficha_atributos(player_id, manual_player_id, fila=fila)
    anterior = next((h for h in historial if h.get('semana') != semana_actual), None)
    delta = 0
    if ficha['_tiene_perfil'] and anterior and anterior.get('overall') is not None:
        delta = ficha['overall'] - anterior['overall']

    clave = str(player_id or manual_player_id)
    alertas = alertas_por_dueno.get(clave, [])
    # Las graves primero, como en la app: si solo caben dos, que se vean esas.
    alertas.sort(key=lambda a: 0 if a.get('severidad') == 'grave' else 1)

    return {
        'id': player_id or manual_player_id,
        'tipo': 'registrado' if player_id else 'manual',
        'name': nombre, 'posicion': posicion or 'Sin posición',
        # Se muestra la posición tal cual, pero se filtra por su familia.
        'familia': db.familia_posicion(posicion),
        'dorsal': dorsal, 'edad': _edad_de(anio_nacimiento),
        #  `profile_photo` es la URL que escribe la app nativa, si la hay.
        #  `_foto` dice si tiene una subida aquí, y `_foto_v` la fecha, que va
        #  en la dirección para que al cambiarla se vea la nueva y no la que
        #  el navegador tenía guardada.
        'profile_photo': foto, 'activo': activo,
        '_foto': bool(subida), '_foto_v': str(subida or '')[:19],
        'overall': ficha['overall'], 'potencial': ficha['potencial'],
        'media_tecnica': ficha['media_tecnica'], 'media_fisica': ficha['media_fisica'],
        'media_mental': ficha['media_mental'],
        '_tiene_perfil': ficha['_tiene_perfil'], '_delta': delta,
        '_alertas': alertas,
        # Resumen semanal escrito por la IA. Vacío hasta la Fase 6 (espera al
        # proxy de IA); la tarjeta simplemente no pinta ese párrafo.
        '_resumen_ia': None,
    }


@bp.route('/foto/jugador/<pid>')
@login_required
def foto_jugador(pid):
    """La foto de un jugador, servida por la app y no por la base.

    Va por aquí y no en el HTML por dos razones. Una, el peso: veinte fotos
    metidas en la página son medio mega en cada visita, y así el navegador se
    las guarda un día entero. Y dos, quién las ve: son caras de chavales, y
    varias de menores — solo las sirve a su equipo.
    """
    uid = db.equipo_id(current_user.id)
    if getattr(current_user, 'role', '') == 'especialista':
        de_mi_equipo = any(str(j['id']) == str(pid) for j in db.plantilla_completa(uid))
    else:
        de_mi_equipo = str(current_user.id) == str(pid)   # el jugador, la suya
    if not de_mi_equipo:
        abort(404)

    jugador = next((j for j in db.plantilla_completa(uid) if str(j['id']) == str(pid)), None)
    fila = db.foto_de(**db.dueno_filtro(
        manual_player_id=pid if (jugador or {}).get('es_manual') else None,
        player_id=None if (jugador or {}).get('es_manual') else pid))
    if not fila or not fila.get('datos'):
        abort(404)

    #  Con ETag el navegador pregunta «¿ha cambiado?» y casi siempre se le
    #  contesta que no con una respuesta vacía, en vez de mandar la foto otra
    #  vez. La marca es la fecha del último cambio: si se sube otra, cambia.
    etag = '"%s"' % str(fila.get('actualizado') or '')[:32]
    if request.headers.get('If-None-Match') == etag:
        return Response(status=304, headers={'ETag': etag})

    try:
        crudo = base64.b64decode(fila['datos'])
    except (ValueError, TypeError) as e:
        #  Solo se traga los fallos de la CONVERSIÓN. Con un `except Exception`
        #  aquí, un despiste de programación —a esta función le faltaba el
        #  import de base64— sale como «no hay foto» y se busca en el sitio
        #  equivocado durante media hora.
        logger.error('foto ilegible del jugador %s: %s', pid, e)
        abort(404)
    return Response(crudo, mimetype=fila.get('mime') or 'image/jpeg', headers={
        'ETag': etag,
        'Cache-Control': 'private, max-age=86400',
        'Content-Length': str(len(crudo)),
    })


@bp.route('/coach/plantilla')
@solo_entrenador
def c_equipo():
    uid = db.equipo_id(current_user.id)
    jugadores = db.jugadores_del_entrenador(uid)
    manuales = db.rows('fut_manual_players', 'manuales equipo', coach_id=uid, activo=True) or []

    hoy = date.today()
    semana_actual = (hoy - timedelta(days=hoy.weekday())).isoformat()

    alertas_por_dueno = {}
    for a in (db.rows('fut_player_alerts', 'alertas equipo', coach_id=uid, activa=True) or []):
        clave = str(a.get('player_id') or a.get('manual_player_id'))
        alertas_por_dueno.setdefault(clave, []).append(a)

    #  Quién tiene foto, en una sola consulta y sin traerse las imágenes.
    fotos = db.fotos_del_equipo(uid)

    #  Y la ficha y el histórico de TODA la plantilla, también de una vez. Con
    #  una consulta por jugador esta pantalla tardaba ocho segundos en abrirse
    #  con veinte fichas, que es justo el tamaño de un equipo de verdad.
    ids_reg = [j['id'] for j in jugadores]
    ids_man = [m['id'] for m in manuales]
    attrs = db.atributos_de_varios(ids_reg, ids_man)
    historiales = db.historial_de_varios(ids_reg, ids_man)

    plantilla = []
    for j in jugadores:
        plantilla.append(_ficha_equipo(
            uid, semana_actual, alertas_por_dueno, player_id=j['id'],
            nombre=j.get('name'), posicion=(j.get('fut') or {}).get('posicion'),
            dorsal=(j.get('fut') or {}).get('dorsal'), anio_nacimiento=j.get('anio_nacimiento'),
            foto=j.get('profile_photo'), activo=j.get('activo', True),
            subida=fotos.get(str(j['id'])),
            fila=attrs.get(str(j['id'])) or {},
            historial=historiales.get(str(j['id']), [])))
    for m in manuales:
        plantilla.append(_ficha_equipo(
            uid, semana_actual, alertas_por_dueno, manual_player_id=m['id'],
            nombre=m.get('nombre'), posicion=m.get('posicion'),
            dorsal=m.get('dorsal'), anio_nacimiento=m.get('anio_nacimiento'),
            #  Al jugador sin cuenta nunca se le pasaba su `foto`, así que la
            #  columna estaba ahí sin que nadie la leyera.
            foto=m.get('foto'), subida=fotos.get(str(m['id'])),
            fila=attrs.get(str(m['id'])) or {},
            historial=historiales.get(str(m['id']), [])))

    # Con perfil primero (de mejor a peor overall); sin evaluar, al final.
    plantilla.sort(key=lambda p: (0 if p['_tiene_perfil'] else 1, -(p['overall'] or 0)))

    con_perfil = [p for p in plantilla if p['_tiene_perfil']]
    resumen = {
        'con_perfil': len(con_perfil),
        'total': len(plantilla),
        'overall_prom': round(sum(p['overall'] for p in con_perfil) / len(con_perfil)) if con_perfil else 0,
        #  La MEDIA de lo que se movió cada uno, no la suma. Sumando, un equipo
        #  de diecinueve donde todos suben uno enseñaba «+19» al lado de un
        #  «Overall promedio 61»: dos números en la misma caja, uno promedio y
        #  el otro no, y el segundo crece solo con fichar gente. Con la media,
        #  «+1» quiere decir que el jugador medio ha subido un punto.
        'cambio_medio': (round(sum(p['_delta'] for p in con_perfil) / len(con_perfil), 1)
                         if con_perfil else 0),
        'subiendo': len([p for p in con_perfil if p['_delta'] > 0]),
        'bajando': len([p for p in con_perfil if p['_delta'] < 0]),
        'con_alertas': len([p for p in plantilla if p['_alertas']]),
    }

    return render_template('c_equipo.html',
                           tab_activa='equipo',
                           jugadores=plantilla,
                           resumen=resumen,
                           equipo=db.equipo_del_entrenador(uid),
                           codigo=db.codigo_equipo(uid))


#  Los periodos que se pueden mirar. El de un mes es el que sale por defecto:
#  una semana suele ser poco para que se mueva nada, y tres meses ya es una
#  pregunta distinta.
PERIODOS = [
    ('7',    'Una semana',         7),
    ('30',   'Un mes',             30),
    ('90',   'Tres meses',         90),
    ('365',  'Una temporada',      365),
    ('todo', 'Desde el principio', None),
]

#  Las cuatro lineas del perfil. Los colores son los mismos que usa la
#  pantalla de evaluar para cada familia: si alli el fisico es gris, aqui
#  tambien, o hay que volver a aprenderse la leyenda en cada pantalla.
#  Un color por atributo dentro de su familia. Siete tonos que se
#  distinguen entre si tambien impresos en gris, y sobre todo que NO son los
#  de las cargas ni los de las alertas: en esta app el rojo ya significa algo.
PALETA_ATRIBUTOS = ('#0ea5e9', '#10b981', '#f59e0b', '#ef4444',
                    '#8b5cf6', '#14b8a6', '#eab308')


LINEAS_PERFIL = [
    ('overall', 'Global',  '#0f172a',        3),
    #  Cuatro TONOS distintos, no cuatro grises: el fisico era gris pizarra
    #  y sobre el negro del global no habia forma de separarlos.
    ('tecnica', 'Técnico', '#059669',        2),   # verde
    ('fisico',  'Físico',  '#0ea5e9',        2),   # azul
    ('mental',  'Mental',  '#8b5cf6',        2),   # morado
]


def _dias_del_periodo(clave):
    for c, _, d in PERIODOS:
        if c == clave:
            return d
    return 30


def _sin_coma_inutil(v):
    """0.0 -> 0, 1.5 -> 1.5. Para no escribir «+0.0» en un informe."""
    if v is None:
        return None
    return int(v) if float(v).is_integer() else v


def _delta(ahora, antes):
    """El cambio entre dos numeros, o None si falta alguno.

    Devolver None y no cero importa: «no habia dato» y «no cambio» son cosas
    distintas, y en una pantalla de evolucion se leen muy distinto.
    """
    if ahora is None or antes is None:
        return None
    return round(ahora - antes, 1)


def _media_de(foto, claves):
    """La media de una familia dentro de una foto semanal."""
    vs = [v for v in (((foto or {}).get('atributos') or {}).get(k) for k in claves)
          if v is not None]
    return round(sum(vs) / float(len(vs)), 1) if vs else None


def datos_de_progreso(uid, jugador, clave='30'):
    """Todo lo que la app sabe de como le ha ido a un jugador en un periodo.

    Lo usan la pantalla y el analisis de la IA. Que sea UNA funcion no es
    limpieza: si cada uno se calculara sus numeros, la pantalla diria «+9» y
    la IA hablaria de otro jugador el mismo dia.
    """
    from datetime import date, timedelta
    from . import evaluaciones as ev
    from . import graficas
    from . import tests_catalogo as cat

    pid = jugador['id']
    dueno = db.dueno_filtro(
        player_id=None if jugador['es_manual'] else pid,
        manual_player_id=pid if jugador['es_manual'] else None)

    dias = _dias_del_periodo(clave)
    desde = (date.today() - timedelta(days=dias)) if dias else None
    desde_iso = desde.isoformat() if desde else '0000-01-01'

    # ─── El perfil dinamico: hoy contra entonces ────────────────────────────
    historial = db.rows('fut_attribute_history', 'historial progreso',
                        _order='semana', **dueno) or []
    ficha = db.ficha_atributos(**dueno)

    dentro = [h for h in historial if (h.get('semana') or '') >= desde_iso]
    #  La referencia es la ultima foto ANTERIOR al periodo; si no la hay, la
    #  primera que caiga dentro. Comparar contra la de hoy no diria nada.
    antes = next((h for h in reversed(historial) if (h.get('semana') or '') < desde_iso),
                 dentro[0] if dentro else None)
    hoy = historial[-1] if historial else None

    #  Si la unica foto que hay es la de hoy, no hay contra que comparar. Antes
    #  se comparaba esa foto CONSIGO MISMA: la cabecera decia «61 · igual ·
    #  comparado con la semana del 24/08» justo encima del aviso de «solo hay
    #  una foto de este jugador». El macro `flecha` ya sabe decir «sin
    #  comparar» cuando el delta es None; lo que faltaba era no inventarselo.
    if antes is not None and antes is hoy:
        antes = None

    #  `ficha_atributos` rellena los huecos con 50 para no dejar pantallas en
    #  blanco, y avisa de ello en `_tiene_perfil`. Aqui ese 50 no vale: seria
    #  ensenar el «progreso» de alguien a quien nadie ha evaluado nunca.
    evaluado = bool(ficha.get('_tiene_perfil'))

    def _valor(foto, k):
        return ((foto or {}).get('atributos') or {}).get(k)

    atributos = []
    for k in db.ATRIBUTOS_18:
        v_hoy = _valor(hoy, k)
        if v_hoy is None and evaluado:
            v_hoy = ficha.get(k)
        atributos.append({
            'clave': k,
            'etiqueta': db.ETIQUETAS_18.get(k, k.replace('_', ' ').capitalize()),
            'familia': ('tecnica' if k in db.ATRIBUTOS_TECNICOS
                        else 'fisico' if k in db.ATRIBUTOS_FISICOS else 'mental'),
            'hoy': v_hoy,
            'delta': _delta(v_hoy, _valor(antes, k)),
        })

    overall_hoy = ((hoy or {}).get('overall') if hoy
                   else (ficha.get('overall') if evaluado else None))

    #  Lo que se dibuja: la foto de referencia mas las del periodo. No todo el
    #  historial: si el numero de arriba dice «+9 en un mes» y la linea arranca
    #  hace un año, el entrenador ve dos cosas que no cuadran.
    a_dibujar = list(dentro)
    if antes is not None and (not dentro or antes is not dentro[0]):
        a_dibujar = [antes] + a_dibujar

    familias_claves = {'tecnica': db.ATRIBUTOS_TECNICOS,
                       'fisico': db.ATRIBUTOS_FISICOS,
                       'mental': db.ATRIBUTOS_MENTALES}
    series = []
    for cl, nombre, color, grosor in LINEAS_PERFIL:
        puntos = []
        for f in a_dibujar:
            v = f.get('overall') if cl == 'overall' else _media_de(f, familias_claves[cl])
            if v is not None:
                puntos.append({'fecha': f.get('semana'), 'valor': v})
        if puntos:
            series.append({'nombre': nombre, 'color': color, 'clave': cl,
                           'grosor': grosor, 'puntos': puntos})
    grafica = graficas.multi(series)

    #  Las mismas cuatro líneas, en cuadros: valor de hoy, cuánto se movió y
    #  de dónde venía. Es lo que se lee de una gráfica de dos puntos, sin
    #  gastar media hoja en dibujarla — el informe en papel va por aquí.
    cuadros = []
    for s in series:
        pts = s['puntos']
        ultimo = pts[-1]['valor']
        primero = pts[0]['valor']
        cuadros.append({
            'titulo': s['nombre'], 'color': s['color'], 'clave': s['clave'],
            'valor': round(ultimo),
            'desde': round(primero) if len(pts) > 1 else None,
            #  Las medias de familia son decimales (46,6) y su cambio sale
            #  como 0.0; en un informe en papel eso se lee peor que «=».
            #  Se deja el decimal solo cuando dice algo.
            'delta': _sin_coma_inutil(_delta(ultimo, primero)) if len(pts) > 1 else None,
            'tomas': len(pts),
            'puntos': pts,
        })

    resumen = {
        'overall': overall_hoy,
        'delta': _delta(overall_hoy, (antes or {}).get('overall')),
        'desde': (antes or {}).get('semana'),
        'fotos': len(historial),
        'en_periodo': len(dentro),
    }

    #  Las tres familias, cada una en un numero. Es la lectura que se quiere de
    #  un golpe —«fisicamente mejor, mentalmente igual»— y que leer 18 filas no
    #  da: al llegar a la fila doce ya no te acuerdas de la tres.
    familias = []
    for fam, titulo, ico, tono, fondo in (
            ('tecnica', 'Técnico', 'target', '#059669', 'var(--primary-soft)'),
            ('fisico', 'Físico', 'zap', '#0ea5e9', '#e0f2fe'),
            ('mental', 'Mental', 'cpu', '#8b5cf6', '#ede9fe')):
        suyos = [a for a in atributos if a['familia'] == fam]
        ahora = [a['hoy'] for a in suyos if a['hoy'] is not None]
        antano = [_valor(antes, a['clave']) for a in suyos]
        antano = [v for v in antano if v is not None]
        media = round(sum(ahora) / float(len(ahora)), 1) if ahora else None
        familias.append({
            'clave': fam, 'titulo': titulo, 'icono': ico, 'tono': tono, 'fondo': fondo,
            'media': media,
            'delta': _delta(media, round(sum(antano) / float(len(antano)), 1)
                            if antano else None),
        })

    #  ─── Un panel por familia, con SUS atributos ────────────────────────
    #  La gráfica de medias dice que el técnico subió dos; no dice que el pase
    #  bajó y la definición subió cuatro, que es lo que se entrena. Cada panel
    #  lleva sus atributos, cada uno con su color, su valor de hoy y su línea.
    paneles = []
    for fam in familias:
        suyos = [a for a in atributos if a['familia'] == fam['clave']]
        series_fam = []
        for i, a in enumerate(suyos):
            puntos = [{'fecha': f.get('semana'), 'valor': _valor(f, a['clave'])}
                      for f in a_dibujar]
            puntos = [p for p in puntos if p['valor'] is not None]
            if puntos:
                series_fam.append({'nombre': a['etiqueta'], 'clave': a['clave'],
                                   'color': PALETA_ATRIBUTOS[i % len(PALETA_ATRIBUTOS)],
                                   'grosor': 2, 'puntos': puntos})
        paneles.append({
            'clave': fam['clave'], 'titulo': fam['titulo'],
            'icono': fam['icono'], 'tono': fam['tono'], 'fondo': fam['fondo'],
            'media': fam['media'], 'delta': fam['delta'],
            #  Más ancho que alto (480x200 en vez de 340x200): con el
            #  cuadrado de antes, en una pantalla de escritorio la gráfica
            #  crecía hasta 590 px de alto y el panel no cabía de un vistazo.
            'grafica': graficas.multi(series_fam, ancho=480, alto=200, marcas_y=4),
            #  Las fichas de la leyenda: nombre, color y el valor de hoy. Van
            #  aunque no haya linea —con una sola evaluacion no hay linea pero
            #  los numeros existen— y valen de leyenda y de resumen a la vez.
            'fichas': [{'clave': a['clave'], 'etiqueta': a['etiqueta'],
                        'valor': a['hoy'], 'delta': a['delta'],
                        'color': PALETA_ATRIBUTOS[i % len(PALETA_ATRIBUTOS)]}
                       for i, a in enumerate(suyos)],
        })

    #  Y lo que de verdad se movio. Los atributos que no cambiaron son ruido en
    #  una pantalla que trata justamente del cambio.
    movidos = sorted([a for a in atributos if a['delta']],
                     key=lambda a: -abs(a['delta']))[:6]

    # ─── Las pruebas: primera contra ultima del periodo ─────────────────────
    if jugador['es_manual']:
        marcas = [f for f in ev.resultados_equipo(uid, 400)
                  if str(f.get('manual_player_id')) == str(pid)]
    else:
        marcas = ev.resultados_de(pid, 300)
    marcas = ev.enriquecer(marcas, uid, con_nivel=True)

    pruebas = {}
    for m in sorted([x for x in marcas if (x.get('fecha') or '') >= desde_iso],
                    key=lambda x: x.get('fecha') or ''):
        p = pruebas.setdefault(m.get('test_clave'), {
            'nombre': m.get('test_nombre') or m.get('test_clave'),
            'unidad': m.get('_unidad') or '',
            #  Si en esta prueba bajar es mejorar. Sale de la direccion del
            #  campo principal: `enriquecer()` NO trae ningun `_menor_mejor`,
            #  y darlo por hecho hacia que un sprint mas lento saliera con
            #  flecha verde.
            'menor_mejor': (m.get('_principal') or {}).get('direccion') == cat.MENOR,
            'marcas': []})
        p['marcas'].append(m)

    tests = []
    lineas_pruebas = []
    for p in pruebas.values():
        primera, ultima = p['marcas'][0], p['marcas'][-1]
        a, b = primera.get('_valor'), ultima.get('_valor')
        mejora = None
        if isinstance(a, (int, float)) and isinstance(b, (int, float)) and a != b:
            #  En una prueba de tiempo, bajar es mejorar. Se normaliza aqui
            #  para que la pantalla no tenga que saber de que va cada prueba.
            mejora = round((a - b) if p['menor_mejor'] else (b - a), 2)
        #  La minilinea. En una prueba de tiempo se dibuja del reves, para que
        #  «mejorar» sea siempre subir: una linea que baja mientras el jugador
        #  mejora es justo lo que hace dudar al que la mira.
        numeros = [x.get('_valor') for x in p['marcas']
                   if isinstance(x.get('_valor'), (int, float))]
        tests.append({
            'datos': [-v for v in numeros] if p['menor_mejor'] else numeros,
            'nombre': p['nombre'], 'unidad': p['unidad'], 'veces': len(p['marcas']),
            'primera': a, 'ultima': b, 'mejora': mejora,
            'menor_mejor': p['menor_mejor'],
            'fecha_primera': primera.get('fecha'), 'fecha_ultima': ultima.get('fecha'),
            'nivel': (ultima.get('_nivel_meta') or {}).get('etiqueta'),
        })

        #  Y la linea de la grafica comun. Segundos y metros no caben en el
        #  mismo eje, asi que cada prueba se dibuja como CUANTO ha mejorado
        #  respecto a su primera marca: eso si es comparable, y de paso el cero
        #  significa lo mismo para todas.
        if isinstance(a, (int, float)) and a and len(numeros) > 1:
            signo = -1 if p['menor_mejor'] else 1
            lineas_pruebas.append({
                'nombre': p['nombre'],
                'puntos': [{'fecha': x.get('fecha'),
                            'valor': round(signo * (x['_valor'] - a) / abs(a) * 100, 1)}
                           for x in p['marcas']
                           if isinstance(x.get('_valor'), (int, float))],
            })
    tests.sort(key=lambda t: -t['veces'])

    #  Colores de la paleta, en orden, para que dos pruebas no salgan iguales.
    PALETA = ['#047857', '#2563eb', '#f59e0b', '#7e6acb', '#ef4444', '#0891b2']
    for i, l in enumerate(lineas_pruebas):
        l['color'] = PALETA[i % len(PALETA)]
    grafica_pruebas = graficas.multi(lineas_pruebas[:6])

    # ─── Competicion y compromiso, dentro del periodo ───────────────────────
    partidos = [m for m in (db.rows('fut_matches', 'partidos progreso', coach_id=uid) or [])
                if (m.get('fecha') or '') >= desde_iso]
    #  Ojo con un `or None` aqui: `totales_de_partidos` entiende None como
    #  «traelos tu», o sea TODOS. Con una lista vacia devuelve {}, que es lo
    #  que se quiere — si no, «esta semana» acaba ensenando los goles de toda
    #  la temporada.
    competicion = db.totales_de_partidos(uid, ids={pid}, partidos=partidos).get(pid)

    columna = 'manual_player_id' if jugador['es_manual'] else 'player_id'
    marcas_asis = db.q(
        lambda: db.sb().table('fut_attendance').select('estado,event_id')
        .eq(columna, pid).execute().data or [], [], 'asistencia progreso')
    eventos_periodo = {e['id'] for e in (db.eventos_equipo(uid) or [])
                       if (e.get('fecha') or '') >= desde_iso}
    #  Solo lo que marco el entrenador. El aviso del jugador no es asistencia.
    puestas = [m for m in marcas_asis
               if m.get('estado') and m['estado'] != 'pendiente'
               and m.get('event_id') in eventos_periodo]
    asistencia = None
    if puestas:
        from collections import Counter
        c = Counter(m['estado'] for m in puestas)
        vino = c.get('presente', 0) + c.get('tarde', 0)
        asistencia = {'total': len(puestas), 'vino': vino,
                      'pct': round(100 * vino / len(puestas)),
                      'tarde': c.get('tarde', 0), 'faltas': c.get('ausente', 0),
                      'justificadas': c.get('justificado', 0)}

    # ─── Lesiones del periodo ───────────────────────────────────────────────
    lesiones = [l for l in (db.rows('fut_injuries', 'lesiones progreso', **dueno) or [])
                if (l.get('fecha') or '') >= desde_iso]
    for l in lesiones:
        l['_fecha'] = db.parse_fecha(l.get('fecha'))

    return {
        'jugador': jugador, 'dueno': dueno, 'evaluado': evaluado,
        'periodo': clave,
        'etiqueta_periodo': next((e for c, e, _ in PERIODOS if c == clave), ''),
        'resumen': resumen, 'atributos': atributos, 'familias': familias,
        'movidos': movidos, 'grafica': grafica, 'grafica_pruebas': grafica_pruebas,
        'cuadros': cuadros, 'paneles': paneles,
        'tests': tests, 'competicion': competicion, 'asistencia': asistencia,
        'lesiones': lesiones,
    }


@bp.route('/coach/jugador/<pid>/informe')
@solo_entrenador
def c_informe_jugador(pid):
    """El informe del jugador en una hoja, lista para imprimir o guardar en PDF.

    Come de `datos_de_progreso`, la misma función que pinta la pantalla: el
    papel que el entrenador le enseña a un padre o manda a un club NO puede
    decir otra cosa que la pantalla desde la que se generó.

    El PDF lo hace el navegador. Montar uno en el servidor pedía WeasyPrint —
    Cairo y Pango enteros— para reproducir lo que Chrome y Safari ya saben
    hacer, y `requirements.txt` es corto a propósito.
    """
    uid = db.equipo_id(current_user.id)
    jugador = next((x for x in db.plantilla_completa(uid) if str(x['id']) == str(pid)), None)
    if not jugador:
        abort(404)

    clave = request.args.get('periodo', '30')
    datos = datos_de_progreso(uid, jugador, clave)

    analisis = db.one('fut_ia_analisis', 'analisis informe',
                      periodo=clave, **datos['dueno']) or ultimo_analisis(datos['dueno'])
    if analisis and not analisis.get('_creado'):
        analisis['_creado'] = db.fecha_local(analisis.get('creado'))

    #  Los datos de la ficha que no salen en la pantalla de progreso pero que un
    #  informe con membrete sí necesita: de quién es este chico y de qué equipo.
    perfil = {} if jugador['es_manual'] else (db.perfil_jugador(pid) or {})
    manual = db.one('fut_manual_players', 'manual informe', id=pid) if jugador['es_manual'] else {}

    #  La foto, si la tiene. En el informe importa más que en la lista: es el
    #  papel que se le enseña a un padre o se manda a un club, y ahí una cara
    #  vale por tres líneas de ficha. Se pide a la app, no se incrusta: quien
    #  imprime ya tiene sesión abierta.
    tiene_foto = bool(db.foto_de(**db.dueno_filtro(
        manual_player_id=pid if jugador['es_manual'] else None,
        player_id=None if jugador['es_manual'] else pid)))

    return render_template(
        'c_informe_jugador.html',
        #  `jugador` NO se pasa aquí: ya viene dentro de `datos`, y repetirlo
        #  hace que render_template reciba el mismo nombre dos veces.
        equipo=db.equipo_del_entrenador(uid) or {},
        entrenador=getattr(current_user, 'name', ''),
        posicion=(manual or {}).get('posicion') or perfil.get('posicion') or '',
        dorsal=(manual or {}).get('dorsal') or perfil.get('dorsal') or '',
        #  `edad_de` recibe los campos, no la ficha entera. El manual guarda su
        #  fecha en su propia fila; el registrado, en `usuarios`.
        edad=db.edad_de(
            fecha_nacimiento=(manual or {}).get('fecha_nacimiento')
                             or perfil.get('fecha_nacimiento')
                             or jugador.get('fecha_nacimiento'),
            anio_nacimiento=(manual or {}).get('anio_nacimiento')
                            or perfil.get('anio_nacimiento')
                            or jugador.get('anio_nacimiento')),
        analisis=analisis,
        tiene_foto=tiene_foto,
        generado=date.today().strftime('%d/%m/%Y'),
        periodos=PERIODOS,
        **datos)


def ultimo_analisis(dueno):
    """La ultima lectura que pidio la IA de este jugador, del periodo que sea.

    Hay una fila por jugador y periodo, asi que puede haber varias. Se coge la
    mas reciente: preguntar «¿de que periodo quieres el informe?» en una
    pantalla de evaluar es preguntar por preguntar.
    """
    filas = db.rows('fut_ia_analisis', 'analisis del jugador', **dueno) or []
    if not filas:
        return None
    fila = max(filas, key=lambda f: f.get('creado') or '')
    fila['_creado'] = db.fecha_local(fila.get('creado'))
    return fila


@bp.route('/coach/jugador/<pid>/progreso')
@solo_entrenador
def c_progreso_jugador(pid):
    """Como ha evolucionado un jugador, con todo lo que la app sabe de el.

    Responde a «¿esta mejorando?» sin que el entrenador tenga que ir juntando
    cuatro pantallas: su ficha dice como esta HOY, y esto dice de donde viene.
    """
    uid = db.equipo_id(current_user.id)

    #  El jugador, tenga cuenta o no. `plantilla_completa` evita el fallo de
    #  siempre: buscar solo entre los registrados y no encontrar a nadie.
    jugador = next((x for x in db.plantilla_completa(uid) if str(x['id']) == str(pid)), None)
    if not jugador:
        abort(404)

    clave = request.args.get('periodo', '30')
    datos = datos_de_progreso(uid, jugador, clave)

    #  La lectura de la IA, si ya se pidio alguna vez para este periodo. No se
    #  genera aqui: cuesta segundos y cuota, y abrir una pantalla no puede
    #  costar eso. La pide el entrenador con un boton.
    analisis = db.one('fut_ia_analisis', 'analisis guardado',
                      periodo=clave, **datos['dueno'])
    if analisis:
        analisis['_creado'] = db.fecha_local(analisis.get('creado'))
    else:
        #  Si no hay del periodo elegido pero si de otro, se ensena ese en vez
        #  de una tarjeta vacia: el entrenador ya pago esa lectura.
        otro = ultimo_analisis(datos['dueno'])
        if otro:
            otro['_de_otro_periodo'] = next(
                (e for c, e, _ in PERIODOS if c == otro.get('periodo')), '')
            analisis = otro

    return render_template('c_progreso_jugador.html',
                           tab_activa='equipo', hide_tabbar=True,
                           periodos=PERIODOS, analisis=analisis,
                           es_pro=roles.es_pro(current_user), **datos)


def _valoracion_media(coach_id, pid, manual):
    """La media de las valoraciones puestas partido a partido.

    Va aparte de `totales_de_partidos` porque una media no se acumula sumando,
    y porque los partidos sin valoracion no deben arrastrarla hacia abajo: no
    puntuar no es puntuar cero.
    """
    partidos = db.rows('fut_matches', 'partidos rating', coach_id=coach_id) or []
    if not partidos:
        return '—'
    columna = 'manual_player_id' if manual else 'player_id'
    filas = db.q(
        lambda: db.sb().table('fut_match_stats').select('valoracion')
        .in_('match_id', [p['id'] for p in partidos])
        .eq(columna, pid).execute().data or [], [], 'valoraciones')
    notas = [float(f['valoracion']) for f in filas if f.get('valoracion')]
    return round(sum(notas) / len(notas), 1) if notas else '—'


@bp.route('/coach/jugador/<pid>')
@solo_entrenador
def c_jugador(pid):
    uid = db.equipo_id(current_user.id)
    # Solo se puede ver a un jugador de la propia plantilla.
    jugadores = db.jugadores_del_entrenador(uid)
    jugador = next((j for j in jugadores if str(j['id']) == str(pid)), None)
    if not jugador:
        abort(404)

    entrenos = db.rows('fut_trainings', 'entrenos jug', player_id=pid,
                       _order='fecha', _desc=True, _limit=10)
    for e in entrenos:
        e['_fecha'] = db.parse_fecha(e.get('fecha'))
    # Los apuntes del entrenador sobre este jugador. En la app son
    # «Observaciones» y van sueltas; aquí viven en la nota de cada evaluación,
    # que es donde el entrenador ya las escribe.
    evaluaciones = db.rows('fut_evaluations', 'evals jug', player_id=pid,
                           _order='fecha', _desc=True, _limit=20)
    for e in evaluaciones:
        e['_fecha'] = db.parse_fecha(e.get('fecha'))
        e.update(e.get('puntuaciones') or {})  # tecnica/fisico/mental sueltos, para el resumen de abajo
    apuntes = [e for e in evaluaciones if (e.get('notas') or '').strip()]

    # Las cuatro cifras de PlayerDetailScreen.
    metas = db.rows('fut_goals', 'metas jug', player_id=pid) or []

    #  Lo de los partidos sale de un solo sitio (db.totales_de_partidos) para
    #  que la hoja del partido, esta ficha y la IA cuenten lo mismo. Antes
    #  aqui se sumaban los goles a mano y solo eso: ni asistencias ni minutos,
    #  que es lo que de verdad dice si un chaval esta jugando o calentando.
    p = db.totales_de_partidos(uid, ids={pid}).get(pid, {})

    cifras = {
        'entrenos': len(db.rows('fut_trainings', 'n entrenos', player_id=pid) or []),
        'goles': p.get('goles', 0),
        'metas': len([m for m in metas if m.get('completada')]),
        'racha': db.racha_actual(pid),
    }
    partidos_jug = {
        'partidos': p.get('partidos', 0),
        'titularidades': p.get('titularidades', 0),
        'minutos': p.get('minutos', 0),
        'goles': p.get('goles', 0),
        'asistencias': p.get('asistencias', 0),
        'jugadas_clave': p.get('jugadas_clave', 0),
        'tarjetas_a': p.get('tarjetas_a', 0),
        'tarjetas_r': p.get('tarjetas_r', 0),
    }

    return render_template('c_jugador.html',
                           tab_activa='equipo',
                           hide_tabbar=True,
                           jugador=jugador,
                           perfil=db.perfil_jugador(pid),
                           atributos=db.atributos(pid),
                           media=db.media_atributos(pid),
                           ficha=db.ficha_atributos(player_id=pid),
                           entrenos=entrenos,
                           evaluaciones=evaluaciones,
                           apuntes=apuntes,
                           partidos_jug=partidos_jug,
                           cifras=cifras,
                           racha=cifras['racha'])


@bp.route('/coach/jugador/<pid>/evaluar')
@solo_entrenador
def c_evaluar(pid):
    uid = db.equipo_id(current_user.id)

    #  Vale para los dos tipos de jugador. Antes solo abría con los que tienen
    #  cuenta, así que en un equipo de formación —donde casi nadie la tiene—
    #  esta pantalla era inalcanzable.
    jugador = next((j for j in db.jugadores_del_entrenador(uid)
                    if str(j['id']) == str(pid)), None)
    manual = None
    if not jugador:
        manual = db.one('fut_manual_players', 'manual eval', id=pid, coach_id=uid)
        if not manual:
            abort(404)
        jugador = {'id': pid, 'name': manual.get('nombre')}

    dueno = db.dueno_filtro(player_id=None if manual else pid,
                            manual_player_id=pid if manual else None)
    ficha = db.ficha_atributos(**dueno)

    # ── Evolución: la línea del overall y el delta de cada atributo ──
    #  Las dos salen del histórico semanal. Sin dos fotos no hay comparación,
    #  así que con una sola semana no se pinta ni gráfica ni deltas.
    historial_filas = db.rows('fut_attribute_history', 'historial eval',
                              _order='semana', **dueno) or []
    historial = [h['overall'] for h in historial_filas
                 if h.get('overall') is not None][-8:]

    deltas = {}
    if len(historial_filas) >= 2:
        previa = historial_filas[-2].get('atributos') or {}
        for clave in db.ATRIBUTOS_18:
            antes, ahora = previa.get(clave), ficha.get(clave)
            if antes is not None and ahora is not None and ahora != antes:
                deltas[clave] = ahora - antes

    delta_overall = 0
    if len(historial) >= 2:
        delta_overall = historial[-1] - historial[-2]

    # ── Stats competitivas ──
    #  Ya salen de los partidos apuntados TAMBIEN para el que no tiene cuenta:
    #  antes esos no cabian en fut_match_stats y habia que quedarse con las
    #  cifras que el entrenador tecleo al darlo de alta, que nadie volvia a
    #  tocar nunca. Esas se siguen usando, pero solo mientras no haya ni un
    #  partido apuntado: son el punto de partida del que llega a mitad de
    #  temporada, no su ficha para siempre.
    t = db.totales_de_partidos(uid, ids={pid}).get(pid)
    if t:
        stats = {
            'partidos': t['partidos'],
            'minutos': t['minutos'],
            'goles': t['goles'],
            'asistencias': t['asistencias'],
            'jugadas_clave': t['jugadas_clave'],
            'rating': _valoracion_media(uid, pid, manual),
        }
        auto = True
    elif manual:
        stats = {'partidos': '—',
                 'minutos': manual.get('minutos_jugados') or 0,
                 'goles': manual.get('goles') or 0,
                 'asistencias': manual.get('asistencias') or 0,
                 'jugadas_clave': 0,
                 'rating': manual.get('valoracion_promedio') or '—'}
        auto = False
    else:
        stats = {'partidos': 0, 'minutos': 0, 'goles': 0, 'asistencias': 0,
                 'jugadas_clave': 0, 'rating': '—'}
        auto = True

    fila = db.fila_atributos(**dueno) or {}
    perfil = {} if manual else db.perfil_jugador(pid)

    analisis = ultimo_analisis(dueno)
    pie_analisis = 'Todavía sin analizar. Mira su progreso para elegir periodo.'
    if analisis:
        pie_analisis = ('Sobre %s. En «Ver su progreso» puedes pedirlo de otro periodo.'
                        % (next((e for c, e, _ in PERIODOS
                                 if c == analisis.get('periodo')), 'un mes')).lower())

    return render_template('c_evaluar.html',
                           hide_tabbar=True,
                           jugador=jugador,
                           es_manual=bool(manual),
                           stats_auto=auto,
                           ficha=ficha,
                           posicion=(manual or {}).get('posicion') or perfil.get('posicion'),
                           deltas=deltas,
                           delta=delta_overall,
                           historial=historial,
                           stats=stats,
                           #  La lectura de la IA. Aqui se ensena la ULTIMA que
                           #  se pidiera, sea del periodo que sea, con su fecha
                           #  y de que periodo era: es una pantalla de trabajo y
                           #  lo que interesa es «que dijo la IA de este chico»,
                           #  no elegir ventana. Para eso esta la de progreso.
                           analisis=analisis,
                           pie_analisis=pie_analisis,
                           actualizado=db.parse_fecha(fila.get('actualizado')),
                           niveles_fatiga=db.NIVELES_FATIGA,
                           fatiga_nivel=db.nivel_de_fatiga(ficha.get('fatiga')))


# ═══════════════════════ 3. AGENDA ═══════════════════════
@bp.route('/coach/agenda')
@solo_entrenador
def c_agenda():
    """Redirige al calendario. Esta pantalla ya no pinta nada propio.

    Era una lista de eventos con un alta rápida encima. El alta se retiró
    —duplicaba la del calendario y guardaba peor— y sin ella lo que quedaba
    eran dos enlaces a otras pestañas y una lista de eventos que el calendario
    ya enseña, por día y con su ficha. Una pantalla entera para no aportar
    nada, con su pestaña compitiendo con la de al lado.

    Se deja la ruta redirigiendo en vez de borrarla: la pestaña Agenda apuntaba
    al calendario desde hace tiempo, pero el enlace seguía en el tablero y en
    el botón de volver de Observaciones y Partidos, y alguien puede tenerla
    guardada.
    """
    return redirect(url_for('futbol.c_calendario'))


#  El detalle del evento vive ahora en futbol/calendario.py (/coach/evento/<id>),
#  que es donde está todo lo del calendario. El que había aquí pintaba la
#  asistencia con los tres estados viejos (asiste/duda/falta), que dejaron de
#  existir al pasar a cuatro (presente/tarde/justificado/ausente) en schema_v2:
#  marcaba a todo el mundo como «sin marcar». Las plantillas que lo enlazan lo
#  hacen por nombre de endpoint, así que siguen funcionando.


# ═══════════════════════ 4. TÁCTICA ═══════════════════════
#  Colores de la miniatura. Son los mismos que pinta static/pizarra.js: una
#  jugada tiene que reconocerse en la lista por los mismos colores con los que
#  se dibujó.
_MINI_COLOR = {'jugador': '#ecfdf5', 'portero': '#ede9fe', 'rival': '#ef4444',
               'neutro': '#f59e0b', 'balon': '#ffffff', 'cono': '#f97316'}
_MINI_ALTO = {'completa': 140, 'media': 95, 'tercio': 72, 'rondo': 100, 'vacia': 100}


def _mini_jugada(datos):
    """Los puntos de la miniatura de una jugada, venga del modelo que venga.

    Las jugadas guardadas antes de la pizarra nueva tienen `jugadores` y
    `rivales` sueltos; las de ahora, `elementos` con su tipo. Se traducen las
    dos a lo mismo — si no, la mitad de la biblioteca saldría en blanco.
    """
    alto = _MINI_ALTO.get(datos.get('cancha') or 'completa', 140)
    puntos, trazos = [], []

    if datos.get('elementos'):
        #  Igual que en la pizarra: la miniatura enseña el ARRANQUE. Lo que se
        #  guarda es dónde quedaron las fichas al final, y una biblioteca de
        #  desenlaces no dice de qué va cada jugada.
        arranque = {}
        for m in (datos.get('momentos') or [])[:1]:
            for e in (m.get('elementos') or []):
                if e.get('id') is not None and e.get('x') is not None:
                    arranque[e['id']] = e
        for e in datos['elementos']:
            color = _MINI_COLOR.get(e.get('tipo'))
            if not color:
                continue
            p = arranque.get(e.get('id')) or e
            if p.get('x') is None or p.get('y') is None:
                continue
            puntos.append({'x': round(p['x'] * 100, 1), 'y': round(p['y'] * alto, 1),
                           'color': color,
                           'r': 2.2 if e.get('tipo') in ('balon', 'cono') else 3.4})
        for t in (datos.get('trazos') or [])[:8]:
            trazos.append({'x1': round(t['x1'] * 100, 1), 'y1': round(t['y1'] * alto, 1),
                           'x2': round(t['x2'] * 100, 1), 'y2': round(t['y2'] * alto, 1)})
    else:
        for p in (datos.get('jugadores') or []):
            puntos.append({'x': round((p.get('x') or 0) * 100, 1),
                           'y': round((p.get('y') or 0) * alto, 1),
                           'color': '#ecfdf5', 'r': 3.4})
        for p in (datos.get('rivales') or []):
            puntos.append({'x': round((p.get('x') or 0) * 100, 1),
                           'y': round((p.get('y') or 0) * alto, 1),
                           'color': '#ef4444', 'r': 3})
        for t in (datos.get('flechas') or [])[:8]:
            trazos.append({'x1': round(t['x1'] * 100, 1), 'y1': round(t['y1'] * alto, 1),
                           'x2': round(t['x2'] * 100, 1), 'y2': round(t['y2'] * alto, 1)})

    return {'_mini': puntos, '_mini_trazos': trazos, '_mini_alto': alto,
            '_cancha': datos.get('cancha') or 'completa',
            '_momentos': len(datos.get('momentos') or [])}


@bp.route('/coach/tactica')
@solo_entrenador
@roles.solo_pro('tactica')
def c_tactica():
    uid = db.equipo_id(current_user.id)
    jugadas = db.rows('fut_tactical_plays', 'jugadas', coach_id=uid,
                      _order='creado', _desc=True)

    #  En cuántas sesiones está colgada cada una. Al borrarla se cae de todas
    #  —los enlaces van en cascada— y eso hay que decirlo ANTES, no después.
    #  Una consulta para todas y no una por jugada.
    usos = {}
    for e in (db.rows('fut_event_plays', 'enlaces', coach_id=uid) or []):
        clave = str(e.get('play_id'))
        usos[clave] = usos.get(clave, 0) + 1

    for j in jugadas:
        j['_fecha'] = db.parse_fecha(j.get('creado'))
        j['_en_sesiones'] = usos.get(str(j.get('id')), 0)
        j.update(_mini_jugada(j.get('datos') or {}))

    #  Las carpetas que se usan de verdad, en el orden de siempre y sin las
    #  vacías: un filtro con cuatro pestañas que no llevan a nada es peor que
    #  no tener filtro.
    usadas = {(j.get('carpeta') or 'Jugada') for j in jugadas}
    carpetas = [c for c in ('Partido', 'Jugada', 'Rondo', 'Pases', 'ABP', 'Calentamiento')
                if c in usadas]

    return render_template('c_tactica.html',
                           tab_activa='tactica', jugadas=jugadas, carpetas=carpetas)


@bp.route('/coach/tactica/pizarra')
@bp.route('/coach/tactica/pizarra/<jid>')
@solo_entrenador
@roles.solo_pro('tactica')
def c_pizarra(jid=None):
    jugada = None
    if jid:
        jugada = db.one('fut_tactical_plays', 'jugada', id=jid, coach_id=db.equipo_id(current_user.id))
        if not jugada:
            abort(404)

    #  Partido o entrenamiento. En una ya guardada manda lo que ELLA es y no la
    #  dirección: abrir un plan de partido como pizarra de entreno escondería
    #  sus fases, y al guardar se perderían.
    if jugada:
        partido = (jugada.get('datos') or {}).get('modo') == 'partido'
    else:
        partido = request.args.get('modo') == 'partido'

    #  Si se viene de una sesión de la agenda, lo que se dibuje se cuelga en ella
    #  al guardar. Uno que no es del equipo se ignora y la pizarra abre igual.
    evento = None
    if not jugada and request.args.get('evento'):
        evento = db.one('fut_events', 'evento pizarra', id=request.args['evento'],
                        coach_id=db.equipo_id(current_user.id))

    #  La plantilla solo se pide para el partido: son tres consultas que la
    #  pizarra de entrenamiento no usa.
    plantilla = []
    if partido:
        plantilla = [{'id': p['id'], 'nombre': p['nombre'], 'dorsal': p['dorsal'],
                      'posicion': p['posicion'] or '',
                      'familia': db.familia_posicion(p['posicion'])}
                     for p in db.plantilla_completa(db.equipo_id(current_user.id))]
    return render_template('c_pizarra.html',
                           tab_activa='tactica',
                           hide_tabbar=True,       # la barra taparía la caja de herramientas
                           jugada=jugada, partido=partido, plantilla=plantilla,
                           evento=evento,
                           archivos=charla.direcciones(db.equipo_id(current_user.id),
                                                       jugada.get('datos')) if jugada else {})


# ═══════════════════════ 5. IA ═══════════════════════
@bp.route('/coach/ia')
@solo_entrenador
def c_ia():
    historial = db.rows('fut_ia_chat', 'chat ia coach', user_id=current_user.id,
                        _order='creado', _limit=40)
    jugadores = db.jugadores_del_entrenador(db.equipo_id(current_user.id))
    return render_template('c_ia.html',
                           tab_activa='ia',
                           historial=historial,
                           n_jugadores=len(jugadores),
                           ia_restantes=roles.ia_restantes(current_user),
                           ia_tope=roles.IA_MENSAJES_GRATIS)


# ═══════════════════════ TESTS (compartido) ═══════════════════════
@bp.route('/coach/tests')
@solo_entrenador
def c_tests():
    uid = db.equipo_id(current_user.id)
    pruebas = db.rows('fut_tests', 'tests', coach_id=uid, _order='fecha', _desc=True)
    for t in pruebas:
        t['_fecha'] = db.parse_fecha(t.get('fecha'))
    return render_template('c_tests.html',
                           tab_activa='equipo', hide_tabbar=True,
                           tests=pruebas,
                           jugadores=db.jugadores_del_entrenador(uid))


@bp.route('/coach/tests/<tid>')
@solo_entrenador
def c_test_detalle(tid):
    uid = db.equipo_id(current_user.id)
    test = db.one('fut_tests', 'test', id=tid, coach_id=uid)
    if not test:
        abort(404)
    resultados = db.rows('fut_test_results', 'resultados', test_id=tid)
    jugadores = {j['id']: j for j in db.jugadores_del_entrenador(uid)}
    for r in resultados:
        r['_jugador'] = jugadores.get(r.get('player_id'), {})

    # Ranking: en pruebas de tiempo gana el menor; en el resto, el mayor.
    menor_mejor = (test.get('tipo') or '') in ('tiempo', 'velocidad')
    resultados.sort(key=lambda r: (r.get('valor') is None,
                                   (r.get('valor') or 0) * (1 if menor_mejor else -1)))
    for i, r in enumerate(resultados, 1):
        r['_puesto'] = i

    return render_template('c_test_detalle.html',
                           tab_activa='equipo', hide_tabbar=True,
                           test=test, resultados=resultados,
                           jugadores=list(jugadores.values()),
                           menor_mejor=menor_mejor)
