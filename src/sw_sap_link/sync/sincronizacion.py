"""Vinculacion persistente SW -> SAP2000 para cambios DIMENSIONALES.

No elimina/recrea elementos: mueve nudos con EditPoint.ChangeCoordinates_1
para mantener secciones, releases, apoyos y nombres de objetos SAP2000.

Requisitos: mismo conjunto de lineas, croquis y conectividad. Si los IDs cambian,
falla de forma segura; nunca asigna un perfil a una linea mediante similitud.
"""
from __future__ import annotations

from sw_sap_link.diagnostics import measured

import json
import itertools
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from sw_sap_link import project_files as pf


@dataclass(frozen=True)
class Segmento:
    key: str
    a: tuple[float, float, float]
    b: tuple[float, float, float]


def ident(feature_name, segment_id):
    if isinstance(segment_id, (tuple, list)):
        numbers = [int(v) for v in segment_id]
    elif isinstance(segment_id, int):
        numbers = [segment_id]
    else:
        raise RuntimeError('SOLIDWORKS no devolvio un ID numerico de segmento utilizable.')
    if not numbers:
        raise RuntimeError('SOLIDWORKS devolvio un ID de segmento vacio.')
    return json.dumps([str(feature_name), 'LINE', numbers], ensure_ascii=False, separators=(',', ':'))


@measured("sw.geometry")
def load_tagged(source: Path, omit_construction: bool, axis: tuple[str, str, str], core, log, progress=None):
    """Se abre SOLIDWORKS y se recuperan IDs de segmento y extremos originales."""
    from sw_sap_link.SW.session import read_model
    # La sesión COM, incluida su limpieza, abarca TODA la lectura del croquis.
    with read_model(source, log) as model:
        return _extract_tagged(model, omit_construction, axis, core, log, progress)


def _extract_tagged(model, omit_construction, axis, core, log, progress=None):
    # Una comparación de Croquis en memoria con una pieza sin guardar puede
    # generar una revisión cuyo archivo SLDPRT en disco no corresponde a ella.
    # Por eso exigimos guardar el modelo antes de leer su geometría.
    try:
        dirty = bool(core.sw_value(model, 'GetSaveFlag'))
    except Exception as exc:
        log(f'AVISO: SOLIDWORKS no permitió consultar GetSaveFlag ({type(exc).__name__}); '
            'guarda manualmente la pieza antes de comparar.')
    else:
        if dirty:
            raise RuntimeError('El Croquis 3D tiene cambios sin guardar en SOLIDWORKS. '
                               'Guarda el archivo .SLDPRT (Ctrl+S) y vuelve a comparar.')
    log('Leyendo ID de cada segmento del Croquis 3D...')
    if progress: progress('Extrayendo segmentos del Croquis 3D…')
    tagged = []
    sketches = 0
    omitted = 0
    for feature in core.sw_features(model, log):
        if feature is None or str(core.sw_value(feature, 'GetTypeName2')) != '3DProfileFeature':
            continue
        sketch = core.sw_value(feature, 'GetSpecificFeature2')
        if sketch is None:
            continue
        sketches += 1
        try:
            name = str(core.sw_value(feature, 'Name'))
        except Exception:
            name = str(core.sw_value(feature, 'Name2'))
        if not name.strip():
            raise RuntimeError('Un croquis 3D no tiene nombre; no es seguro vincularlo.')
        for seg in core.sw_array(core.sw_value(sketch, 'GetSketchSegments')):
            if seg is None:
                continue
            if int(core.sw_value(seg, 'GetType')) != 0:
                omitted += 1
                continue
            if omit_construction and bool(core.sw_value(seg, 'ConstructionGeometry')):
                omitted += 1
                continue
            key = ident(name, core.sw_value(seg, 'GetID'))
            p1 = core.point3(core.sw_value(seg, 'GetStartPoint2'), 1.0)
            p2 = core.point3(core.sw_value(seg, 'GetEndPoint2'), 1.0)
            tagged.append(Segmento(key, core.map_coordinates(p1, axis), core.map_coordinates(p2, axis)))
    log(f'SOLIDWORKS: {sketches} croquis, {len(tagged)} lineas vinculables, {omitted} otras entidades omitidas.')
    if not tagged:
        raise RuntimeError('No hay segmentos lineales en el SLDPRT.')
    if len({s.key for s in tagged}) != len(tagged):
        raise RuntimeError('IDs de segmento duplicados; revisa nombres de croquis y lineas.')
    return tagged


