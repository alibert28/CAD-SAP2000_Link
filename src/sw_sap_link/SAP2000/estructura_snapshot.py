"""V10.10: inventario estructural SAP2000 de SOLO LECTURA.

Dos ficheros distintos por modelo:
 - .cadlink.json: geometria/identidades, existente desde V5.
 - .structdata.json: propiedades leidas de la instancia activa.

El inventario no es un formato de restauracion y NO altera ninguna propiedad.
Los fallos de lectura quedan visibles; una captura parcial no reemplaza a una
captura previa sin que el usuario lo autorice expresamente.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from sw_sap_link import project_files as pf
from typing import Any

from sw_sap_link.SAP2000 import sap_vivo as live
from sw_sap_link.SAP2000 import frame_visual as fv
from sw_sap_link.sync import sincronizacion as s

SCHEMA = 1


def structure_sidecar(sdb: Path) -> Path:
    return pf.structure_path(sdb)


def _primitive(value: Any) -> Any:
    """Normaliza solo tipos simples y matrices provenientes de SAFEARRAY COM."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError('La API devolvio un valor numerico no finito')
        return value
    if isinstance(value, (list, tuple)):
        return [_primitive(x) for x in value]
    # SAFEARRAY / numpy-like: iterables sin representar objetos COM por str()
    try:
        return [_primitive(x) for x in value]
    except TypeError as exc:
        raise ValueError(f'Tipo de respuesta COM no serializable: {type(value).__name__}') from exc


def _read(method, trials, label):
    """Probar firmas COM comunes; rechazar códigos de retorno no cero."""
    errors = []
    for args in trials:
        try:
            return _primitive(s.sap_call(method(*args), label))
        except Exception as exc:
            errors.append(f'{type(exc).__name__}: {str(exc)[:140]}')
    raise RuntimeError('; '.join(errors[-2:]) if errors else 'Sin firma de lectura')


def _capture(obj, method_name, trials, label, problems, essential=False):
    try:
        return _read(getattr(obj, method_name), trials, label)
    except Exception as exc:
        problems.append({
            'campo': label,
            'motivo': str(exc)[:300],
            'critico': bool(essential),
        })
        return None


def _load_rows(obj, method_name, entity, fields, problems):
    """Lee cargas por objeto y convierte los arrays paralelos a filas.

    En caso de fallar la llamada, devuelve None, NO []: es importante
    distinguir datos no leidos de la ausencia real de cargas.
    """
    raw = _capture(obj, method_name,
                   [(entity, 0, *([] for _ in fields)), (entity, 0, *([()] * len(fields)))],
                   f'{method_name}({entity})', problems, essential=True)
    if raw is None:
        return None
    if len(raw) != 1 + len(fields):
        problems.append({'campo': f'{method_name}({entity})', 'critico': True,
                         'motivo': f'Numero de campos inesperado: {len(raw)}'})
        return None
    count, *arrays = raw
    if count == 0:
        arrays = [([] if a is None else a) for a in arrays]
    if not isinstance(count, int) or count < 0 or any(
        not isinstance(a, list) or len(a) != count for a in arrays
    ):
        problems.append({'campo': f'{method_name}({entity})', 'critico': True,
                         'motivo': 'Recuento inconsistente de cargas'})
        return None
    return [dict(zip(fields, (array[i] for array in arrays))) for i in range(count)]


FRAME_POINT = ('frame', 'patron', 'tipo', 'sistema', 'direccion', 'distancia_relativa', 'distancia_m', 'valor')
FRAME_DISTRIBUTED = ('frame', 'patron', 'tipo', 'sistema', 'direccion', 'rel1', 'rel2', 'dist1_m', 'dist2_m', 'valor1', 'valor2')
POINT_FORCE = ('punto', 'patron', 'paso', 'sistema', 'F1', 'F2', 'F3', 'M1', 'M2', 'M3')
POINT_DISPL = ('punto', 'patron', 'paso', 'sistema', 'U1', 'U2', 'U3', 'R1', 'R2', 'R3')


