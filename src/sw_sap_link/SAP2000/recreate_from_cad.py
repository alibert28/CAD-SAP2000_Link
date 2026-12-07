"""Explicit destructive rebuild from CURRENT SOLIDWORKS geometry.

This is NOT an ordinary sync. Create and link a separate SDB before safely
publishing it to the existing path, retaining the full previous SDB snapshot.
"""
from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

from sw_sap_link import project_files as pf
from sw_sap_link.SAP2000 import safe_publish
from sw_sap_link.sync.integrity import sha_file


def _file_state(path: Path):
    st=path.stat()
    return st.st_size, st.st_mtime_ns, sha_file(path)


def recreate(source, target, axes, omit, tolerance_mm, axis_mode, custom_axes,
             core, sync, log, progress=None):
    """Recreate, verify linking, back up, and replace; fail closed on conflicts.

    COM integration can fail if the newly generated model is locked in SAP2000.
    In that case original target is not overwritten and backup is retained.
    """
    source, target=Path(source).resolve(), Path(target).resolve()
    if not source.is_file() or source.suffix.lower()!='.sldprt':
        raise ValueError('Se requiere un SLDPRT guardado.')
    if not target.is_file() or target.suffix.lower()!='.sdb':
        raise ValueError('Solo puede reemplazarse un SDB existente.')
    source_state, target_state=_file_state(source), _file_state(target)
    stage=target.with_name(f'.{target.stem}.recrear-{uuid4().hex[:12]}.sdb')
    if pf.destination_occupied(stage):
        raise FileExistsError('Ya existe el SDB temporal de trabajo.')
    if progress: progress('Creando modelo temporal y vinculándolo desde SOLIDWORKS…')
    verified={}
    def link_during_creation(saved_stage):
        if progress: progress('Verificando correspondencia CAD ↔ SAP2000 temporal…')
        verified.update(sync.link_open(source,saved_stage,axes,omit,tolerance_mm,
                                       core,log,progress=progress))
    nodes, frames=core.convert(source,stage,tolerance_mm,omit,axis_mode,
                               custom_axes,log,after_save=link_during_creation,
                               close_after=True)
    if not stage.is_file() or stage.stat().st_size==0:
        raise RuntimeError('SAP2000 no generó el SDB temporal. Original intacto.')
    if _file_state(source)!=source_state:
        raise RuntimeError('El SLDPRT cambió durante la recreación. Original intacto.')
    stage_link=pf.geometry_path(stage)
    if not stage_link.is_file() or not verified.get('link'):
        raise RuntimeError('No se pudo verificar el vínculo del nuevo SDB. Original intacto.')
    manifest=json.loads(stage_link.read_text(encoding='utf-8'))
    if len(manifest.get('segments',{}))!=frames:
        raise RuntimeError('La cantidad de barras vinculadas no coincide. Original intacto.')
    if _file_state(source)!=source_state or _file_state(target)!=target_state:
        raise RuntimeError('Cambió el CAD o el SDB original durante la recreación. No se reemplazará.')
    if progress: progress('Guardando respaldo completo del SDB anterior…')
    backup=safe_publish.prepare_backup(target)
    if progress: progress('Publicando el nuevo modelo con el mismo nombre…')
    # This API checks source/link hashes against the backup and rolls back a
    # partial promotion. File-lock errors are reported without forcing a write.
    safe_publish.publish(target,stage,backup,manifest=manifest,
        reopen=lambda path: None,
        verify=lambda: _verify_published(path=target, count=frames))
    log(f'SDB recreado solo con geometría. Respaldo: {backup}')
    return {'sdb':str(target),'backup':str(backup),'frames':frames,'nodes':nodes}


def _verify_published(path: Path, count: int):
    """File-level verification only. COM validation must be done in Windows."""
    if not path.is_file() or not path.stat().st_size:
        raise RuntimeError('El SDB publicado no existe o está vacío.')
    link=pf.geometry_path(path)
    manifest=json.loads(link.read_text(encoding='utf-8'))
    if len(manifest.get('segments',{}))!=count:
        raise RuntimeError('El vínculo publicado no coincide con la cantidad de barras.')
    if Path(manifest.get('sdb','')).resolve()!=path.resolve():
        raise RuntimeError('El vínculo publicado apunta a otro SDB.')