def dist(a, b):
    return math.dist(a, b)


def topology(tagged, tol_m: float):
    """Mapa de nudos por incidencias de los extremos de segmentos etiquetados."""
    if not math.isfinite(tol_m) or tol_m <= 0:
        raise ValueError('La tolerancia debe ser positiva.')
    nodes = []
    incidences = []
    mapping = {}
    connections = set()
    cells = {}
    neighbors = tuple(itertools.product((-1, 0, 1), repeat=3))
    for seg in tagged:
        indexes = []
        for endpoint, pt in (('I', seg.a), ('J', seg.b)):
            if not all(math.isfinite(v) for v in pt):
                raise RuntimeError('El croquis tiene coordenadas no finitas.')
            cell = tuple(math.floor(v / tol_m) for v in pt)
            # Sorting by insertion index preserves the original deterministic
            # ambiguity detection even across neighboring spatial cells.
            nearby = sorted(index for offset in neighbors
                            for index in cells.get(tuple(cell[k] + offset[k] for k in range(3)), ()))
            matches = [i for i in nearby if dist(pt, nodes[i]) <= tol_m]
            if len(matches) > 1:
                raise RuntimeError('La tolerancia produce una agrupacion ambigua de nudos.')
            if matches:
                i = matches[0]
            else:
                i = len(nodes)
                nodes.append(pt)
                incidences.append([])
                cells.setdefault(cell, []).append(i)
            incidences[i].append(seg.key + '|' + endpoint)
            indexes.append(i)
        if indexes[0] == indexes[1]:
            raise RuntimeError('Existe un segmento de longitud nula o inferior a la tolerancia.')
        edge = tuple(sorted(indexes))
        if edge in connections:
            raise RuntimeError('Hay segmentos superpuestos o duplicados; no es posible vincularlos uno a uno.')
        connections.add(edge)
        mapping[seg.key] = indexes
    signatures = [json.dumps(sorted(v), ensure_ascii=False, separators=(',', ':')) for v in incidences]
    if len(set(signatures)) != len(signatures):
        raise RuntimeError('Firmas de nudos duplicadas.')
    return nodes, signatures, mapping


def sap_call(value, label):
    """comtypes devuelve (out1, ..., return_code) o el return_code solo."""
    if isinstance(value, (tuple, list)):
        if not value or not isinstance(value[-1], int):
            raise RuntimeError(f'API SAP2000: respuesta inesperada en {label}: {value!r}')
        code, output = value[-1], tuple(value[:-1])
    else:
        code, output = value, ()
    if code != 0:
        raise RuntimeError(f'API SAP2000: {label} devolvio codigo {code}.')
    return output


def start_sap():
    """Compatibilidad interna: arranque SAP2000 privado centralizado."""
    from sw_sap_link.SAP2000.session import start_private
    return start_private()


def sap_model_open(sap, model_path: Path):
    model = sap.SapModel
    sap_call(model.File.OpenFile(str(model_path)), 'File.OpenFile')
    sap_call(model.SetPresentUnits(6), 'SetPresentUnits(kN,m,C)')
    return model


@measured("sap.geometry")
def frame_geometry(model, progress=None):
    cnt, names = sap_call(model.FrameObj.GetNameList(0, []), 'FrameObj.GetNameList')
    frames = {}
    ptcoords = {}
    # Reutilizar los proxies y métodos COM durante un único inventario.
    get_points = model.FrameObj.GetPoints
    get_coord = model.PointObj.GetCoordCartesian
    for index, name in enumerate(names,1):
        i, j = sap_call(get_points(name, '', ''), f'FrameObj.GetPoints({name})')
        for p in (i, j):
            if p not in ptcoords:
                ptcoords[p] = tuple(float(x) for x in sap_call(
                    get_coord(p, 0, 0, 0, 'Global'),
                    f'PointObj.GetCoordCartesian({p})'))
        frames[name] = (i, j)
        if progress: progress('Leyendo geometría de Frames SAP2000',index,len(names))
    if cnt != len(frames):
        raise RuntimeError('SAP2000 devolvio recuento inconsistente de barras.')
    return frames, ptcoords


