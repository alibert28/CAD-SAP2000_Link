"""CAD–SAP Link V6: inspeccion y sincronizacion del SAP2000 YA ABIERTO.

No usa proxies COM entre hilos; cada llamada se ejecuta en un hilo STA
inicializado por la GUI. Ninguna operacion cierra la aplicacion del usuario.
Comparar es de solo lectura en geometria/modelo (restaura unidades de vista).
Aplicar realiza backup + revision ANTES de modificar un nudo.
"""
from __future__ import annotations

from sw_sap_link.diagnostics import measured

from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from pathlib import Path
import json
import math
import re
import sys

import sw_sap_link.sync.sincronizacion as s


class SyncBlocked(RuntimeError):
    """Operación bloqueada por una precaución de integridad."""


def helper_sap():
    import sys
    if sys.platform != 'win32':
        raise RuntimeError('Para conectar a SAP2000 se necesita Windows.')
    import comtypes.client
    helper = comtypes.client.CreateObject('SAP2000v1.Helper')
    try:
        from comtypes.gen.SAP2000v1 import cHelper
        helper = helper.QueryInterface(cHelper)
    except (ImportError, AttributeError):
        pass
    return helper


def _candidate_model(sap):
    """Comprueba la referencia COM sin crear modelos ni editar el actual.

    comtypes puede entregar un puntero COM nulo (distinto de None) si la
    instancia en el ROT no expone un modelo. Nunca considerar eso como OK.
    """
    if sap is None:
        return None, 'GetObject devolvió None'
    try:
        if not bool(sap):
            return None, 'GetObject devolvió un puntero COM nulo'
    except (TypeError, ValueError):
        pass
    try:
        model = sap.SapModel
    except Exception as exc:
        return None, 'No fue posible leer SapModel: ' + str(exc)
    if model is None:
        return None, 'SapModel es None'
    try:
        if not bool(model):
            return None, 'SapModel es un puntero COM nulo'
    except (TypeError, ValueError):
        pass
    return model, ''


def _sap_from_result(value):
    """Normaliza retornos COM; nunca acepta código de error como SapObject."""
    if isinstance(value, (tuple, list)):
        for item in value:
            if item is not None and not isinstance(item, (int, float, str, bool)):
                model, _ = _candidate_model(item)
                if model is not None:
                    return item
    return value


# Each GUI worker runs in its own STA/COM thread. Never pass the COM proxy
# between threads, and never attach to or close a user's SAP2000 process.
_own_session: ContextVar[object | None] = ContextVar('cad_sap_owned_session', default=None)


@contextmanager
def selected_sdb_session(sdb: Path, *, progress=None):
    """Open a private SAP2000 process for a SAVED SDB; close only ours.

    Preview uses this context in read-only mode; apply creates an independent
    revision and backup, never touching the original SDB in place.
    The caller is responsible for ensuring the SDB is closed elsewhere.
    """
    path = Path(sdb).resolve()
    if path.suffix.lower() != '.sdb' or not path.is_file():
        raise SyncBlocked('Selecciona un .SDB existente y guardado.')
    if _own_session.get() is not None:
        raise SyncBlocked('No se permiten sesiones SAP2000 anidadas.')
    if progress: progress('Iniciando SAP2000 oculto para el SDB seleccionado…')
    sap = s.start_sap()
    token = None
    try:
        model = sap.SapModel
        s.sap_call(model.File.OpenFile(str(path)), 'File.OpenFile(SDB seleccionado)')
        verify_active(model, path)
        token = _own_session.set(sap)
        if progress: progress('Modelo SAP2000 abierto para la operación')
        yield sap
    finally:
        operation_failed = sys.exc_info()[0] is not None
        if token is not None:
            _own_session.reset(token)
        from sw_sap_link.SAP2000.session import close_private
        if progress: progress('Cerrando SAP2000 temporal…')
        closed = close_private(sap, log=progress)
        if closed:
            if progress: progress('SAP2000 temporal cerrado.')
        elif not operation_failed:
            raise SyncBlocked('La operación terminó, pero SAP2000 no confirmó el cierre '
                              'de la sesión privada. Revisa el Administrador de tareas.')


