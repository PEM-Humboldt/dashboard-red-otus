# Dashboard Red OTUS 2026

Solución para validar, transformar, analizar y visualizar datos de fototrampeo de la Red OTUS. La publicación 2026 integra un pipeline en Python y un dashboard unificado en R Shiny para consultas por proyecto, corporación y temporada de muestreo.

## Alcance

La solución cubre tres procesos complementarios:

1. **Preparación de datos:** recibe archivos CSV exportados desde Wildlife Insights, controla su calidad y genera productos Parquet optimizados.
2. **Visualización:** presenta indicadores operativos y de biodiversidad mediante una única aplicación con vistas por proyecto y corporación.
3. **Actualización institucional:** valida la publicación aprobada y genera desde la GUI un ZIP de insumos con manifiestos y huellas SHA-256, listo para transferir al servidor.

Los cálculos de mayor costo se realizan previamente en Python. R consume productos aprobados y se concentra en filtros, visualizaciones, tablas y descargas.

## Estructura

```text
dashboard-red-otus/
├── 1_input/               ZIP, iniciativas, fotografías y límites geográficos
├── 2_Iniciar_procesamiento.bat Acceso principal a la interfaz gráfica
├── 3_output/              Resultados históricos autocontenidos y reportes
├── docs/                  Documentación técnica y operativa
├── processing/            Pipeline, GUI, validaciones y estado técnico
│   ├── red_otus_pipeline/ Código fuente del procesamiento
│   │   ├── packaging.py   Validación y empaquetado de actualizaciones
│   │   └── deployment.py  Cliente de publicación controlada por SSH
│   ├── tests/             Pruebas automatizadas de reglas y publicación
│   ├── run_gui.py         Inicio portable de la interfaz gráfica
│   └── validate_release.py Validación independiente de la publicación
└── dashboard/             Aplicación R Shiny
    ├── app.R              Interfaz y lógica reactiva
    ├── dashboard_functions.R Lectura, validación y visualizaciones
    ├── data/              Publicación vigente del pipeline
    ├── spatial/           Límites usados en el mapa
    └── www/               Estilos, fuentes, imágenes y JavaScript
```

## Inicio rápido

