"""Extracción común de líneas SOLIDWORKS en coordenadas globales (metros).

Los extremos de ISketchLine están en el sistema local del croquis 2D.
En un croquis 3D ya están en el sistema del modelo. No aplicar aquí el
mapeo de ejes CAD -> SAP; ambos consumidores lo aplican una sola vez.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

SKETCH_TYPES = {"ProfileFeature": "2D", "3DProfileFeature": "3D"}
EXTRACTION_PHASE = "Extrayendo segmentos de croquis 2D/3D"


@dataclass(frozen=True)
class SketchLine:
    feature: object
    segment: object
    a: tuple[float, float, float]
    b: tuple[float, float, float]


class NoSketchLines(ValueError):
    """Lectura correcta, pero sin líneas elegibles."""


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
        # Recorrer también croquis absorbidos por operaciones como extrusiones.
        # Pila explícita: evita recursión profunda y mantiene el límite COM.
        stack = [(sw_value(model, "FirstFeature"), "GetNextFeature")]
        while stack:
            feature, next_member = stack.pop()
            if feature is None:
                continue
            out.append(feature)
            if len(out) > 100000:
                raise RuntimeError("Se superaron 100000 operaciones recorriendo SOLIDWORKS.")
            stack.append((sw_value(feature, next_member), next_member))
            child = sw_value(feature, "GetFirstSubFeature")
            if child is not None:
                stack.append((child, "GetNextSubFeature"))
        return out


def _model_transform(sketch):
    """Leer una vez la transformación inversa nativa de SOLIDWORKS.

    IMathTransform.ArrayData almacena R (0..8), t (9..11), s (12)
    y tres entradas sin uso. La operación sobre un punto fila es
    p_model = s * p_sketch @ R + t (rotar, escalar, trasladar).
    """
    inverse = sw_value(sw_value(sketch, "ModelToSketchTransform"), "Inverse")
    data = tuple(float(v) for v in sw_value(inverse, "ArrayData"))
    if len(data) != 16 or not all(math.isfinite(v) for v in data[:13]) or data[12] <= 0:
        raise ValueError("Matriz de transformación 2D inválida.")
    # La rotación debe ser ortonormal. Evitar aplanar/deformar una estructura
    # si la API devuelve una matriz incompleta o no utilizable.
    for i in range(3):
        for j in range(3):
            dot = sum(data[3*i+k] * data[3*j+k] for k in range(3))
            if not math.isclose(dot, float(i == j), abs_tol=1e-8):
                raise ValueError("Rotación de croquis no ortonormal.")
    return data


def _global_point(obj, transform):
    if obj is None:
        raise ValueError("Extremo de línea ausente.")
    p = point3(obj, 1.0)
    if transform is not None:
        p = tuple(transform[12] * sum(p[i] * transform[3*i+j] for i in range(3))
                  + transform[9+j] for j in range(3))
    if not all(math.isfinite(v) for v in p):
        raise ValueError("Coordenadas no finitas.")
    return p


def extract_sketch_segments(model, omit_construction: bool, log) -> list[SketchLine]:
    """Mismo conjunto de líneas y coordenadas para crear, vincular y comparar.

    Fallar ante errores COM o geometría ilegible, en vez de publicar una
    extracción parcial que podría interpretarse como eliminación de barras.
    """
    lines = []
    counts = {"2D": 0, "3D": 0}
    skipped_other = skipped_construction = 0
    for feature in sw_features(model, log):
        if feature is None:
            continue
        kind = SKETCH_TYPES.get(str(sw_value(feature, "GetTypeName2")))
        if kind is None:
            continue
        counts[kind] += 1
        try:
            sketch = sw_value(feature, "GetSpecificFeature2")
            if sketch is None:
                raise ValueError("No se obtuvo el objeto ISketch.")
            transform = None
            for seg in sw_array(sw_value(sketch, "GetSketchSegments")):
                if seg is None:
                    raise ValueError("Segmento de croquis no legible.")
                if int(sw_value(seg, "GetType")) != 0:  # swSketchLINE
                    skipped_other += 1
                    continue
                if omit_construction and bool(sw_value(seg, "ConstructionGeometry")):
                    skipped_construction += 1
                    continue
                if kind == "2D" and transform is None:
                    transform = _model_transform(sketch)
                a = _global_point(sw_value(seg, "GetStartPoint2"), transform)
                b = _global_point(sw_value(seg, "GetEndPoint2"), transform)
                lines.append(SketchLine(feature, seg, a, b))
        except Exception as exc:
            try:
                name = str(sw_value(feature, "Name"))
            except Exception:
                name = "(nombre no disponible)"
            raise RuntimeError(f"Error leyendo croquis {kind} {name}: {exc}") from exc
    log(f"SOLIDWORKS: {counts['2D']} croquis 2D, {counts['3D']} croquis 3D, "
        f"{len(lines)} líneas rectas, {skipped_construction} líneas de construcción omitidas, "
        f"{skipped_other} entidades adicionales omitidas.")
    if not lines:
        if skipped_construction:
            raise NoSketchLines("Se omitieron todas las líneas de construcción. Desmarca la "
                                "casilla 'Omitir líneas de construcción de SOLIDWORKS'.")
        raise NoSketchLines("No se encontraron líneas rectas en croquis 2D o 3D del archivo .SLDPRT.")
    return lines
