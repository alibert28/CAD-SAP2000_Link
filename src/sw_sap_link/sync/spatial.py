"""Índice espacial efímero para validar movimientos antes de editar SAP2000.

El índice contiene exclusivamente posiciones PREVIAS. No se conserva entre
operaciones porque el modelo puede cambiar fuera de CAD–SAP Link.
"""
from __future__ import annotations

import itertools
import math

_OFFSETS = tuple(itertools.product((-1, 0, 1), repeat=3))


def first_prior_collision(points, moves, tolerance):
    """Primer (nudo móvil, nudo anterior distinto) a distancia <= tolerancia.

    Respeta el orden de movimientos y de los puntos de entrada, incluso ante
    varias coincidencias. No evalúa posiciones finales de otros nudos: conserva
    la misma protección de la revisión anterior. Devuelve None si no colisionan.
    """
    if not moves or not points:
        return None
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError('La tolerancia debe ser finita y positiva.')
    items = list(points.items())
    # Para modelos pequeños el barrido directo evita construir el índice.
    finite = all(all(math.isfinite(v) for v in xyz) for _, xyz in items)
    finite = finite and all(all(math.isfinite(v) for v in xyz) for _, xyz in moves)
    if len(items) < 32 or not finite:
        for moved, target in moves:
            for other, previous in items:
                if moved != other and math.dist(previous, target) <= tolerance:
                    return moved, other
        return None

    buckets = {}
    for idx, (_, xyz) in enumerate(items):
        cell = tuple(math.floor(v / tolerance) for v in xyz)
        buckets.setdefault(cell, []).append(idx)
    for moved, target in moves:
        cell = tuple(math.floor(v / tolerance) for v in target)
        # Primero se comprueban los índices de inserción menores, igual que
        # en el barrido anterior. Celdas vecinas incluyen los límites exactos.
        candidates = sorted(idx for offset in _OFFSETS for idx in
                            buckets.get(tuple(cell[k] + offset[k] for k in range(3)), ()))
        for idx in candidates:
            other, previous = items[idx]
            if moved != other and math.dist(previous, target) <= tolerance:
                return moved, other
    return None
