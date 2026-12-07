# Fase 25 — UX y separación de estados

## Objetivo

Evitar mensajes contradictorios, texto excesivo y cambios impredecibles de
etiquetas, sin modificar el motor COM ni relajar ninguna comprobación de
creación, recreación, vinculación, verificación y sincronización.

## Fuentes de verdad

- `gui/status.py`: estado conservador de archivos, vínculos, comparación e
  inventario estructural. La existencia de un SDB **no prueba** que esté
  sincronizado. Las fechas solo invalidan una comparación; no la certifican.
- `gui/ui_state.py`: única proyección de ese estado en título, insignia, texto
  breve y prioridad visual; es una función pura que no realiza llamadas COM.
- `gui/app.py`: sigue controlando la ejecución de trabajos y las decisiones
  críticas. Los mensajes operativos se muestran abajo y no sustituyen el
  estado del modelo en la tarjeta superior derecha.

## Nueva experiencia

- Tarjeta superior derecha de 350 × 108 px: indica únicamente el estado
  **persistente del modelo** (`Sin CAD`, `SDB pendiente`, `Vínculo pendiente`,
  `Por verificar`, `Cambios pendientes`, `Geometría verificada`,
  `Desactualizado`, `Conflicto geométrico`). No cambia de tamaño al actualizar.
- Franja inferior: operación en curso, tiempo, resultado o error. Una lectura
  de propiedades puede terminar mientras la geometría sigue por verificar;
  ambas informaciones aparecen en su lugar.
- Barra indeterminada para operaciones sin porcentaje medible y determinada
  para eventos que informan `done/total`.
- Botones principales con nombres estables y disponibles según los controles
  existentes. El texto de **Crear SDB inicial** solo pasa a **Recrear SDB** al
  autorizar explícitamente la operación destructiva con el checkbox. Su estilo
  se distingue visualmente mientras está autorizada.
- Línea breve debajo de los botones: siguiente paso o, al pasar el puntero o
  enfocar por teclado, el motivo por el cual una acción está deshabilitada.
- La verificación no cambia la preferencia **Solo cambios** del usuario.
- Resumen geométrico compacto; advertencias detalladas siguen disponibles en
  **Herramientas → Registro**.
- Temporizadores de Tkinter se cancelan al cerrar la ventana, también cuando
  se destruye desde un test o un controlador externo.

## Seguridad

- La vista UX **no concede permisos** ni salta las validaciones de los handlers.
- No se ha alterado el arranque ni cierre de SolidWorks/SAP2000, sus APIs COM,
  ni la publicación/respaldos de SDB.
- La lectura del inventario estructural sigue siendo parcial. Nunca debe
  interpretarse «Geometría verificada» como garantía de que se preservaron
  todas las asignaciones estructurales.

## Comprobación

Ejecutar `py run_tests.py` en Windows. Las pruebas del nuevo módulo incluyen
prioridad de estados, independencia del progreso, refrescos periódicos,
explicaciones contextuales, navegación visual y preferencia de filtrado.

La integración real con las versiones instaladas de SolidWorks y SAP2000,
además del escalado DPI nativo de Windows, requiere validación en el equipo
objetivo antes de emplearlo en proyectos estructurales de producción.
