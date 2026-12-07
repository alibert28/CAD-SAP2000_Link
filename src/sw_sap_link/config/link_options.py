"""Opciones persistentes de un vínculo SW-SAP. Solo lectura, nunca re-vincula.

Un manifiesto de sincronización conserva las opciones usadas al crear la
relación entre segmentos de SW y Frames de SAP2000; la GUI NO debe usar otras
preferencias globales silenciosamente.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import NamedTuple

import sw_sap_link.sync.sincronizacion as s


class LinkOptions(NamedTuple):
    axes: tuple[str, str, str]
    omit_construction: bool
    tolerance_mm: float
    link_path: Path


def load_link_options(source: Path, sdb: Path) -> LinkOptions | None:
    """Lee y valida únicamente el manifiesto: no accede a COM ni cambia archivos.

    None significa que aún no existe vínculo. Si el vínculo existe pero es
    inválido, se lanza error: NUNCA se autoriza sobrescribirlo automáticamente.
    """
    source, sdb = Path(source), Path(sdb)
    path = s.sidecar(sdb)
    if not path.exists():
        return None
    try:
        document = json.loads(path.read_text(encoding='utf-8'))
        if document.get('version') != 5:
            raise ValueError('versión de manifiesto no compatible')
        if Path(document['source']).resolve() != source.resolve():
            raise ValueError('el vínculo pertenece a otra pieza SOLIDWORKS')
        if Path(document['sdb']).resolve() != sdb.resolve():
            raise ValueError('el vínculo pertenece a otro archivo SAP2000')
        axes = tuple(document['axis'])
        valid = ('X','-X','Y','-Y','Z','-Z')
        if len(axes) != 3 or any(x not in valid for x in axes) or len({x.lstrip('-') for x in axes}) != 3:
            raise ValueError('correspondencia de ejes guardada inválida')
        omit = document['omit_construction']
        if not isinstance(omit, bool):
            raise ValueError('valor de líneas de construcción inválido')
        tolerance_mm = float(document['tolerance_m']) * 1000.0
        if not math.isfinite(tolerance_mm) or tolerance_mm <= 0:
            raise ValueError('tolerancia guardada inválida')
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise RuntimeError(f'Ya existe el vínculo {path.name}, pero no se puede usar: {exc}. '
                           'NO lo borres ni lo reemplaces. Revisa el archivo y su procedencia.') from exc
    return LinkOptions(axes, omit, tolerance_mm, path)


def option_differences(current_axes, current_omit, current_tolerance_mm, saved):
    """Describe los ajustes diferentes (ninguno implica un cambio geométrico)."""
    differences = []
    if tuple(current_axes) != saved.axes:
        differences.append(f'Ejes: actuales {tuple(current_axes)} → guardados {saved.axes}')
    if bool(current_omit) != saved.omit_construction:
        txt = lambda x: 'omitir' if x else 'incluir'
        differences.append(f'Líneas de construcción: actual {txt(current_omit)} → guardado {txt(saved.omit_construction)}')
    if not math.isclose(float(current_tolerance_mm), saved.tolerance_mm,
                        rel_tol=0, abs_tol=1e-9):
        differences.append(f'Tolerancia: actual {current_tolerance_mm:g} mm → guardada {saved.tolerance_mm:g} mm')
    return differences
