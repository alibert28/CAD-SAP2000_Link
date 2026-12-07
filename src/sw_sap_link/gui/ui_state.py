"""Proyección UX de solo lectura sobre el estado de archivos/COM.

El estado persistente del modelo nunca representa operaciones en curso ni la
última llamada COM. El progreso y los errores de ejecución tienen otro canal.
No realiza llamadas COM ni modifica archivos.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelView:
    code: str
    title: str
    badge: str
    detail: str
    tone: str


@dataclass(frozen=True)
class ActionGuidance:
    instruction: str
    reasons: dict[str, str]


def describe_model(dashboard, *, source_changed=False, sdb_changed=False) -> ModelView:
    """Una única prioridad para todas las notificaciones persistentes del modelo."""
    source, sdb, link = dashboard.source, dashboard.sdb, dashboard.link
    if source.kind == 'error':
        return ModelView('source_error', 'CAD no disponible', 'Revisar',
                         'Comprueba la ruta del archivo de SolidWorks.', 'blocked')
    if source.title.endswith('por seleccionar'):
        return ModelView('no_cad', 'Sin CAD', 'Inicio',
                         'Selecciona un archivo .SLDPRT.', 'neutral')
    if sdb.kind == 'missing' or sdb.title.endswith('por seleccionar'):
        return ModelView('no_sdb', 'SDB pendiente', 'Nuevo',
                         'Define la ruta y crea el modelo SDB.', 'pending')
    if link.kind == 'error':
        return ModelView('link_error', 'Vínculo inválido', 'Bloqueado',
                         'Revisa la asociación y el archivo de vínculo.', 'blocked')
    if link.kind == 'missing':
        return ModelView('no_link', 'Vínculo pendiente', 'Pendiente',
                         'Crea el vínculo CAD–SDB antes de verificar.', 'pending')
    if dashboard.action == 'Revisar vínculo CAD–SDB':
        return ModelView('model_error', 'Revisión necesaria', 'Bloqueado',
                         'Revisa la asociación o el inventario estructural.', 'blocked')
    if source_changed or sdb_changed or dashboard.source_link.kind == 'stale' and dashboard.action == 'Comparar SOLIDWORKS con SAP2000':
        return ModelView('outdated', 'Desactualizado', 'Verificar',
                         'Se modificaron archivos: verifica nuevamente.', 'outdated')
    if dashboard.action == 'Resolver conflicto y comparar':
        return ModelView('conflict', 'Conflicto geométrico', 'Bloqueado',
                         'Resuelve los conflictos antes de sincronizar.', 'blocked')
    if dashboard.action == 'Actualizar modelo SAP2000':
        return ModelView('changes', 'Cambios pendientes', 'Revisado',
                         'Revisa los cambios y sincroniza si corresponde.', 'pending')
    if dashboard.action in ('Archivos comprobados', 'Actualizar inventario estructural'):
        return ModelView('verified', 'Geometría verificada', 'Verificado',
                         'Sin diferencias geométricas pendientes.', 'current')
    return ModelView('unverified', 'Por verificar', 'Pendiente',
                     'Ejecuta Verificar antes de sincronizar.', 'neutral')


def guide_actions(*, busy, source_ok, sdb_ok, linked, can_verify, can_sync,
                  can_create, can_link, recreate_possible, recreate_checked,
                  model_code='unverified', has_sdb_target=True) -> ActionGuidance:
    """Mensajes cortos que explican exactamente por qué falta habilitar una acción.

    Las decisiones de seguridad se calculan en el motor/UI existente. Esta
    función no concede permisos: únicamente explica los resultados de esas
    comprobaciones, sin sustituir las comprobaciones de los handlers.
    """
    if busy:
        return ActionGuidance('Operación en curso. Las acciones estarán disponibles al finalizar.', {
            key: 'Espera a que finalice la operación.'
            for key in ('verify', 'sync', 'create', 'link')
        })
    reasons = {
        'verify': ('Selecciona un CAD válido.' if not source_ok else
                   'Crea el SDB.' if not sdb_ok else
                   'Crea el vínculo CAD–SDB.' if not linked else
                   'Verificar está disponible.'),
        'sync': ('Primero selecciona el CAD y el SDB.' if not (source_ok and sdb_ok) else
                 'Primero crea el vínculo CAD–SDB.' if not linked else
                 'Resuelve los conflictos geométricos antes de sincronizar.' if model_code == 'conflict' else
                 'No hay diferencias geométricas pendientes.' if model_code == 'verified' else
                 'Verifica el modelo y revisa las diferencias antes de sincronizar.' if not can_sync else
                 'Sincronizar está disponible.'),
        'create': ('Selecciona un CAD válido.' if not source_ok else
                   'La recreación está bloqueada por la asociación o el vínculo.' if sdb_ok and not recreate_possible else
                   'Marca «Permitir recrear» para habilitar la recreación.' if sdb_ok and not recreate_checked else
                   'Recrear SDB: operación destructiva; confirma el respaldo.' if sdb_ok else
                   'Elige la ruta del SDB.' if not has_sdb_target else
                   'Crear SDB está disponible.' if can_create else
                   'Selecciona una ruta libre para crear el SDB.'),
        'link': ('Selecciona un CAD y un SDB existentes.' if not (source_ok and sdb_ok) else
                 'El vínculo CAD–SDB ya existe.' if linked else
                 'Crear vínculo está disponible.' if can_link else
                 'Revisa la asociación de los archivos.'),
    }
    if not source_ok:
        instruction = 'Selecciona un archivo CAD.'
    elif not sdb_ok:
        instruction = ('Siguiente paso: Crear SDB inicial.' if can_create else
                       'Selecciona una ruta libre para el SDB.')
    elif not linked:
        instruction = 'Siguiente paso: Crear vínculo.'
    elif recreate_possible and recreate_checked:
        instruction = 'Recreación habilitada: revisa el respaldo antes de continuar.'
    elif model_code == 'conflict':
        instruction = 'Hay conflictos geométricos. Revisa la tabla.'
    elif model_code == 'model_error' or model_code == 'link_error':
        instruction = 'Revisa el vínculo o el inventario del modelo.'
    elif model_code == 'verified':
        instruction = 'Geometría verificada. Sin diferencias pendientes.'
    elif can_sync:
        instruction = 'Diferencias verificadas. Puedes sincronizar.'
    elif can_verify:
        instruction = 'Siguiente paso: Verificar geometría.'
    else:
        instruction = 'Revisa los archivos seleccionados.'
    return ActionGuidance(instruction, reasons)
