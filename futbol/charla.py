# -*- coding: utf-8 -*-
"""
futbol/charla.py — Las fotos y los videos de la charla de un plan de partido.

Van a un cubo PRIVADO de Supabase Storage y no a la base como las fotos de los
jugadores: un video de móvil son decenas de megas. Y los sube el navegador
directo, con una dirección firmada de un solo uso, porque pasarlos por aquí
ocuparía un proceso del servidor durante toda la subida.

En el plan (`fut_tactical_plays.datos.charla`) solo se guarda la RUTA. Como esa
lista la escribe el navegador, la ruta no prueba nada: solo se firman las que
cuelgan de la carpeta del propio equipo.
"""
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone

from . import db

logger = logging.getLogger(__name__)

CUBO = 'charla'
MAXIMO = 50 * 1024 * 1024          # el tope por archivo del plan gratis de Supabase
MAX_COSAS = 20
#  Un partido se prepara por la mañana y la charla es por la tarde, con la
#  pantalla abierta todo el rato.
DURA = 24 * 3600

TIPOS = {
    'image/jpeg': 'jpg',           # las fotos llegan siempre así: las encoge el navegador
    'video/mp4': 'mp4',
    'video/quicktime': 'mov',      # lo que graba un iPhone
    'video/webm': 'webm',
}


def _cubo():
    return db.sb().storage.from_(CUBO)


def _crear_cubo():
    """El cubo, si todavía no está. Así no hay un paso a mano por entorno."""
    if any(c.id == CUBO for c in db.sb().storage.list_buckets()):
        return False
    db.sb().storage.create_bucket(CUBO, options={
        'public': False, 'file_size_limit': MAXIMO,
        'allowed_mime_types': list(TIPOS)})
    logger.info('charla: cubo creado')
    return True


def _es_suya(equipo, ruta):
    return bool(re.fullmatch(re.escape(str(equipo)) + r'/[0-9a-f]{32}\.[a-z0-9]{3,4}',
                             str(ruta or '')))


def permiso_de_subida(equipo, tipo):
    """{ruta, url} para subir UN archivo a la carpeta del equipo."""
    ruta = '%s/%s.%s' % (equipo, uuid.uuid4().hex, TIPOS[tipo])
    try:
        firmada = _cubo().create_signed_upload_url(ruta)
    except Exception:
        if not _crear_cubo():
            raise
        firmada = _cubo().create_signed_upload_url(ruta)
    return {'ruta': ruta, 'url': firmada['signed_url']}


def limpiar_lista(equipo, cosas):
    """Lo que manda el navegador, reducido a lo que la charla sabe enseñar."""
    salida = []
    for c in cosas if isinstance(cosas, list) else []:
        if not isinstance(c, dict):
            continue
        if c.get('t') == 'texto' and str(c.get('texto') or '').strip():
            salida.append({'t': 'texto', 'texto': str(c['texto']).strip()[:80]})
        elif c.get('t') in ('imagen', 'video') and _es_suya(equipo, c.get('ruta')):
            salida.append({'t': c['t'], 'ruta': c['ruta'],
                           'nombre': str(c.get('nombre') or '')[:80]})
    return salida[:MAX_COSAS]


def direcciones(equipo, datos):
    """{ruta: url} para ver lo guardado en un plan. Caducan solas."""
    rutas = [c['ruta'] for c in limpiar_lista(equipo, (datos or {}).get('charla'))
             if c.get('ruta')]
    if not rutas:
        return {}
    firmadas = db.q(lambda: _cubo().create_signed_urls(rutas, DURA), [], 'firmar charla')
    return {f['path']: f['signedURL'] for f in firmadas if not f.get('error')}


def barrer(equipo):
    """Borra los archivos del equipo que ya no usa ningún plan.

    Se llama al guardar y al borrar un plan. Los de menos de un día se respetan:
    pueden ser de alguien que los acaba de subir y todavía no ha guardado.

    Las consultas van SIN `db.q()`: ese devuelve «vacío» cuando la base falla, y
    aquí «ningún plan los usa» significaría borrarlos todos.
    """
    try:
        archivos = _cubo().list(str(equipo), {'limit': 1000})
        limite = datetime.now(timezone.utc) - timedelta(days=1)
        viejos = ['%s/%s' % (equipo, a['name']) for a in archivos
                  if a.get('id') and a.get('created_at') and
                  datetime.fromisoformat(a['created_at'].replace('Z', '+00:00')) < limite]
        if not viejos:
            return 0
        planes = (db.sb().table('fut_tactical_plays').select('charla:datos->charla')
                  .eq('coach_id', equipo).execute().data)
        if planes is None or len(planes) >= 1000:      # la base corta ahí: no se ve todo
            return 0
        usados = {c.get('ruta') for p in planes for c in (p.get('charla') or [])
                  if isinstance(c, dict)}
        sobran = [v for v in viejos if v not in usados]
        if sobran:
            _cubo().remove(sobran)
        return len(sobran)
    except Exception as e:
        logger.warning('charla: no se pudo barrer: %s', e)
        return 0