1. Instale Python 3.11, 3.12 o 3.13. La versión validada para este release es Python 3.13.11. Luego restaure las dependencias congeladas:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r processing/requirements.lock.txt
   python -m pip install -e processing --no-deps
   ```

2. Solicite en Wildlife Insights la descarga completa de la iniciativa y
   conserve el archivo ZIP original en `1_input/`. Puede mantener
   allí varias descargas; no es necesario descomprimirlas ni mezclar sus CSV.
3. Abra `2_Iniciar_procesamiento.bat` en la raíz. En la pestaña **Procesamiento de datos** seleccione el ZIP
   por su nombre o utilice **Importar archivo ZIP…**. Pulse **Validar y preparar insumo**
   para comprobar su integridad y estructura, calcular su SHA-256 y conservar
   los CSV requeridos en `1_input/initiatives/`.
4. Confirme que los componentes de `CAR_MPIO` sean idénticos en
   `1_input/spatial/` y `dashboard/spatial/`.
5. Agregue las fotografías originales en `1_input/favorites_originals/`
   y use la pestaña **Publicación y galería** para publicar copias optimizadas en
   `dashboard/www/images/favorites/`. La carpeta `General` alimenta las vistas
   globales y cada carpeta nombrada con un `project_id` alimenta ese proyecto y
   su corporación.
6. Indique el nombre de la iniciativa, configure el alcance
   y procese los datos. La GUI conservará automáticamente una copia
   autocontenida en `3_output/` con datos, reportes y trazabilidad.
   Desde **Publicación de datos** puede buscar otra ejecución y
   activarla de forma segura en `dashboard/data/` sin modificar su copia maestra.
   El catálogo muestra el tamaño de cada ejecución y permite editar su etiqueta
   o eliminar, con confirmación, únicamente resultados que no estén activos.
7. Abra `dashboard/dashboard_red_otus_2026.Rproj` en RStudio y ejecute `app.R` con **Run App**. Revise los datos, filtros, imágenes, mapas y descargas.
8. En la pestaña **Despliegue institucional**, valide el contenido, confirme la revisión local y genere el ZIP junto con su archivo `.sha256`. Los polígonos espaciales solo se incluyen cuando la opción correspondiente se selecciona expresamente.
9. Cuando exista una ventana institucional autorizada, use **Comprobar conexión** y luego **Transferir y activar actualización**. La GUI valida la identidad del servidor, publica el paquete y confirma qué versión queda activa y si el dashboard responde con HTTP 200. La reversión queda disponible como medida de recuperación.

Para preparar R por primera vez, abra el archivo `.Rproj` del paso 7 y
restaure las dependencias desde la consola de RStudio.

```r
renv::restore(prompt = FALSE)
```

El procesamiento y la activación son decisiones separadas: una ejecución nueva
se conserva en el histórico y no reemplaza los datos aprobados previamente.

La actualización de insumos es una operación manual y controlada, prevista
aproximadamente entre dos y cinco veces al año. El responsable inicia la GUI,
revisa el reporte de calidad y valida el dashboard antes de preparar o publicar
un paquete institucional. No existe una tarea calendarizada que procese o
despliegue datos sin intervención.

## Flujo de actualización segura

El procesador construye los once archivos Parquet y los informes en carpetas
temporales, valida la estructura, las relaciones, los intervalos y las huellas,
y conserva el resultado en `3_output/`. Solo cuando el usuario elige
**Activar datos en el dashboard** se preparan y validan copias para reemplazar
transaccionalmente `dashboard/data/` y `processing/.state/active_reports/`. Si el proceso o la
activación fallan, la publicación anterior continúa disponible.

Cada publicación aprobada registra en `manifest.json` sus conteos, parámetros,
tiempos, versiones y huellas SHA-256. Estas cifras dependen de los insumos y no
se fijan en la documentación pública.

## Empaquetado para el servidor institucional

El empaquetado es una decisión manual posterior a la validación local, no una
consecuencia automática de terminar el procesamiento. La GUI comprueba el
manifiesto aprobado de datos, los hashes de los Parquet y el manifiesto de la
galería antes de habilitar la creación. El resultado contiene `data/`,
`favorites/`, `spatial/` cuando se solicita, `RELEASE.json` y `FILES.sha256`.
También se genera un archivo `.zip.sha256` para comprobar la transferencia.
Los datos activos y el ZIP tienen tamaños distintos. El ZIP comprimido incluye
la galería publicada y, si se eligieron, los límites geográficos. La GUI muestra
el desglose en **Detalles de los datos** y **Detalles del ZIP**.

El paquete vigente y su archivo `.sha256` se guardan en la ruta fija
`internal_deployment/packages/`, dentro de la copia institucional del proyecto
pero excluidos de Git. El nombre incorpora la etiqueta de la publicación activa
y cada creación sustituye de forma transaccional el par anterior administrado
por la herramienta; así se conserva un único paquete listo para desplegar. La
GUI lo selecciona automáticamente en la sección del servidor. No se incluyen
archivos RAW, informes de calidad, código fuente ni imágenes Docker.

La publicación semiautomática utiliza servidor, puerto, usuario y contraseña.
En la primera conexión registra localmente la identidad SSH observada y bloquea
cambios posteriores; la contraseña solo permanece en memoria durante la
operación. Los scripts de administración y los datos particulares de la
infraestructura institucional se distribuyen por canales internos autorizados y
no forman parte del repositorio público.

## Despliegue en Posit Connect

Para desplegar la aplicación con las dependencias congeladas, abra en RStudio el
archivo `dashboard/dashboard_red_otus_2026.Rproj`. Esta acción inicia R dentro de
la carpeta correcta y permite que `dashboard/.Rprofile` active automáticamente
el entorno `renv` antes de generar el paquete de publicación.

En una instalación nueva, ejecute una sola vez:

```r
renv::restore(prompt = FALSE)
stopifnot(renv::status()$synchronized)
```

Después reinicie la sesión de R. Para publicar por consola, ejecute desde la
carpeta `dashboard` con `rsconnect` disponible y una cuenta ya registrada. Use el nombre de cuenta y de servidor
que muestra `rsconnect::accounts()`.

```r
rsconnect::deployApp(
  appDir = ".",
  appName = "dashboard_red_otus_2026",
  account = "<cuenta_posit_connect>",
  server = "<servidor_configurado>"
)
```

Conserve `renv.lock` en el paquete y deje que `rsconnect` use la resolución
predeterminada de dependencias. La opción `dependencyResolution = "library"`
usa la biblioteca instalada en lugar del entorno congelado. Consulte la
[referencia de rsconnect](https://rstudio.github.io/rsconnect/reference/deployApp.html).

En el diálogo de publicación de RStudio deben incluirse `.Rprofile`, `app.R`,
`dashboard_functions.R`, `renv.lock`, `renv/activate.R`, `renv/settings.json`,
`data/`, `spatial/` y `www/`. No se deben
incorporar `processing/`, `processing/.state/`, `1_input/`, `3_output/`, `.Rproj.user/`, `.Rhistory` ni
la biblioteca local `renv/library/`.

## Despliegue institucional

La aplicación también puede ejecutarse mediante Shiny Server en Linux. La
configuración concreta del servidor -contenedores, proxy inverso, HTTPS, DNS,
credenciales, rutas y scripts de actualización- depende de la infraestructura
autorizada por el Instituto y se administra fuera de este repositorio. El código
público no incluye secretos ni datos operativos.

La imagen Docker lleva el código de la aplicación y sus dependencias. El ZIP que
genera la GUI actualiza los datos, la galería y, opcionalmente, los límites
geográficos mediante el actualizador instalado en el servidor.

Antes de declarar estable un despliegue institucional se debe comprobar, en el
servidor de destino, el arranque de la aplicación, WebSocket, filtros, mapas,
galería, descargas, actualización de datos y reversión. Los cambios derivados de
esa validación deben incorporarse mediante una nueva revisión del código y sus
pruebas.

## Validación

Desde la raíz del proyecto:

```powershell
python -m unittest discover -s processing/tests -v
python processing/validate_release.py --output dashboard/data
```

## Documentación

- [Arquitectura de la solución](docs/ARCHITECTURE.md)
- [Flujo de procesamiento](docs/PROCESSING_WORKFLOW.md)
- [Diccionario de datos](docs/DATA_DICTIONARY.md)
- [Manual de operación](docs/OPERATION_MANUAL.md)

## Versionamiento

- Aplicación: **v2026.1.0**
- Estructura de datos: **2.2.0**
- Entorno Python validado: **3.13.11**
- Entorno R bloqueado: **4.5.2**

Durante esta iteración, los ajustes finos y correcciones menores permanecen identificados como `v2026.1.0`. Un cambio de versión se realizará únicamente cuando se defina una nueva iteración funcional.

La rama `legacy/2025` conserva la versión anterior únicamente como referencia
histórica. Esa implementación está deprecada y no debe usarse para nuevas
actualizaciones, despliegues ni desarrollos.

## Responsables

- **Desarrollo:** Cristian C. Acevedo, Ingeniero de Soluciones.
- **Supervisión:** Angélica Diaz Pulido, Investigador Adjunto, Centro Estudios Socioecológicos y Cambio Global, Dirección de Conocimiento, Instituto de Investigación de Recursos Biológicos Alexander von Humboldt.

## Licencia

El código desarrollado para esta solución se distribuye bajo la [Licencia MIT](LICENSE). Los datos, imágenes, marcas, fuentes y recursos de terceros mantienen sus condiciones de uso y atribución originales.

## Información privada

El repositorio público contiene código y documentación. Los CSV, datos procesados, límites geográficos y fotografías están excluidos de Git y deben administrarse únicamente en espacios institucionales autorizados.

La exclusión mediante `.gitignore` evita nuevas incorporaciones, pero no elimina archivos que hayan quedado registrados en commits anteriores. Antes de publicar una actualización del repositorio, se debe revisar su historial y, si la clasificación institucional lo exige, retirar de forma controlada cualquier dato o límite espacial histórico.
