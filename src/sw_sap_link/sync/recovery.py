"""V10.9 | Apertura de documentos y recuperación conservadora de archivos.

El manifiesto .cadlink.json solo almacena topología, nombres y coordenadas;
NO contiene perfiles, cargas, apoyos, liberaciones ni resultados SAP2000.
No se usa esta herramienta para restaurar esas asignaciones.
"""
from __future__ import annotations

import gc
import hashlib
import json
import math
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

import sw_sap_link.sync.sincronizacion as s
from sw_sap_link.SAP2000 import sap_vivo as live
from sw_sap_link.SAP2000.sections import require_no_section


class RecoveryBlocked(RuntimeError):
    """Rechaza una recuperación insegura, sin eliminar originales."""


@dataclass(frozen=True)
class LinkSnapshot:
    link: Path
    sdb: Path
    source: Path
    points: dict[str, tuple[float, float, float]]
    frames: dict[str, tuple[str, str]]


def _finite_point(values, label):
    if not isinstance(values, (tuple, list)) or len(values) != 3:
        raise RecoveryBlocked(f'Coordenadas inválidas en {label}.')
    try:
        result = tuple(float(v) for v in values)
    except (TypeError, ValueError) as exc:
        raise RecoveryBlocked(f'Coordenadas no numéricas en {label}.') from exc
    if not all(math.isfinite(v) for v in result):
        raise RecoveryBlocked(f'Coordenadas no finitas en {label}.')
    return result


def snapshot_from_link(link_path: Path, target_sdb: Path) -> LinkSnapshot:
    """Validación estricta previa: sólo reconstruye la geometría registrada."""
    link_path = Path(link_path).resolve()
    target_sdb = Path(target_sdb).resolve()
    if target_sdb.suffix.lower() != '.sdb':
        raise RecoveryBlocked('El archivo de destino debe ser un .sdb.')
    if not link_path.is_file():
        raise RecoveryBlocked('No se encontró el archivo .cadlink.json junto al SDB.')
    try:
        manifest = json.loads(link_path.read_text(encoding='utf-8'))
    except (ValueError, OSError, UnicodeError) as exc:
        raise RecoveryBlocked('El archivo .cadlink.json no es un JSON legible.') from exc
    if not isinstance(manifest, dict) or manifest.get('version') != 5:
        raise RecoveryBlocked('El vínculo no tiene el formato compatible (versión 5).')
    if Path(str(manifest.get('sdb', ''))).resolve() != target_sdb:
        raise RecoveryBlocked('El archivo de vínculo apunta a otro SDB. No se reconstruirá este destino.')
    raw_points = manifest.get('nodes')
    raw_frames = manifest.get('segments')
    if not isinstance(raw_points, dict) or not raw_points:
        raise RecoveryBlocked('El vínculo no contiene nudos recuperables.')
    if not isinstance(raw_frames, dict) or not raw_frames:
        raise RecoveryBlocked('El vínculo no contiene Frames recuperables.')
    points = {}
    for signature, record in raw_points.items():
        if not isinstance(record, dict) or not isinstance(record.get('sap_point'), str):
            raise RecoveryBlocked('Un nudo del vínculo tiene datos incompletos.')
        name = record['sap_point'].strip()
        if not name or name in points:
            raise RecoveryBlocked('Hay nombres de nudos vacíos o duplicados en el vínculo.')
        points[name] = _finite_point(record.get('xyz'), f'nudo {name}')
    frames = {}
    used_keys = set()
    for key, record in raw_frames.items():
        if not isinstance(key, str) or not isinstance(record, dict):
            raise RecoveryBlocked('El vínculo contiene segmentos de formato inválido.')
        frame, i, j = (record.get(part) for part in ('frame', 'i', 'j'))
        if any(not isinstance(v, str) or not v.strip() for v in (frame, i, j)):
            raise RecoveryBlocked('Un Frame tiene nombres de objeto incompletos.')
        if frame in frames or key in used_keys:
            raise RecoveryBlocked('Hay identificadores de Frames duplicados en el vínculo.')
        if i not in points or j not in points or i == j:
            raise RecoveryBlocked(f'El Frame {frame} referencia nudos inexistentes o repetidos.')
        if math.dist(points[i], points[j]) < 1e-10:
            raise RecoveryBlocked(f'El Frame {frame} tiene longitud cero en la última vinculación.')
        frames[frame] = (i, j)
        used_keys.add(key)
    source = Path(str(manifest.get('source', '')))
    return LinkSnapshot(link_path, target_sdb, source, points, frames)