@measured("sap.connect")
def connect_sap(pid: int | None = None):
    owned = _own_session.get()
    if owned is not None:
        if pid is not None:
            raise SyncBlocked('No se permite PID dentro de una sesión privada.')
        return owned
    """Adjunta al SAP2000 *ya abierto*, sin ejecutar ApplicationStart.

    Si el Helper devuelve un SapObject sin SapModel (caso observado en Windows),
    también intenta la conexión directa al objeto activo del ROT. Si ninguno
    expone SapModel, no crea ningún modelo ni modifica la sesión existente.
    """
    if pid is not None:
        raise SyncBlocked('La selección de SAP2000 por PID no está habilitada. '
                          'En SAP2000 usa Tools > Set as active instance for API.')
    import sys
    if sys.platform != 'win32':
        raise RuntimeError('La conexión COM a SAP2000 requiere Windows.')
    import comtypes.client

    attempts = []
    progid = 'CSI.SAP2000.API.SapObject'

    def test_connection(label, get_sap):
        try:
            sap = _sap_from_result(get_sap())
            model, reason = _candidate_model(sap)
            if model is None:
                attempts.append(f'{label}: {reason}')
                return None
            return sap
        except Exception as exc:
            attempts.append(f'{label}: {type(exc).__name__}: {exc}')
            return None

    found = test_connection('Helper.GetObject', lambda: helper_sap().GetObject(progid))
    if found is not None:
        return found

    # Mismo mecanismo de instancia activa, pero acceso directo al ROT.
    # La consulta tipada evita errores de despacho en algunas instalaciones.
    def direct_typed():
        from comtypes.gen.SAP2000v1 import cOAPI
        return comtypes.client.GetActiveObject(progid, interface=cOAPI)

    found = test_connection('GetActiveObject (cOAPI)', direct_typed)
    if found is not None:
        return found
    found = test_connection('GetActiveObject (dinámico)',
                            lambda: comtypes.client.GetActiveObject(progid))
    if found is not None:
        return found

    detail = '\n'.join('  • ' + item for item in attempts)
    raise SyncBlocked(
        'No se pudo obtener un SapModel válido del SAP2000 abierto.\n\n'
        'Comprueba que el archivo .SDB esté abierto y guardado en SAP2000. '
        'En SAP2000 24.1 o posterior, selecciona Tools > '
        'Set as active instance for API; luego pulsa Conectar al abierto. '
        'Si tienes varias ventanas de SAP2000, selecciona la correcta.\n\n'
        'Diagnóstico de los intentos (solo lectura):\n' + detail)


def active_path(model) -> Path:
    try:
        result = model.GetModelFilename(True)
    except Exception as exc:
        raise SyncBlocked('El SAP2000 conectado no expone GetModelFilename(True). Guarda el SDB.') from exc
    if isinstance(result, (tuple, list)):
        result = result[0]
    path = Path(str(result).strip())
    if not str(result).strip() or path.suffix.lower() != '.sdb' or not path.is_absolute():
        raise SyncBlocked('El modelo activo de SAP2000 no tiene una ruta .SDB absoluta. Guárdalo primero.')
    return path.resolve()


def verify_active(model, requested: Path):
    actual = active_path(model)
    if actual != requested.resolve():
        raise SyncBlocked('El modelo ACTIVO de SAP2000 no coincide con el seleccionado.\n'
                          f'Activo: {actual}\nEsperado: {requested.resolve()}\n'
                          'Abre el SDB correcto o pulsa Usar SAP abierto.')
    return actual



