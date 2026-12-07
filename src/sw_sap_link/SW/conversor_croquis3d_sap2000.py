"""Croquis 3D de SOLIDWORKS (.SLDPRT) a SAP2000 (.SDB)."""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Line3D:
    a: tuple[float, float, float]  # SIEMPRE metros
    b: tuple[float, float, float]


# Correspondencia de ejes. Cada valor indica de qué eje ORIGINAL toma
# su coordenada el eje correspondiente del modelo SAP2000.
# Según correspondencia definida: SW X+ → SAP Y−; SW Y+ → SAP Z+; SW Z+ → SAP X−.
# Salida expresada en orden (SAP X, SAP Y, SAP Z).
SW_TO_SAP = ("-Z", "-X", "Y")
SAME_AXES = ("X", "Y", "Z")
AXIS_CHOICES = ("X", "-X", "Y", "-Y", "Z", "-Z")
AXIS_SW = "SOLIDWORKS → SAP2000"
AXIS_KEEP = "Conservar XYZ"
AXIS_CUSTOM = "Personalizado"


def axis_mapping(mode: str, custom: tuple[str, str, str]) -> tuple[str, str, str]:
    """Determina el mapeo explícito: salida (SAP X, SAP Y, SAP Z)."""
    if mode == AXIS_SW:
        mapping = SW_TO_SAP
    elif mode == AXIS_KEEP:
        mapping = SAME_AXES
    elif mode == AXIS_CUSTOM:
        mapping = tuple(custom)
    else:
        raise ValueError(f"Modo de ejes no reconocido: {mode!r}")

    if len(mapping) != 3 or any(axis not in AXIS_CHOICES for axis in mapping):
        raise ValueError("Cada eje SAP2000 debe tomar un eje válido: X, Y, Z, -X, -Y o -Z.")
    # Impide que dos coordenadas de SAP2000 usen el mismo eje de origen.
    if len({axis.lstrip("-") for axis in mapping}) != 3:
        raise ValueError("Los ejes SAP2000 X, Y y Z deben provenir de tres ejes de origen diferentes.")
    return mapping


def map_coordinates(point: tuple[float, float, float], mapping: tuple[str, str, str]):
    """Reordena e invierte coordenadas sin cambiar unidades ni distancias."""
    coords = {"X": point[0], "Y": point[1], "Z": point[2]}
    return tuple((-1.0 if axis.startswith("-") else 1.0) * coords[axis.lstrip("-")]
                 for axis in mapping)


def transform_lines(lines: list[Line3D], mapping: tuple[str, str, str]) -> list[Line3D]:
    """Convierte ambos extremos antes de crear nudos y barras."""
    return [Line3D(map_coordinates(line.a, mapping), map_coordinates(line.b, mapping))
            for line in lines]


def point3(obj, multiplier: float) -> tuple[float, float, float]:
    """Adapta un punto COM de SOLIDWORKS a coordenadas en metros."""
    if hasattr(obj, "X"):
        return tuple(float(getattr(obj, axis)) * multiplier for axis in "XYZ")
    return tuple(float(obj[i]) * multiplier for i in range(3))


def sw_value(obj, member: str):
    """Lee un miembro sin argumentos de SOLIDWORKS con COM dinámico.

    pywin32 puede devolver *ya evaluado* FirstFeature, GetNextFeature,
    GetSpecificFeature2, etc. Aunque CDispatch sea callable, NO hay que
    ejecutar el objeto retornado como una función: eso genera -2147352573.
    """
    value = getattr(obj, member)
    if hasattr(value, "_oleobj_"):
        return value
    return value() if callable(value) else value


def sw_array(value):
    """SOLIDWORKS retorna a veces tuplas, None o un solo objeto COM."""
    if value is None:
        return []
    if isinstance(value, (tuple, list)):
        return list(value)
    return [value]


def sw_features(model, log):
    """Preferir FeatureManager.GetFeatures(False) al recorrido FirstFeature."""
    try:
        manager = sw_value(model, "FeatureManager")
        features = sw_array(manager.GetFeatures(False))
        log(f"SOLIDWORKS: {len(features)} operaciones obtenidas del árbol de diseño.")
        return features
    except Exception as exc:
        log(f"SOLIDWORKS: GetFeatures no disponible ({type(exc).__name__}); "
            "probando recorrido FirstFeature.")
        out = []
        feature = sw_value(model, "FirstFeature")
        # No permitir un bucle infinito en una instalación COM defectuosa.
        while feature is not None:
            out.append(feature)
            if len(out) > 100000:
                raise RuntimeError("Se superaron 100000 operaciones recorriendo SOLIDWORKS.")
            feature = sw_value(feature, "GetNextFeature")
        return out