def match_initial(tagged, frames, points, tol_m, progress=None):
    """Primer emparejamiento SOLO por geometria intacta; sin aproximar barras dudosas."""
    if len(tagged) != len(frames):
        raise RuntimeError(f'Distinto numero de segmentos SW ({len(tagged)}) y barras SAP ({len(frames)}). '
                           'No puedes hacer la vinculacion inicial si ya cambiaste la geometria.')
    # Index frames by the 3D cell of each endpoint. This avoids scanning
    # every frame for each SOLIDWORKS line while preserving ambiguity checks.
    if not math.isfinite(tol_m) or tol_m <= 0:
        raise ValueError('La tolerancia debe ser positiva.')
    cells = {}
    for fname, (pi, pj) in frames.items():
        for point in (pi, pj):
            xyz = points[point]
            if not all(math.isfinite(v) for v in xyz):
                raise RuntimeError('SAP2000 devolvio coordenadas no finitas.')
            cell = tuple(math.floor(v / tol_m) for v in xyz)
            cells.setdefault(cell, set()).add(fname)
    offsets = tuple(itertools.product((-1, 0, 1), repeat=3))
    result = {}
    used = set()
    for index, seg in enumerate(tagged, 1):
        if not all(math.isfinite(v) for pt in (seg.a, seg.b) for v in pt):
            raise RuntimeError('SOLIDWORKS devolvio coordenadas no finitas.')
        cell = tuple(math.floor(v / tol_m) for v in seg.a)
        nearby = set().union(*(cells.get(tuple(cell[k] + off[k] for k in range(3)), set())
                               for off in offsets))
        candidates = []
        for fname in nearby:
            pi, pj = frames[fname]
            a, b = points[pi], points[pj]
            if dist(seg.a, a) <= tol_m and dist(seg.b, b) <= tol_m:
                candidates.append((fname, pi, pj))
            elif dist(seg.a, b) <= tol_m and dist(seg.b, a) <= tol_m:
                candidates.append((fname, pj, pi))
        if len(candidates) != 1:
            raise RuntimeError(f'La linea SW {seg.key} tiene {len(candidates)} coincidencias SAP. '
                               'La vinculacion requiere un modelo geometrico original identico.')
        fname, point_i, point_j = candidates[0]
        if fname in used:
            raise RuntimeError('Varios segmentos SW corresponden a una sola barra SAP.')
        used.add(fname)
        result[seg.key] = {'frame': fname, 'i': point_i, 'j': point_j}
        if progress: progress('Vinculando líneas y Frames',index,len(tagged))
    if used != set(frames):
        raise RuntimeError('No se vincularon todas las barras SAP2000.')
    return result


def sidecar(path: Path):
    return pf.geometry_path(path)


def write_json_atomic(path: Path, document):
    tmp = path.with_name(path.name + '.tmp')
    try:
        tmp.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def make_manifest(source, sdb, axis, omit, tol, tagged, linked):
    nodes, signatures, paths = topology(tagged, tol)
    nodes_by_signature = {}
    for idx, signature in enumerate(signatures):
        associated = set()
        for key, (i, j) in paths.items():
            if i == idx:
                associated.add(linked[key]['i'])
            if j == idx:
                associated.add(linked[key]['j'])
        if len(associated) != 1:
            raise RuntimeError('El croquis SW no comparte un unico nudo SAP para algunas conexiones.')
        nodes_by_signature[signature] = {'sap_point': associated.pop(), 'xyz': list(nodes[idx])}
    return {
        'version': 5,
        'geometry_provider': 'solidworks',
        'geometry_format': '.sldprt',
        'analysis_provider': 'sap2000',
        'source': str(source.resolve()),
        'sdb': str(sdb.resolve()),
        'axis': list(axis),
        'omit_construction': bool(omit),
        'tolerance_m': float(tol),
        'segments': linked,
        'nodes': nodes_by_signature,
    }


