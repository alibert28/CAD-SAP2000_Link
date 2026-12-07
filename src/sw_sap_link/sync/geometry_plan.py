"""Planificador fiel SW->SAP2000 V9.

Nunca infiere nudos de cruces de segmentos ni crea particiones.
Las conexiones se determinan SOLAMENTE por extremos explícitos coincidentes.
No modifica SAP2000; funciones puras para planificar y validar.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
from collections import defaultdict
import math
import json

import sw_sap_link.sync.identity as ids
import sw_sap_link.sync.sincronizacion as base
from sw_sap_link.sync.endpoint_index import EndpointIndex


class Conflict(RuntimeError):
    pass


@dataclass
class Plan:
    kept: dict                # nuevo ID SW -> vínculo SAP previo
    removed: list             # [{key,frame,i,j,section}]
    added: list               # [{key,label,i,j,a,b,length_m}]
    new_points: dict          # clave virtual -> xyz
    targets: dict             # nombre de nudo SAP conservado -> xyz nuevo
    remaps: dict
    delta: dict
    orphan_points: list       # puntos que quedarán sin barras después del cambio
    warnings: list


def build_graph(tagged, tol):
    """Agrupa SOLO extremos. Permite cruces y segmentos superpuestos explícitos."""
    nodes, incidences, refs = [], [], {}
    index = EndpointIndex(tol)
    for seg in tagged:
        if base.dist(seg.a, seg.b) <= tol:
            raise Conflict(f'Línea SW de longitud nula o inferior a tolerancia: {ids.short_id(seg.key)}')
        entry = []
        for end, xyz in [('I', seg.a), ('J', seg.b)]:
            matches = index.matches(xyz)
            if len(matches) > 1:
                raise Conflict('Extremos ambiguos dentro de tolerancia; reduce la tolerancia.')
            if matches:
                idx = matches[0]
            else:
                idx = len(nodes)
                nodes.append(tuple(xyz))
                incidences.append([])
                index.add(idx, xyz)
            incidences[idx].append((seg.key, end))
            entry.append(idx)
        if entry[0] == entry[1]:
            raise Conflict('Una línea tiene ambos extremos en el mismo nudo de tolerancia.')
        refs[seg.key] = tuple(entry)
    return nodes, incidences, refs


def _point_from_manifest(manifest):
    positions = {}
    for obj in manifest.get('nodes', {}).values():
        name, xyz = obj['sap_point'], tuple(obj['xyz'])
        if name in positions and base.dist(positions[name], xyz) > 1e-7:
            raise Conflict(f'Manifiesto inconsistente para nudo {name}.')
        positions[name] = xyz
    return positions


def plan(tagged, manifest, frames, points, tol, remaps=None, sections=None):
    """Permite altas, bajas, movimientos e IDs reasociados, sin deducir estructura.

    Las barras antiguas siguen conectadas a los MISMOS puntos de SAP2000.
    Cambiar esta conectividad se bloquea para proteger asignaciones de puntos.
    """
    delta, remaps = ids.normalize_remaps(tagged, manifest, remaps)
    previous = manifest['segments']
    inverse = {new: old for old, new in remaps.items()}
    old_ids = set(previous)
    kept = {x.key: dict(previous[inverse.get(x.key, x.key)]) for x in tagged
            if inverse.get(x.key, x.key) in previous}
    removed_keys = old_ids - {inverse.get(x.key, x.key) for x in tagged if inverse.get(x.key, x.key) in previous}
    removed = [{'key':k,'frame':previous[k]['frame'],'i':previous[k]['i'],'j':previous[k]['j'],
                'section': (sections or {}).get(previous[k]['frame'], 'No leído')}
               for k in sorted(removed_keys)]
    added_segs = sorted((x for x in tagged if x.key not in kept), key=lambda v:v.key)

    if set(frames) != {item['frame'] for item in previous.values()}:
        raise Conflict('El SDB tiene un conjunto de Frames distinto al vínculo. No se editarán objetos ajenos.')
    for key, link in previous.items():
        name = link['frame']
        if tuple(frames[name]) != (link['i'], link['j']):
            raise Conflict(f'Cambió la conectividad/orientación SAP del Frame {name}.')
    for name, xyz in _point_from_manifest(manifest).items():
        if name not in points or base.dist(points[name], xyz) > max(tol, 2e-6):
            raise Conflict(f'El nudo SAP {name} cambió después de la vinculación. No se sobrescribirá.')

    # Cada extremo superviviente propone nueva posición de su MISMO nudo SAP.
    # Si 2 líneas compartían un nudo pero ahora se separan, no se puede preservar
    # la identidad del punto y la conectividad simultáneamente: bloquear.
    targets = {}
    for seg in tagged:
        if seg.key not in kept: continue
        link = kept[seg.key]
        for node_name, xyz in ((link['i'], seg.a), (link['j'], seg.b)):
            if node_name not in points:
                raise Conflict(f'Falta el nudo original {node_name}.')
            if node_name in targets and base.dist(targets[node_name], xyz) > tol:
                raise Conflict('Se separó un nudo compartido entre barras existentes; '
                               'V9 no lo separará automáticamente para no perder asignaciones.')
            targets[node_name] = tuple(xyz)

    # Dos puntos antiguos distintos nunca se fusionan automáticamente.
    # Índice efímero: conserva la misma comprobación <= tol y bloquea empates.
    target_index = EndpointIndex(tol)
    for ni, xi in targets.items():
        collisions = target_index.matches(xi)
        if collisions:
            raise Conflict(f'Los nudos SAP {collisions[0]} y {ni} pasarían a ocupar el mismo extremo. '
                           'La fusión de nudos antiguos requiere revisión manual.')
        target_index.add(ni, xi)

    new_points, additions = {}, []
    new_index = EndpointIndex(tol)
    def attach(xyz):
        possible = target_index.matches(xyz) + new_index.matches(xyz)
        if len(possible)>1:
            raise Conflict('Extremo SW coincidente con varios nudos posibles; reduce la tolerancia.')
        if possible: return possible[0]
        name = f'@SWNEW_{len(new_points)+1:05d}'
        new_points[name] = tuple(xyz)
        new_index.add(name, xyz)
        return name

    for seg in added_segs:
        i,j = attach(seg.a), attach(seg.b)
        if i==j:
            raise Conflict('Ambos extremos de una línea nueva coinciden dentro de la tolerancia.')
        additions.append({'key':seg.key,'label':ids.short_id(seg.key),
                          'i':i,'j':j,'a':list(seg.a),'b':list(seg.b),
                          'length_m':base.dist(seg.a,seg.b)})

    # Verificar conectividad real explícita: una línea nueva puede coincidir con el
    # extremo de UNA antigua; no se hace unión en el punto interior de otras barras.
    # Los extremos de las líneas antiguas deben apuntar al mismo nudo SAP donde se
    # conectan geométricamente las nuevas.
    nodes, incidences, refs = build_graph(tagged, tol)
    additions_by_key = {bar["key"]: bar for bar in additions}
    node_by_segment = {}
    for key,(i,j) in refs.items():
        if key in kept:
            node_by_segment[(key,'I')] = kept[key]['i']
            node_by_segment[(key,'J')] = kept[key]['j']
        else:
            bar = additions_by_key[key]
            node_by_segment[(key,'I')] = bar['i']
            node_by_segment[(key,'J')] = bar['j']
    for contacts in incidences:
        names = {node_by_segment[c] for c in contacts}
        if len(names) != 1:
            raise Conflict('La conectividad explícita entre extremos de SOLIDWORKS difiere '
                           'de la conectividad SAP existente. Requiere intervención manual.')

    # Los puntos usados solamente por las barras eliminadas se dejan sin usos.
    count_usage = defaultdict(int)
    for k,link in kept.items():
        count_usage[link['i']]+=1; count_usage[link['j']]+=1
    for bar in additions:
        count_usage[bar['i']]+=1; count_usage[bar['j']]+=1
    orphan_points = sorted({p for item in removed for p in (item['i'],item['j'])
                            if not count_usage[p]})
    warnings = []
    if removed:
        warnings.append('Borrar Frames elimina también sus asignaciones propias, incluidas sus cargas. '
                        'Se requiere confirmación explícita.')
    if orphan_points:
        warnings.append(f'{len(orphan_points)} nudos dejarán de tener Frames; sus asignaciones '
                        'deberán revisarse en SAP2000.')
    if added_segs:
        warnings.append('Los nuevos Frames usarán la propiedad Default de SAP2000; '
                        'asigna los perfiles definitivos desde SAP2000.')
    return Plan(kept, removed, additions, new_points, targets, dict(remaps),delta,
                orphan_points,warnings)


def make_manifest(source:Path, sdb:Path, axis, omit, tol, tagged, linked):
    """Manifest V5 compatible con vínculos previos, permitiendo líneas coincidentes."""
    nodes, incidences, refs = build_graph(tagged, tol)
    if set(linked) != {x.key for x in tagged}:
        raise Conflict('No están vinculadas todas las líneas de SOLIDWORKS.')
    mapped={}
    for index, contacts in enumerate(incidences):
        assigned=[]
        for key,end in contacts:
            assigned.append(linked[key]['i' if end=='I' else 'j'])
        if len(set(assigned)) != 1:
            raise Conflict('Un nudo del croquis fue asignado a varios nudos SAP distintos.')
        signature=json.dumps(sorted(key+'|'+end for key,end in contacts),ensure_ascii=False,separators=(',',':'))
        mapped[signature]={'sap_point':assigned[0], 'xyz':list(nodes[index])}
    return {'version':5,'source':str(source.resolve()),'sdb':str(sdb.resolve()),
            'axis':list(axis),'omit_construction':bool(omit),
            'tolerance_m':float(tol),'segments':linked,'nodes':mapped}