@contextmanager
def session_for_sdb(sdb: Path, *, expected_mode=None, progress=None):
    """Use the selected file, never an unrelated SAP2000 active model.

    A matching user session can be read without launching another process.
    When the active model is different, open our own *hidden* session and load
    the selected file there. Never open/close a file in the user's SAP session.
    Applying a preview preserves its original session mode.
    """
    target = Path(sdb).resolve()
    if target.suffix.lower() != '.sdb' or not target.is_file():
        raise SyncBlocked('Selecciona un SDB existente y guardado.')
    if expected_mode not in (None, 'abierto', 'privado'):
        raise SyncBlocked('Modo de conexión de SAP2000 desconocido.')

    # A preview created privately must also be applied privately. Do not allow
    # a change in the ROT active instance to switch the operation's target.
    if expected_mode == 'privado':
        if progress:
            progress('Usando sesión privada para el SDB seleccionado…')
        with selected_sdb_session(target, progress=progress):
            yield 'privado'
        return

    try:
        sap = connect_sap()
    except SyncBlocked as exc:
        # Only the explicit absence of an attached SAP2000 instance permits
        # starting our own process. A COM or selection error fails closed.
        if 'No se pudo obtener un SapModel válido' not in str(exc):
            raise
        sap = None

    if sap is not None:
        model, reason = _candidate_model(sap)
        if model is None:
            raise SyncBlocked('SAP2000 conectado no expone un modelo válido: ' + reason)
        try:
            verify_active(model, target)
        except SyncBlocked:
            if expected_mode == 'abierto':
                raise SyncBlocked('El modelo SAP2000 activo cambió desde la verificación. '
                                  'Vuelve a verificar antes de sincronizar.')
            # The active model differs from the selected SDB: never mutate or
            # replace the open user's model merely to read a different file.
            if progress:
                progress('Otro SDB está activo; leyendo el seleccionado en sesión privada…')
        else:
            if progress:
                progress('Usando SAP2000 abierto con el SDB seleccionado.')
            yield 'abierto'
            return
    elif expected_mode == 'abierto':
        raise SyncBlocked('La sesión SAP2000 utilizada al verificar ya no está disponible. '
                          'Vuelve a verificar antes de sincronizar.')

    with selected_sdb_session(target, progress=progress):
        yield 'privado'


@contextmanager
def metric_units(model):
    """Lectura/edicion en kN-m-C y restauracion de unidades visibles."""
    try:
        old_units = int(model.GetPresentUnits())
    except Exception as exc:
        raise SyncBlocked('No fue posible leer las unidades del SAP2000 activo.') from exc
    changed = old_units != 6  # API eUnits.kN_m_C
    if changed:
        s.sap_call(model.SetPresentUnits(6), 'SetPresentUnits(kN-m-C)')
    try:
        yield
    finally:
        if changed:
            s.sap_call(model.SetPresentUnits(old_units), 'Restaurar unidades originales')


def fingerprint(frames, points):
    obj = {
        'frames': {k: list(v) for k, v in sorted(frames.items())},
        'points': {k: [round(float(x), 10) for x in v] for k, v in sorted(points.items())},
    }
    return sha256(json.dumps(obj, sort_keys=True).encode('utf-8')).hexdigest()


def tagged_hash(tagged):
    obj = [(v.key, list(v.a), list(v.b)) for v in sorted(tagged, key=lambda v: v.key)]
    return sha256(json.dumps(obj, ensure_ascii=False).encode('utf-8')).hexdigest()


@measured("sap.assignments")
def simple_sap_assignments(model, frames, points, progress=None):
    """Snapshot de algunas asignaciones. No reemplaza la auditoría del modelo.

    Lecturas no disponibles se informan, no se inventan resultados.
    """
    sections = {}
    releases = {}
    restraints = {}
    warnings = []
    # Un solo acceso a los despachadores COM por inventario.
    frame_obj = model.FrameObj
    point_obj = model.PointObj
    get_section = frame_obj.GetSection
    get_releases = frame_obj.GetReleases
    get_restraint = point_obj.GetRestraint
    for ix, frame in enumerate(sorted(frames),1):
        try:
            out = s.sap_call(get_section(frame, '', ''), f'GetSection({frame})')
            sections[frame] = str(out[0]) if out else '?'
            if progress: progress('Leyendo perfiles SAP2000',ix,len(frames))
        except Exception:
            warnings.append('Perfiles: no se pudieron leer todos mediante GetSection.')
            sections = {}
            break
    for ix, frame in enumerate(sorted(frames),1):
        try:
            out = s.sap_call(get_releases(frame, [], [], [], []), f'GetReleases({frame})')
            releases[frame] = json.dumps(out, default=list, sort_keys=True)
            if progress: progress('Leyendo liberaciones SAP2000',ix,len(frames))
        except Exception:
            warnings.append('Liberaciones: no se pudo verificar la lectura automática.')
            releases = {}
            break
    for ix, point in enumerate(sorted(points),1):
        try:
            out = s.sap_call(get_restraint(point, []), f'GetRestraint({point})')
            restraints[point] = tuple(bool(v) for v in out[0]) if out else ()
            if progress: progress('Leyendo apoyos SAP2000',ix,len(points))
        except Exception:
            warnings.append('Apoyos: no se pudo verificar la lectura automática.')
            restraints = {}
            break
    return {'sections': sections, 'releases': releases, 'restraints': restraints,
            'warnings': list(dict.fromkeys(warnings))}


