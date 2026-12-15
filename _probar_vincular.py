# -*- coding: utf-8 -*-
r"""Vincular una ficha manual a una cuenta pasa TODO, sin cambiar un valor.

Antes `/api/manual/<id>/vincular` solo traspasaba las evaluaciones y
desactivaba la ficha: el Perfil Dinámico, el histórico, la asistencia y la
ficha médica se quedaban colgando de una ficha invisible. Esta prueba lo vigila
contra el Supabase de verdad, con el coach de prueba de `_probar.py` y una
cuenta `vincular@prueba.profoot` propia que se borra al terminar.

    .venv\Scripts\python.exe _probar_vincular.py
"""
import sys

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import app as aplicacion  # noqa: E402
from _probar import CLAVE, CUENTAS, DOMINIO, entrar, preparar  # noqa: E402
from usuarios import hash_password  # noqa: E402
from futbol import db  # noqa: E402

VERDE, ROJO, FIN = '\033[92m', '\033[91m', '\033[0m'
_ok = _mal = 0
CORREO = f'vincular@{DOMINIO}'


def comprobar(texto, condicion, detalle=''):
    global _ok, _mal
    if condicion:
        _ok += 1
        print(f'{VERDE}  ✓{FIN} {texto}')
    else:
        _mal += 1
        print(f'{ROJO}  ✗ {texto}  {detalle}{FIN}')


def post(c, url, datos):
    with c.session_transaction() as s:
        tok = s.get('_csrf')
    r = c.post(url, json=datos, headers={'X-CSRFToken': tok})
    return r.status_code, r.get_json() or {}


def main():
    aplicacion.app.config['SESSION_COOKIE_SECURE'] = False
    ids = preparar()
    coach = ids['coach_pro']

    cuenta = db.insert('usuarios', {'nombre': 'Prueba Vincular', 'correo': CORREO,
                                    'rol': 'paciente', 'tier': 'free', 'activo': False,
                                    'password': hash_password(CLAVE)},
                       'cuenta vincular', obligatorio=True)
    pid = cuenta['id']
    db.insert('fut_plantilla', {'coach_id': coach, 'player_id': pid, 'activo': True},
              'plantilla vincular', obligatorio=True)
    ficha = db.insert('fut_manual_players', {
        'coach_id': coach, 'nombre': "Ficha D'Vincular", 'dorsal': 77,
        'posicion': 'Pivote', 'pie_habil': 'Izquierdo', 'activo': True,
        'registrado_por': coach}, 'ficha vincular', obligatorio=True)
    mid = ficha['id']
    try:
        db.insert('fut_attributes', {'manual_player_id': mid, 'pase': 63,
                                     'velocidad': 71, 'overall': 67}, 'attrs', obligatorio=True)
        for semana in ('2026-11-02', '2026-11-09'):
            db.insert('fut_attribute_history', {'manual_player_id': mid, 'semana': semana,
                                                'overall': 60, 'atributos': {}}, 'hist',
                      obligatorio=True)
        # La cuenta ya tenía esa semana: la de la ficha NO puede pisarla.
        db.insert('fut_attribute_history', {'player_id': pid, 'semana': '2026-11-09',
                                            'overall': 55, 'atributos': {}}, 'hist cuenta',
                  obligatorio=True)
        db.insert('fut_medical', {'manual_player_id': mid, 'alergias': 'polen'},
                  'medico', obligatorio=True)

        c = aplicacion.app.test_client()
        if not entrar(c, CUENTAS['coach_pro']['correo']):
            raise SystemExit('No se pudo entrar como coach_pro')

        html = c.get('/coach/jugadores-manuales').get_data(as_text=True)
        comprobar('la pantalla ofrece vincular la ficha', f'vin-sel-{mid}' in html)
        comprobar('y la cuenta aparece en el selector', f'value="{pid}"' in html)
        comprobar('un apostrofe en el nombre no rompe el boton',
                  'data-nombre="Ficha D&#39;Vincular"' in html and "D'Vincular')" not in html)

        st, j = post(c, f'/api/manual/{mid}/vincular', {'player_id': pid})
        comprobar('vincular responde 200', st == 200, f'{st} {j}')
        print('    ', j.get('mensaje'))

        a = db.one('fut_attributes', 'a', player_id=pid) or {}
        comprobar('el perfil dinámico pasó a la cuenta con los mismos valores',
                  (a.get('pase'), a.get('velocidad'), a.get('overall')) == (63, 71, 67), a)
        comprobar('y no quedó en la ficha', not db.rows('fut_attributes', 'x', manual_player_id=mid))
        h = {r['semana'][:10]: r['overall'] for r in
             db.rows('fut_attribute_history', 'h', player_id=pid) or []}
        comprobar('la semana libre pasó', h.get('2026-11-02') == 60, h)
        comprobar('la semana que la cuenta ya tenía no se pisó', h.get('2026-11-09') == 55, h)
        comprobar('el conflicto se informa',
                  (j.get('conflictos') or {}).get('fut_attribute_history') == 1, j)
        comprobar('la ficha médica pasó',
                  (db.one('fut_medical', 'm', player_id=pid) or {}).get('alergias') == 'polen')
        perfil = db.one('fut_player_profile', 'p', user_id=pid) or {}
        comprobar('dorsal, posición y pie llegan al perfil',
                  (perfil.get('dorsal'), perfil.get('posicion'), perfil.get('pie_habil'))
                  == (77, 'Pivote', 'izquierdo'), perfil)
        f = db.one('fut_manual_players', 'f', id=mid) or {}
        comprobar('la ficha queda vinculada e inactiva',
                  str(f.get('vinculado_a')) == str(pid) and f.get('activo') is False, f)

        st, _ = post(c, f'/api/manual/{mid}/vincular', {'player_id': pid})
        comprobar('vincular dos veces se rechaza', st == 400, st)
        html = c.get(f'/coach/jugador/{pid}').get_data(as_text=True)
        comprobar('el entrenador ve «Pivote» elegido en su ficha (no «Sin asignar»)',
                  '<option value="Pivote" selected>' in html)
        jug = aplicacion.app.test_client()
        comprobar('el jugador entra con su cuenta', entrar(jug, CORREO))
        html = jug.get('/perfil').get_data(as_text=True)
        comprobar('y en su perfil ve «Pivote» elegido',
                  '<option value="Pivote" selected>' in html)
        html = c.get('/coach/jugadores-manuales').get_data(as_text=True)
        comprobar('los archivados dicen a qué cuenta', 'Vinculado a Prueba Vincular' in html)
    finally:
        for t in ('fut_attributes', 'fut_attribute_history', 'fut_medical'):
            db.delete(t, 'limpiar', player_id=pid)
            db.delete(t, 'limpiar', manual_player_id=mid)
        db.delete('fut_player_profile', 'limpiar', user_id=pid)
        db.delete('fut_player_alerts', 'limpiar', player_id=pid)
        db.delete('fut_manual_players', 'limpiar', id=mid)
        db.delete('fut_plantilla', 'limpiar', player_id=pid)
        db.delete('usuarios', 'limpiar', id=pid)

    print(f'\n{_ok} bien, {_mal} mal')
    return 1 if _mal else 0


if __name__ == '__main__':
    sys.exit(main())
