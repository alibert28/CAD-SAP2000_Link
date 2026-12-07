# CAD-SAP2000 Link

**Sincronización geométrica entre SOLIDWORKS y SAP2000 mediante Python y automatización COM.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Windows](https://img.shields.io/badge/Platform-Windows-0078D4)
![Status](https://img.shields.io/badge/Estado-En%20desarrollo-orange)
![Version](https://img.shields.io/badge/Versi%C3%B3n-11.0--dev-blue)

## Descripción

CAD–SAP Link es una aplicación de escritorio que permite transferir la geometría de croquis 3D de SOLIDWORKS (`.SLDPRT`) a modelos de análisis estructural SAP2000 (`.SDB`) y sincronizar manualmente los cambios geométricos posteriores.

El objetivo es reducir la reconstrucción manual del modelo analítico cuando cambia la geometría CAD, mantener la correspondencia entre líneas y barras (Frames) y conservar, en la medida en que lo permiten las verificaciones implementadas, las asignaciones estructurales existentes.

La aplicación utiliza las APIs COM de SOLIDWORKS y SAP2000. No es un lector independiente de formatos CAD/SDB ni un motor de análisis estructural.

## Características principales

- **Creación inicial del modelo:** convierte líneas de croquis 3D en nodos y Frames de SAP2000, sin asignar perfiles, cargas ni apoyos de ingeniería por parte del sincronizador.
- **Vinculación persistente:** mantiene la asociación CAD → SDB y la correspondencia geométrica entre líneas CAD y barras SAP2000.
- **Verificación geométrica:** identifica altas, bajas y modificaciones antes de aplicar cambios; controla tolerancias, ambigüedades y coherencia del vínculo.
- **Sincronización incremental:** aplica cambios compatibles mediante una revisión del modelo, con comprobaciones y respaldo previo a la publicación. Las eliminaciones requieren confirmación explícita.
- **Consulta estructural:** presenta un inventario parcial de barras, nodos, perfiles, apoyos y cargas sin modificar el SDB.
- **Configuración de ejes:** permite definir la transformación CAD → SAP2000 antes de establecer el vínculo y conserva sus parámetros.
- **Recuperación y protección:** incluye restauración de respaldos del SDB, recuperación del CAD anterior y recreación excepcional del modelo con confirmación.
- **Gestión de sesiones COM:** reutiliza sesiones adecuadas o solicita instancias privadas ocultas; intenta cerrar únicamente las que crea y notifica los fallos de cierre.
- **Diagnóstico opcional:** registra tiempos por etapas de operación para estudiar el rendimiento de las APIs.

## Compatibilidad y requisitos

| Componente | Requisito |
| --- | --- |
| Sistema operativo | Windows (necesario para la integración COM) |
| Python | 3.10 o superior como base de instalación; compatibilidad por verificar en el equipo objetivo |
| Interfaz gráfica | Tkinter, incluido habitualmente en la instalación de Python para Windows |
| SOLIDWORKS | Instalado, licenciado y con API COM disponible |
| SAP2000 | Instalado, licenciado y con OAPI COM disponible |
| Dependencias Python | `pywin32>=305`, `comtypes>=1.1.14` |

**Formatos:** SOLIDWORKS `.SLDPRT` → SAP2000 `.SDB`. Autodesk Inventor (`.IPT`) está previsto, pero su lector aún no está implementado. No se admite importación DXF/IGES en el núcleo actual.

No se ha certificado una matriz de versiones de SOLIDWORKS, SAP2000 y Python. La integración real debe validarse en Windows con las versiones instaladas.

## Instalación

En una terminal CMD de Windows, una vez publicado el repositorio:

```bat
git clone https://github.com/alibert28/CAD-SAP2000_Link.git
cd CAD-SAP2000_Link
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python main.py
```

Si descargaste el proyecto como ZIP, descomprímelo y abre la terminal en la carpeta que contiene `main.py`; omite los comandos de clonación.

También puedes iniciar la aplicación con `INICIAR.bat` (utiliza `pyw.exe` para evitar una consola visible). Este lanzador requiere que las dependencias estén instaladas en el intérprete seleccionado por el launcher de Python. Si instalaste las dependencias en `.venv`, usa preferentemente `python main.py` con el entorno activado o `.venv\Scripts\pythonw.exe main.py`.

## Flujo de trabajo

1. Abre **Sincronización** y selecciona la pieza SOLIDWORKS (`.SLDPRT`) con el croquis 3D guardado. También puedes detectar el documento activo.
2. Selecciona o revisa la ruta del SDB. Si hay una asociación previa, la aplicación recupera la ruta vinculada; no reasocia silenciosamente otro modelo.
3. Antes del primer vínculo, configura ejes y tolerancia. El mapeo predeterminado es **SAP X = −CAD Z, SAP Y = −CAD X, SAP Z = CAD Y**.
4. Si el destino no existe, utiliza **Crear SDB inicial**. Si tienes un SDB existente sin vínculo, usa **Crear vínculo** para comprobar la correspondencia geométrica; no lo recrees innecesariamente.
5. Tras modificar y guardar el CAD, utiliza **Verificar** para comparar geometrías. Revisa los cambios en la tabla y ejecuta **Sincronizar** para aplicar los cambios compatibles. Las bajas de barras requieren autorización explícita mediante `ELIMINAR`.
6. En **Modelo SAP2000 → Leer modelo**, consulta el inventario parcial de barras y nodos. La lectura no altera el modelo estructural ni equivale a verificar su geometría.

El flujo normal es manual; no existe sincronización automática bidireccional en tiempo real.

### Interfaz

| Pestaña | Función |
| --- | --- |
| Sincronización | Selección de archivos, creación, vínculo, verificación y cambios geométricos. |
| Modelo SAP2000 | Lectura del inventario parcial y tablas de barras y nodos. |
| Configuración | Transformación de ejes y parámetros del vínculo. |
| Herramientas | Identificadores, recuperación y registro de operaciones. |

El estado persistente del vínculo y la geometría se muestra independientemente del progreso y los errores de la operación actual.

## Archivos auxiliares y recuperación

| Archivo o carpeta | Finalidad |
| --- | --- |
| `NOMBRE.cadsap.json` | Puntero persistente al SDB, junto al CAD. |
| `NOMBRE.cadlink.json` | Identidades geométricas y parámetros del vínculo, junto al SDB. |
| `NOMBRE.structdata.json` | Inventario estructural parcial, junto al SDB. |
| `.CAD_SAP_Link_Backups/` | Respaldos del SDB y sus auxiliares en la carpeta del modelo. |
| `%APPDATA%/CAD_SAP_Link/baselines/` | Copia del CAD de la última sincronización aceptada. |
| `%APPDATA%/SW_SAP_Link/` | Configuración local e historial de perfiles. |

Estos archivos se generan durante el trabajo y no forman parte del código fuente. El `.gitignore` excluye modelos de trabajo, auxiliares, respaldos, diagnósticos, cachés y credenciales. Guarda respaldos de tus modelos fuera del repositorio: Git no sustituye el mecanismo de recuperación.

## Estructura del proyecto

```text
CAD-SAP2000_Link/
├── main.py                    # Punto de entrada
├── INICIAR.bat                # Lanzador de Windows
├── requirements.txt           # Dependencias Python
├── run_tests.py               # Ejecutor de pruebas unittest
├── src/
│   └── sw_sap_link/
│       ├── SW/                # API y conversión SOLIDWORKS
│       ├── SAP2000/           # OAPI, lectura y publicación del SDB
│       ├── sync/              # Identidad, geometría, integridad y recuperación
│       ├── gui/               # Interfaz Tkinter, estados y progreso
│       ├── config/            # Opciones del vínculo
│       ├── file_associations.py
│       ├── project_files.py
│       └── diagnostics.py
├── tests/                     # Pruebas automatizadas
├── tools/                     # Resumen de diagnósticos
├── docs/                      # Documentación técnica
├── .gitignore
└── README.md
```

## Pruebas y diagnóstico

Desde la raíz del proyecto, con el entorno Python preparado:

```bat
python run_tests.py
```

La suite incluye pruebas unitarias, de interfaz y simulaciones de operaciones COM, asociaciones de archivos, cambios geométricos, respaldos, estados y gestión de sesiones. Las pruebas de interfaz requieren un entorno gráfico adecuado.

Para habilitar informes de rendimiento opcionales en CMD:

```bat
set "CAD_SAP_PROFILE_DIR=%USERPROFILE%\Documents\CADSAP-Diagnosticos"
python main.py
```

Para resumir los informes generados:

```bat
python tools\resumen_diagnosticos.py "%CAD_SAP_PROFILE_DIR%"
```

## Limitaciones y seguridad

> [!IMPORTANT]
> **Software en desarrollo (`11.0-dev`).** La automatización COM con aplicaciones reales en Windows y la conservación completa de asignaciones estructurales aún requieren validación. No utilizar en modelos críticos o de producción sin pruebas sobre copias, respaldos independientes y revisión de ingeniería.

- La verificación geométrica no garantiza la conservación de todas las cargas, perfiles, apoyos, liberaciones, casos de análisis ni demás datos estructurales.
- El inventario es parcial: un dato no leído no significa que la asignación no exista.
- Guarda los cambios de SOLIDWORKS y SAP2000 antes de trabajar. Para recrear un SDB, el archivo de destino debe estar cerrado.
- **Recrear SDB** es una operación destructiva distinta de sincronizar. Requiere habilitación expresa y escribir `RECREAR SDB`; el nuevo modelo pierde las asignaciones de ingeniería anteriores. Utiliza la sincronización ordinaria si deseas conservarlas.
- La ejecución oculta y la terminación efectiva de procesos privados dependen de la API instalada; no se deben cerrar indiscriminadamente procesos de SAP2000 del usuario.

## Documentación técnica

- [Arquitectura actual](docs/ORGANIZACION.md)
- [Limpieza de distribución](docs/LIMPIEZA.md)
- [Fase 25 — UX y separación de estados](docs/FASE25_UX_ESTADOS.md)
- [Fase 26 — Control de sesiones privadas SAP2000](docs/FASE26_CONTROL_SESIONES.md)

## Licencia

El proyecto no incluye actualmente un archivo `LICENSE`. No se ha declarado una licencia de distribución o reutilización. SOLIDWORKS y SAP2000 son aplicaciones de terceros y requieren sus respectivas licencias; no se distribuyen con este proyecto.
