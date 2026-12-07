"""Publish a verified SAP2000 revision under the original SDB name.

The original bytes are backed up first. No attempt is made to bypass a Windows
file lock. A failed promotion is rolled back or stopped with recovery paths.
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
import shutil
from uuid import uuid4

from sw_sap_link import project_files
from sw_sap_link.SAP2000.sap_vivo import SyncBlocked
from sw_sap_link.sync import integrity


def _files(sdb: Path):
    return {'sdb': sdb, 'link': project_files.geometry_path(sdb),
            'structure': project_files.structure_path(sdb)}


def prepare_backup(sdb: Path) -> Path:
    """Create a durable backup directory before publishing any new version."""
    sdb = Path(sdb).resolve()
    if not sdb.is_file():
        raise SyncBlocked('El SDB original no está disponible para respaldarlo.')
    root = sdb.parent / '.CAD_SAP_Link_Backups'
    root.mkdir(parents=True, exist_ok=True)
    folder = root / (datetime.now().strftime('%Y%m%d_%H%M%S_%f') + '_' + uuid4().hex[:8])
    folder.mkdir()
    try:
        hashes = {}
        for name, src in _files(sdb).items():
            if src.is_file():
                dest = folder / (name + src.suffix)
                shutil.copy2(src, dest)
                if integrity.sha_file(src) != integrity.sha_file(dest):
                    raise SyncBlocked('Falló la verificación del respaldo: ' + str(src))
                hashes[name] = {'source':str(src), 'copy':dest.name,
                                'sha256':integrity.sha_file(src)}
        metadata={'original_sdb':str(sdb), 'files':hashes, 'status':'prepared'}
        (folder/'backup.json').write_text(json.dumps(metadata,indent=2),encoding='utf-8')
        return folder
    except Exception:
        shutil.rmtree(folder,ignore_errors=True)
        raise


def _restore_files(backup_dir: Path, *, names):
    payload=json.loads((backup_dir/'backup.json').read_text(encoding='utf-8'))
    names = tuple(names)
    # Validar TODOS los archivos antes de restaurar cualquiera. Un respaldo
    # incompleto/corrupto no debe causar una restauración parcial evitable.
    for name in names:
        record = payload['files'].get(name)
        if record:
            source = backup_dir / record['copy']
            if not source.is_file() or integrity.sha_file(source) != record['sha256']:
                raise SyncBlocked('Respaldo incompleto o corrupto; ningún archivo fue restaurado: '
                                  + str(source))
    failures=[]
    for name in names:
        record=payload['files'].get(name)
        target=_files(Path(payload['original_sdb']))[name]
        if record:
            try:
                src=backup_dir/record['copy']
                if integrity.sha_file(src)!=record['sha256']:
                    raise RuntimeError('El respaldo no pasó la comprobación SHA256.')
                # Copy to a sibling and replace only after fsync of the copy.
                tmp=target.with_name('.'+target.name+'.restore-'+uuid4().hex)
                try:
                    with src.open('rb') as inp, tmp.open('wb') as out:
                        shutil.copyfileobj(inp,out)
                        out.flush(); os.fsync(out.fileno())
                    os.replace(tmp,target)
                finally:
                    tmp.unlink(missing_ok=True)
            except Exception as exc:
                failures.append(f'{name}: {exc}')
        elif target.exists():
            try: target.unlink()
            except OSError as exc: failures.append(f'{name}: {exc}')
    if failures:
        raise SyncBlocked('No se pudo restaurar automáticamente: '+'; '.join(failures)+
                          '\nRespaldo manual en '+str(backup_dir))


def publish(sdb: Path, revision: Path, backup_dir: Path, *, manifest: dict, reopen, verify):
    """Replace the selected SDB only after a verified backup and a saved revision.

    reopen(path) must release the revision, then load the updated original;
    verify() must validate the final model after reopening. The caller MUST
    ensure SAP2000 has released the revision before invoking this function.
    """
    sdb,revision,backup_dir=Path(sdb).resolve(),Path(revision).resolve(),Path(backup_dir).resolve()
    if sdb == revision or not revision.is_file():
        raise SyncBlocked('No existe una revisión separada para publicar.')
    payload=json.loads((backup_dir/'backup.json').read_text(encoding='utf-8'))
    if Path(payload['original_sdb']).resolve()!=sdb or 'sdb' not in payload['files']:
        raise SyncBlocked('El respaldo no corresponde al SDB seleccionado.')
    # Re-check original bytes: fail closed if any actor saved the selected SDB meanwhile.
    for name,rec in payload['files'].items():
        current=_files(sdb)[name]
        if not current.is_file() or integrity.sha_file(current)!=rec['sha256']:
            raise SyncBlocked('El archivo original o sus vínculos cambiaron durante la operación: '+str(current))
    for name,path in _files(sdb).items():
        if name not in payload['files'] and path.exists():
            raise SyncBlocked('Apareció un archivo auxiliar nuevo durante la operación: '+str(path))
    updated=dict(manifest)
    updated['sdb']=str(sdb)
    # Saving link before promotion to the backup folder, then copying atomically.
    manifest_file=backup_dir/'new.cadlink.json'
    from sw_sap_link.sync.sincronizacion import write_json_atomic
    write_json_atomic(manifest_file,updated)
    touched=[]
    try:
        # On Windows this fails if SAP2000 still locks either file: do NOT force it.
        os.replace(revision,sdb)
        touched.append('sdb')
        os.replace(manifest_file,project_files.geometry_path(sdb))
        touched.append('link')
        # Existing structural inventory is stale after changing geometry.
        struct=project_files.structure_path(sdb)
        if struct.exists():
            struct.unlink()
        touched.append('structure')
        reopen(sdb)
        verify()
        payload['status']='published'
        (backup_dir/'backup.json').write_text(json.dumps(payload,indent=2),encoding='utf-8')
        return backup_dir
    except Exception as exc:
        # Keep the verified new model available for manual recovery if a
        # post-publication COM check or Windows lock causes rollback.
        if touched and sdb.is_file():
            try:
                shutil.copy2(sdb,backup_dir/'failed_published_model.sdb')
            except OSError:
                pass
        try:
            # Ensure SAP releases current original if it had been opened.
            # Any failure to release is reported; backups are never deleted.
            if touched:
                _restore_files(backup_dir,names=('sdb','link','structure'))
        except Exception as restore_exc:
            raise SyncBlocked(f'Publicación fallida: {exc}. RESTAURACIÓN MANUAL NECESARIA: {restore_exc}. '
                              f'Respaldo: {backup_dir}') from exc
        raise SyncBlocked(f'No se publicó el SDB actualizado: {exc}. '
                          f'Se conserva el respaldo en {backup_dir}.') from exc


def restore_backup(sdb: Path, backup_dir: Path, *, confirm=False):
    """Restore an existing snapshot only with explicit user approval and closed SDB."""
    if not confirm:
        raise SyncBlocked('La restauración requiere confirmación explícita.')
    sdb=Path(sdb).resolve()
    backup_dir=Path(backup_dir).resolve()
    info=json.loads((backup_dir/'backup.json').read_text(encoding='utf-8'))
    if Path(info['original_sdb']).resolve()!=sdb:
        raise SyncBlocked('El respaldo no pertenece al SDB seleccionado.')
    # Preserve currently published model before undo, making undo itself reversible.
    safety=prepare_backup(sdb)
    try:
        _restore_files(backup_dir,names=('sdb','link','structure'))
    except Exception:
        # The safety copy can be used manually even if rollback fails.
        raise
    info['status']='undone'
    (backup_dir/'backup.json').write_text(json.dumps(info,indent=2),encoding='utf-8')
    safety_meta=json.loads((safety/'backup.json').read_text(encoding='utf-8'))
    safety_meta['status']='published'  # Undo itself can be undone safely.
    (safety/'backup.json').write_text(json.dumps(safety_meta,indent=2),encoding='utf-8')
    return safety
