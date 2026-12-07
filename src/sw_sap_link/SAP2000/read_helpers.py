"""CAD–SAP Link V7: vista previa de diferencias de identidad y sincronizacion protegida.

No agrega ni elimina objetos Frame existentes. Permite re-identificar manualmente
una linea de SW que sustituye a otra SOLO cuando la topologia permanece identica.
"""
from __future__ import annotations

from sw_sap_link.diagnostics import measured

import json
from hashlib import sha256
from pathlib import Path

import sw_sap_link.sync.identity as changes
import sw_sap_link.sync.sincronizacion as s
import sw_sap_link.SAP2000.sap_vivo as live

SyncBlocked = live.SyncBlocked
connect_sap = live.connect_sap
connection_info = live.connection_info
link_open = live.link_open
validate_settings = live.validate_settings


@measured("linked_model.read")
def load_for_compare(source, sdb, axes, omit, tol_mm, core, log, progress=None):
    live.validate_settings(source, sdb, axes, omit, tol_mm)
    link = s.sidecar(sdb)
    if not link.is_file():
        raise SyncBlocked('Falta el .cadlink.json del SDB. Vincúlalo antes de editar el croquis.')
    raw = link.read_bytes()
    manifest = json.loads(raw)
    s.validate_manifest(source, sdb, axes, omit, tol_mm, manifest)
    tagged = s.load_tagged(source, omit, axes, core, log, progress=progress)
    return tagged, manifest, raw


def compare_open(source: Path, sdb: Path, axes, omit: bool, tol_mm: float,
                 core, log, remaps=None, pid=None):
    """Comparar NUNCA modifica geometría, secciones ni archivos SAP."""
    tagged, manifest, raw = load_for_compare(source, sdb, axes, omit, tol_mm, core, log)
    delta, remaps = changes.normalize_remaps(tagged, manifest, remaps)
    sap = connect_sap(pid)
    model = sap.SapModel
    with live.metric_units(model):
        live.verify_active(model, sdb)
        frames, points = s.frame_geometry(model)
        assignments = live.simple_sap_assignments(model, frames, points)
        reason = None
        targets = {}
        linked_new = {}
        try:
            effective, linked_new = changes.resolve(tagged, manifest, remaps)
            targets = s.build_move_plan(effective, manifest, frames, points, tol_mm / 1000.)
        except (changes.ConflictError, RuntimeError, ValueError) as exc:
            reason = str(exc)

    changed = []
    moves = 0
    if not reason:
        moves = sum(s.dist(points[p], xyz) > 1e-9 for p, xyz in targets.items())
        keys_remapped = set(remaps)
        for old_key, old_link in sorted(manifest['segments'].items(), key=lambda v: v[1]['frame']):
            pi, pj = old_link['i'], old_link['j']
            displacement = max(s.dist(points[pi], targets[pi]), s.dist(points[pj], targets[pj]))
            relinked = old_key in keys_remapped
            if displacement <= 1e-9 and not relinked:
                continue
            length_before = s.dist(points[pi], points[pj])
            length_after = s.dist(targets[pi], targets[pj])
            changed.append({
                'frame': old_link['frame'], 'section': assignments['sections'].get(old_link['frame'], 'No leído'),
                'before_m': length_before, 'after_m': length_after,
                'kind': 'ID restaurado' if relinked and displacement <= 1e-9 else
                        ('ID + geometría' if relinked else
                         ('Longitud' if abs(length_before - length_after) > 1e-8 else 'Posición')),
                'displacement_m': displacement,
            })
    for item in delta['missing']:
        item['section'] = assignments['sections'].get(item['frame'], 'No leído')
    pending_old = {x['key'] for x in delta['missing']} - set(remaps)
    pending_new = {x['key'] for x in delta['extra']} - set(remaps.values())
    return {
        'sdb': str(sdb.resolve()), 'source': str(source.resolve()),
        'sap_geometry': live.fingerprint(frames, points),
        'sw_geometry': live.tagged_hash(tagged),
        'manifest_sha256': sha256(raw).hexdigest(),
        'moves': moves, 'nodes': len(points), 'frames': len(frames),
        'changes': changed, 'warnings': assignments['warnings'],
        'remaps': dict(remaps), 'delta': delta, 'linked_new': linked_new,
        'pending_old': len(pending_old), 'pending_new': len(pending_new),
        'blocked_reason': reason, 'can_apply': not reason and bool(moves or remaps),
    }