def extract_sldprt_lines(model, omit_construction: bool, log) -> list[Line3D]:
    """Recorrer las operaciones de Croquis 3D y extraer líneas (metros)."""
    lines: list[Line3D] = []
    sketches, skipped_other, skipped_construction = 0, 0, 0
    for feature in sw_features(model, log):
        if feature is None or str(sw_value(feature, "GetTypeName2")) != "3DProfileFeature":
            continue
        sketch = sw_value(feature, "GetSpecificFeature2")
        if sketch is None:
            continue
        sketches += 1
        for seg in sw_array(sw_value(sketch, "GetSketchSegments")):
            if seg is None:
                continue
            # swSketchLINE = 0; arcos/splines no son barras rectas.
            if int(sw_value(seg, "GetType")) != 0:
                skipped_other += 1
                continue
            if omit_construction and bool(sw_value(seg, "ConstructionGeometry")):
                skipped_construction += 1
                continue
            try:
                a_obj = sw_value(seg, "GetStartPoint2")
                b_obj = sw_value(seg, "GetEndPoint2")
            except Exception as exc:
                raise RuntimeError(
                    "SOLIDWORKS devolvió una línea pero no expone sus extremos "
                    "GetStartPoint2/GetEndPoint2 a través de COM. "
                    "Indica este mensaje para adaptar la interfaz SketchLine."
                ) from exc
            if a_obj is None or b_obj is None:
                skipped_other += 1
                continue
            lines.append(Line3D(point3(a_obj, 1.0), point3(b_obj, 1.0)))
    log(f"SOLIDWORKS: {sketches} croquis 3D, {len(lines)} líneas rectas, "
        f"{skipped_construction} líneas de construcción omitidas, "
        f"{skipped_other} entidades adicionales omitidas.")
    if not lines:
        if skipped_construction:
            raise ValueError("Se omitieron todas las líneas de construcción. Desmarca la "
                             "casilla 'Omitir líneas de construcción de SOLIDWORKS'.")
        raise ValueError("No se encontraron líneas rectas en croquis 3D del archivo .SLDPRT.")
    return lines


def load_sldprt(path: Path, omit_construction: bool, log) -> list[Line3D]:
    """Lee geometría a través de una sesión COM que solo cierra procesos propios."""
    from sw_sap_link.SW.session import read_model
    with read_model(path, log) as model:
        return extract_sldprt_lines(model, omit_construction, log)


def build_graph(lines: list[Line3D], tol_m: float):
    """Fusión real por distancia usando índice espacial de 27 celdas vecinas."""
    if not math.isfinite(tol_m) or tol_m <= 0:
        raise ValueError("La tolerancia debe ser positiva.")
    cells: dict[tuple[int, int, int], list[int]] = {}
    nodes: list[tuple[float, float, float]] = []
    edges: list[tuple[int, int]] = []
    seen_edges = set()
    repeated = zero_length = 0

    def register(pt):
        if not all(math.isfinite(v) for v in pt):
            raise ValueError("La geometría incluye coordenadas NaN o infinitas.")
        key = tuple(math.floor(v / tol_m) for v in pt)
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for k in (-1, 0, 1):
                    for index in cells.get((key[0]+i, key[1]+j, key[2]+k), ()):
                        old = nodes[index]
                        if sum((pt[a] - old[a])**2 for a in range(3)) <= tol_m**2:
                            return index
        index = len(nodes)
        nodes.append(pt)
        cells.setdefault(key, []).append(index)
        return index

    for line in lines:
        a, b = register(line.a), register(line.b)
        if a == b:
            zero_length += 1
            continue
        identity = tuple(sorted((a, b)))
        if identity in seen_edges:
            repeated += 1
            continue
        seen_edges.add(identity)
        edges.append((a, b))
    if not edges:
        raise ValueError("No quedan barras válidas tras eliminar segmentos nulos/repetidos.")
    # No exportar puntos aislados que procedan de segmentos de longitud cero.
    used = sorted({index for edge in edges for index in edge})
    remap = {old: new for new, old in enumerate(used)}
    nodes = [nodes[old] for old in used]
    edges = [(remap[a], remap[b]) for a, b in edges]
    return nodes, edges, repeated, zero_length


