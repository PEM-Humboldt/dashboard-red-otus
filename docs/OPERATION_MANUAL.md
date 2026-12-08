# Manual de operación

## 1. Público y alcance

Este manual está dirigido a las personas responsables de actualizar los datos, revisar su calidad y publicar el Dashboard Red OTUS 2026. No se requiere experiencia avanzada en programación para utilizar la interfaz gráfica.

## 2. Requisitos

### Sistema

- Windows 10 o posterior.
- Espacio suficiente para los CSV, los archivos temporales y la publicación.
- Permisos de lectura y escritura sobre el proyecto.

### Python

- Python 3.11, 3.12 o 3.13. La versión validada para este release es Python 3.13.11.
- Dependencias declaradas en `processing/pyproject.toml`.

Instalación recomendada:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r processing/requirements.lock.txt
python -m pip install -e processing --no-deps
python -m pip check
```

### R

R 4.5.2 y los paquetes:

```text
arrow, dplyr, DT, ggplot2, htmltools, jsonlite, leaflet, lubridate,
openxlsx, plotly, scales, sf, shiny, shinydashboard, shinyjs, slickR, tzdb, zip
```

La publicación `v2026.1.0` fue validada con R 4.5.2. Abra
`dashboard/dashboard_red_otus_2026.Rproj` y restaure el entorno desde la consola
de RStudio.

```r
renv::restore(prompt = FALSE)
```

No ejecute `renv::snapshot()` durante la operación normal. Este comando modifica el bloqueo y debe reservarse para una actualización técnica planificada.

## 3. Preparación de insumos

### Incorporación y selección de una descarga

1. Solicite desde Wildlife Insights la descarga completa de la iniciativa. La
   plataforma entregará un archivo comprimido ZIP.
2. Conserve el ZIP original sin cambiar su contenido. Cópielo en
   `1_input/` o utilice **Importar archivo ZIP…** en la pestaña **Procesamiento de datos** de la GUI.
3. Pulse **Actualizar lista de archivos** cuando el archivo se haya copiado con la GUI
   abierta y búsquelo escribiendo cualquier fragmento de su nombre.
4. Seleccione el ZIP y continúe con **Validar y preparar insumo**.
   La herramienta rechazará archivos dañados, cifrados, con rutas inseguras o
   sin `projects.csv`, `deployments.csv` y al menos un `images_<project_id>.csv`.
5. Revise el nombre, tamaño y fecha del ZIP. Después de validarlo, confirme
   el conteo de proyectos e imágenes disponibles para la galería. El registro
   de **Estado del procesamiento** conserva la huella SHA-256 y el inventario
   detallado de archivos y registros.
6. No descomprima ni modifique manualmente los CSV. La GUI conserva una copia
   verificable en `1_input/initiatives/`; si detecta una modificación posterior,
   prepara nuevamente el contenido desde el ZIP original.

Antes de abrir la GUI, cierre programas que puedan mantener abiertos
`dashboard/data/` o `processing/.state/active_reports/`. También confirme que el disco tenga
espacio para preparar los CSV, los resultados históricos y la publicación.

### Nota sobre los límites espaciales

Los límites se mantienen en dos ubicaciones:

- `1_input/spatial/` para asignar corporaciones durante el procesamiento.
- `dashboard/spatial/` para dibujar los polígonos en el mapa.

Si el límite cambia, reemplace en ambas carpetas los componentes `.shp`, `.dbf`, `.shx`, `.prj` y `.cpg`. No mezcle archivos de fechas o versiones diferentes.

La comprobación debe realizarse sobre el conjunto completo, no solo sobre el
archivo `.shp`. Los cinco componentes deben compartir el mismo nombre base y
pertenecer a la misma versión. Una diferencia entre las dos carpetas puede
producir una asignación de corporación distinta de la geometría mostrada en el
dashboard.

### Preparación de fotografías destacadas

Las imágenes del carrusel no provienen automáticamente de Wildlife Insights.
El usuario selecciona las fotografías autorizadas y conserva los archivos de
máxima resolución en `1_input/favorites_originals/`. La GUI genera
copias optimizadas en `dashboard/www/images/favorites/`, que es la ubicación
leída por el dashboard.

- `General/` contiene las fotografías de las vistas globales de todas las
  corporaciones o todos los proyectos.
- `<project_id>/` contiene las fotografías propias de un proyecto. El nombre
  de la carpeta debe coincidir exactamente con el identificador disponible en
  `projects.csv`, por ejemplo `2002517`.
- Una vista de corporación reúne automáticamente las fotografías de las
  carpetas de los proyectos que pertenecen a esa corporación y al alcance
  aplicado.

Para incorporar un proyecto nuevo, cree su carpeta con el `project_id` dentro
de `favorites_originals` y copie allí las fotografías autorizadas. No es
necesario modificar el código. Si existen
datos procesados para una selección pero no se encuentran imágenes, el
dashboard muestra una indicación explícita con la carpeta que se debe crear o
revisar; no sustituye esas fotografías con imágenes de otro proyecto.

Al iniciar el dashboard, su consola de R identifica el conjunto activo.
Consulte la disponibilidad de las fotografías en **Publicación y galería**
de la GUI de procesamiento.

En la sección **Galería de imágenes**, seleccione
**Optimizar y publicar imágenes**. La operación corrige la orientación,
conserva la proporción, limita el lado mayor a 1.600 píxeles, guarda los JPEG
con calidad 82 % y elimina metadatos EXIF de las copias publicadas. Los PNG sin
transparencia se convierten a JPEG; los PNG con transparencia se conservan.
La huella SHA-256 evita volver a procesar originales que no cambiaron.

La carpeta de originales funciona como fuente maestra: cada ejecución construye
una galería completa en un directorio temporal y reemplaza
`dashboard/www/images/favorites/` únicamente cuando todas las fotografías son
válidas. Por ello, un archivo retirado de `favorites_originals` también deja de
publicarse en la siguiente ejecución y no quedan copias antiguas combinadas con
la nueva galería.

El resumen aparece en la interfaz y el detalle se guarda en
`processing/.state/active_reports/gallery_optimization.json` y
`processing/.state/active_reports/gallery_optimization.csv`. Un archivo defectuoso se
reporta sin reemplazar su copia publicada anteriormente.

Antes del despliegue, confirme que las fotografías cuentan con autorización de
uso y no contienen información que deba restringirse. Los originales y las
copias publicadas se excluyen de Git. Solo las copias optimizadas de
`dashboard/www/images/favorites/` deben incluirse con `www/` en el despliegue.

Estas carpetas están excluidas de Git. Esta regla protege incorporaciones nuevas, pero no elimina copias presentes en versiones históricas del repositorio; esa revisión debe realizarse antes de una publicación pública.

## 4. Inicio de la GUI

Ejecute desde la raíz del proyecto:

```powershell
.\2_Iniciar_procesamiento.bat
```

La GUI detecta automáticamente la raíz del proyecto y utiliza las rutas estándar
sin exponerlas como parámetros editables. Para diagnóstico técnico también puede
ejecutarse `python processing/run_gui.py`.

La operación se organiza en tres pestañas: **Procesamiento de datos** para
preparar una nueva ejecución, **Publicación y galería** para activar históricos
y optimizar fotografías, y **Despliegue institucional** para crear y transferir
el paquete de actualización. Las pestañas permanecen disponibles en todo
momento; únicamente se deshabilitan las acciones cuyos requisitos aún no se han
cumplido.

## 5. Validación de entrada

En **Carga y validación del insumo**:

1. Abra la pestaña **Procesamiento de datos** y seleccione el ZIP original de Wildlife Insights.
2. Seleccione **Validar y preparar insumo**.
3. Revise el nombre de la carpeta persistente creada o reutilizada en
   `1_input/initiatives/` y el resumen de proyectos encontrados.

La aplicación comprueba internamente `dashboard/data/`,
`processing/.state/active_reports/`, `3_output/` y `1_input/spatial/CAR_MPIO.shp`; estas rutas no se
modifican durante la operación normal.

La validación muestra los proyectos disponibles y habilita la parametrización. Si falla, revise el mensaje antes de procesar.

## 6. Parámetros

### Nombre de la iniciativa

Identifica la procedencia institucional del conjunto de información. Se guarda
como metadato en el manifiesto y en la dimensión de proyectos para conservar
la trazabilidad de la publicación; no cambia los filtros, los cálculos ni el
texto visible del encabezado.

### Título del dashboard

Es el texto visible que completa el encabezado “Reporte de Datos de
Fototrampeo”. Su modificación solo cambia la presentación del título.

El nombre de la iniciativa también identifica el resultado dentro del histórico
local. La carpeta física se genera automáticamente con la fecha y hora local y
una versión segura de este nombre. Por ejemplo:

```text
2026_Nov_23_101237_Red OTUS 2026
```

El ZIP, su SHA-256, el `run_id` y los parámetros permanecen registrados en los
manifiestos aunque el nombre visible sea editado posteriormente.

### Periodo

Seleccione fecha inicial y final. Los registros externos al periodo no se publican y quedan documentados como exclusiones informativas.

### Intervalos

Seleccione por lo menos una opción entre sin filtro, 30 minutos, 1 hora y 24 horas. Elegir más intervalos aumenta el tiempo y el tamaño de los productos. El procesamiento genera para cada opción el total de registros independientes y los indicadores de diversidad asociados.

### Proyectos

Puede procesar todos los proyectos o una selección. La interfaz muestra identificador y nombre.

### Corporación

La asignación se obtiene espacialmente. Use la reasignación manual únicamente cuando exista una corrección confirmada; la decisión queda registrada.
Los selectores de proyecto y corporación permiten escribir cualquier fragmento
del identificador, nombre o sigla para localizar rápidamente una opción.

### Botones de la sección de parámetros

- **Seleccionar proyectos** abre un buscador con identificador, nombre, temporadas
  y corporación estimada. Debe conservarse al menos un proyecto.
- **Aplicar reasignación** reemplaza la corporación calculada para el proyecto
  elegido y registra la decisión en el reporte de calidad.
- **Eliminar reasignación** retira la corrección manual del proyecto activo.

## 7. Procesamiento

Seleccione **Procesar y guardar resultado**. Durante la ejecución:

- El botón de procesamiento permanece deshabilitado.
- **Detener procesamiento** solicita una cancelación segura.
- La barra muestra el avance.
- La publicación activa permanece sin cambios.
- El resultado aprobado se conserva en `3_output/` y queda pendiente
  de una activación explícita.

No cierre la aplicación mientras el proceso esté en ejecución.

**Detener procesamiento** solicita una cancelación cooperativa. El proceso
termina en un punto seguro, elimina los temporales cuando es posible y conserva
la publicación activa. **Preparar una nueva ejecución** vuelve a habilitar los
parámetros después de finalizar, cancelar o reportar un error. **Abrir carpeta
de resultados** abre el resultado que se está revisando, con sus datos e informes.

### Preparación independiente de la galería

Esta operación es independiente del procesamiento de datos y puede ejecutarse
antes o después de una actualización. Organice primero los originales en
`General/` y `<project_id>/`; después seleccione **Optimizar y publicar
imágenes**. La barra informa el avance y al terminar muestra imágenes
optimizadas, omitidas por no tener cambios y archivos con error. No cierre la
GUI mientras esté activa.

**Detener optimización** solicita una cancelación cooperativa. La fotografía que
se esté procesando puede tardar unos segundos en terminar, pero la carpeta
temporal se descarta y la galería anterior continúa disponible sin cambios.

No copie posteriormente los originales de máxima resolución sobre las copias
publicadas, porque volvería a aumentar el paquete del dashboard. Para una
actualización futura, cambie el archivo correspondiente en
`favorites_originals` y ejecute nuevamente la operación.

## 8. Revisión de resultados

### Estado del procesamiento

Informa el avance, la duración y el balance de proyectos y registros.
La información técnica de CPU y memoria queda registrada en el manifiesto.

### Resumen de proyectos excluidos

Identifica los proyectos que quedaron fuera del resultado y muestra el motivo
general, un ejemplo del valor de origen cuando está disponible y el detalle
para revisarlo. Si todos los proyectos se incluyen, la pestaña lo indica.

### Resumen por proyecto

Permite comprobar los proyectos incluidos, las corporaciones y los conteos de
eventos de muestreo, temporadas, especies y registros publicados.

### Detalle de calidad de los datos

La pestaña presenta el detalle de los hallazgos. Pulse **Abrir reporte completo
en el navegador** para consultar el `quality_report.html` de la ejecución. Antes de
activarla, el archivo se encuentra dentro de `3_output/<ejecución>/reports/`;
después de activarla, también queda disponible en `processing/.state/active_reports/`. El encabezado
identifica el `run_id` y presenta el número de tipos de situación y registros
afectados, separados según el tratamiento aplicado: exclusión, procesamiento
con limitación, resolución automática o configuración del usuario.

La sección **Resumen y acciones sugeridas** explica cada situación, su efecto
en el procesamiento, ejemplos tomados del archivo fuente y la recomendación de
revisión. La sección **Detalle de registros** muestra una muestra navegable de
hasta 1.000 filas, indica cuántos hallazgos existen en el detalle completo y
permite filtrar por la combinación de estado y situación. También dispone de
una búsqueda por archivo, identificador, campo, valor o texto. Para cada caso
informa archivo, fila, identificador, campo, valor original y acción técnica.
Los archivos CSV y Parquet contienen el detalle completo, mientras que el HTML
presenta una muestra estratificada para facilitar su revisión.

Los archivos de soporte se guardan fuera del paquete desplegable, dentro de
`3_output/<ejecución>/reports/`. Al activar una ejecución, esa carpeta
se sincroniza con `processing/.state/active_reports/`:

- `quality_report.html`: reporte visual completo que abre la GUI.
- `quality_report.json`: resumen estructurado de los hallazgos de calidad.
- `quality_issues.csv`: detalle completo para revisión en herramientas de
  oficina.
- `quality_issues.parquet`: detalle equivalente para análisis técnico.
- `project_summary.csv`: resumen operativo por proyecto.
- `excluded_project_summary.csv`: causas y ejemplos de exclusión por proyecto.

La operación de galería genera `gallery_optimization.json` y
`gallery_optimization.csv` en `processing/.state/active_reports/`. En la GUI,
use **Ver resumen de la optimización de la galería** para consultar los resultados
y filtrar los proyectos según su disponibilidad de fotografías.
Si estos informes existen al procesar datos, se conservan como evidencia en
la ejecución histórica. Activar un resultado recupera sus informes, mientras
que las fotografías publicadas se administran desde **Galería de imágenes**.

Cada ejecución aprobada conserva automáticamente una copia autocontenida en
`3_output/<ejecución>/` sin reemplazar los datos o informes activos:

- `data/`: publicación Parquet validada que consume el dashboard;
- `reports/`: informes de calidad y resúmenes de esa ejecución;
- `execution.json`: nombre descriptivo, identificador, ZIP y SHA-256 de origen,
  parámetros, fecha, balance de proyectos y rutas relativas del contenido.

Estas carpetas no deben renombrarse manualmente.

### Consulta y activación de un resultado histórico

La pestaña **Publicación y galería** presenta un catálogo buscable construido
desde `3_output/`. Cada opción muestra el nombre
descriptivo, la fecha, el ZIP de origen y la marca `[ACTIVA]` cuando corresponde
a la publicación que actualmente consume el dashboard.

Para cambiar la publicación local:

1. Seleccione el resultado por nombre, fecha o ZIP de origen.
2. Revise el periodo, el número de proyectos y el estado informado.
3. Pulse **Activar datos en el dashboard** y confirme la operación.
4. Espere a que la herramienta valide y copie los datos y reportes.
5. Abra el dashboard en local y compruebe filtros, indicadores y descargas.

La activación no modifica la carpeta histórica. Los datos y reportes vigentes
se respaldan temporalmente y se restauran si ocurre un error; una copia parcial
nunca queda expuesta en `dashboard/data/`. Después de cambiar la publicación,
debe validar nuevamente el paquete antes de enviarlo al servidor.

#### Administración del espacio histórico

El catálogo informa el tamaño aproximado de cada ejecución y dispone de dos
acciones de mantenimiento:

- **Editar nombre** cambia solamente la etiqueta visible de `execution.json`;
  no renombra la carpeta física ni modifica los Parquet.
- **Eliminar resultado** retira permanentemente los datos y reportes de una
  ejecución inactiva, después de una confirmación explícita.

La ejecución marcada `[ACTIVA]` no puede eliminarse. Para retirarla, primero
active otro resultado, compruebe el dashboard y después elimine la ejecución
anterior. La eliminación está limitada a una carpeta hija directa de
`3_output/`; no admite rutas externas ni se ejecuta automáticamente.

Las categorías tienen efectos diferentes:

- **Excluido por inconsistencia** identifica datos que no se publicaron porque
  falta información obligatoria o existen valores incompatibles.
- **Procesado con limitación** identifica datos conservados que no pueden
  utilizarse en una parte de la visualización, por ejemplo en el mapa.
- **Resuelto automáticamente** informa una decisión conservadora aplicada por
  el pipeline, por ejemplo ante duplicados o periodos superpuestos.
- **Excluido por criterios de análisis** documenta datos fuera del periodo o
  sin taxonomía utilizable; no siempre representa un error del archivo fuente.
- **Configuración aplicada** registra una decisión explícita del usuario, como
  la reasignación manual de corporación.

## 9. Preparación de la actualización institucional

Utilice la pestaña **Despliegue institucional** únicamente después de revisar los datos, las imágenes y el
funcionamiento del dashboard en local:

1. Compruebe la publicación activa indicada por la herramienta. Su nombre se
   incorporará al nombre del paquete para mantener la trazabilidad.
2. Incluya los polígonos solo cuando sus archivos hayan cambiado y estén
   validados.
3. Marque la confirmación de revisión local.
4. Seleccione **Validar contenido**.
5. Use **Detalles de los datos** para verificar el conjunto, periodo, número
   de proyectos y ZIP de origen. Seleccione **Crear paquete de actualización**.
6. En **Detalles del ZIP**, confirme la fecha de creación, el conjunto incluido,
   el nombre del archivo de verificación y el peso del paquete comprimido.
   El ZIP incluye la galería publicada y, si se seleccionaron, los límites
   geográficos. El peso de los datos mostrado en la GUI corresponde a los Parquet.

El paquete contiene únicamente los insumos desplegables y sus archivos de
control. No incorpora CSV originales, informes de calidad, código fuente ni
credenciales. La ruta `internal_deployment/packages/` es fija y conserva un
solo par vigente: al crear uno nuevo, la herramienta sustituye de forma
transaccional el ZIP y el `.sha256` anteriores. **Detener empaquetado** cancela
la preparación antes de publicar los archivos finales.

## 10. Publicación controlada en el servidor

Esta sección requiere una ventana de acceso autorizada y un servidor preparado
con el actualizador institucional. El operador recibe servidor, puerto,
usuario y contraseña temporal:

1. Confirme que la sección muestre automáticamente el ZIP generado en el paso
   anterior; esta ruta es de solo lectura.
2. Ingrese los cuatro datos de conexión.
3. Seleccione **Comprobar conexión**. Use **Detalles del servidor** para revisar
   la versión activa, su fecha de activación, Docker y el espacio disponible.
4. Seleccione **Transferir y activar actualización** y compare el conjunto
   activo con el contenido del ZIP antes de confirmar.
5. Espere el resultado y la verificación HTTP 200. Durante la activación o
   reversión, la barra indica actividad sin mostrar un porcentaje.
6. Abra el dashboard publicado y realice una comprobación funcional.

La primera conexión solicita confirmar la identidad observada del servidor y
la recuerda localmente. Un cambio posterior bloquea la operación. La contraseña
no se guarda. Con el actualizador vigente, un ZIP idéntico de una versión
inactiva permite reactivarla. Si ya está activa, el servidor comprueba la
respuesta del dashboard. **Revertir a la versión anterior** restaura la última
versión sustituida.

Los registros de cada consulta, actualización o reversión se guardan en la
carpeta interna de auditoría, excluida de Git. La configuración particular del
servidor y sus scripts de administración se mantienen en documentación interna.

## 11. Criterio de publicación exitosa

- El procesamiento termina cuando la GUI confirma que guardó el resultado en
  `3_output/` y su `data/manifest.json` tiene estado `approved`.
- La activación local queda confirmada cuando el catálogo marca la ejecución
  como `[ACTIVA]` y el manifiesto de `dashboard/data/` identifica ese resultado.
- La publicación institucional queda confirmada cuando la GUI informa qué
  versión está activa, verifica HTTP 200 y el operador comprueba la vista publicada.

## 12. Ejecución del dashboard

En RStudio:

1. Abra `dashboard/dashboard_red_otus_2026.Rproj` y después `app.R`.
2. Confirme que `dashboard/data/` contiene la publicación.
3. Seleccione **Run App**.

Desde una consola R con las dependencias disponibles, situada en la raíz del
repositorio:

```r
shiny::runApp("dashboard")
```

Shiny resuelve los recursos de la aplicación desde la carpeta `dashboard/`.

## 13. Uso del dashboard

1. Seleccione vista de proyectos o corporaciones.
2. Seleccione la entidad.
3. Seleccione una temporada o todas las temporadas.
4. Seleccione el intervalo disponible.
5. Aplique la selección.

La aplicación presenta:

- Indicadores operativos y de biodiversidad.
- Mapa de eventos de muestreo.
- Ocupación por especie.
- Patrón de actividad.
- Diurnalidad.
- Ranking detallado.
- Galería y opciones de descarga.

En la tabla de indicadores, **Imágenes** representa los registros válidos y
permanece estable entre intervalos. **Registros independientes** muestra los
registros conservados por la regla temporal seleccionada. Los números de Hill
se calculan a partir de estos registros independientes.

**Trampas/noche** suma las noches transcurridas entre las fechas efectivas
de inicio y fin de cada despliegue de la selección. Por ejemplo, un despliegue
del 1 al 5 de mayo aporta cuatro trampas/noche.

Los tres botones de descarga de datos generan archivos `.xlsx`: indicadores,
ranking de especies y datos de las visualizaciones. Conservan los campos
numéricos como números para su análisis en Excel. El libro del ranking incluye
las hojas `Parametros` y `Ranking`. El botón de exportación de la vista genera
una imagen PNG.

## 14. Validaciones antes del despliegue

Desde la raíz:

```powershell
python -m unittest discover -s processing/tests -v
python processing/validate_release.py --output dashboard/data
```

## 15. Despliegue de la aplicación

### 15.1 Posit Connect

Publique como directorio de aplicación `dashboard/`. Incluya:

- `app.R`
- `dashboard_functions.R`
- `data/`
- `spatial/`
- `www/`
- `.Rprofile`
- `renv.lock`
- `renv/activate.R`
- `renv/settings.json`

No seleccione `processing/.state/active_reports/`: contiene información de revisión local y
se mantiene fuera de la carpeta desplegable del dashboard.

Tampoco seleccione `.Rhistory`, `.Rproj.user/`, `rsconnect/` ni
`renv/library/`. Estos elementos corresponden al equipo local y no forman parte
de la aplicación reproducible.

`processing/` no es obligatorio para ejecutar el dashboard ya publicado. Sí debe conservarse en el repositorio para futuras actualizaciones de datos.

### 15.2 Servidor institucional

La misma carpeta `dashboard/` puede ejecutarse en Linux mediante Shiny Server.
La instalación concreta -contenedor, proxy, ruta pública, HTTPS, permisos,
respaldo y actualización de releases- debe ajustarse a las decisiones del equipo
de TI y validarse en el servidor de destino.

Los archivos operativos que incluyan nombres de host, rutas institucionales,
certificados, usuarios o scripts de administración no deben publicarse en este
repositorio. El puerto de Shiny tampoco debe exponerse directamente a Internet;
la publicación debe pasar por el proxy y los controles autorizados por TI.

## 16. Solución de problemas

| Situación | Acción recomendada |
|---|---|
| No se detectan proyectos | Revise `projects.csv`, `deployments.csv` y archivos de imágenes. |
| No se encuentra el shapefile | Confirme que `1_input/spatial/` contenga todos los componentes de `CAR_MPIO`. |
| Acceso denegado al publicar | Cierre exploradores, RStudio u otros procesos que usen `dashboard/data/`. |
| El dashboard informa datos incompletos | Ejecute `validate_release.py` y revise el manifiesto. |
| Faltan paquetes R | Instale los paquetes enumerados en este manual. |
| No aparecen imágenes en un proyecto | Cree o revise `1_input/favorites_originals/<project_id>/`, agregue archivos JPG, JPEG o PNG y ejecute **Optimizar y publicar imágenes**. |
| No aparecen imágenes en una vista global | Revise `1_input/favorites_originals/General/` y vuelva a optimizar; el uso de mayúscula inicial es obligatorio en Linux y Posit Connect. |
| No aparecen imágenes en una corporación | Confirme que al menos uno de sus proyectos tenga una carpeta `<project_id>` con imágenes. |
| Una imagen no se optimiza | Revise `processing/.state/active_reports/gallery_optimization.csv`; confirme que el archivo pueda abrirse y no esté dañado. |
| La corporación no corresponde | Revise coordenadas y límites; use reasignación solo con soporte técnico. |
| La carpeta de resultados está bloqueada | Cierre el Explorador, el reporte HTML o una sesión del dashboard que mantenga archivos abiertos y repita la ejecución. |

## 17. Conservación y actualización

El pipeline mantiene una sola publicación activa y un solo conjunto vigente de
informes en `processing/.state/active_reports/`. Los resultados de la GUI
quedan en `3_output/`. Para una copia de respaldo, conserve la carpeta de la
ejecución completa en un espacio institucional autorizado.

No edite manualmente los Parquet. Las correcciones deben aplicarse en Wildlife Insights, en los parámetros autorizados o en el código versionado.

## 18. Simulación recomendada de una actualización

Antes de un despliegue institucional, ejecute el siguiente ensayo operativo:

1. Conserve una copia externa de `manifest.json` y anote su `run_id`.
2. Inicie la GUI, valide los insumos y seleccione un periodo, uno o más
   proyectos y los intervalos requeridos.
3. Inicie el procesamiento y confirme que los campos quedan bloqueados, el
   botón de detener está disponible y la publicación vigente continúa siendo
   legible por el dashboard.
4. Deje terminar el proceso y revise las cuatro pestañas de resultados.
5. Valide la carpeta `data/` del resultado histórico con `validate_release.py`.
   Compruebe que el `run_id` activo sigue siendo el anterior.
6. Active el resultado en **Publicación y galería** y ejecute
   `python processing/validate_release.py --output dashboard/data`.
7. Abra el dashboard, aplique filtros de proyecto y corporación y confirme que
   los intervalos disponibles corresponden al manifiesto.
8. Compruebe que `dashboard/data/manifest.json` identifica el `run_id` activado.

Registre como evidencia el `run_id`, el resultado de la validación independiente
y las pruebas funcionales realizadas. Las pruebas automatizadas verifican que
una cancelación anterior a la activación conserva el manifiesto vigente sin
modificaciones.

## 19. Responsables y licencia

- Desarrollo: Cristian C. Acevedo, Ingeniero de Soluciones.
- Supervisión: Angélica Diaz Pulido, Investigador Adjunto, Centro Estudios Socioecológicos y Cambio Global, Dirección de Conocimiento, Instituto Humboldt.
- Versión: `v2026.1.0`.
- Licencia del código: MIT.

## 20. Manejo de información privada

El repositorio público no debe contener datos de operación. `.gitignore` excluye:

- Archivos RAW de Wildlife Insights.
- Datos procesados y reportes de calidad.
- Límites espaciales de corporaciones.
- Fotografías del dashboard.

Estos recursos deben conservarse en infraestructura institucional con acceso
restringido. Antes de ejecutar `git add`, confirme que ningún archivo privado
aparezca en `git status`. El acceso al servicio desplegado debe seguir la
política definida por el Instituto.