def apply_open(preview, source: Path, sdb: Path, axes, omit: bool, tol_mm: float,
               core, log, pid=None):
    """Aplicar SOLO previa confirmación de la GUI. Respaldos antes de tocar geometría."""
    if preview.get('blocked_reason') or not preview.get('can_apply'):
        raise SyncBlocked('No hay una previsualización válida y con cambios pendientes.')
    live.validate_settings(source, sdb, axes, omit, tol_mm)
    if str(sdb.resolve()) != preview.get('sdb') or str(source.resolve()) != preview.get('source'):
        raise SyncBlocked('La previsualización pertenece a otros archivos. Compara nuevamente.')
    tagged, manifest, raw = load_for_compare(source, sdb, axes, omit, tol_mm, core, log)
    if sha256(raw).hexdigest() != preview['manifest_sha256']:
        raise SyncBlocked('El archivo de vínculo cambió. Compara nuevamente.')
    if live.tagged_hash(tagged) != preview['sw_geometry']:
        raise SyncBlocked('El croquis cambió desde la comparación. Compara nuevamente.')
    delta, remaps = changes.normalize_remaps(tagged, manifest, preview.get('remaps', {}))
    effective, linked_new = changes.resolve(tagged, manifest, remaps)
    sap = connect_sap(pid)
    model = sap.SapModel
    backup = None
    revision = None
    try:
        with live.metric_units(model):
            live.verify_active(model, sdb)
            live.ensure_unlocked(model)
            frames, points = s.frame_geometry(model)
            if live.fingerprint(frames, points) != preview['sap_geometry']:
                raise SyncBlocked('La geometría SAP2000 cambió desde la comparación.')
            targets = s.build_move_plan(effective, manifest, frames, points, tol_mm / 1000.)
            moves = [(name, xyz) for name, xyz in targets.items() if s.dist(points[name], xyz) > 1e-9]
            from sw_sap_link.sync.spatial import first_prior_collision
            collision = first_prior_collision(points, moves, tol_mm / 1000.)
            if collision is not None:
                name, other = collision
                raise SyncBlocked(f'El nudo {name} coincide con una posición anterior de {other}. '
                                  'Se bloqueó antes de guardar o mover nada.')
            if not moves and not remaps:
                return {'status': 'sin_cambios', 'path': str(sdb), 'nodes': len(points), 'frames': len(frames)}
            before_assignments = live.simple_sap_assignments(model, frames, points)
            backup = live.fresh_file(sdb, 'SWBACKUP')
            revision = live.fresh_file(sdb, 'SW')
            log('Guardando un respaldo del modelo activo, incluidas las asignaciones no guardadas...')
            s.sap_call(model.File.Save(str(backup)), 'File.Save(backup)')
            s.sap_call(model.File.Save(str(revision)), 'File.Save(revisión previa)')
            for name, xyz in moves:
                s.sap_call(model.EditPoint.ChangeCoordinates_1(name, *map(float, xyz), True),
                           f'ChangeCoordinates_1({name})')
            after_frames, after_points = s.frame_geometry(model)
            if frames != after_frames:
                raise SyncBlocked('SAP2000 cambió los objetos Frame o su conectividad.')
            for name, dest in targets.items():
                if name not in after_points or s.dist(after_points[name], dest) > max(tol_mm/1000., 2e-6):
                    raise SyncBlocked(f'No se pudo verificar el nuevo nudo {name}.')
            after_assignments = live.simple_sap_assignments(model, after_frames, after_points)
            live.assert_assignments_unchanged(before_assignments, after_assignments)
            # Guardar el archivo antes del .json vinculado evita publicar un enlace
            # hacia un SDB que no haya sido creado completamente.
            s.sap_call(model.File.Save(str(revision)), 'File.Save(revisión final)')
            updated = s.make_manifest(source, revision, axes, omit, tol_mm / 1000., tagged, linked_new)
            s.write_json_atomic(s.sidecar(revision), updated)
            try:
                model.View.RefreshView(0, False)
            except Exception:
                pass
            log(f'Conservados {len(frames)} objetos Frame y sus asignaciones. '
                f'Se movieron {len(moves)} nudos y se actualizaron {len(remaps)} IDs.')
            return {'status': 'ok', 'nodes': len(targets), 'frames': len(frames),
                    'path': str(revision), 'backup': str(backup), 'moves': len(moves),
                    'relinks': len(remaps), 'warnings': before_assignments['warnings']}
    except Exception:
        if backup is not None and backup.exists():
            try:
                s.sap_call(model.File.OpenFile(str(backup)), 'Reabrir respaldo')
                log('Se restauró el modelo desde el respaldo.')
            except Exception as exc:
                log('ADVERTENCIA: no se pudo restaurar el respaldo: ' + str(exc))
                log('Respaldo disponible en: ' + str(backup))
        raise


def highlight_frame(sdb: Path, frame: str, log, pid=None):
    """Selección visual en SAP2000; no edita geometría ni archivo."""
    sap = connect_sap(pid)
    model = sap.SapModel
    live.verify_active(model, sdb)
    frames, _ = s.frame_geometry(model)
    if frame not in frames:
        raise SyncBlocked(f'La barra {frame} ya no existe en el SAP2000 abierto.')
    s.sap_call(model.FrameObj.SetSelected(frame, True, 0), f'FrameObj.SetSelected({frame})')
    try:
        model.View.RefreshView(0, False)
    except Exception:
        pass
    log(f'Barra {frame} seleccionada en SAP2000. No se modificó la estructura.')
    return {'frame': frame}
