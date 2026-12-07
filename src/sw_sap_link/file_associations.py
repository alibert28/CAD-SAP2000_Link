"""Local CAD -> SAP2000 association and recoverable synchronized CAD baseline.

The registry is only navigation state, never evidence that SAP2000 matches CAD.
"""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile


def data_home() -> Path:
    return Path(os.getenv('APPDATA') or (Path.home() / '.config')) / 'CAD_SAP_Link'


def _key(source: str | Path) -> str:
    return sha256(str(Path(source).resolve()).casefold().encode('utf-8')).hexdigest()


def association_path(source: str | Path) -> Path:
    """Portable, CAD-owned pointer. It lives beside the .SLDPRT."""
    source = Path(source).resolve()
    return source.with_suffix('.cadsap.json')


def _atomic_json(path: Path, value: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix='.tmp-', suffix='.json')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def get(source: str | Path) -> Path | None:
    """Absence means first use; corruption is NOT treated as first use."""
    source = Path(source).resolve()
    path = association_path(source)
    if not path.exists():
        return None
    try:
        record = json.loads(path.read_text(encoding='utf-8'))
        if (record.get('version') != 1 or
                Path(record['source']).resolve() != source or
                not isinstance(record['sdb'], str) or
                Path(record['sdb']).suffix.lower() != '.sdb'):
            raise ValueError('Identidad o ruta inválida')
        return Path(record['sdb']).resolve()
    except (OSError, AttributeError, TypeError, ValueError, KeyError) as exc:
        raise ValueError(f'El vínculo CAD {path.name} está dañado o pertenece a otro CAD: {exc}. '
                         'No se creará otro SDB automáticamente.') from exc


def remember(source: str | Path, sdb: str | Path) -> None:
    source, sdb = Path(source).resolve(), Path(sdb).resolve()
    if source.suffix.lower() != '.sldprt' or sdb.suffix.lower() != '.sdb':
        raise ValueError('Se requiere una pareja .SLDPRT / .SDB.')
    path = association_path(source)
    if path.exists():
        old = get(source)
        if old != sdb:
            raise ValueError('El CAD ya tiene un SDB asociado. Usa la reasociación verificada '
                             'si se movió el archivo; no se cambiará el vínculo silenciosamente.')
    _atomic_json(path, {'version': 1, 'source': str(source), 'sdb': str(sdb)})


def _replace_association_after_verified_move(source: Path, previous: Path, new_sdb: Path) -> None:
    if get(source) != previous:
        raise ValueError('La asociación CAD cambió mientras se verificaba el movimiento.')
    _atomic_json(association_path(source), {
        'version': 1, 'source': str(source), 'sdb': str(new_sdb)})


def baseline_path(source: str | Path) -> Path:
    return data_home() / 'baselines' / (_key(source) + '.sldprt')


def save_baseline(source: str | Path) -> Path:
    """Call only after confirmed initial linking or successful synchronization."""
    source = Path(source).resolve()
    if not source.is_file() or source.suffix.lower() != '.sldprt':
        raise FileNotFoundError(f'CAD no disponible: {source}')
    target = baseline_path(source)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix='.sldprt')
    os.close(fd)
    try:
        shutil.copy2(source, tmp)
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return target


def recover_baseline(source: str | Path) -> Path:
    """Restore last accepted CAD, backing up the current CAD BEFORE replacement.

    Caller must obtain explicit approval and ensure SOLIDWORKS has closed the file.
    """
    source = Path(source).resolve()
    baseline = baseline_path(source)
    if not baseline.is_file() or not source.is_file():
        raise FileNotFoundError('Falta el CAD actual o su copia de la última sincronización.')
    backup = source.with_name(source.stem + '.antes_de_recuperar' + source.suffix)
    n = 1
    while backup.exists():
        backup = source.with_name(f'{source.stem}.antes_de_recuperar_{n}{source.suffix}')
        n += 1
    shutil.copy2(source, backup)
    try:
        shutil.copy2(baseline, source)
    except Exception:
        shutil.copy2(backup, source)
        raise
    return backup


def reassociate_moved_sdb(source: str | Path, previous: str | Path, new_sdb: str | Path) -> None:
    """Update only link paths after explicit user selection of a moved SDB.

    Never create a new link; refuse any mismatch and leave SAP data untouched.
    """
    from sw_sap_link import project_files as pf
    source, previous, new_sdb = Path(source).resolve(), Path(previous).resolve(), Path(new_sdb).resolve()
    if not new_sdb.is_file():
        raise FileNotFoundError(new_sdb)
    link_path = pf.geometry_path(new_sdb)
    old_link_path = pf.geometry_path(previous)
    from_old_directory = False
    if not link_path.is_file():
        # The SDB alone may have moved while the original sidecars stayed put.
        if not old_link_path.is_file():
            raise ValueError('No hay .cadlink.json ni junto al SDB localizado ni en su ubicación antigua.')
        link_path = old_link_path
        from_old_directory = True
    link = json.loads(link_path.read_text(encoding='utf-8'))
    if (Path(link.get('source','')).resolve() != source or
            Path(link.get('sdb','')).resolve() != previous):
        raise ValueError('El vínculo no pertenece a la asociación original. Reasociación cancelada.')
    structural_path = pf.structure_path(new_sdb)
    old_structural_path = pf.structure_path(previous)
    if from_old_directory and not structural_path.exists() and old_structural_path.exists():
        structural_path = old_structural_path
    structural = None
    if structural_path.exists():
        structural = json.loads(structural_path.read_text(encoding='utf-8'))
        if Path(structural.get('sdb','')).resolve() != previous:
            raise ValueError('El inventario estructural corresponde a otro modelo.')
    link['sdb'] = str(new_sdb)
    # Do not update original sidecar in place without first retaining bytes.
    link_backup = link_path.with_name(link_path.name + '.antes_de_reasociar')
    if link_backup.exists():
        raise FileExistsError('Ya existe respaldo de reasociación: ' + str(link_backup))
    shutil.copy2(link_path, link_backup)
    if structural is not None:
        struct_backup = structural_path.with_name(structural_path.name + '.antes_de_reasociar')
        if struct_backup.exists():
            raise FileExistsError('Ya existe respaldo estructural de reasociación.')
        shutil.copy2(structural_path, struct_backup)
    # Publish the link at the new SDB location; keep the old sidecar untouched.
    _atomic_json(pf.geometry_path(new_sdb), link)
    if structural is not None:
        structural['sdb'] = str(new_sdb)
        structural['geometry_link'] = str(pf.geometry_path(new_sdb))
        _atomic_json(pf.structure_path(new_sdb), structural)
    _replace_association_after_verified_move(source, previous, new_sdb)
