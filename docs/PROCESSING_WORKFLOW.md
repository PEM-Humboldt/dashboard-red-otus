# Flujo de procesamiento de datos

## 1. Objetivo

El pipeline transforma exportaciones de Wildlife Insights en una publicación validada y optimizada para el Dashboard Red OTUS 2026. El usuario puede operarlo mediante la interfaz gráfica o por línea de comandos.

## 2. Insumos

### Descargas ZIP y archivos CSV

La carpeta `1_input/` de la raíz funciona como catálogo de las descargas ZIP
originales de Wildlife Insights. La pestaña **Procesamiento de datos** de la GUI permite buscar,
seleccionar o importar un ZIP. Antes de validar los proyectos, la aplicación:

- comprueba la integridad, las rutas internas, el cifrado y los límites de tamaño;
- calcula la huella SHA-256 del archivo de origen;
- localiza en una misma carpeta interna los siguientes archivos mínimos:

- `projects.csv`
- `deployments.csv`
- Uno o más archivos `images_<project_id>.csv`

Los CSV se validan y conservan de forma transaccional en `1_input/initiatives/`.
Cada carpeta registra el ZIP, su SHA-256, la carpeta interna original y las
huellas de sus CSV en `.source.json`. Una selección posterior reutiliza la
preparación únicamente si todas las huellas continúan coincidiendo. La carpeta
incluye la fecha y hora local con segundos y, cuando se reconoce, el
identificador corto de la iniciativa. Por ejemplo,
`2026_Nov_23_095137_initiative-2001608_data`. Los archivos
adicionales de la misma carpeta, como cámaras o secuencias, se preparan junto
con el conjunto aunque no todos intervengan
directamente en los productos actuales. El modo por línea de comandos mantiene
la posibilidad de recibir una carpeta CSV ya preparada mediante `--raw`.

### Información espacial

`1_input/spatial/` debe contener los componentes del shapefile:

- `CAR_MPIO.shp`
- `CAR_MPIO.dbf`
- `CAR_MPIO.shx`
- `CAR_MPIO.prj`
- `CAR_MPIO.cpg`

### Fotografías originales de la galería

`1_input/favorites_originals/` conserva las fotografías seleccionadas
por el usuario en máxima resolución. `General/` corresponde a las vistas
consolidadas y cada carpeta `<project_id>/` corresponde a un proyecto. Se
admiten JPG, JPEG y PNG.

## 3. Operación mediante la GUI

### 3.1 Selección y validación del ZIP

La pestaña **Procesamiento de datos** selecciona o importa el ZIP y confirma:

- Existencia de archivos requeridos.
- Proyectos presentes en los CSV.
- Disponibilidad del archivo espacial.
- Corporación inferida para cada proyecto cuando existe información suficiente.

El procesamiento no se habilita hasta completar esta validación.

### 3.2 Parametrización

El usuario define:

- Nombre de la iniciativa, almacenado como metadato y usado como etiqueta
  inicial del resultado histórico.
- Texto visible que acompaña el título principal del dashboard.
- Fecha inicial y fecha final.
- Uno o varios intervalos de independencia.
- Todos los proyectos o una selección.
- Reasignaciones manuales de corporación cuando existe una corrección conocida.

Los selectores de proyecto y corporación de la reasignación manual permiten
buscar escribiendo cualquier fragmento del identificador, nombre o sigla.

La zona horaria operativa es `America/Bogota`.

### 3.3 Catálogo y activación histórica

La GUI recorre `3_output/`, lee cada `execution.json` y presenta un
catálogo buscable por nombre, fecha o ZIP de origen. El `run_id` del manifiesto
activo permite marcar qué resultado está cargado en `dashboard/data/`.

Al activar una ejecución, la herramienta valida su copia de `data/`, prepara
datos y reportes en carpetas temporales y reemplaza de forma transaccional
`dashboard/data/` y `processing/.state/active_reports/`. Si el cambio falla, restaura ambos
respaldos. La carpeta histórica seleccionada permanece inmutable.

El catálogo calcula el espacio utilizado por ejecución. El nombre descriptivo
puede editarse mediante una escritura atómica de `execution.json`, sin cambiar
la ruta física. La eliminación solo se permite para ejecuciones inactivas y se
limita a hijos directos de la carpeta histórica configurada; nunca se aplica
como política automática de retención.

### 3.4 Intervalos de independencia

Se admiten cuatro opciones:

