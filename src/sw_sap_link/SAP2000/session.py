"""Ciclo de vida de instancias PRIVADAS de SAP2000 mediante la OAPI.

No adjunta procesos del usuario, no traslada objetos COM entre hilos, y
nunca sustituye silenciosamente un arranque oculto por uno visible.
"""
from __future__ import annotations

from sw_sap_link.diagnostics import measured

import sys
from contextlib import contextmanager


class HiddenStartupUnavailable(RuntimeError):
    """La instalación no admite la firma de arranque oculto requerida."""


def _check_start_result(value):
    """El método COM de arranque devuelve un código de estado, no un objeto."""
    if isinstance(value, (tuple, list)):
        if not value or not isinstance(value[-1], int):
            raise RuntimeError(f'Respuesta inesperada al iniciar SAP2000: {value!r}')
        value = value[-1]
    if value != 0:
        raise RuntimeError(f'ApplicationStart(oculto) devolvió código {value!r}.')


@measured("sap.private_start")
def start_private(*, units=6):
    """Crea instancia propia y solicita invisibilidad; falla de forma cerrada."""
    if sys.platform != 'win32':
        raise RuntimeError('SAP2000 y su API COM requieren Windows.')
    import comtypes.client

    helper = comtypes.client.CreateObject('SAP2000v1.Helper')
    try:
        from comtypes.gen.SAP2000v1 import cHelper
        helper = helper.QueryInterface(cHelper)
    except (ImportError, AttributeError):
        pass
    sap = helper.CreateObjectProgID('CSI.SAP2000.API.SapObject')
    if sap is None:
        raise RuntimeError('La OAPI no devolvió una instancia SAP2000.')
    try:
        try:
            result = sap.ApplicationStart(units, False, '')
        except TypeError as exc:
            raise HiddenStartupUnavailable(
                'Esta versión de SAP2000 no admite el arranque oculto vía API; '
                'no se iniciará una ventana visible.') from exc
        _check_start_result(result)
    except BaseException:
        # Solo esta referencia, creada por nosotros, es elegible para cierre.
        close_private(sap)
        raise
    return sap


@measured("sap.private_close")
def close_private(sap, *, log=None):
    """Intenta cerrar exclusivamente una instancia propia; nunca enmascara un error."""
    if sap is None:
        return False
    try:
        result = sap.ApplicationExit(False)
        if isinstance(result, (tuple, list)):
            result = result[-1] if result else None
        if result not in (0, None):
            raise RuntimeError(f'ApplicationExit devolvió {result!r}')
        return True
    except Exception as exc:
        if log is not None:
            log(f'AVISO: no se pudo cerrar SAP2000 temporal: {exc}')
        return False


@contextmanager
def private_session(*, log=None):
    sap = start_private()
    try:
        yield sap
    finally:
        close_private(sap, log=log)