def validate_settings(source: Path, sdb: Path, axes, omit, tol_mm):
    if source.suffix.lower() != '.sldprt' or not source.is_file():
        raise SyncBlocked('Selecciona un archivo de origen .SLDPRT existente.')
    if sdb.suffix.lower() != '.sdb' or not sdb.is_file():
        raise SyncBlocked('El SDB seleccionado no existe: guárdalo en SAP2000 primero.')
    if not math.isfinite(tol_mm) or tol_mm <= 0:
        raise SyncBlocked('Tolerancia inválida.')
    if len(axes) != 3:
        raise SyncBlocked('Correspondencia de ejes inválida.')


def connection_info(pid=None,progress=None):
    if progress: progress('Conectando a la instancia activa de SAP2000…')
    sap = connect_sap(pid)
    model = sap.SapModel
    with metric_units(model):
        frames, points = s.frame_geometry(model,progress=progress)
        path = active_path(model)
    return {'path': str(path), 'frames': len(frames), 'nodes': len(points)}


def link_open(source: Path, sdb: Path, axes, omit: bool, tol_mm: float,
              core, log, pid=None,progress=None):
    """Primera vinculacion contra SAP activo. No guarda ni edita el SDB."""
    validate_settings(source, sdb, axes, omit, tol_mm)
    if s.sidecar(sdb).exists():
        raise SyncBlocked('Ya existe .cadlink.json. Usa Comparar cambios; no vuelvas a vincular.')
    tagged = s.load_tagged(source, omit, axes, core, log, progress=progress)
    if progress: progress('Conectando a SAP2000 para crear vínculo…')
    sap = connect_sap(pid)
    model = sap.SapModel
    with metric_units(model):
        verify_active(model, sdb)
        frames, points = s.frame_geometry(model,progress=progress)
        matching = s.match_initial(tagged, frames, points, tol_mm / 1000.,progress=progress)
        manifest = s.make_manifest(source, sdb, axes, omit, tol_mm / 1000., tagged, matching)
    # Sólo crear el vínculo cuando la verificación 1:1 ha sido completa.
    s.write_json_atomic(s.sidecar(sdb), manifest)
    log('Vinculación creada sin modificar el modelo SAP2000 abierto.')
    return {'nodes': len(manifest['nodes']), 'frames': len(matching),
            'link': str(s.sidecar(sdb))}