| Valor | Interpretación |
|---:|---|
| 0 minutos | Conserva todos los registros válidos. |
| 30 minutos | Conserva registros separados por al menos 30 minutos. |
| 60 minutos | Conserva registros separados por al menos una hora. |
| 1440 minutos | Conserva registros separados por al menos 24 horas. |

La comparación se realiza por proyecto, temporada, evento de muestreo y especie, tomando como referencia el último registro conservado.

### 3.5 Optimización de la galería

La opción **Optimizar y publicar imágenes** funciona de manera independiente
al procesamiento analítico. Corrige la orientación EXIF, reduce el lado mayor
a 1.600 píxeles sin ampliar fotografías pequeñas, guarda JPEG progresivo con
calidad 82 % y conserva PNG únicamente cuando requiere transparencia. Las
copias se preparan en una carpeta temporal. Al terminar sin errores, la carpeta
completa `dashboard/www/images/favorites/` se reemplaza de manera atómica. La
fuente es autoritativa: archivos eliminados de los originales no permanecen en
la publicación siguiente.

Un manifiesto privado dentro de la carpeta publicada conserva la huella SHA-256
de cada original y evita recomprimir archivos sin cambios. La operación produce
`gallery_optimization.json` y `gallery_optimization.csv` en
`processing/.state/active_reports/` con pesos, dimensiones, reducción y errores.

La cancelación cooperativa o cualquier imagen defectuosa impide activar la
nueva carpeta y conserva íntegra la galería publicada anteriormente.

### 3.6 Preparación del paquete institucional

Después de revisar el dashboard en local, el usuario valida el contenido y
confirma su aprobación. La GUI genera un ZIP autocontenido con los datos
publicados, la galería, los polígonos cuando se solicitan, un manifiesto de
release y las huellas SHA-256. También crea una huella externa para comprobar
que el ZIP no cambió durante la transferencia. La etiqueta de la publicación
activa forma parte del nombre de la release. El único par vigente de ZIP y
`.sha256` se guarda en `internal_deployment/packages/`, carpeta fija excluida
del control de versiones; una nueva creación reemplaza el par anterior de forma
transaccional y la GUI lo selecciona automáticamente para el despliegue.
El ZIP conserva la identidad del resultado que se empaquetó aunque después
se active otro conjunto local. Para desplegar ese nuevo conjunto, valide el
contenido y genere su propio paquete. **Detalles del ZIP** permite verificar
su procedencia y distinguir el peso comprimido del peso de los datos.

### 3.7 Publicación controlada en el servidor

Con una ventana autorizada, el usuario ingresa servidor, puerto, usuario y
contraseña temporal. La primera conexión registra localmente la identidad SSH;
las conexiones posteriores se bloquean si esta cambia. **Comprobar conexión**
consulta la release activa, su fecha, el estado de Docker y el espacio
disponible. **Transferir y activar actualización** envía el paquete, ejecuta el
procedimiento institucional y confirma la release activa y la respuesta HTTP.
La contraseña permanece únicamente en memoria y se elimina al cerrar la GUI.

El actualizador admite reactivar un paquete idéntico ya instalado. Si ya está
activo y responde correctamente, confirma su estado sin reiniciar el
contenedor. Si se reutiliza un identificador con una huella distinta, rechaza
el paquete. La reversión restaura la versión anterior. Los nombres de host, credenciales y scripts de
administración del servidor se distribuyen por canales internos y no forman
parte del repositorio público.

## 4. Etapas internas

### 4.1 Lectura

El pipeline lee proyectos, eventos de muestreo y archivos de imágenes. Cada registro recibe información de archivo y fila de origen.

### 4.2 Normalización

Se estandarizan identificadores, textos, coordenadas, fechas, temporadas y campos taxonómicos. Las fechas se interpretan con la zona horaria configurada.

### 4.3 Selección temporal

Solo se publican observaciones dentro del periodo indicado por el usuario. Los
registros fuera del rango quedan documentados como exclusiones por criterios de
análisis.

### 4.4 Asociación con eventos de muestreo

Cada observación se relaciona con un evento de muestreo compatible. El control
distingue entre una combinación de proyecto y deployment_id inexistente en
`deployments.csv` y un evento de muestreo existente cuyo campo `subproject_name` está
vacío. Cuando existen periodos superpuestos, el pipeline aplica una decisión
conservadora basada en fechas y registra la situación.