def build_snapshot(model, sdb: Path, link: Path, progress=None):
    """Construye datos sin escribir archivos ni llamar Set* (excepto unidades
    gestionadas fuera por metric_units). Debe ejecutarse en el hilo STA COM.
    """
    if not link.is_file():
        raise live.SyncBlocked('No existe el .cadlink.json geométrico. Vincula antes de guardar el inventario.')
    raw_link = link.read_bytes()
    manifest = json.loads(raw_link.decode('utf-8'))
    if Path(manifest.get('sdb', '')).resolve() != Path(sdb).resolve():
        raise live.SyncBlocked('El .cadlink.json no pertenece al SDB conectado.')
    frames, frame_points = s.frame_geometry(model)
    problems = []
    read_frames = {}
    sec_names = set()
    for idx, frame in enumerate(sorted(frames), 1):
        section = _capture(model.FrameObj, 'GetSection', [(frame, '', ''), (frame,)],
                           f'GetSection({frame})', problems, essential=True)
        sec = section[0] if isinstance(section, list) and section and isinstance(section[0], str) else None
        if sec is None:
            problems.append({'campo': f'GetSection({frame})', 'critico': True,
                             'motivo': 'No se obtuvo el nombre del perfil'})
        elif sec not in ('None', ''):
            sec_names.add(sec)
        releases = _capture(model.FrameObj, 'GetReleases',
                            [(frame, [], [], [], []), (frame,)],
                            f'GetReleases({frame})', problems, essential=False)
        visual = fv.read_frame_visual(model, frame)
        problems.extend(visual['errors'])
        axes = (None if visual['local_axes_detail'] is None else
                [visual['local_axes_detail']['angle_deg'], visual['local_axes_detail']['advanced']])
        # Guardar cargas como registros con patrón, dirección, distribución y valor.
        concentrated = _load_rows(model.FrameObj, 'GetLoadPoint', frame, FRAME_POINT, problems)
        distributed = _load_rows(model.FrameObj, 'GetLoadDistributed', frame, FRAME_DISTRIBUTED, problems)
        read_frames[frame] = {
            'section': sec,
            'section_details': section,
            'releases': releases,
            # Mantener el campo existente y añadir los datos de inserción.
            'local_axes': axes,
            'local_axes_detail': visual['local_axes_detail'],
            'insertion_point': visual['insertion_point'],
            'loads': {'point': concentrated, 'distributed': distributed},
        }
        if progress:
            progress('Leyendo perfiles, liberaciones y cargas de Frames', idx, len(frames))

    # Incluye todos los puntos, incluso puntos especiales que no sean extremos de Frame.
    names_raw = _capture(model.PointObj, 'GetNameList', [(0, []), ()],
                         'PointObj.GetNameList', problems)
    names = sorted(frame_points)
    if names_raw is not None and len(names_raw) >= 2 and isinstance(names_raw[1], list):
        names = sorted(set(names) | set(str(n) for n in names_raw[1]))
    else:
        problems.append({'campo': 'PointObj.GetNameList', 'critico': True,
                         'motivo': 'No se garantizó la inclusión de puntos aislados'})
    point_data = {}
    for idx, point in enumerate(names, 1):
        restr = _capture(model.PointObj, 'GetRestraint', [(point, []), (point,)],
                         f'GetRestraint({point})', problems, essential=True)
        restraint = restr[0] if isinstance(restr, list) and restr and isinstance(restr[0], list) else None
        if restraint is not None and len(restraint) != 6:
            restraint = None
            problems.append({'campo': f'GetRestraint({point})', 'critico': True,
                             'motivo': 'El apoyo no tiene seis grados de libertad'})
        force = _load_rows(model.PointObj, 'GetLoadForce', point, POINT_FORCE, problems)
        displ = _load_rows(model.PointObj, 'GetLoadDispl', point, POINT_DISPL, problems)
        point_data[point] = {
            'restraint': restraint,
            'load_force': force,
            'load_displacement': displ,
        }
        if progress: progress('Leyendo apoyos y cargas de nudos', idx, len(names))

    # Referencias de materiales y secciones usadas. No inventar composición.
    materials = {}
    material_names_raw = _capture(model.PropMaterial, 'GetNameList', [(0, []), ()],
                                  'PropMaterial.GetNameList', problems)
    material_names = []
    if material_names_raw and len(material_names_raw) >= 2 and isinstance(material_names_raw[1], list):
        material_names = material_names_raw[1]
    else:
        problems.append({'campo': 'PropMaterial.GetNameList', 'critico': True,
                         'motivo': 'No se obtuvo el catálogo de materiales'})
    for name in material_names:
        mat = str(name)
        materials[mat] = {
            'type_oapi': _capture(model.PropMaterial, 'GetTypeOAPI', [(mat, 0), (mat,)],
                                  f'GetTypeOAPI({mat})', problems),
            'isotropic': _capture(model.PropMaterial, 'GetMPIsotropic',
                                  [(mat, 0.0, 0.0, 0.0, 0.0), (mat,)],
                                  f'GetMPIsotropic({mat})', problems),
        }
    sections = {}
    for name in sorted(sec_names):
        sections[name] = {
            'material': _capture(model.PropFrame, 'GetMaterial', [(name, ''), (name,)],
                                 f'PropFrame.GetMaterial({name})', problems),
            'type_oapi': _capture(model.PropFrame, 'GetTypeOAPI', [(name, 0), (name,)],
                                  f'PropFrame.GetTypeOAPI({name})', problems),
            'modifiers': _capture(model.PropFrame, 'GetModifiers', [(name, []), (name,)],
                                  f'PropFrame.GetModifiers({name})', problems),
        }
    patterns_raw = _capture(model.LoadPatterns, 'GetNameList', [(0, []), ()],
                            'LoadPatterns.GetNameList', problems)
    patterns = patterns_raw[1] if patterns_raw and len(patterns_raw) >= 2 else None
    if patterns is None:
        problems.append({'campo': 'LoadPatterns.GetNameList', 'critico': True,
                         'motivo': 'No se obtuvo el catálogo de patrones de carga'})

    snapshot = {
        'schema_version': SCHEMA,
        'kind': 'sap2000-structural-snapshot',
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'sdb': str(Path(sdb).resolve()),
        'geometry_link': str(link.resolve()),
        'geometry_link_sha256': hashlib.sha256(raw_link).hexdigest(),
        'geometry_fingerprint': live.fingerprint(frames, frame_points),
        'units': 'kN-m-C',
        'frames': read_frames,
        'points': point_data,
        'definitions': {'materials': materials, 'sections': sections, 'load_patterns': patterns},
        'coverage': {
            'complete': False,  # no se exportan TODAS las categorías de SAP2000
            'errors': problems,
            'unrepresented': [
                'Definiciones completas de todos los tipos de seccion',
                'Combinaciones/casos de carga y análisis',
                'Cargas de temperatura, gravedad, deformación, pretensado y otras especiales',
                'Asignaciones de áreas, cables, links y sólidos',
                'Diafragmas, restricciones especiales, resortes y masas no auditados',
                'Resultados del análisis, diseño y tablas avanzadas',
            ],
            'restorable_as_complete_sdb': False,
        },
    }
    return snapshot


