# Soporte de croquis 2D y 3D

## Contrato de extracción

- `SW/sketch_geometry.py` es el extractor común de creación inicial y lectura etiquetada para vínculo y sincronización. Acepta `ProfileFeature` y `3DProfileFeature`, y extrae únicamente `swSketchLINE` (tipo 0), respetando la opción existente de omitir líneas de construcción.
- Los puntos de croquis 2D se transforman a metros en el espacio global del modelo mediante `ISketch.ModelToSketchTransform.Inverse.ArrayData`. Para croquis 3D los puntos ya están en el espacio global. Solo después se aplica la correspondencia de ejes CAD → SAP en cada consumidor.
- Se consulta la transformación una vez por croquis 2D con líneas elegibles. Una transformación o extremo ilegible detiene la operación con diagnóstico; no se exporta geometría parcial. Un croquis reconocido sin objeto ISketch legible también detiene la operación; revisar el estado de las operaciones en SOLIDWORKS.
- La enumeración normal sigue siendo `FeatureManager.GetFeatures(False)`, que incluye suboperaciones. El recorrido alternativo visita también las suboperaciones. Se leen todos los croquis reconocidos, no solamente los visibles ni los seleccionados; la herramienta no identifica automáticamente cuáles son estructurales.
- Se mantiene el nombre histórico `conversor_croquis3d_sap2000.py` para no romper importaciones. El formato de ID sigue siendo `[nombre_de_croquis, "LINE", id_numérico]`. Se conservan los controles de identidad, topología, respaldo y publicación.
- El soporte de croquis 2D puede descubrir líneas previamente ignoradas en un vínculo existente. Revisar las altas y cualquier conflicto antes de aceptar la sincronización. No se altera el formato del vínculo ni se migran automáticamente los SDB.

## Referencias de la API

- [Transform Sketch to Model (SOLIDWORKS API)](https://help.solidworks.com/2012/english/api/sldworksapi/transform_sketch_to_model_example_vb.htm)
- [IMathTransform (disposición de la matriz)](https://help.solidworks.com/2018/english/api/sldworksapi/solidworks.interop.sldworks~solidworks.interop.sldworks.imathtransform.html)
- [Get All Elements of Sketch](https://help.solidworks.com/2022/english/api/sldworksapi/Get_All_Elements_of_Sketch_Example_VB.htm)

## Validación manual pendiente en Windows

Realizar las pruebas sobre archivos de ensayo, no sobre modelos de producción:

1. Ejecutar `INSTALAR.bat`, `py run_tests.py` e `INICIAR.bat`.
2. Crear una pieza con un croquis 2D de dos líneas conectadas (p. ej. 1 m y 2 m) en cada plano principal. Guardar y crear SDB inicial para cada caso. Verificar 3 nudos, 2 barras, longitudes y coordenadas esperadas según los ejes configurados.
3. Repetir con un plano inclinado y otro desplazado. Confirmar que el modelo no se aplana ni se traslada erróneamente.
4. Añadir un croquis 3D conectado al 2D y repetir con un SDB nuevo. Confirmar la coincidencia de los extremos compartidos y el vínculo.
5. Asignar una sección, carga y apoyo de prueba en SAP2000, guardar, editar una dimensión del croquis 2D sin recrear líneas, guardar SOLIDWORKS y usar Verificar/Sincronizar. Comprobar nombres, geometría y asignaciones resultantes manualmente.
6. Probar las dos opciones de líneas de construcción y una pieza con curvas sin líneas. Revisar diagnósticos y ausencia de escritura inesperada.
7. Comprobar una pieza 3D previamente vinculada (sin croquis 2D): la verificación sin cambios debe conservar las identidades.

Las pruebas automatizadas de `tests/test_sketch_geometry.py` simulan COM; no certifican la integración con versiones reales de SOLIDWORKS y SAP2000 ni la conservación completa de datos estructurales.
