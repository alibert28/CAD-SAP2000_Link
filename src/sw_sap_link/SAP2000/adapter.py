"""SW–SAP Link V10: sincronización fiel y protección reforzada de archivos/nudos.

API SAP2000: conserva los objetos Frame existentes, mueve puntos, añade
Frames según extremos explícitos, elimina únicamente Frames confirmados.
No conecta cruces interiores, no divide, no infiere perfiles ni cargas.
"""
from __future__ import annotations

from sw_sap_link.diagnostics import profiled, measured

import json
from hashlib import sha256
from pathlib import Path

import sw_sap_link.sync.identity as ids
import sw_sap_link.sync.sincronizacion as s
import sw_sap_link.sync.geometry_plan as geo
import sw_sap_link.SAP2000.sap_vivo as live
import sw_sap_link.SAP2000.read_helpers as v7
import sw_sap_link.sync.integrity as protect
import sw_sap_link.SAP2000.grid as grid
from sw_sap_link.SAP2000.sections import require_no_section
from sw_sap_link.SAP2000 import frame_visual as fv
from sw_sap_link.SAP2000 import safe_publish

SyncBlocked = live.SyncBlocked
connect_sap = live.connect_sap
connection_info = live.connection_info
link_open = live.link_open
highlight_frame = v7.highlight_frame


def highlight_frames(sdb: Path, names, log, pid=None, progress=None):
    """Seleccionar múltiples Frames existentes sin editar el SDB."""
    names=list(dict.fromkeys(str(n) for n in names if n and n!='(nuevo)'))
    if not names:
        raise SyncBlocked('Selecciona al menos un Frame existente.')
    sap=live.connect_sap(pid)
    model=sap.SapModel
    live.verify_active(model,sdb)
    frames,_=s.frame_geometry(model)
    absent=[n for n in names if n not in frames]
    if absent:
        raise SyncBlocked('Frames que ya no existen: '+', '.join(absent[:10]))
    # Limpiar selección actual; no elimina nada de la estructura.
    s.sap_call(model.SelectObj.ClearSelection(),'SelectObj.ClearSelection')
    for idx,name in enumerate(names,1):
        s.sap_call(model.FrameObj.SetSelected(name, True, 0),f'FrameObj.SetSelected({name})')
        if progress: progress('Seleccionando Frames en SAP2000',idx,len(names))
    try:model.View.RefreshView(0, False)
    except Exception as exc: log('AVISO: No se pudo redibujar selección: '+str(exc))
    log(f'{len(names)} Frames seleccionados en SAP2000 (solo selección visual).')
    return {'selected':len(names),'names':names}

EPS = 1e-9


def _snap_digest(a):
    obj = {name: a[name] for name in ('sections','releases','restraints')}
    return sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,default=list).encode('utf-8')).hexdigest()


def _plan_and_snap(tagged, manifest, model, tol, remaps=None):
    frames, points = s.frame_geometry(model)
    a = live.simple_sap_assignments(model, frames, points)
    p = geo.plan(tagged,manifest,frames,points,tol,remaps,sections=a['sections'])
    # La eliminación de un Frame puede dejar un punto aislado con cargas/apoyos.
    # No se eliminarán automáticamente nudos especiales; bloquear apoyos huérfanos.
    # Los nudos aislados se preservarán como puntos especiales en APPLY,
    # únicamente si la API soporta SetSpecialPoint y la verificación posterior.
    return frames, points, a, p