def compare_open(source: Path, sdb: Path, axes, omit: bool, tol_mm: float,
                 core, log, pid=None):
    """Solo lectura: entrega cambios y token que se revalida al aplicar."""
    validate_settings(source, sdb, axes, omit, tol_mm)
    link = s.sidecar(sdb)
    if not link.is_file():
        raise SyncBlocked('Falta el .cadlink.json de este SDB. Vincúlalo antes de editar el croquis.')
    manifest = json.loads(link.read_text(encoding='utf-8'))
    s.validate_manifest(source, sdb, axes, omit, tol_mm, manifest)
    tagged = s.load_tagged(source, omit, axes, core, log)
    sap = connect_sap(pid)
    model = sap.SapModel
    with metric_units(model):
        verify_active(model, sdb)
        frames, points = s.frame_geometry(model)
        targets = s.build_move_plan(tagged, manifest, frames, points, tol_mm / 1000.)
        assignments = simple_sap_assignments(model, frames, points)
    moves = {name: xyz for name, xyz in targets.items() if s.dist(points[name], xyz) > 1e-9}
    changed = []
    for key, data in sorted(manifest['segments'].items(), key=lambda z: z[1]['frame']):
        a, b = data['i'], data['j']
        length_before = s.dist(points[a], points[b])
        length_after = s.dist(targets[a], targets[b])
        displacement = max(s.dist(points[a], targets[a]), s.dist(points[b], targets[b]))
        if displacement <= 1e-9:
            continue
        changed.append({
            'frame': data['frame'], 'section': assignments['sections'].get(data['frame'], 'No leído'),
            'before_m': length_before, 'after_m': length_after,
            'displacement_m': displacement,
            'kind': 'Longitud' if abs(length_before - length_after) > 1e-8 else 'Posición',
        })
    result = {
        'sdb': str(sdb.resolve()), 'source': str(source.resolve()),
        'sap_geometry': fingerprint(frames, points), 'sw_geometry': tagged_hash(tagged),
        'manifest_sha256': sha256(link.read_bytes()).hexdigest(),
        'moves': len(moves), 'nodes': len(points), 'frames': len(frames),
        'changes': changed, 'warnings': assignments['warnings'],
    }
    log(f'Comparación: {len(changed)} barras afectadas y {len(moves)} nudos por mover. Sin modificaciones en SAP2000.')
    return result


def fresh_file(sdb: Path, label: str, suffix: str = '.sdb') -> Path:
    # Revisiones SW_001, SW_002... en lugar de SW_001_SW_001.
    base_stem = re.sub(r'_SW_\d{3,}$', '', sdb.stem) if label == 'SW' else sdb.stem
    for number in range(1, 10000):
        dest = sdb.with_name(f'{base_stem}_{label}_{number:03d}{suffix}')
        if not dest.exists() and not s.sidecar(dest).exists():
            return dest
    raise SyncBlocked('No quedan nombres de revisión libres.')


def ensure_unlocked(model):
    try:
        locked = model.GetModelIsLocked()
    except Exception as exc:
        raise SyncBlocked('No se pudo verificar si el modelo está bloqueado. No se hará ninguna modificación.') from exc
    if isinstance(locked, (tuple, list)):
        locked = locked[0]
    if bool(locked):
        raise SyncBlocked('El modelo está BLOQUEADO en SAP2000. Desbloquéalo manualmente y vuelve a comparar. '
                          'Al hacerlo SAP2000 puede eliminar resultados anteriores.')


def assert_assignments_unchanged(before, after):
    for key, label in [('sections', 'perfiles'), ('releases', 'liberaciones'), ('restraints', 'apoyos')]:
        if before[key] and after[key] and before[key] != after[key]:
            raise SyncBlocked(f'La API detectó un cambio imprevisto en {label} al mover nudos.')