def check_com(result, operation: str):
    """Comtypes devuelve [salidas..., código] cuando hay parámetros out."""
    if isinstance(result, (tuple, list)):
        if not result or result[-1] != 0:
            raise RuntimeError(f"SAP2000 rechazó '{operation}': {result!r}")
        return result[0] if len(result) > 1 else None
    if result != 0:
        raise RuntimeError(f"SAP2000 rechazó '{operation}': {result!r}")
    return None


def write_sdb(path: Path, nodes, edges, log, *, after_save=None, close_after=True):
    if sys.platform != "win32":
        raise RuntimeError("Para crear .SDB mediante la API se necesita Windows con SAP2000 instalado.")
    from sw_sap_link.SAP2000.session import start_private, close_private
    # La creación centralizada nunca se adjunta a sesiones ajenas.
    sap = start_private()
    started = True
    try:
        model = sap.SapModel
        check_com(model.InitializeNewModel(6), "InitializeNewModel(kN_m_C)")
        check_com(model.File.NewBlank(), "File.NewBlank")
        check_com(model.SetPresentUnits(6), "SetPresentUnits(kN_m_C)")
        log("SAP2000: modelo nuevo, unidades kN-m-C; secciones Frame sin asignar.")
        names = []
        for i, (x, y, z) in enumerate(nodes, start=1):
            name = check_com(
                model.PointObj.AddCartesian(x, y, z, "", f"P{i}", "Global", False, 0),
                f"PointObj.AddCartesian P{i}",
            )
            if not isinstance(name, str) or not name:
                raise RuntimeError(f"SAP2000 no devolvió el nombre del nudo P{i}.")
            names.append(name)
        for i, (a, b) in enumerate(edges, start=1):
            check_com(
                model.FrameObj.AddByPoint(names[a], names[b], "", "None", f"B{i}"),
                f"FrameObj.AddByPoint B{i}",
            )
        check_com(model.File.Save(str(path)), "File.Save")
        log(f"SAP2000: archivo guardado: {path}")
        if after_save is not None:
            # Only this newly created SAP process is exposed to the callback.
            from sw_sap_link.SAP2000.sap_vivo import _own_session
            token=_own_session.set(sap)
            try:
                after_save(path)
            finally:
                _own_session.reset(token)
        # La instancia temporal no debe quedar en segundo plano después de
        # crear/vincular. Solo un llamador que lo solicite explícitamente puede
        # conservarla. Un fallo de cierre se informa, nunca se oculta.
        if close_after:
            started = False  # Evita invocar ApplicationExit por segunda vez.
            if not close_private(sap, log=log):
                raise RuntimeError(
                    'Se guardó el SDB, pero no se pudo cerrar la instancia privada de '
                    'SAP2000. Revisa el Administrador de tareas y el registro.')
            log('SAP2000 temporal cerrado después de crear el SDB.')
    except BaseException:
        if started:
            if not close_private(sap, log=log):
                log('AVISO: una sesión SAP2000 temporal podría seguir ejecutándose.')
        raise


def convert(input_path: Path, output_path: Path, tolerance_mm: float,
            omit_construction: bool, axis_mode: str,
            custom_axes: tuple[str, str, str], log, *, after_save=None, close_after=True):
    """Primera importación: solo geometría de croquis 3D SLDPRT.

    Se rechazan formatos y modos fuera del contrato actual, sin rutas heredadas.
    """
    input_path, output_path = Path(input_path), Path(output_path)
    if input_path.suffix.lower() != '.sldprt':
        raise ValueError('Solo se admite un archivo SOLIDWORKS .SLDPRT.')
    if output_path.suffix.lower() != '.sdb':
        raise ValueError('La salida debe ser un modelo SAP2000 .SDB.')
    mapping = axis_mapping(axis_mode, custom_axes)
    lines = transform_lines(load_sldprt(input_path, omit_construction, log), mapping)
    nodes, edges, repeats, tiny = build_graph(lines, tolerance_mm / 1000)
    log(f'Ejes (SAP X, Y, Z): {mapping}.')
    log(f'Topología: {len(nodes)} nudos, {len(edges)} barras; {repeats} duplicadas y {tiny} nulas omitidas.')
    log('Las barras que se cruzan en su interior no se dividen automáticamente.')
    write_sdb(output_path, nodes, edges, log, after_save=after_save, close_after=close_after)
    return len(nodes), len(edges)
