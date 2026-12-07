"""Protección de secciones en altas de Frames de SAP2000."""
import sw_sap_link.sync.sincronizacion as s
from sw_sap_link.SAP2000.sap_vivo import SyncBlocked

def require_no_section(model, frame_name: str) -> None:
    """Bloquea la revisión si una barra nueva recibe una sección no solicitada.

    SAP2000/CSI: GetSection devuelve (PropName, SAuto, return_code).
    Al fallar la lectura o discrepar, se activa la recuperación del respaldo.
    Nunca cambia secciones de barras que ya existían.
    """
    try:
        result = s.sap_call(model.FrameObj.GetSection(frame_name, '', ''),
                            f'FrameObj.GetSection({frame_name})')
    except Exception as exc:
        raise SyncBlocked(
            f'No se pudo verificar que el Frame nuevo {frame_name} tenga sección None. '
            'Se cancelará la sincronización para proteger las asignaciones.') from exc
    value = str(result[0]).strip() if result else ''
    auto = str(result[1]).strip() if len(result) > 1 else ''
    if value.casefold() != 'none' or auto.casefold() not in ('', 'none'):
        raise SyncBlocked(
            f'El Frame nuevo {frame_name} recibió una sección inesperada: '
            f'{value!r} (AutoSelect: {auto!r}); se cancelará la revisión.')