### 4.5 Asignación de corporación

Las coordenadas de los eventos de muestreo se cruzan con los polígonos de corporaciones. Las reasignaciones manuales autorizadas tienen prioridad y quedan registradas.

### 4.6 Validación taxonómica

Los registros sin género y especie utilizables se conservan en el reporte de
calidad con su archivo y fila de origen. No se incorporan a
`fact_observation.parquet` ni a los indicadores, rankings o gráficas de
biodiversidad.

### 4.7 Construcción de datos validados

Se generan seis archivos en `validated_data/`:

- `fact_observation.parquet`
- `dim_project.parquet`
- `dim_event.parquet`
- `dim_deployment.parquet`
- `dim_taxon.parquet`
- `bridge_deployment_corporation.parquet`

### 4.8 Cálculo de resultados

Se generan cinco archivos en `dashboard_outputs/`:

- `filter_catalog.parquet`
- `indicator_summary.parquet`
- `species_metrics.parquet`
- `activity_hour.parquet`
- `map_deployment.parquet`

Los resultados se calculan para alcance global, proyectos, corporaciones, temporadas e intervalos solicitados. `indicator_summary.parquet` conserva el total de observaciones, agrega el total de registros independientes y publica los números de Hill calculados para cada intervalo.

### 4.9 Control de calidad

Cada situación contiene etapa, nivel, regla, entidad, valor original, acción, archivo y fila. La interfaz resume los casos y el reporte HTML permite filtrarlos.

Las reglas vigentes cubren identificadores duplicados, coordenadas inválidas,
fechas no interpretables o fuera del periodo, eventos de muestreo ambiguos o sin
correspondencia, códigos de temporada inválidos, diferencias entre el año de la
captura y la temporada, taxonomía incompleta, periodos de instalación invertidos o
fuera del rango y reasignaciones manuales de corporación. Cada regla informa si
el dato fue excluido por una inconsistencia o por un criterio de análisis, se
procesó con limitaciones, se resolvió automáticamente o corresponde a una
configuración aplicada por el usuario.

### 4.10 Validación, conservación histórica y publicación

Antes de activar la salida se comprueban:

- Presencia de todos los archivos.
- Unicidad de claves de eventos de muestreo.
- Integridad entre observaciones y eventos de muestreo.
- Intervalos solicitados.
- Métricas dentro del rango de 0 a 1.
- Existencia de resultados para alcances representativos.
- Tamaño y SHA-256 de cada Parquet.

Cuando los productos superan estas comprobaciones, el pipeline construye en
`3_output/` una carpeta autocontenida con `data/`, `reports/` y
`execution.json`. El nombre físico combina la fecha y hora de `America/Bogota`,
con segundos, y una versión segura del nombre de la iniciativa; por ejemplo,
`2026_Nov_23_101237_Red OTUS 2026`. El SHA-256 del ZIP original permanece en
`manifest.json` y `execution.json`.
La copia de `data/` se valida nuevamente antes de quedar disponible.

Finalizar el procesamiento en la GUI no modifica `dashboard/data/` ni
`processing/.state/active_reports/`. El resultado queda pendiente hasta que el usuario lo
selecciona en el catálogo y confirma **Activar datos en el dashboard**. La publicación
nueva reemplaza la anterior únicamente si supera todas las comprobaciones.

### 4.11 Preparación y reemplazo de la publicación activa

Durante la activación, los datos y los informes se copian en directorios
temporales independientes. La publicación vigente se mantiene intacta durante
la validación. El cambio de versión ocurre al final mediante reemplazos de
directorios; si uno falla, la herramienta restaura ambos respaldos.

### 4.12 Integridad y activación remota

El paquete institucional conserva las huellas de cada archivo y una huella del
ZIP completo. El servidor valida ambas antes de crear una release
autocontenida. La activación cambia la referencia vigente, reinicia el
contenedor y verifica la respuesta HTTP. La release anterior permanece
disponible para una reversión controlada.

## 5. Archivos de control

El manifiesto requerido por el dashboard permanece en `dashboard/data/`. Los
demás archivos de control se guardan en `processing/.state/active_reports/` y no forman parte
del paquete desplegado con la aplicación.

