"""Lectura estrictamente de SOLO LECTURA de ejes locales e insertion point.

Nunca supone valores por defecto si una API COM no devuelve el campo.
GetInsertionPoint_1 incluye Mirror3 (SAP2000 v24.2 documentó su firma);
la firma clásica no lo incluye: el resultado se mantiene en None.
"""
from __future__ import annotations

import math
from typing import Any
from sw_sap_link.sync import sincronizacion as s


def _call(method, variants, label):
    errors = []
    for args in variants:
        try:
            out = s.sap_call(method(*args), label)
            return tuple(out)
        except Exception as exc:
            errors.append(f'{type(exc).__name__}: {str(exc)[:120]}')
    raise RuntimeError(f'{label}: ' + ' / '.join(errors[-2:]))


def _vec3(value):
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        raise ValueError('Se esperaba un vector de tres desplazamientos')
    result = [float(v) for v in value]
    if any(not math.isfinite(v) for v in result):
        raise ValueError('Desplazamiento no finito')
    return result


def read_local_axes(model: Any, frame: str) -> dict:
    raw = _call(model.FrameObj.GetLocalAxes,
                [(frame, 0.0, False), (frame, 0.0), (frame,)],
                f'GetLocalAxes({frame})')
    if len(raw) not in (1, 2):
        raise ValueError(f'GetLocalAxes devolvió {len(raw)} salidas, se esperaban 1 o 2')
    angle = float(raw[0])
    if not math.isfinite(angle):
        raise ValueError('Ángulo de ejes locales no finito')
    return {'angle_deg': angle, 'advanced': bool(raw[1]) if len(raw) == 2 else None}


def _parse_insertion(raw, modern: bool):
    expected = 7 if modern else 6
    if len(raw) != expected:
        raise ValueError(f'GetInsertionPoint devolvió {len(raw)} salidas (esperadas {expected})')
    if modern:
        cardinal, mirror2, mirror3, stiff, offset_i, offset_j, csys = raw
    else:
        cardinal, mirror2, stiff, offset_i, offset_j, csys = raw
        mirror3 = None
    cardinal = int(cardinal)
    if not 1 <= cardinal <= 11:
        raise ValueError(f'Punto cardinal no válido: {cardinal}')
    if not isinstance(csys, str) or not csys.strip():
        raise ValueError('No se obtuvo sistema de coordenadas de insertion point')
    return {'cardinal_point': cardinal, 'mirror2': bool(mirror2),
            'mirror3': (bool(mirror3) if mirror3 is not None else None),
            'stiffness_transform': bool(stiff),
            'offset_i_m': _vec3(offset_i), 'offset_j_m': _vec3(offset_j),
            'coordinate_system': csys, 'api': 'GetInsertionPoint_1' if modern else 'GetInsertionPoint'}


def read_insertion_point(model: Any, frame: str) -> dict:
    api = model.FrameObj
    errors = []
    # Algunos SAP2000 no ofrecen _1: probar entonces la firma documentada clásica.
    method = getattr(api, 'GetInsertionPoint_1', None)
    if method is not None:
        try:
            out = _call(method,
                        [(frame, 10, False, False, True, [], [], 'Local'),
                         (frame, 10, False, False, True, [0.0]*3, [0.0]*3, 'Local'),
                         (frame,)],
                        f'GetInsertionPoint_1({frame})')
            return _parse_insertion(out, True)
        except Exception as exc:
            errors.append(str(exc))
    try:
        out = _call(api.GetInsertionPoint,
                    [(frame, 10, False, True, [], [], 'Local'),
                     (frame, 10, False, True, [0.0]*3, [0.0]*3, 'Local'),
                     (frame,)],
                    f'GetInsertionPoint({frame})')
        return _parse_insertion(out, False)
    except Exception as exc:
        errors.append(str(exc))
        raise RuntimeError('; '.join(errors[-2:])) from exc


def read_frame_visual(model, frame: str):
    """Datos y errores parciales (None significa: no se pudo leer)."""
    errors = []
    axes = insertion = None
    for field, fn in [('Local Axes', read_local_axes), ('Insertion Point', read_insertion_point)]:
        try:
            value = fn(model, frame)
            if field == 'Local Axes': axes = value
            else: insertion = value
        except Exception as exc:
            errors.append({'campo': f'{field}({frame})', 'critico': True,
                           'motivo': str(exc)[:350]})
    return {'local_axes_detail': axes, 'insertion_point': insertion, 'errors': errors}


