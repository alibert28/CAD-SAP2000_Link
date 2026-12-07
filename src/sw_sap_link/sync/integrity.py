"""Guardas de integridad de V10; sin decisiones de modelado estructural.

Se usan sobre el modelo activo *antes* de eliminar Frames o publicar un vínculo.
El módulo no necesita COM para sus pruebas unitarias.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
import json
import math

import sw_sap_link.sync.sincronizacion as s


class IntegrityError(RuntimeError):
    pass


def sha_file(path: Path) -> str:
    """Hash real del archivo guardado (no sólo mtime)."""
    h = sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def options_digest(axes, omit, tol_mm) -> str:
    if not math.isfinite(float(tol_mm)) or float(tol_mm) <= 0:
        raise IntegrityError('Tolerancia inválida.')
    data = {'axes': list(axes), 'omit_construction': bool(omit), 'tol_m': float(tol_mm) / 1000}
    return sha256(json.dumps(data, sort_keys=True).encode('utf-8')).hexdigest()


def check_preflight(preview, source, axes, omit, tol_mm):
    if preview.get('source_file_sha256') != sha_file(source):
        raise IntegrityError('El archivo .SLDPRT guardado cambió desde la vista previa. Compara nuevamente.')
    if preview.get('options_sha256') != options_digest(axes, omit, tol_mm):
        raise IntegrityError('Se cambiaron los ejes, la tolerancia o la opción de construcción. Compara nuevamente.')


def protect_orphan_points(model, names, points, log):
    """Conserva el objeto Point si se elimina su último Frame.

    SAP2000 puede eliminar automáticamente un punto sin elementos salvo que
    sea especial. Esto preserva sus apoyos/cargas asociadas al nombre.
    No crea barras ni conexiones ni mueve coordenadas.
    """
    for name in names:
        if name not in points:
            raise IntegrityError(f'No se conoce la coordenada original del nudo huérfano {name}.')
        try:
            s.sap_call(model.PointObj.SetSpecialPoint(name, True, 0), f'SetSpecialPoint({name})')
        except Exception as exc:
            raise IntegrityError(f'No se puede proteger el nudo {name} de una baja automática. '
                                 'No se eliminará ningún Frame; revisa compatibilidad API SAP2000.') from exc
        log(f'Nudo {name}: protegido como punto especial para conservar sus asignaciones.')


def verify_orphan_points(model, names, before, tol):
    for name in names:
        try:
            out = s.sap_call(model.PointObj.GetCoordCartesian(name, 0, 0, 0, 'Global'),
                             f'GetCoordCartesian(nudo protegido {name})')
        except Exception as exc:
            raise IntegrityError(f'SAP2000 eliminó o dejó inaccesible el nudo protegido {name}.') from exc
        xyz = tuple(float(x) for x in out)
        if len(xyz) != 3 or s.dist(xyz, before[name]) > max(2e-6, float(tol)):
            raise IntegrityError(f'El nudo protegido {name} cambió de coordenadas.')


def verify_retained_assignments(before, after, frames, points):
    """Compara solo las asignaciones cuya lectura fue fiable en AMBOS estados."""
    for field in ('sections', 'releases'):
        a, b = before.get(field, {}), after.get(field, {})
        if a and not b:
            raise IntegrityError(f'La lectura de {field} falló tras sincronizar.')
        for name in frames:
            if name in a and (name not in b or a[name] != b[name]):
                raise IntegrityError(f'La asignación {field} cambió en el Frame {name}.')
    a, b = before.get('restraints', {}), after.get('restraints', {})
    if a and not b:
        raise IntegrityError('La lectura de apoyos falló tras sincronizar.')
    for name in points:
        if name in a and (name not in b or a[name] != b[name]):
            raise IntegrityError(f'Cambió el apoyo del nudo conservado {name}.')


def write_audit(path, *, original, revision, backup, preview, summary):
    """Informe no autoritativo (el vínculo .cadlink.json sí es autoritativo)."""
    payload = {
        'app': 'CAD-SAP Link V10.16',
        'original_sdb': str(original), 'revision_sdb': str(revision),
        'backup_sdb': str(backup),
        'source': preview['source'], 'source_file_sha256': preview['source_file_sha256'],
        'summary': summary,
        'warnings': preview.get('warnings', []),
        'nota': ('El informe no sustituye la verificación ingenieril. '
                 'No se auditan todas las combinaciones de cargas y asignaciones especiales.'),
    }
    s.write_json_atomic(path, payload)
    return path