| Archivo | Finalidad |
|---|---|
| `manifest.json` | Identifica ejecución, parámetros, conteos, rendimiento y huellas. |
| `quality_report.html` | Presenta el reporte completo en navegador. |
| `quality_report.json` | Conserva el resumen estructurado de calidad. |
| `quality_issues.parquet` | Conserva detalle estructurado de calidad. |
| `quality_issues.csv` | Facilita revisión fuera de herramientas analíticas. |
| `project_summary.csv` | Resume los proyectos incluidos, sus corporaciones y sus conteos. |
| `excluded_project_summary.csv` | Identifica proyectos excluidos y documenta causas y ejemplos. |
| `gallery_optimization.json` | Resume la optimización y la reducción de peso de la galería. |
| `gallery_optimization.csv` | Detalla el resultado de cada fotografía procesada. |

`dashboard/data/` contiene únicamente `manifest.json`, seis Parquet de datos
validados y cinco Parquet para la vista. Esta separación evita que los reportes
de revisión, en especial el CSV detallado de calidad, aumenten innecesariamente
el paquete enviado al servicio de visualización.

## 6. Ejecución

La actualización ordinaria se inicia manualmente por el responsable cuando el
Instituto dispone de una nueva descarga de Wildlife Insights. Su frecuencia
esperada es de dos a cinco veces al año. El sistema automatiza las validaciones,
los cálculos y las comprobaciones del resultado. En la GUI, el procesamiento,
la activación local y el despliegue se inician por separado.

### Interfaz gráfica

```powershell
.\2_Iniciar_procesamiento.bat
```

### Línea de comandos

Desde la raíz, sustituya `NOMBRE_CARPETA` por el nombre de una iniciativa ya
preparada. Cuando se usa `dashboard/data` como destino, la CLI actualiza la
publicación local directamente al completar las validaciones. Para conservar
un resultado en el histórico antes de activarlo, use la GUI.

```powershell
python processing/run_cli.py `
  --raw "1_input/initiatives/NOMBRE_CARPETA" `
  --output dashboard/data `
  --reports processing/.state/active_reports `
  --shapefile 1_input/spatial/CAR_MPIO.shp `
  --initiative "Red OTUS" `
  --dashboard-title "Red OTUS" `
  --start-date 2020-01-01 `
  --cutoff 2026-09-30 `
  --intervals 0 30 60 1440
```

### Validación independiente

```powershell
python processing/validate_release.py --output dashboard/data
```

## 7. Cancelación y recuperación

El botón de detener solicita una cancelación cooperativa. El pipeline elimina el directorio temporal cuando es posible. Si Windows mantiene un archivo abierto, la operación reintenta antes de reportar el bloqueo. La publicación anterior no se elimina hasta confirmar la nueva.

## 8. Recomendaciones

- Procese siempre una descarga completa y coherente.
- Cierre exploradores o programas que estén usando `dashboard/data/` o `processing/.state/active_reports/`.
- Revise el reporte de calidad antes de desplegar.
- Corrija en Wildlife Insights los problemas de origen cuando sea posible.
- Respalde las ejecuciones que deba conservar a largo plazo en un espacio autorizado.

## 9. Entorno reproducible de Python

`processing/requirements.lock.txt` contiene las versiones exactas probadas con Python 3.13.11. Para reconstruir el entorno:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r processing/requirements.lock.txt
python -m pip install -e processing --no-deps
python -m pip check
```

`pyproject.toml` se mantiene como declaración de compatibilidad. El archivo de bloqueo es la referencia operativa para reproducir `v2026.1.0`.

## 10. Evidencia de cada actualización

Los resultados operativos no se fijan en este documento porque cambian con los
insumos. Para cada ejecución conserve, en un espacio institucional autorizado:

- El `run_id` y el estado `approved` de `manifest.json`.
- Los conteos de entrada, publicación y exclusión.
- Los intervalos, periodo, duración, CPU y memoria registrados.
- El resultado de `validate_release.py`.
- El reporte de calidad y, cuando corresponda, el reporte de galería.
- El identificador del paquete, su SHA-256 y el registro local de publicación.
- La release activa, su fecha de activación y el resultado HTTP cuando se
  actualice el servidor institucional.

Las pruebas automatizadas cubren la regla acumulativa de independencia, el
intervalo sin filtro, los números de Hill, la cancelación cooperativa, los
reintentos ante bloqueos de Windows, el reporte de calidad y la publicación
atómica. También comprueban el empaquetado, la integridad de la transferencia y
el contrato de despliegue. GitHub ejecuta la suite automáticamente en cada
cambio propuesto hacia la rama principal.
