"""Sesiones de lectura COM de SOLIDWORKS sin abrir ventanas intencionalmente.

El dueño de la instancia temporal es el único autorizado a cerrarla.
Todos los accesos deben ejecutarse desde el mismo hilo COM STA.
"""
from contextlib import contextmanager
from pathlib import Path
import sys


@contextmanager
def read_model(path: Path, log):
    if sys.platform != 'win32':
        raise RuntimeError('La lectura de SLDPRT requiere Windows y SOLIDWORKS instalado.')
    import pythoncom
    import win32com.client

    path = Path(path).resolve()
    owned = False
    sw = None
    try:
        try:
            sw = win32com.client.GetActiveObject('SldWorks.Application')
            log('Reutilizando la API de SOLIDWORKS ya abierto.')
        except Exception:
            # DispatchEx avoids attaching to an unrelated process through Dispatch.
            sw = win32com.client.DispatchEx('SldWorks.Application')
            owned = True
            try:
                sw.Visible = False
            except Exception:
                log('AVISO: no se pudo garantizar la invisibilidad de SOLIDWORKS.')
            log('Instancia privada de SOLIDWORKS para lectura silenciosa.')

        model = sw.GetOpenDocumentByName(str(path))
        if model is None:
            from sw_sap_link.SW.conversor_croquis3d_sap2000 import sw_value
            try:
                active = sw_value(sw, 'ActiveDoc')
                if active is not None and Path(sw_value(active, 'GetPathName')).resolve() == path:
                    model = active
            except Exception:
                pass
        if model is None:
            err = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            warn = win32com.client.VARIANT(pythoncom.VT_BYREF | pythoncom.VT_I4, 0)
            result = sw.OpenDoc6(str(path), 1, 1, '', err, warn)
            model = result[0] if isinstance(result, (list, tuple)) else result
            if int(err.value) or int(warn.value):
                log(f'OpenDoc6: errores={err.value}, advertencias={warn.value}.')
        if model is None:
            raise RuntimeError(f'SOLIDWORKS no pudo leer la pieza: {path}')
        yield model
    finally:
        if owned and sw is not None:
            try:
                sw.ExitApp()
            except Exception as exc:
                log(f'AVISO: no se pudo cerrar SOLIDWORKS temporal: {exc}')