def apply_open(preview, source: Path, sdb: Path, axes, omit: bool, tol_mm: float,
               core, log, pid=None):
    """Confirma -> valida -> backup completo activo -> revision -> edita -> guarda.

    No sobrescribe el SDB original ni llama ApplicationExit. En caso de fallo
    tras guardar backup intenta abrirlo para recuperar la sesión del usuario.
    """
    validate_settings(source, sdb, axes, omit, tol_mm)
    if str(sdb.resolve()) != preview.get('sdb') or str(source.resolve()) != preview.get('source'):
        raise SyncBlocked('La previsualización pertenece a otros archivos. Compara de nuevo.')
    link = s.sidecar(sdb)
    raw = link.read_bytes()
    if sha256(raw).hexdigest() != preview['manifest_sha256']:
        raise SyncBlocked('El archivo de vinculación cambió después de comparar. Compara de nuevo.')
    manifest = json.loads(raw)
    s.validate_manifest(source, sdb, axes, omit, tol_mm, manifest)
    tagged = s.load_tagged(source, omit, axes, core, log)
    if tagged_hash(tagged) != preview['sw_geometry']:
        raise SyncBlocked('El croquis cambió desde la comparación. Vuelve a comparar.')
    sap = connect_sap(pid)
    model = sap.SapModel
    backup = None
    revision = None
    try:
        with metric_units(model):
            verify_active(model, sdb)
            ensure_unlocked(model)
            frames, points = s.frame_geometry(model)
            if fingerprint(frames, points) != preview['sap_geometry']:
                raise SyncBlocked('La geometría de SAP2000 cambió desde la comparación. Vuelve a comparar.')
            targets = s.build_move_plan(tagged, manifest, frames, points, tol_mm / 1000.)
            moves = [(name, pos) for name, pos in targets.items() if s.dist(points[name], pos) > 1e-9]
            if not moves:
                log('No hay cambios geométricos; no se guarda ni modifica SAP2000.')
                return {'status': 'sin_cambios', 'nodes': len(points), 'frames': len(frames), 'path': str(sdb)}
            from sw_sap_link.sync.spatial import first_prior_collision
            collision = first_prior_collision(points, moves, tol_mm / 1000.)
            if collision is not None:
                name, other = collision
                raise SyncBlocked(f'El nudo {name} coincide con la POSICIÓN ANTERIOR de {other}. '
                                  'Movimiento bloqueado; no se alteró SAP2000.')
            current_assignments = simple_sap_assignments(model, frames, points)
            backup = fresh_file(sdb, 'SWBACKUP')
            revision = fresh_file(sdb, 'SW')
            log(f'Guardando respaldo completo del modelo activo: {backup.name}')
            # Captura las asignaciones en memoria (no sólo lo guardado en disco).
            s.sap_call(model.File.Save(str(backup)), 'File.Save(respaldo)')
            log(f'Creando revisión de trabajo en la sesión SAP actual: {revision.name}')
            s.sap_call(model.File.Save(str(revision)), 'File.Save(revisión previa)')
            change = model.EditPoint.ChangeCoordinates_1
            for name, xyz in moves:
                s.sap_call(change(name, *map(float, xyz), True), f'ChangeCoordinates_1({name})')
            after_frames, after_points = s.frame_geometry(model)
            if after_frames != frames:
                raise SyncBlocked('SAP2000 modificó la conectividad durante la sincronización.')
            for name, pos in targets.items():
                if name not in after_points or s.dist(after_points[name], pos) > max(tol_mm/1000., 2e-6):
                    raise SyncBlocked(f'No se verificó el desplazamiento del nudo {name}.')
            after_assignments = simple_sap_assignments(model, after_frames, after_points)
            assert_assignments_unchanged(current_assignments, after_assignments)
            s.sap_call(model.File.Save(str(revision)), 'File.Save(revisión final)')
            updated = s.make_manifest(source, revision, axes, omit, tol_mm / 1000., tagged,
                                      manifest['segments'])
            s.write_json_atomic(s.sidecar(revision), updated)
            if _own_session.get() is None:
                try:
                    model.View.RefreshView(0, False)
                except Exception:
                    pass
            log('Sincronización completada. Los objetos Frame y Point conservan sus nombres; '
                'revisa apoyos, cargas, ejes locales y vuelve a analizar.')
            return {'status': 'ok', 'nodes': len(targets), 'frames': len(frames),
                    'path': str(revision), 'backup': str(backup), 'moves': len(moves),
                    'warnings': current_assignments['warnings']}
    except Exception:
        if backup is not None and backup.exists():
            try:
                # Abrir el backup devuelve a la aplicación una copia consistente
                # incluso si el modelo de trabajo tuvo una edición parcial.
                s.sap_call(model.File.OpenFile(str(backup)), 'Restaurar respaldo en SAP2000')
                log(f'Se recuperó la sesión SAP2000 desde el respaldo {backup.name}.')
            except Exception as rollback_exc:
                log(f'ATENCIÓN: no se pudo reabrir el respaldo automáticamente: {rollback_exc}')
                log(f'Abre manualmente el respaldo: {backup}')
        raise
