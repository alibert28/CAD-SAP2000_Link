"""Resumen offline de diagnósticos COM (sin dependencias de terceros).

Uso: python tools/resumen_diagnosticos.py C:\\CADSAP\\diagnosticos
"""
from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import statistics
import sys


def percentile(values, fraction):
    ordered = sorted(values)
    if not ordered:
        return 0.0
    position = (len(ordered) - 1) * fraction
    low, high = int(position), min(int(position) + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def summarize(directory):
    operations = defaultdict(list)
    stages = defaultdict(list)
    failures = defaultdict(int)
    invalid = 0
    for path in sorted(Path(directory).glob('cad_sap_*.json')):
        try:
            payload = json.loads(path.read_text(encoding='utf-8'))
            if payload.get('schema') != 1:
                invalid += 1
                continue
            name = payload['operation']
            operations[name].append(float(payload['total_ms']))
            if payload['status'] != 'ok':
                failures[name] += 1
            for stage in payload['stages']:
                stages[(name, stage['stage'])].append(float(stage['duration_ms']))
        except (OSError, ValueError, TypeError, KeyError):
            invalid += 1
    return operations, stages, failures, invalid


def show(directory):
    operations, stages, failures, invalid = summarize(directory)
    print('Operación/etapa | n | mediana ms | p95 ms | máximo ms | fallos')
    print('-' * 77)
    for name, values in sorted(operations.items()):
        print(f'{name} | {len(values)} | {statistics.median(values):.3f} | '
              f'{percentile(values, .95):.3f} | {max(values):.3f} | {failures[name]}')
        for (parent, stage), times in sorted(stages.items()):
            if parent == name:
                print(f'  {stage} | {len(times)} | {statistics.median(times):.3f} | '
                      f'{percentile(times, .95):.3f} | {max(times):.3f} | -')
    print(f'Registros inválidos u omitidos: {invalid}')
    if not operations:
        print('No se encontraron informes válidos.')


if __name__ == '__main__':
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        raise SystemExit('Uso: python tools/resumen_diagnosticos.py DIRECTORIO_EXISTENTE')
    show(sys.argv[1])
