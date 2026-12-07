"""SW–SAP Link V7: identificadores de croquis y resolucion MANUAL segura.

Esta capa no modifica SAP2000 ni SOLIDWORKS. Una correspondencia manual
significa que una nueva entidad SW reemplaza a la entidad previamente ligada,
no que se crea o elimina un elemento Frame. Toda conectividad se revalida.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
import sw_sap_link.sync.sincronizacion as s


class ConflictError(RuntimeError):
    pass


def short_id(key: str) -> str:
    try:
        a = json.loads(key)
        if isinstance(a, list) and len(a) >= 3:
            return f'{a[0]} · {a[2]}'
    except (TypeError, ValueError):
        pass
    return str(key)


def sketch_name(key: str) -> str:
    try:
        a = json.loads(key)
        if isinstance(a, list) and len(a) == 3:
            return str(a[0])
    except (TypeError, ValueError):
        pass
    return ''


def difference(tagged, manifest):
    """Todos los elementos ajenos al enlace original son cambios de identidad.

    No se infiere automaticamente que sean barras agregadas o eliminadas: una
    linea reemplazada puede cambiar de ID aunque la topologia sea equivalente.
    """
    old = set(manifest['segments'])
    new = {line.key for line in tagged}
    if len(new) != len(tagged):
        raise ConflictError('SOLIDWORKS devolvió IDs de segmentos duplicados.')
    missing = sorted(old - new)
    extra = sorted(new - old)
    return {
        'missing': [{'key': key, 'label': short_id(key),
                     'frame': manifest['segments'][key]['frame']} for key in missing],
        'extra': [{'key': key, 'label': short_id(key)} for key in extra],
        'common': len(old & new), 'total_old': len(old), 'total_new': len(new),
    }


def normalize_remaps(tagged, manifest, remaps):
    """Valida correspondencias old_SW_ID -> new_SW_ID explícitas y biunívocas."""
    delta = difference(tagged, manifest)
    lost = {x['key'] for x in delta['missing']}
    gained = {x['key'] for x in delta['extra']}
    remaps = dict(remaps or {})
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in remaps.items()):
        raise ConflictError('Las correspondencias deben ser pares de identificadores.')
    if len(set(remaps.values())) != len(remaps):
        raise ConflictError('Una línea nueva no puede sustituir varias líneas antiguas.')
    for old, new in remaps.items():
        if old not in lost:
            raise ConflictError(f'La línea de origen ya no está pendiente: {short_id(old)}.')
        if new not in gained:
            raise ConflictError(f'La línea nueva no está pendiente: {short_id(new)}.')
        if sketch_name(old) != sketch_name(new):
            raise ConflictError('La sustitución entre croquis distintos está bloqueada.')
    return delta, remaps


def resolve(tagged, manifest, remaps):
    """Entrega segmentos equivalentes con IDs antiguos y mapeo para nuevo JSON.

    Exige resolver TODOS los IDs y la misma cantidad de barras. El comprobador
    de incidencias ``build_move_plan`` debe ejecutarse DESPUÉS con los tags
    equivalentes; este módulo por sí solo no autoriza aplicar en SAP2000.
    """
    delta, remaps = normalize_remaps(tagged, manifest, remaps)
    lost = {x['key'] for x in delta['missing']}
    gained = {x['key'] for x in delta['extra']}
    unmapped_old = lost - set(remaps)
    unmapped_new = gained - set(remaps.values())
    if unmapped_old or unmapped_new:
        raise ConflictError(
            f'Identidades sin resolver: {len(unmapped_old)} antiguas y '
            f'{len(unmapped_new)} nuevas. No se crean ni eliminan barras sin revisión.')
    inverse = {new: old for old, new in remaps.items()}
    effective = [s.Segmento(inverse.get(seg.key, seg.key), seg.a, seg.b) for seg in tagged]
    if len(effective) != len(manifest['segments']) or {x.key for x in effective} != set(manifest['segments']):
        raise ConflictError('La vinculación de líneas no es biunívoca.')
    linked_new = {}
    for seg in tagged:
        old = inverse.get(seg.key, seg.key)
        linked_new[seg.key] = dict(manifest['segments'][old])
    return effective, linked_new
