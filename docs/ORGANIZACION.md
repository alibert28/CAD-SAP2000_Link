# Arquitectura actual

- `main.py`: entrada única.
- `src/sw_sap_link/gui/app.py`: interfaz y orquestación; `status.py`: estado de archivos; `avance.py`: progreso.
- `src/sw_sap_link/file_associations.py`: asociaciones CAD→SDB, localización y recuperación de baseline CAD.
- `src/sw_sap_link/project_files.py`: rutas de archivos auxiliares actuales.
- `src/sw_sap_link/SW/`: lectura y conversión SOLIDWORKS; `sketch_geometry.py`: extractor común 2D/3D en coordenadas globales del modelo.
- `src/sw_sap_link/SAP2000/adapter.py`: comparación y aplicación; `read_helpers.py` y `sap_vivo.py`: capa COM; `estructura_snapshot.py`: lectura parcial de asignaciones.
- `src/sw_sap_link/sync/geometry_plan.py`: planificación de altas, bajas y movimientos; `integrity.py`: verificaciones; `identity.py`: IDs de segmentos; `recovery.py`: reconstrucción avanzada.
- `src/sw_sap_link/config/link_options.py`: validación de ejes y tolerancias del vínculo.
- `tests/test_workflow.py`: pruebas de asociación, rutas y recuperación CAD sin SAP2000.

La nomenclatura de algunos módulos conservados se mantiene por representar conceptos técnicos, no compatibilidad con proyectos antiguos.
