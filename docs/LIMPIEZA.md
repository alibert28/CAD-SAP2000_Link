# Limpieza de distribución — Fase 10

## Retirados
- `INICIAR_DIAGNOSTICO.bat`: intentaba ejecutar `tools\DIAGNOSTICO_V10.py`, ausente del paquete.
- `INICIAR_SIN_CONSOLA.vbs`: lanzador alternativo redundante; `INICIAR.bat` utiliza `pyw.exe`.
- Cachés `__pycache__`, archivos `.pyc`, temporales, imágenes, logs y versiones anteriores (no incluidos en la distribución).

## Conservados
- `src/`: módulos actuales, incluidos auxiliares con referencias directas o indirectas a COM.
- `tests/` y `run_tests.py`: verificaciones automatizadas para futuras modificaciones.
- `docs/ORGANIZACION.md`, `README.md`: documentación técnica y de uso.
- `requirements.txt`, `main.py`, `INICIAR.bat`: arranque y dependencias.

No se cambia la lógica de sincronización ni la estructura de los archivos `.SDB`/`.SLDPRT`. Las pruebas automatizadas no sustituyen validación COM real en Windows.
