"""Historial de perfiles SOLO LECTURA para la GUI.

No escribe ni carga un SDB y NO modifica el archivo .cadlink.json.
Guarda el último inventario comprobado en APPDATA para detectar diferencias
entre comparaciones sucesivas de un mismo modelo y vínculo.
"""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path

HISTORY_DIR = Path(os.getenv('APPDATA', str(Path.home()))) / 'SW_SAP_Link' / 'perfiles'
SCHEMA_VERSION = 1
UNREADABLE = {'', '?', 'No leído', 'No leido'}


def _normalized_path(path):
    # En Windows las rutas de Windows no distinguen mayúsculas/minúsculas.
    return os.path.normcase(str(Path(path).resolve()))


def history_path(sdb):
    key = sha256(_normalized_path(sdb).encode('utf-8')).hexdigest()
    return HISTORY_DIR / f'{key}.json'


def read_history(sdb, manifest_sha256):
    """Devuelve None si todavía no existe o si corresponde a otro vínculo."""
    path = history_path(sdb)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if (data.get('schema') != SCHEMA_VERSION or
                data.get('model_path') != _normalized_path(sdb) or
                data.get('manifest_sha256') != manifest_sha256 or
                not isinstance(data.get('sections'), dict)):
            return None
        return {str(k):str(v) for k, v in data['sections'].items()}
    except (OSError, UnicodeError, ValueError, TypeError, AttributeError):
        return None


def _valid_current(sections, frame_count):
    if not isinstance(sections, dict) or frame_count != len(sections):
        return False
    return all(isinstance(name, str) and name and isinstance(value, str) and
               value.strip() not in UNREADABLE for name, value in sections.items())


def profile_diff(previous, current):
    """Compara perfiles sin interpretar cambios como modificaciones geométricas."""
    diffs = {}
    for frame, section in current.items():
        old = previous.get(frame) if previous is not None else None
        if old is None:
            diffs[frame] = {'before':'—', 'current':section, 'changed':False,
                            'status':'Sin historial'}
        elif old != section:
            diffs[frame] = {'before':old, 'current':section, 'changed':True,
                            'status':'Actualizado'}
        else:
            diffs[frame] = {'before':old, 'current':section, 'changed':False,
                            'status':'Sin cambios'}
    return diffs


def _save_history(sdb, manifest_sha256, sections):
    path=history_path(sdb)
    path.parent.mkdir(parents=True, exist_ok=True)
    data={'schema':SCHEMA_VERSION, 'model_path':_normalized_path(sdb),
          'manifest_sha256':manifest_sha256,
          'recorded_at':datetime.now(timezone.utc).isoformat(),
          'sections':dict(sorted(sections.items()))}
    # Grabar el historial de forma atómica; nunca tocar el SDB o el vínculo.
    tmp_name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', suffix='.tmp',
                                         prefix='.perfiles_', dir=path.parent,
                                         delete=False) as handle:
            tmp_name = handle.name
            json.dump(data, handle, ensure_ascii=False, indent=2)
        os.replace(tmp_name, path)
    finally:
        if tmp_name is not None:
            try: Path(tmp_name).unlink(missing_ok=True)
            except OSError: pass


def update_history(sdb, manifest_sha256, sections, frame_count):
    """Contrasta y conserva la nueva referencia una vez leídos todos los perfiles.

    - Sin historial, el primer éxito establece una línea base sin falsos cambios.
    - Una falla parcial de lectura no borra la referencia anterior.
    - No se asigna ni se modifica ninguna sección en SAP2000.
    """
    if not _valid_current(sections, frame_count):
        return {'profiles':{}, 'changed_count':0, 'baseline_created':False,
                'valid':False, 'reason':'No se pudieron leer todos los perfiles de SAP2000.'}
    previous=read_history(sdb, manifest_sha256)
    changes=profile_diff(previous, sections)
    count=sum(1 for row in changes.values() if row['changed'])
    _save_history(sdb, manifest_sha256, sections)
    return {'profiles':changes,'changed_count':count,
            'baseline_created':previous is None,'valid':True,'reason':''}