def link_sdb(source: Path, sdb: Path, axis, omit: bool, tol_mm: float, core, log):
    """Vincula geometria original a SAP; NO modifica el SDB."""
    if sidecar(sdb).exists():
        raise RuntimeError('Ya existe una vinculacion para este SDB. '
                           'La vinculacion inicial no debe repetirse sobre geometria modificada.')
    tol = tol_mm / 1000.0
    tagged = load_tagged(source, omit, axis, core, log)
    nodes, signatures, connections = topology(tagged, tol)
    log(f'Croquis: {len(nodes)} nudos; {len(tagged)} barras con IDs persistentes por croquis.')
    sap = start_sap()
    try:
        model = sap_model_open(sap, sdb)
        frames, points = frame_geometry(model)
        linked = match_initial(tagged, frames, points, tol)
        manifest = make_manifest(source, sdb, axis, omit, tol, tagged, linked)
        out = sidecar(sdb)
        write_json_atomic(out, manifest)
        log(f'Vinculacion guardada: {out}')
        return len(nodes), len(linked), str(out)
    finally:
        from sw_sap_link.SAP2000.session import close_private
        close_private(sap, log=log)


def validate_manifest(source, sdb, axis, omit, tol_mm, manifest):
    if manifest.get('version') != 5:
        raise RuntimeError('Version de archivo de vinculo no compatible.')
    if manifest.get('geometry_provider', 'solidworks') != 'solidworks':
        raise RuntimeError('El proveedor CAD del vínculo no está implementado en esta versión.')
    if Path(manifest['source']).resolve() != source.resolve():
        raise RuntimeError('El archivo SW no es el vinculado a este SDB.')
    if Path(manifest['sdb']).resolve() != sdb.resolve():
        raise RuntimeError('El .json pertenece a otro SDB; comprueba los archivos.')
    if tuple(manifest['axis']) != tuple(axis):
        raise RuntimeError('Los ejes han cambiado respecto a la vinculacion inicial.')
    if bool(manifest['omit_construction']) != bool(omit):
        raise RuntimeError('Has cambiado la opcion de lineas de construccion.')
    if not math.isclose(float(manifest['tolerance_m']), tol_mm / 1000, abs_tol=1e-12):
        raise RuntimeError('Has cambiado la tolerancia de nudos.')


def new_version_file(sdb):
    for number in range(1, 1000):
        dest = sdb.with_name(sdb.stem + f'_REV_{number:03d}.sdb')
        if not dest.exists() and not sidecar(dest).exists():
            return dest
    raise RuntimeError('No hay nombres de revision libres.')


def build_move_plan(tagged, manifest, frames, points, tol):
    nodes, signatures, paths = topology(tagged, tol)
    previous = manifest['nodes']
    if set(signatures) != set(previous):
        gone = len(set(previous) - set(signatures))
        added = len(set(signatures) - set(previous))
        raise RuntimeError('La conectividad de los nudos cambio (viejos no encontrados: '
                           f'{gone}, nuevos: {added}). Se bloquea para evitar apoyos mal asignados.')
    old_frames = manifest['segments']
    if {seg.key for seg in tagged} != set(old_frames):
        raise RuntimeError('Se agregaron/eliminaron/recrearon segmentos de croquis. '
                           'La sincronizacion segura solo permite editar dimensiones.')
    if set(frames) != {item['frame'] for item in old_frames.values()}:
        raise RuntimeError('Se modificaron los nombres o la cantidad de barras SAP desde la vinculacion.')
    for key, data in old_frames.items():
        if data['frame'] not in frames or set((data['i'], data['j'])) != set(frames[data['frame']]):
            raise RuntimeError(f'El frame {data["frame"]} fue reconectado o reorientado en SAP2000.')
    # Comprobar que el SDB que se abre aun tiene los nudos originales.
    # Ninguna lectura de secciones se necesita: al mover nudos los perfiles no cambian.
    targets = {}
    for idx, signature in enumerate(signatures):
        old = previous[signature]
        name = old['sap_point']
        if name not in points or dist(points[name], old['xyz']) > max(tol, 2e-6):
            raise RuntimeError(f'El nudo SAP {name} fue movido o eliminado desde la vinculacion. '
                               'Se cancela para no sustituir cambios de SAP2000.')
        targets[name] = tuple(nodes[idx])
    if set(targets) != set(points):
        raise RuntimeError('SAP2000 contiene nudos adicionales/no vinculados. '
                           'Esta version solo sincroniza modelos generados por el conversor.')
    if len(set(targets.values())) != len(targets):
        raise RuntimeError('Dos nudos tienen coordenadas de destino identicas.')
    return targets