def _atomic_write(path: Path, payload: dict):
    tmp = path.with_name(f'{path.name}.{os.getpid()}.tmp')
    try:
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False),
                       encoding='utf-8')
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def save_snapshot(snapshot: dict, sdb: Path, *, allow_partial_overwrite=False):
    """Evita reemplazar un inventario valioso por uno con lecturas fallidas."""
    path = structure_sidecar(sdb)
    if path.is_file() and not allow_partial_overwrite:
        try:
            old = json.loads(path.read_text(encoding='utf-8'))
            if old.get('kind') != 'sap2000-structural-snapshot' or old.get('schema_version') != SCHEMA:
                raise ValueError('Versión de inventario no compatible')
            # No bloquear el inventario solo porque aparezcan más Frames. Se
            # comprueban las pérdidas de datos de los objetos que siguen
            # existiendo, no el número absoluto de avisos COM.
            for kind, fields in {
                'frames': ('section', 'releases', 'local_axes', 'local_axes_detail', 'insertion_point'),
                'points': ('restraint', 'load_force', 'load_displacement'),
            }.items():
                for name, previous in old.get(kind, {}).items():
                    current = snapshot.get(kind, {}).get(name)
                    if current is None:
                        continue  # objeto borrado legítimamente en el SDB
                    for field in fields:
                        if previous.get(field) is not None and current.get(field) is None:
                            raise live.SyncBlocked(
                                f'No se sobrescribirá el inventario: la lectura de {kind}/{name}/{field} '
                                'falló, aunque antes estaba disponible.')
                if kind == 'frames':
                    for name, previous in old.get('frames', {}).items():
                        current = snapshot.get('frames', {}).get(name)
                        if current is None: continue
                        for field in ('point', 'distributed'):
                            if previous.get('loads', {}).get(field) is not None and \
                               current.get('loads', {}).get(field) is None:
                                raise live.SyncBlocked(
                                    f'No se sobrescribirá el inventario: no se pudo leer '
                                    f'la carga {field} del Frame {name}.')
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            raise live.SyncBlocked('El inventario estructural existente es inválido. '
                                   'No se sobrescribirá automáticamente.') from exc
    _atomic_write(path, snapshot)
    return path