@measured("comparison")
def _compare_in_session(source:Path, sdb:Path, axes, omit:bool, tol_mm:float, core, log,
                 remaps=None, pid=None, progress=None):
    """Solo lectura. Nunca guarda ni modifica un SDB."""
    if progress: progress('Verificando vínculo y leyendo SOLIDWORKS…')
    tagged,manifest,raw = v7.load_for_compare(source,sdb,axes,omit,tol_mm,core,log,progress=progress)
    if progress: progress('Conectando al modelo activo de SAP2000…')
    sap=live.connect_sap(pid)
    model=sap.SapModel
    with live.metric_units(model):
        live.verify_active(model,sdb)
        frames,points=s.frame_geometry(model,progress=progress)
        assignments=live.simple_sap_assignments(model,frames,points,progress=progress)
        blocked=None
        try:
            p=geo.plan(tagged,manifest,frames,points,tol_mm/1000.,remaps,sections=assignments['sections'])
            if p.orphan_points:
                p.warnings.append('Los nudos que pierdan su última barra se conservarán como puntos especiales; verifica sus apoyos y cargas.')
        except Exception as exc:
            blocked=str(exc)
            p=None
    changes=[]; moves=0; added=[]; removed=[]; warnings=list(assignments['warnings']); delta=ids.difference(tagged,manifest)
    if p:
        moves=sum(s.dist(points[n],xyz)>EPS for n,xyz in p.targets.items())
        added=p.added; removed=p.removed
        for key,link in sorted(p.kept.items(),key=lambda x:x[1]['frame']):
            ni,nj=link['i'],link['j']
            before=s.dist(points[ni],points[nj]); after=s.dist(p.targets[ni],p.targets[nj])
            displacement=max(s.dist(points[ni],p.targets[ni]),s.dist(points[nj],p.targets[nj]))
            renamed=key in p.remaps.values()
            if displacement > EPS or renamed:
                changes.append({'frame':link['frame'], 'section':assignments['sections'].get(link['frame'],'No leído'),
                                'kind':('ID restaurado' if renamed and displacement<=EPS else
                                        ('Longitud' if abs(after-before)>EPS else 'Posición')),
                                'before_m':before,'after_m':after})
        warnings+=p.warnings
        if len(p.added):
            warnings.append('Se permiten líneas aisladas y cruces interiores; solo se conectan extremos coincidentes.')
    for item in delta['missing']:
        item['section']=assignments['sections'].get(item['frame'],'No leído')

    # Inventario de SOLO LECTURA del SAP2000 ACTIVO, incluso si no hay
    # cambios pendientes. No extrapolar las longitudes del croquis: mostrar
    # las longitudes realmente leídas de SAP2000 para que la GUI pueda
    # actualizarse después de aplicar una revisión.
    by_frame = {entry['frame']: key for key, entry in manifest['segments'].items()}
    restored = dict(remaps or {})
    inventory = []
    visual_warnings = []
    for idx, (frame, (i, j)) in enumerate(sorted(frames.items(), key=lambda item: fv.frame_sort_key(item[0])),1):
        old_key = by_frame.get(frame)
        new_key = restored.get(old_key, old_key) if old_key else None
        visual = fv.read_frame_visual(model, frame)
        visual_warnings.extend(visual['errors'])
        if progress: progress('Preparando inventario completo',idx,len(frames))
        inventory.append({
            'frame': frame,
            'sw': ids.short_id(new_key) if new_key else '(sin vínculo)',
            'length_m': s.dist(points[i], points[j]),
            'section': assignments['sections'].get(frame, 'No leído'),
            'local_axes_detail': visual['local_axes_detail'],
            'insertion_point': visual['insertion_point'],
        })
    preview={
        'version':10,
        'source':str(source.resolve()), 'sdb':str(sdb.resolve()),
        'manifest_sha256':sha256(raw).hexdigest(),
        'source_file_sha256':protect.sha_file(source),
        'options_sha256':protect.options_digest(axes, omit, tol_mm),
        'sw_geometry':live.tagged_hash(tagged),
        'sap_geometry':live.fingerprint(frames,points),
        'sap_assignments':_snap_digest(assignments),
        'frame_sections':assignments['sections'],
        'changes':changes,'moves':moves,'new_bars':added,'removed_bars':removed,
        'inventory':inventory,
        'visual_warnings': visual_warnings,
        'nodes':len(points),'frames':len(frames), 'delta':delta, 'remaps': dict(remaps or {}),
        'pending_old':len(removed), 'pending_new':len(added),
        'blocked_reason':blocked, 'warnings':list(dict.fromkeys(warnings)),
        'can_apply':not blocked and bool(moves or added or removed or (p and p.remaps)),
        'orphan_points':p.orphan_points if p else [],
    }
    log(f"V10 comparación: {moves} nudos por mover, {len(added)} altas, "
        f"{len(removed)} bajas, {len(changes)} barras antiguas afectadas. "
        + ('BLOQUEADO: '+blocked if blocked else 'Sin editar SAP2000.'))
    return preview