def _file_stamp(path: Path):
    try:
        st=path.stat()
    except FileNotFoundError:
        return None
    return st.st_size, st.st_mtime_ns


def _file_hash(path: Path) -> str:
    h=hashlib.sha256()
    with path.open('rb') as reader:
        for block in iter(lambda:reader.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def _unique_backup(path: Path, tag: str) -> Path:
    for number in range(1, 10000):
        out = path.with_name(f'{path.stem}_{tag}_{number:03d}{path.suffix}')
        if not out.exists():
            return out
    raise RecoveryBlocked('No hay nombres disponibles para respaldos.')


def _check_model_not_active(target_sdb: Path, log):
    """No tocar una copia abierta en la instancia API visible.

    Otros procesos SAP pueden no ser visibles en el ROT. Un bloqueo del sistema
    de archivos detiene el reemplazo y mantiene el SDB y su respaldo.
    """
    try:
        obj = live.connect_sap()
    except Exception:
        log('Comprobación de sesión API: no hay SAP2000 activo accesible. Verifica que el SDB esté cerrado.')
        return
    actual = live.active_path(obj.SapModel)
    if actual == target_sdb.resolve():
        raise RecoveryBlocked(
            'El SDB seleccionado está abierto en SAP2000. Guárdalo y ciérralo '
            'antes de reconstruirlo. El botón no modificó ningún archivo.')


def _add_named_point(model, name, xyz):
    response = s.sap_call(model.PointObj.AddCartesian(*xyz, '', name, 'Global', True, 0),
                          f'PointObj.AddCartesian({name})')
    actual = str(response[0]) if response else ''
    if actual != name:
        raise RecoveryBlocked(f'SAP2000 no respetó el nombre del nudo {name!r} (devolvió {actual!r}).')


def _add_named_frame(model, name, i, j):
    response = s.sap_call(model.FrameObj.AddByPoint(i, j, '', 'None', name),
                          f'FrameObj.AddByPoint({name})')
    actual = str(response[0]) if response else ''
    if actual != name:
        raise RecoveryBlocked(f'SAP2000 no respetó el nombre del Frame {name!r} (devolvió {actual!r}).')
    require_no_section(model, actual)


def build_sdb_candidate(snapshot: LinkSnapshot, stage: Path, log, progress=None) -> None:
    """Crea nueva instancia SAP2000, no carga ni reemplaza el modelo original."""
    sap = None
    model = None
    try:
        sap = s.start_sap()
        model = sap.SapModel
        s.sap_call(model.InitializeNewModel(6), 'InitializeNewModel(kN-m-C)')
        s.sap_call(model.File.NewBlank(), 'File.NewBlank')
        s.sap_call(model.SetPresentUnits(6), 'SetPresentUnits(kN-m-C)')
        for idx, (name, xyz) in enumerate(sorted(snapshot.points.items()), 1):
            _add_named_point(model, name, xyz)
            if progress: progress('Reconstruyendo nudos desde el vínculo', idx, len(snapshot.points))
        for idx, (name, (i, j)) in enumerate(sorted(snapshot.frames.items()), 1):
            _add_named_frame(model, name, i, j)
            if progress: progress('Reconstruyendo Frames sin sección', idx, len(snapshot.frames))
        frames, points = s.frame_geometry(model, progress=progress)
        if frames != snapshot.frames:
            raise RecoveryBlocked('La topología reconstruida no coincide con el vínculo.')
        for name, expected in snapshot.points.items():
            if name not in points or math.dist(points[name], expected) > 1e-7:
                raise RecoveryBlocked(f'El nudo {name} no tiene las coordenadas esperadas.')
        for name in snapshot.frames:
            require_no_section(model, name)
        s.sap_call(model.File.Save(str(stage)), 'File.Save(SDB temporal reconstruido)')
        if not stage.is_file() or stage.stat().st_size == 0:
            raise RecoveryBlocked('SAP2000 no generó un SDB temporal válido.')
        log(f'SDB temporal verificado: {len(frames)} Frames, {len(snapshot.points)} nudos, secciones None.')
    finally:
        if sap is not None:
            from sw_sap_link.SAP2000.session import close_private
            close_private(sap, log=log)
        model = None
        sap = None
        gc.collect()


def recreate_sdb_from_link(sdb_path: Path, log, progress=None, *, builder=None,
                           check_open=True):
    """Operación transaccional: generar -> validar -> respaldar -> reemplazar.

    Los perfiles y otras asignaciones no pueden reconstruirse del JSON.
    """
    target = Path(sdb_path).resolve()
    if not target.parent.is_dir():
        raise RecoveryBlocked('La carpeta del SDB no existe.')
    link = s.sidecar(target)
    snapshot = snapshot_from_link(link, target)
    original_stamp = _file_stamp(target)
    link_digest = _file_hash(link)
    if check_open:
        _check_model_not_active(target, log)
    if progress: progress('Vínculo validado: geometría recuperable')
    stage = target.with_name(f'.{target.stem}.rebuild_{uuid4().hex}.sdb')
    backup = None
    try:
        (builder or build_sdb_candidate)(snapshot, stage, log, progress)
        if not stage.is_file() or stage.stat().st_size == 0:
            raise RecoveryBlocked('No se generó un SDB temporal válido; el original está intacto.')
        if _file_stamp(target) != original_stamp or _file_hash(link) != link_digest:
            raise RecoveryBlocked('El SDB o su vínculo cambiaron durante la reconstrucción. '
                                  'Se conservan los archivos originales.')
        if target.exists():
            backup = _unique_backup(target, 'RECUPERACION')
            shutil.copy2(target, backup)
            if _file_hash(backup) != _file_hash(target):
                raise RecoveryBlocked('El respaldo del SDB original no coincide byte a byte.')
            log('Copia completa del SDB original: ' + str(backup))
        if _file_stamp(target) != original_stamp or _file_hash(link) != link_digest:
            raise RecoveryBlocked('El SDB o el vínculo cambiaron después del respaldo. Se canceló el reemplazo.')
        if progress: progress('Sustituyendo SDB solo después de verificar y respaldar')
        # Atómico si el sistema permite reemplazo; Windows lo rechazará si está
        # bloqueado por SAP2000 y no se borrará el archivo anterior.
        os.replace(stage, target)
        log('SDB reconstruido en: ' + str(target))
        return {'path': str(target), 'backup': str(backup) if backup else None,
                'link': str(link), 'nodes': len(snapshot.points),
                'frames': len(snapshot.frames), 'assignments': 'NO_RECUPERABLES_DEL_JSON'}
    finally:
        if stage.exists():
            try: stage.unlink()
            except OSError: pass


def recreate_link_from_models(source: Path, sdb_path: Path, axes, omit: bool,
                              tol_mm: float, core, log, progress=None,
                              *, loader=None, matcher=None):
    """No modifica SDB: relee SW y SDB activo, exige coincidencia 1 a 1."""
    source = Path(source).resolve()
    sdb_path = Path(sdb_path).resolve()
    if source.suffix.lower() != '.sldprt' or not source.is_file():
        raise RecoveryBlocked('Selecciona un archivo .SLDPRT existente.')
    if sdb_path.suffix.lower() != '.sdb' or not sdb_path.is_file():
        raise RecoveryBlocked('Selecciona un archivo .SDB existente.')
    if not math.isfinite(tol_mm) or tol_mm <= 0:
        raise RecoveryBlocked('Tolerancia inválida para reconstruir el vínculo.')
    start_source_stamp = _file_stamp(source)
    start_sdb_stamp = _file_stamp(sdb_path)
    link = s.sidecar(sdb_path)
    link_stamp = _file_stamp(link)
    if progress: progress('Leyendo líneas e identificadores de SOLIDWORKS…')
    tagged = (loader or s.load_tagged)(source, omit, axes, core, log, progress=progress)
    if progress: progress('Leyendo Frames del SDB abierto…')
    if matcher is None:
        sap = live.connect_sap()
        model = sap.SapModel
        with live.metric_units(model):
            live.verify_active(model, sdb_path)
            frames, points = s.frame_geometry(model, progress=progress)
            matched = s.match_initial(tagged, frames, points, tol_mm / 1000., progress=progress)
    else:
        frames, points, matched = matcher(sdb_path, tagged, tol_mm / 1000., progress)
    # Verificación redundante ante APIs parciales, pruebas o formatos futuros.
    tagged_keys = {segment.key for segment in tagged}
    if set(matched) != tagged_keys:
        raise RecoveryBlocked('La vinculación no cubre exactamente todas las líneas de SOLIDWORKS.')
    if len(matched) != len(frames):
        raise RecoveryBlocked('Distinto número de segmentos SW y barras SAP2000.')
    matched_frame_names = [record.get('frame') for record in matched.values()]
    if len(set(matched_frame_names)) != len(matched_frame_names) or set(matched_frame_names) != set(frames):
        raise RecoveryBlocked('Las correspondencias Frame no son únicas o no cubren SAP2000.')
    manifest = s.make_manifest(source, sdb_path, axes, omit, tol_mm/1000., tagged, matched)
    if (start_source_stamp != _file_stamp(source) or
            start_sdb_stamp != _file_stamp(sdb_path) or
            link_stamp != _file_stamp(link)):
        raise RecoveryBlocked('El SLDPRT, SDB o vínculo cambió durante la lectura. '
                              'No se reemplazó el archivo de vinculación.')
    backup = None
    if link.exists():
        backup = _unique_backup(link, 'RECUPERACION')
        shutil.copy2(link, backup)
        if _file_hash(backup) != _file_hash(link):
            raise RecoveryBlocked('No se pudo verificar el respaldo del vínculo anterior.')
    if (start_source_stamp != _file_stamp(source) or
            start_sdb_stamp != _file_stamp(sdb_path) or
            link_stamp != _file_stamp(link)):
        raise RecoveryBlocked('Los modelos o el vínculo cambiaron después de la validación. '
                              'No se guardó el vínculo nuevo.')
    if progress: progress('Guardando nuevo vínculo tras verificación geométrica…')
    s.write_json_atomic(link, manifest)
    log(f'Vínculo regenerado: {len(matched)} Frames asociados a {len(tagged)} líneas SW.')
    return {'path': str(link), 'backup': str(backup) if backup else None,
            'nodes': len(manifest['nodes']), 'frames': len(matched),
            'sdb': str(sdb_path), 'source': str(source)}


def open_selected_file(path: Path, extension: str):
    """Equivalente a doble clic en Windows. No altera modelos ni conexiones COM."""
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() != extension.lower():
        raise RecoveryBlocked(f'Selecciona un archivo {extension} existente.')
    if sys.platform != 'win32':
        raise RecoveryBlocked('La apertura de SOLIDWORKS y SAP2000 requiere Windows.')
    os.startfile(str(path))  # type: ignore[attr-defined]
    return str(path)