def model_summary(snapshot: dict) -> dict:
    """Recuento conservador: una lectura fallida nunca se interpreta como cero."""
    frames=snapshot.get('frames', {})
    points=snapshot.get('points', {})
    def count_rows(entries):
        if any(not isinstance(rows, list) for rows in entries):
            return None
        return sum(len(rows) for rows in entries)
    loads=count_rows([f.get('loads', {}).get(k) for f in frames.values()
                      for k in ('point','distributed')] +
                     [pt.get(k) for pt in points.values()
                      for k in ('load_force','load_displacement')])
    supports=None if any(not isinstance(pt.get('restraint'), list) for pt in points.values()) else sum(
        any(bool(x) for x in pt['restraint']) for pt in points.values())
    sections=None if any(f.get('section') is None for f in frames.values()) else len({
        f['section'] for f in frames.values() if f['section'] not in ('', 'None')})
    return {'frames':len(frames), 'points':len(points), 'sections':sections,
            'loads':loads, 'supports':supports,
            'warnings':len(snapshot.get('coverage',{}).get('errors',[]))}


def format_model_summary(result: dict) -> str:
    summary=result.get('summary',{})
    def show(value):
        return str(value) if isinstance(value,int) else 'sin verificar'
    return ('Estado SAP2000 consultado · '
            f"{show(summary.get('frames'))} barras · {show(summary.get('points'))} nodos · "
            f"{show(summary.get('sections'))} perfiles distintos · "
            f"{show(summary.get('supports'))} nodos con apoyo · "
            f"{show(summary.get('loads'))} asignaciones de carga consultadas. "
            f"Avisos de lectura: {show(summary.get('warnings'))}. "
            'Inventario parcial; no incluye todas las propiedades de SAP2000.')


def capture_active(sdb: Path, log, progress=None):
    """Botón GUI: conectar al SAP2000 abierto, leer y exportar sin editar SAP."""
    path = Path(sdb).resolve()
    link = s.sidecar(path)
    if not path.is_file():
        raise live.SyncBlocked('Selecciona un SDB guardado antes de exportar propiedades.')
    if not link.is_file():
        raise live.SyncBlocked('Primero crea la vinculación geométrica .cadlink.json.')
    # La lectura ocurre en COM, pero el documento podría guardarse en otra
    # ventana mientras se extraen las asignaciones. Detectar esa carrera.
    old_link_sha = hashlib.sha256(link.read_bytes()).hexdigest()
    initial_stamp = (path.stat().st_size, path.stat().st_mtime_ns)
    if progress: progress('Conectando a SAP2000 para leer propiedades…')
    sap = live.connect_sap()
    model = sap.SapModel
    with live.metric_units(model):
        live.verify_active(model, path)
        result = build_snapshot(model, path, link, progress=progress)
    if hashlib.sha256(link.read_bytes()).hexdigest() != old_link_sha:
        raise live.SyncBlocked('La vinculación geométrica cambió durante la lectura. Vuelve a comparar.')
    if (path.stat().st_size, path.stat().st_mtime_ns) != initial_stamp:
        raise live.SyncBlocked('El SDB fue guardado mientras se leían propiedades. Vuelve a guardar el inventario.')
    if progress: progress('Guardando inventario estructural…')
    out = save_snapshot(result, path)
    issues = result['coverage']['errors']
    critical = sum(bool(x.get('critico')) for x in issues)
    log(f'Inventario estructural guardado: {out.name} · '
        f'{len(result["frames"])} Frames, {len(result["points"])} nudos · '
        f'{critical} lecturas críticas pendientes.')
    return {'path': str(out), 'summary': model_summary(result), 'frames': len(result['frames']),
            'points': len(result['points']), 'warnings': len(issues), 'critical': critical}