@measured("apply_and_publish")
def _apply_in_session(preview, source:Path, sdb:Path, axes, omit:bool, tol_mm:float, core, log,
               confirm_deletions=False,pid=None,progress=None,adjust_grid=False):
    """La GUI pide aprobación antes. Revalida todo contra vista previa y SDB actual.

    En cualquier error después del primer guardado, reabre el respaldo. El SDB
    original solo se sustituye tras verificar y respaldar una revisión.
    """
    if not preview.get('can_apply') or preview.get('blocked_reason'):
        raise SyncBlocked('No existe una comparación válida para sincronizar.')
    if progress: progress('Validando archivos y configuración…')
    protect.check_preflight(preview, source, axes, omit, tol_mm)
    if preview['source']!=str(source.resolve()) or preview['sdb']!=str(sdb.resolve()):
        raise SyncBlocked('Las rutas cambiaron; compara nuevamente.')
    tagged,manifest,raw=v7.load_for_compare(source,sdb,axes,omit,tol_mm,core,log,progress=progress)
    if sha256(raw).hexdigest()!=preview['manifest_sha256']:
        raise SyncBlocked('Se modificó el archivo de vínculo; compara nuevamente.')
    if live.tagged_hash(tagged)!=preview['sw_geometry']:
        raise SyncBlocked('Se modificó el croquis; compara nuevamente.')
    if progress: progress('Verificando SAP2000 y asignaciones actuales…')
    sap=live.connect_sap(pid); model=sap.SapModel
    backup=None; revision=None; archive=None; published=False
    try:
        with live.metric_units(model):
            live.verify_active(model,sdb)
            live.ensure_unlocked(model)
            frames,points,assign,p=_plan_and_snap(tagged,manifest,model,tol_mm/1000.,preview['remaps'])
            if progress: progress('Comprobando integridad de la revisión…')
            if live.fingerprint(frames,points)!=preview['sap_geometry']:
                raise SyncBlocked('La geometría SAP2000 cambió desde la comparación.')
            if _snap_digest(assign)!=preview['sap_assignments']:
                raise SyncBlocked('Las asignaciones SAP2000 cambiaron desde la comparación.')
            if {b['key'] for b in p.added}!={b['key'] for b in preview['new_bars']} or \
               {b['key'] for b in p.removed}!={b['key'] for b in preview['removed_bars']}:
                raise SyncBlocked('El listado de altas y bajas cambió. Compara nuevamente.')
            if p.removed and not confirm_deletions:
                raise SyncBlocked('Las bajas de Frames requieren confirmación explícita.')
            moves=[(n,xyz) for n,xyz in p.targets.items() if s.dist(points[n],xyz)>EPS]
            # Bloqueo preventivo frente a fusiones no deseadas.
            from sw_sap_link.sync.spatial import first_prior_collision
            if first_prior_collision(points, moves, tol_mm / 1000.) is not None:
                raise SyncBlocked('Un nudo antiguo coincidiría temporalmente con otro durante el movimiento. '
                                  'Requiere edición manual, no se hará una fusión automática.')
            if progress: progress('Preparando copia de seguridad…')
            backup=live.fresh_file(sdb,'SWBACKUP')
            revision=live.fresh_file(sdb,'SW')
            log('Guardando copia de seguridad de la sesión SAP activa: '+backup.name)
            s.sap_call(model.File.Save(str(backup)),'File.Save(respaldo V10)')
            if not backup.is_file():
                raise SyncBlocked('SAP2000 no creó el archivo de respaldo. Se detuvo sin modificar geometría.')
            s.sap_call(model.File.Save(str(revision)),'File.Save(revisión V10)')
            if not revision.is_file():
                raise SyncBlocked('SAP2000 no creó la revisión de trabajo. Se detuvo sin editar geometría.')
            if live.active_path(model) != revision.resolve():
                raise SyncBlocked('SAP2000 no activó la revisión. La geometría NO será editada.')
            # Antes de borrar un Frame, proteger sus puntos terminales si
            # perderían su último elemento. No se crean conexiones nuevas.
            if p.orphan_points:
                if progress: progress('Protegiendo nudos especiales…')
                protect.protect_orphan_points(model, p.orphan_points, points, log)
            # 1. Modificar nodos de barras que deben conservar sus asignaciones.
            for idx,(n,xyz) in enumerate(moves,1):
                s.sap_call(model.EditPoint.ChangeCoordinates_1(n,*map(float,xyz),True),
                           f'EditPoint.ChangeCoordinates_1({n})')
                if progress: progress('Moviendo nudos existentes',idx,len(moves))
            # 2. Nudos explícitamente nuevos; nunca inferir nudos en cruces.
            existing_names=set(points)
            real={}
            for idx,(virt,xyz) in enumerate(p.new_points.items(),1):
                out=s.sap_call(model.PointObj.AddCartesian(*map(float,xyz),'','','Global',True,0),
                               f'PointObj.AddCartesian({virt})')
                name=str(out[0])
                if not name or name in existing_names or name in real.values():
                    raise SyncBlocked('SAP2000 no devolvió un nombre único para el nuevo nudo.')
                real[virt]=name
                if progress: progress('Creando nudos nuevos',idx,len(p.new_points))
            # 3. Incorporar segmentos 3D explícitos SIN sección de Frame.
            linked={key:dict(link) for key,link in p.kept.items()}
            created={}
            existing_frame_names=set(frames)
            for idx,b in enumerate(p.added,1):
                ni=real.get(b['i'],b['i']); nj=real.get(b['j'],b['j'])
                requested_name=fv.next_b_name(existing_frame_names | set(created.values()))
                out=s.sap_call(model.FrameObj.AddByPoint(ni,nj,'','None',requested_name),
                               f'FrameObj.AddByPoint({b["label"]})')
                name=str(out[0])
                if name != requested_name or name in frames or name in created.values():
                    raise SyncBlocked(f'SAP2000 no respetó el nombre solicitado {requested_name} '
                                      f'(devolvió {name!r}); se cancela la revisión.')
                # Verificación inmediata: SAP2000 no debe asignar perfiles implícitos.
                require_no_section(model, name)
                created[b['key']]=name
                linked[b['key']]={'frame':name,'i':ni,'j':nj}
                if progress: progress('Añadiendo barras nuevas',idx,len(p.added))
            # 4. Borrar SOLO los Frames desaparecidos autorizados. No borrar nudos.
            for idx,b in enumerate(p.removed,1):
                s.sap_call(model.FrameObj.Delete(b['frame'],0),f'FrameObj.Delete({b["frame"]})')
                if progress: progress('Eliminando barras confirmadas',idx,len(p.removed))
            if p.orphan_points:
                protect.verify_orphan_points(model, p.orphan_points, points, tol_mm/1000.)
            if progress: progress('Verificando el modelo resultante…')
            after_frames,after_points=s.frame_geometry(model,progress=progress)
            expected=set(frames)-{x['frame'] for x in p.removed}|set(created.values())
            if set(after_frames)!=expected:
                raise SyncBlocked('SAP2000 creó/eliminó barras inesperadamente. Revisión rechazada.')
            for key,link in p.kept.items():
                if tuple(after_frames.get(link['frame'],()))!=(link['i'],link['j']):
                    raise SyncBlocked('Cambió la identidad o conexión de una barra conservada.')
            for b in p.added:
                link=linked[b['key']]
                if tuple(after_frames.get(link['frame'],()))!=(link['i'],link['j']):
                    raise SyncBlocked('La nueva barra tiene extremos distintos de los previstos.')
            tagged_by_key = {seg.key: seg for seg in tagged}
            for idx,(key,link) in enumerate(linked.items(),1):
                seg=tagged_by_key.get(key)
                if seg is None: raise SyncBlocked('Falta un segmento en la revisión.')
                for node,xyz in ((link['i'],seg.a),(link['j'],seg.b)):
                    if node not in after_points or s.dist(after_points[node],xyz)>max(tol_mm/1000.,2e-6):
                        raise SyncBlocked(f'El extremo {node} no coincide con SOLIDWORKS.')
                if progress: progress('Verificando extremos de barras',idx,len(linked))
            after_assign=live.simple_sap_assignments(model,after_frames,after_points,progress=progress)
            for new_frame in created.values():
                require_no_section(model, new_frame)
            retained_points={v for frame in after_frames.values() for v in frame if v in points}
            protect.verify_retained_assignments(assign,after_assign,expected & set(frames),retained_points)
            # Verificar también los apoyos de puntos ahora aislados (no aparecen
            # en frame_geometry, que enumera solamente puntos de Frames).
            for node in p.orphan_points:
                if node in assign['restraints']:
                    try:
                        out=s.sap_call(model.PointObj.GetRestraint(node,[]),f'GetRestraint({node})')
                        if tuple(bool(v) for v in out[0]) != assign['restraints'][node]:
                            raise SyncBlocked(f'El apoyo del nudo aislado {node} cambió.')
                    except Exception as exc:
                        raise SyncBlocked(f'No se puede verificar el apoyo del nudo {node}.') from exc
            grid_status={'changed':0,'axes':[]}
            if adjust_grid:
                if progress: progress('Adaptando Grid GLOBAL a la geometría…')
                grid_status=grid.update_global_grid(model,after_points,log)
                # La opción Glue to Grid Lines en SAP2000 podría desplazar
                # puntos al editar la rejilla. Si ocurre, rollback completo.
                verified_frames,verified_points=s.frame_geometry(model)
                if live.fingerprint(verified_frames,verified_points)!=live.fingerprint(after_frames,after_points):
                    raise SyncBlocked('Ajustar Grid modificó inesperadamente la geometría. '
                                      'Se recuperará el respaldo. Desactiva Glue to Grid Lines.')
                verified_assign=live.simple_sap_assignments(model,verified_frames,verified_points)
                for new_frame in created.values():
                    require_no_section(model, new_frame)
                protect.verify_retained_assignments(after_assign,verified_assign,expected,retained_points)
            updated=geo.make_manifest(source,revision,axes,omit,tol_mm/1000.,tagged,linked)
            if progress: progress('Guardando revisión final y vinculación…')
            s.sap_call(model.File.Save(str(revision)),'File.Save(revisión final V10)')
            # La revisión conserva el contenido estructural completo del SDB
            # base. Solo se publica después de verificar las asignaciones
            # accesibles y conservar un respaldo real del archivo original.
            archive=safe_publish.prepare_backup(sdb)
            if progress: progress('Publicando sobre el mismo SDB con respaldo…')
            s.sap_call(model.File.OpenFile(str(backup)),'File.OpenFile(liberar revisión)')
            live.verify_active(model,backup)
            def _reopen_original(path):
                s.sap_call(model.File.OpenFile(str(path)),'File.OpenFile(SDB publicado)')
                live.verify_active(model,path)
            def _verify_published():
                published_frames,published_points=s.frame_geometry(model)
                if live.fingerprint(published_frames,published_points)!=live.fingerprint(after_frames,after_points):
                    raise SyncBlocked('El SDB publicado no conserva la geometría verificada.')
                published_assign=live.simple_sap_assignments(model,published_frames,published_points)
                protect.verify_retained_assignments(after_assign,published_assign,expected,retained_points)
                for frame in created.values():
                    require_no_section(model,frame)
            safe_publish.publish(sdb,revision,archive,manifest=updated,
                                 reopen=_reopen_original,verify=_verify_published)
            published=True
            # El redibujado solo aporta valor a una sesión visible del usuario.
            # La sesión privada (ContextVar) no necesita renderizar la vista.
            if live._own_session.get() is None:
                try:
                    refreshed=model.View.RefreshView(0,False)
                    if isinstance(refreshed, int) and refreshed!=0:
                        log(f'AVISO: SAP2000 respondió {refreshed} al refrescar la vista.')
                    else:
                        log('Vista gráfica de SAP2000 redibujada (los ejes Grid son independientes).')
                except Exception as exc:
                    log('AVISO: no fue posible redibujar la vista SAP2000: '+str(exc))
            audit=archive / 'sync.audit.json'
            try:
                protect.write_audit(audit, original=sdb,revision=sdb,backup=archive,preview=preview,
                                    summary={'kept':len(p.kept),'added':len(created),
                                             'removed':len(p.removed),'moved_nodes':len(moves),
                                             'orphan_points_preserved':len(p.orphan_points),
                                             'grid_ordinates_changed':grid_status['changed']})
            except Exception as exc:
                log(f'AVISO: No se pudo guardar informe de auditoría: {exc}')
            log(f'V10: {len(p.kept)} Frames conservados, {len(created)} creados, '
                f'{len(p.removed)} eliminados, {len(moves)} nudos actualizados.')
            return {'status':'ok','path':str(sdb),'backup':str(archive),
                    'added':len(created),'removed':len(p.removed),'moves':len(moves),
                    'relinks':len(p.remaps),'orphans':len(p.orphan_points),
                    'audit':str(audit) if audit.exists() else '',
                    'grid':grid_status,
                    'warnings':list(dict.fromkeys(assign['warnings']+p.warnings))}
    except Exception:
        restored=False
        if not published and backup and backup.is_file():
            try:
                s.sap_call(model.File.OpenFile(str(backup)),'File.OpenFile(restaurar V10)')
                restored=True
                log('Se abrió el respaldo en SAP2000. El SDB original permanece intacto.')
            except Exception as exc:
                log(f'ADVERTENCIA: restauración automática falló ({exc}). Abre manualmente: {backup}')
        if restored and revision and revision.exists():
            # Revisión incompleta nunca debe parecer válida. Se intenta borrar
            # solo después de haber salido de ella con OpenFile(respaldo).
            for candidate in (s.sidecar(revision),revision.with_suffix('.audit.json'),revision):
                try:
                    if candidate.exists():candidate.unlink()
                except OSError:
                    log('AVISO: archivo de revisión incompleta que debes descartar: '+str(candidate))
        raise