def short_axes(value):
    if value is None: return 'No leído'
    angle = float(value['angle_deg'])
    suffix = ' · avanzado' if value.get('advanced') is True else ''
    if value.get('advanced') is None: suffix = ' · modo no leído'
    return f'{angle:g}°{suffix}'


# Nombres del manual CSI: puntos 1-9 sobre el contorno, 10 centroide,
# 11 centro de cortante. No dependen del material ni de la orientación global.
CARDINAL_POINTS = {
    1: 'Esquina inferior izquierda',
    2: 'Centro inferior',
    3: 'Esquina inferior derecha',
    4: 'Centro izquierdo',
    5: 'Centro geométrico',
    6: 'Centro derecho',
    7: 'Esquina superior izquierda',
    8: 'Centro superior',
    9: 'Esquina superior derecha',
    10: 'Centroide de la sección',
    11: 'Centro de cortante',
}


def cardinal_label(number):
    try:
        key = int(number)
    except (ValueError, TypeError):
        return 'No leído'
    return CARDINAL_POINTS.get(key, f'Punto desconocido ({key})')


def cardinal_tooltip(number):
    try:
        key = int(number)
    except (ValueError, TypeError):
        return 'No se pudo leer el punto cardinal.'
    meaning = CARDINAL_POINTS.get(key)
    if meaning is None:
        return f'CP{key}: valor de punto cardinal no reconocido.'
    return (f'CP{key} — {meaning}.\n'
            'Referencia de inserción de la sección respecto al eje dibujado '
            'del Frame, en el plano de sus ejes locales 2–3.')


def insertion_components(value):
    """Campos breves de solo lectura: CP, espejo 2, espejo 3, rigidez.

    No inventar valores cuando una API antigua no devuelve Mirror3.
    """
    if value is None:
        return ('No leído', 'No leído', 'No leído', 'No leído')
    cardinal = value.get('cardinal_point')
    cp = f'CP{cardinal}' if cardinal in CARDINAL_POINTS else 'No leído'
    def yesno(v):
        return 'Sí' if v is True else ('No' if v is False else 'No leído')
    return (cp, yesno(value.get('mirror2')), yesno(value.get('mirror3')),
            yesno(value.get('stiffness_transform')))


def short_insertion(value):
    """Representación larga mantenida por compatibilidad con otras vistas."""
    cp, m2, m3, rigid = insertion_components(value)
    if value is None:
        return 'No leído'
    label = cardinal_label(value.get('cardinal_point'))
    mirror = 'sin espejo' if m2 == 'No' and m3 == 'No' else (
        ', '.join((axis if flag == 'Sí' else axis + ' ?')
                  for axis, flag in (('espejo eje 2', m2), ('espejo eje 3', m3))
                  if flag in ('Sí', 'No leído')) or 'sin espejo')
    stiffness = ('rigidez transformada' if rigid == 'Sí' else
                 ('sin transformar rigidez' if rigid == 'No' else 'rigidez no leída'))
    return f'{label} ({cp}) · {mirror} · {stiffness}'


def short_offsets(value):
    if value is None: return 'No leído'
    def fmt(seq): return '(' + ', '.join(f'{n:g}' for n in seq) + ')'
    return f"I{fmt(value['offset_i_m'])} J{fmt(value['offset_j_m'])} m [{value['coordinate_system']}]"


def next_b_name(names):
    """Nombre nuevo creciente B<n>, nunca reutiliza un nombre ocupado."""
    used = {str(x).upper() for x in names}
    numbers = [int(n[1:]) for n in used if n.startswith('B') and n[1:].isdigit()]
    i = max(numbers, default=0) + 1
    while f'B{i}' in used: i += 1
    return f'B{i}'


def frame_sort_key(name):
    """Orden natural de nombres: B1, B2, B10 (no B1, B10, B2)."""
    import re
    raw=str(name)
    match=re.fullmatch(r'(?i)B(\d+)', raw)
    if match: return (0, int(match.group(1)), raw)
    match=re.fullmatch(r'\d+', raw)
    if match: return (1, int(raw), raw)
    # Otros prefijos no se renombran ni reinterpretan.
    return (2, raw.casefold(), raw)
