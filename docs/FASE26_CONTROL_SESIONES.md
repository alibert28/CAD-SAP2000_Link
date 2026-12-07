# Fase 26 — Sesiones privadas de SAP2000 y vinculación por archivo

## Problema observado

El comando «Crear vínculo» consultaba directamente la instancia SAP2000 activa para API. Si esa instancia tenía abierto un archivo con el mismo nombre, pero en una carpeta distinta del SDB seleccionado en CAD–SAP Link, la verificación de rutas bloqueaba correctamente la vinculación. Sin embargo, el comando no utilizaba una instancia privada para leer el SDB realmente seleccionado.

Además, la creación inicial invocaba el conversor con `close_after=False`, dejando SAP2000 en segundo plano tras guardar el archivo.

## Correcciones

1. «Crear vínculo» ahora utiliza `session_for_sdb()` y trabaja con la ruta completa del SDB seleccionado. Si la instancia activa del usuario apunta a otro archivo, abre una **instancia privada y oculta** y lee el archivo seleccionado; no modifica ni cierra la instancia del usuario.
2. La creación inicial solicita explícitamente `close_after=True`. El conversor también lo utiliza como valor por defecto para nuevas invocaciones.
3. Después de guardar y ejecutar la vinculación inicial, el conversor intenta cerrar su instancia privada incluso si el callback de vinculación falla. Si SAP2000 devuelve un error al cerrarse, el error no se oculta.
4. La sesión privada utilizada para leer un SDB notifica su arranque y cierre mediante el progreso existente. Si no confirma el cierre, se informa al usuario.

## Seguridad

- No se ejecuta `taskkill`, ni se busca terminar procesos SAP2000 por nombre.
- No se cierra una sesión a la que se adjuntó el usuario.
- No se cambia la ruta de un SDB seleccionado automáticamente.
- Las rutas de archivo se comparan completas, no solo por nombre.
- El manejo del cierre no demuestra que el proceso del sistema operativo haya terminado: se valida la respuesta de `ApplicationExit(False)` de la OAPI. La terminación del proceso aún debe comprobarse en Windows.

## Proceso oculto existente de una versión anterior

El programa no puede demostrar por sí solo a qué usuario o ejecución pertenece un proceso SAP2000 que ya está en memoria. Cierra los programas y las sesiones abiertas con trabajo guardado y, si queda un proceso oculto, confirma que ninguna sesión propia del usuario lo necesita antes de finalizarlo mediante el Administrador de tareas. **No** es seguro cerrar todos los `SAP2000.exe` automáticamente.

## Pruebas

La suite incluye pruebas simuladas del cierre después de crear, después del callback de vínculo, después de errores y después de un cierre rechazado, así como la selección por ruta completa cuando dos SDB comparten nombre. Estas pruebas no sustituyen la prueba con SAP2000 real en Windows.