@profiled("sap.compare")
def compare_open(source:Path, sdb:Path, axes, omit:bool, tol_mm:float, core, log,
                 remaps=None, pid=None, progress=None):
    """Compare the chosen SDB without requiring an open user SAP session."""
    if pid is not None:
        raise SyncBlocked('El flujo por archivo no admite selección de SAP por PID.')
    # Preliminary validation before starting the expensive COM application.
    v7.validate_settings(source, sdb, axes, omit, tol_mm)
    with live.session_for_sdb(sdb, progress=progress) as mode:
        preview = _compare_in_session(source, sdb, axes, omit, tol_mm, core, log,
                                      remaps=remaps, progress=progress)
        preview['session_mode'] = mode
        return preview


@profiled("sap.apply")
def apply_open(preview, source:Path, sdb:Path, axes, omit:bool, tol_mm:float, core, log,
               confirm_deletions=False, pid=None, progress=None, adjust_grid=False):
    """Apply against a verified revision, publish under the original SDB name."""
    if pid is not None:
        raise SyncBlocked('El flujo por archivo no admite selección de SAP por PID.')
    if not preview.get('can_apply') or preview.get('blocked_reason'):
        raise SyncBlocked('No existe una comparación aprobada para aplicar.')
    # Reject stale CAD and changed options before launching SAP2000.
    protect.check_preflight(preview, source, axes, omit, tol_mm)
    if preview.get('session_mode') not in ('abierto', 'privado'):
        raise SyncBlocked('Comparación sin modo de sesión: vuelve a comparar antes de sincronizar.')
    with live.session_for_sdb(sdb, expected_mode=preview['session_mode'], progress=progress):
        return _apply_in_session(preview, source, sdb, axes, omit, tol_mm, core, log,
                                 confirm_deletions=confirm_deletions, progress=progress,
                                 adjust_grid=adjust_grid)
