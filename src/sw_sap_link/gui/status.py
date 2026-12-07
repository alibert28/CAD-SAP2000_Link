"""Estados CONSERVADORES de la relación de archivos SW ↔ SAP2000.

Nunca se declara 'sincronizado' por la mera presencia o fecha de un archivo.
La verificación geométrica usa una comparación COM completada en esta sesión.
Las fechas de disco sirven para INVALIDAR una verificación, no para probarla.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path

from sw_sap_link import project_files as pf


@dataclass(frozen=True)
class State:
    kind: str  # missing, unknown, current, stale, error
    title: str
    detail: str


@dataclass(frozen=True)
class Dashboard:
    source: State
    link: State
    structural: State
    sdb: State
    source_link: State
    link_sdb: State
    struct_sdb: State
    action: str
    note: str


def stamp(path: Path):
    """Sello ligero de archivo para detectar cambios de disco entre comparaciones."""
    try:
        st = Path(path).stat()
        return (st.st_mtime_ns, st.st_size)
    except (OSError, ValueError):
        return None


def _load(path):
    try:
        raw = Path(path).read_bytes()
        return json.loads(raw), sha256(raw).hexdigest()
    except (OSError, ValueError, TypeError, UnicodeDecodeError):
        return None, None


def _same_path(one, two):
    try:
        return Path(one).resolve() == Path(two).resolve()
    except (TypeError, ValueError, OSError):
        return False


def evaluate(source_path, sdb_path, verified=None, *, source_changed=False, sdb_changed=False) -> Dashboard:
    source = Path(source_path) if str(source_path).strip() else None
    sdb = Path(sdb_path) if str(sdb_path).strip() else None
    source_ok = bool(source and source.is_file())
    sdb_ok = bool(sdb and sdb.is_file())
    link_conflict = struct_conflict = None
    try:
        link_path = pf.geometry_path(sdb) if sdb else None
    except pf.SidecarConflict as exc:
        link_conflict = str(exc)
        link_path = pf.geometry_candidates(sdb)[0]
    try:
        struct_path = pf.structure_path(sdb) if sdb else None
    except pf.SidecarConflict as exc:
        struct_conflict = str(exc)
        struct_path = pf.structure_candidates(sdb)[0]
    link_exists = bool(link_conflict or (link_path and link_path.is_file()))
    struct_exists = bool(struct_conflict or (struct_path and struct_path.is_file()))
    manifest, link_hash = _load(link_path) if link_exists else (None, None)
    snapshot, _ = _load(struct_path) if struct_exists else (None, None)

    a = (State('unknown','SOLIDWORKS por seleccionar', 'Elige un archivo .SLDPRT.')
         if source is None else
         State('unknown','Archivo SOLIDWORKS seleccionado', source.name) if source_ok else
         State('error','Archivo SOLIDWORKS no disponible', str(source)))
    d = (State('unknown','SAP2000 por seleccionar','Abre o selecciona un archivo .SDB.')
         if sdb is None else
         State('unknown','Modelo SAP2000 seleccionado',sdb.name) if sdb_ok else
         State('missing','SDB pendiente de creación',str(sdb)))
    if link_conflict:
        b = State('error','Archivos de vínculo duplicados',link_conflict)
    elif not link_exists:
        b = State('missing','Vínculo no creado','El modelo aún no tiene .cadlink.json.')
    elif not isinstance(manifest, dict):
        b = State('error','Vínculo ilegible','El .cadlink.json no es válido; revisa Recuperación.')
    elif source is not None and not (_same_path(manifest.get('source'),source) and _same_path(manifest.get('sdb'),sdb)):
        b = State('error','Vínculo de otro modelo','El JSON apunta a otros archivos SW o SAP2000.')
    else:
        b = State('unknown','Vínculo geométrico disponible', link_path.name)
    if struct_conflict:
        c = State('error','Inventarios duplicados',struct_conflict)
    elif not struct_exists:
        c = State('missing','Inventario aún no creado','El .structdata.json se genera tras leer SAP2000.')
    elif not isinstance(snapshot,dict) or snapshot.get('kind') != 'sap2000-structural-snapshot':
        c = State('error','Inventario estructural ilegible','El .structdata.json no tiene un formato válido.')
    elif not _same_path(snapshot.get('sdb'),sdb):
        c = State('error','Inventario de otro SDB','El inventario se creó desde otro modelo.')
    else:
        c = State('unknown','Inventario de propiedades disponible',struct_path.name)

    is_verified = (not link_conflict and not struct_conflict and isinstance(verified,dict) and source_ok and sdb_ok and
                   stamp(source) == verified.get('source_stamp') and
                   stamp(sdb) == verified.get('sdb_stamp') and
                   link_hash is not None and link_hash == verified.get('link_sha256') and
                   _same_path(verified.get('source'),source) and
                   _same_path(verified.get('sdb'),sdb))
    if is_verified:
        a=State('current','Croquis leído en comparación','Archivo verificado en la última comparación.')
        d=State('current','SDB leído en comparación','Modelo verificado en SAP2000 durante la comparación.')
    if b.kind == 'error':
        source_link = link_sdb = State('error','Vínculo no comprobable',b.detail)
    elif b.kind == 'missing':
        source_link = link_sdb = State('missing','Falta .cadlink.json','Crea o vincula el SDB.')
    elif not (source_ok and sdb_ok):
        source_link = link_sdb = State('unknown','Sin verificar','Selecciona ambos archivos y compáralos.')
    elif source_changed:
        source_link=State('stale','SOLIDWORKS fue modificado','Pulsa Comparar para revisar los cambios del croquis.')
        link_sdb=State('unknown','Modelo aún no comprobado','La relación con el SDB debe verificarse nuevamente.')
    elif sdb_changed:
        source_link=State('unknown','Croquis aún no comprobado','Vuelve a comparar el croquis con el vínculo.')
        link_sdb=State('unknown','SDB guardado de nuevo','Verifica la correspondencia geométrica antes de aplicar cambios.')
    elif is_verified:
        pending = bool(verified.get('pending'))
        blocked = bool(verified.get('blocked'))
        source_link = (State('error','Conflicto geométrico', 'Revisa los IDs o conexiones antes de actualizar.') if blocked else
                       State('stale','Croquis con cambios pendientes','Actualiza SAP2000 para guardar un vínculo nuevo.') if pending else
                       State('current','Geometría comparada','SOLIDWORKS coincide con el vínculo guardado.'))
        link_sdb = (State('error','Conexión no verificable', 'Revisa el conflicto en la vista previa.') if blocked else
                    State('current','Vínculo y modelo verificados','Frames y nudos vinculados comprobados en SAP2000.'))
    else:
        source_link = State('unknown','Geometría por verificar','Pulsa Comparar SW con SAP2000.')
        link_sdb = State('unknown','Modelo por verificar','Pulsa Comparar SW con SAP2000.')

    if c.kind == 'missing':
        struct_sdb = State('missing','Sin inventario estructural','Lee SAP2000 para crear .structdata.json.')
    elif c.kind == 'error':
        struct_sdb = State('error','Inventario incompatible',c.detail)
    elif not isinstance(snapshot,dict) or not sdb_ok:
        struct_sdb = State('unknown','No verificado','Selecciona el modelo SAP2000.')
    elif sdb_changed:
        struct_sdb = State('stale','Modelo SAP2000 guardado de nuevo','Vuelve a leer .structdata.json desde SAP2000.')
    elif link_hash != snapshot.get('geometry_link_sha256'):
        struct_sdb = State('stale','Vínculo cambiado','Vuelve a leer las propiedades después de actualizar el vínculo.')
    else:
        created_raw = snapshot.get('created_utc')
        try:
            created = datetime.fromisoformat(created_raw).timestamp()
        except (TypeError,ValueError,OverflowError,AttributeError):
            created = None
        try:
            mtime = sdb.stat().st_mtime
        except OSError:
            mtime = None
        if created is None or mtime is None:
            struct_sdb = State('unknown','Fecha no verificable','Actualiza el inventario estructural.')
        elif mtime > created + 1.0:
            struct_sdb = State('stale','SAP2000 guardado después del inventario',
                               'Vuelve a leer perfiles, cargas y apoyos del modelo.')
        elif is_verified and verified.get('sap_geometry') == snapshot.get('geometry_fingerprint'):
            problems=snapshot.get('coverage',{}).get('errors',[])
            critical=sum(isinstance(x,dict) and x.get('critico') for x in problems)
            if critical:
                struct_sdb=State('stale','Inventario leído parcialmente',
                                 f'{critical} lecturas críticas pendientes; consulta el Registro.')
            else:
                struct_sdb=State('current','Inventario actualizado','Coincide con la última lectura de SAP2000. No es un respaldo SDB completo.')
        else:
            struct_sdb = State('unknown','Inventario guardado, no verificado',
                               'Compara el modelo activo y actualiza el inventario para comprobarlo.')
    if c.kind not in ('missing','error'):
        c = State(struct_sdb.kind,c.title,struct_sdb.detail)
    if b.kind == 'unknown' and source_link.kind in ('current','stale'):
        b = State(source_link.kind,b.title,source_link.detail)

    if source is None and sdb is None:
        action = 'Seleccionar archivo CAD'
    elif source is None or not source_ok:
        action = 'Seleccionar croquis SOLIDWORKS'
    elif sdb is None or not sdb_ok:
        action = 'Crear SDB inicial'
    elif not link_exists:
        action = 'Vincular croquis con SDB'
    elif b.kind == 'error' or c.kind == 'error':
        action = 'Revisar vínculo CAD–SDB'
    elif not is_verified or source_changed or sdb_changed:
        action = 'Comparar SOLIDWORKS con SAP2000'
    elif verified.get('blocked'):
        action = 'Resolver conflicto y comparar'
    elif verified.get('pending'):
        action = 'Actualizar modelo SAP2000'
    elif struct_sdb.kind != 'current':
        action = 'Actualizar inventario estructural'
    else:
        action = 'Archivos comprobados'

    note = ('Los indicadores verdes requieren una comparación válida en esta sesión. '
            'Los cambios sin guardar dentro de SAP2000 no pueden detectarse desde el disco.')
    return Dashboard(a,b,c,d,source_link,link_sdb,struct_sdb,action,note)
