"""Índice espacial efímero para extremos geométricos.

No guarda resultados entre comparaciones. Devuelve candidatos en orden de inserción
para conservar la semántica del planificador previo, incluidos los empates.
"""
from __future__ import annotations

import itertools
import math

_OFFSETS = tuple(itertools.product((-1, 0, 1), repeat=3))


class EndpointIndex:
    def __init__(self, tolerance):
        self.tolerance = float(tolerance)
        if not math.isfinite(self.tolerance) or self.tolerance <= 0:
            raise ValueError('La tolerancia debe ser finita y positiva.')
        self.items = []
        self.buckets = {}
        self.nonfinite = False

    def _cell(self, point):
        return tuple(math.floor(float(v) / self.tolerance) for v in point)

    def add(self, name, xyz):
        xyz = tuple(xyz)
        idx = len(self.items)
        self.items.append((name, xyz))
        if len(xyz) != 3 or not all(math.isfinite(float(v)) for v in xyz):
            self.nonfinite = True
            return
        self.buckets.setdefault(self._cell(xyz), []).append(idx)

    def matches(self, xyz):
        xyz = tuple(xyz)
        if self.nonfinite or len(xyz) != 3 or not all(math.isfinite(float(v)) for v in xyz):
            candidates = range(len(self.items))
        else:
            cell = self._cell(xyz)
            candidates = sorted(idx for offset in _OFFSETS for idx in
                                self.buckets.get(tuple(cell[k] + offset[k] for k in range(3)), ()))
        return [self.items[idx][0] for idx in candidates
                if math.dist(self.items[idx][1], xyz) <= self.tolerance]