def update_sdb(source: Path, sdb: Path, axis, omit: bool, tol_mm: float, core, log):
    """Abre SDB en instancia separada, mueve nudos, guarda OTRO SDB y replica vinculo."""
    link = sidecar(sdb)
    if not link.exists():
        raise RuntimeError(f'Falta el archivo {link.name}. Primero usa Vincular SDB existente.')
    manifest = json.loads(link.read_text(encoding='utf-8'))
    validate_manifest(source, sdb, axis, omit, tol_mm, manifest)
    tagged = load_tagged(source, omit, axis, core, log)
    destination = new_version_file(sdb)
    sap = start_sap()
    keep_open = False
    try:
        model = sap_model_open(sap, sdb)
        frames, points = frame_geometry(model)
        targets = build_move_plan(tagged, manifest, frames, points, tol_mm / 1000.)
        moves = [(name, target) for name, target in targets.items()
                 if dist(points[name], target) > 1e-9]
        # Bloquear colisiones temporales con posiciones de otros nodos.
        from sw_sap_link.sync.spatial import first_prior_collision
        collision = first_prior_collision(points, moves, tol_mm / 1000.)
        if collision is not None:
            name, other = collision
            raise RuntimeError(f'El nudo {name} alcanzaria la posicion previa del nudo {other}. '
                               'Requiere estrategia especial de movimiento; no se altero el original.')
        log(f'Sincronizando {len(moves)} nudos modificados de {len(targets)}. '
            f'Se mantienen {len(frames)} objetos Frame y sus asignaciones.')
        try:
            edit = model.EditPoint
            change = edit.ChangeCoordinates_1
        except AttributeError as exc:
            raise RuntimeError('Esta version de SAP2000 no expone EditPoint.ChangeCoordinates_1. '
                               'No se modifica el SDB original.') from exc
        # Los cambios ocurren solo en la instancia separada y todavia no estan guardados.
        for name, xyz in moves:
            sap_call(change(name, float(xyz[0]), float(xyz[1]), float(xyz[2]), True),
                     f'EditPoint.ChangeCoordinates_1({name})')
        # Comprobacion posterior: todas las posiciones, nombres y conectividad.
        after_frames, after_points = frame_geometry(model)
        if after_frames != frames:
            raise RuntimeError('SAP2000 cambio la conectividad o nombres de barras tras mover los nudos.')
        for name, xyz in targets.items():
            if name not in after_points or dist(xyz, after_points[name]) > max(tol_mm / 1000., 2e-6):
                raise RuntimeError(f'La nueva coordenada del nudo {name} no se pudo verificar.')
        # Guardar a otro SDB mantiene intacto el archivo original y sus asignaciones.
        sap_call(model.File.Save(str(destination)), 'File.Save(revision)')
        updated = make_manifest(source, destination, axis, omit, tol_mm / 1000., tagged,
                                manifest['segments'])
        write_json_atomic(sidecar(destination), updated)
        # No se necesita refrescar la vista de una instancia privada oculta.
        log(f'Revision guardada: {destination}')
        log('Conservados: nombres de barras, perfiles, liberaciones de extremos y '
            'restricciones de nudos; SAP2000 conserva las demas asignaciones de objetos existentes.')
        keep_open = True
        return len(targets), len(frames), str(destination)
    finally:
        if not keep_open:
            from sw_sap_link.SAP2000.session import close_private
            close_private(sap, log=log)
