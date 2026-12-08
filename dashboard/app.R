# Dashboard Red OTUS 2026
# Aplicación Shiny unificada para consulta por proyectos y corporaciones.
# Desarrollo: Cristian C. Acevedo, Ingeniero de Soluciones.
# Supervisión: Angélica Diaz Pulido, Investigador Adjunto, Centro Estudios
# Socioecológicos y Cambio Global, Dirección de Conocimiento,
# Instituto de Investigación de Recursos Biológicos Alexander von Humboldt.
# Versión: v2026.1.0. Licencia: MIT; consulte LICENSE en la raíz del proyecto.

# ===============================================================================
# LIBRERÍAS REQUERIDAS
# ===============================================================================

.dashboard_app_packages <- c(
  "arrow", "dplyr", "DT", "ggplot2", "htmltools", "leaflet", "lubridate", "openxlsx", "plotly",
  "scales", "sf", "shiny", "shinydashboard", "shinyjs", "slickR"
)
.dashboard_missing_packages <- .dashboard_app_packages[
  !vapply(.dashboard_app_packages, requireNamespace, logical(1), quietly = TRUE)
]

if (length(.dashboard_missing_packages) > 0) {
  stop(
    "Faltan paquetes requeridos por app.R: ",
    paste(.dashboard_missing_packages, collapse = ", "),
    ". Instálelos antes de iniciar el dashboard.",
    call. = FALSE
  )
}

rm(.dashboard_app_packages, .dashboard_missing_packages)

suppressWarnings(suppressPackageStartupMessages({
  library(shiny)
  library(shinydashboard)
  library(shinyjs)
  library(plotly)
  library(leaflet)
  library(slickR)
  library(DT)
}))

# ===============================================================================
# CONFIGURACIÓN GLOBAL
# ===============================================================================

options(
  plotly.message = FALSE,
  plotly.warning = FALSE,
  plotly.verbose = FALSE
)

# Localiza la carpeta de la aplicación en RStudio, Rscript o Shiny Server.
resolver_directorio_dashboard <- function() {
  archivos_origen <- vapply(
    sys.frames(),
    function(frame) if (is.null(frame$ofile)) "" else as.character(frame$ofile),
    character(1)
  )
  argumento_archivo <- grep("^--file=", commandArgs(FALSE), value = TRUE)
  if (length(argumento_archivo) > 0) {
    archivos_origen <- c(archivos_origen, sub("^--file=", "", argumento_archivo[[1]]))
  }

  candidatos <- c(
    dirname(archivos_origen[nzchar(archivos_origen)]),
    getwd(),
    file.path(getwd(), "dashboard")
  )
  candidatos <- unique(vapply(
    candidatos,
    function(path) normalizePath(path, winslash = "/", mustWork = FALSE),
    character(1)
  ))
  valido <- candidatos[file.exists(file.path(candidatos, "dashboard_functions.R"))]
  if (length(valido) == 0) {
    stop("No fue posible localizar los archivos de la aplicación 2026.", call. = FALSE)
  }
  valido[[1]]
}

.dashboard_dir <- resolver_directorio_dashboard()
source(file.path(.dashboard_dir, "dashboard_functions.R"))

.data_path_config <- Sys.getenv("RED_OTUS_DATA_PATH", unset = "")
if (!nzchar(trimws(.data_path_config))) {
  .data_path_config <- file.path(.dashboard_dir, "data")
} else if (!grepl("^([A-Za-z]:[/\\\\]|/|\\\\\\\\)", .data_path_config)) {
  .data_path_config <- file.path(.dashboard_dir, .data_path_config)
}
.data_path_config <- normalizePath(.data_path_config, winslash = "/", mustWork = FALSE)

options(red_otus.data_path = .data_path_config)

# Valor de respaldo; se reemplaza automáticamente si los insumos incluyen
# `initiative_name`, `nombre_iniciativa` o `iniciativa`.
NOMBRE_INICIATIVA <- "Red OTUS"

# ===============================================================================
# CARGA DE DATOS
# ===============================================================================
eventos_disponibles <- obtener_eventos_disponibles()

if (length(eventos_disponibles) == 0) {
  stop("Datos 2026 no encontrados en: ", getOption("red_otus.data_path"), "\n",
       "Ejecute 2_Iniciar_procesamiento.bat desde la raíz del proyecto.")
}

datos_iniciales <- cargar_datos()

if (is.null(datos_iniciales)) {
  stop("Error crítico al cargar archivos parquet.")
}

intervalos_manifest <- as.integer(unlist(datos_iniciales$manifest$independence_minutes))
intervalos_catalogo <- c(
  "Sin filtro temporal" = 0L,
  "30 minutos" = 30L,
  "1 hora" = 60L,
  "24 horas" = 1440L
)
intervalos_catalogo <- intervalos_catalogo[intervalos_catalogo %in% intervalos_manifest]
if (length(intervalos_catalogo) == 0) stop("La publicación no contiene intervalos de análisis válidos.", call. = FALSE)
intervalos_choices <- stats::setNames(
  c("sin_filtro", "30min", "1h", "24h")[match(intervalos_catalogo, c(0L, 30L, 60L, 1440L))],
  names(intervalos_catalogo)
)
INTERVALO_DEFAULT <- if ("30min" %in% intervalos_choices) "30min" else unname(intervalos_choices[[1]])

for (datos_meta in list(datos_iniciales$projects, datos_iniciales$iavhdata)) {
  columna_iniciativa <- intersect(
    c("initiative_name", "nombre_iniciativa", "iniciativa"),
    names(datos_meta)
  )
  if (length(columna_iniciativa) > 0) {
    candidatos <- as.character(datos_meta[[columna_iniciativa[[1]]]])
    candidatos <- candidatos[!is.na(candidatos) & nzchar(trimws(candidatos))]
    if (length(candidatos) > 0) {
      NOMBRE_INICIATIVA <- trimws(candidatos[[1]])
      break
    }
  }
}
if (!is.null(datos_iniciales$manifest$dashboard_title) &&
    nzchar(trimws(as.character(datos_iniciales$manifest$dashboard_title)))) {
  NOMBRE_INICIATIVA <- trimws(as.character(datos_iniciales$manifest$dashboard_title))
}

# Límite jurisdiccional usado en la vista de corporaciones.
shapefile_path <- file.path(.dashboard_dir, "spatial", "CAR_MPIO.shp")
if (file.exists(shapefile_path)) {
  car_shapefile <- sf::st_read(shapefile_path, quiet = TRUE)
  car_shapefile <- sf::st_transform(car_shapefile, 4326)
} else {
  warning("Shapefile de CARs no encontrado en: ", shapefile_path)
  car_shapefile <- NULL
}

# ===============================================================================
# PREPARACIÓN DE DATOS PARA DASHBOARD
# ===============================================================================

iavhdata <- datos_iniciales$iavhdata
tableSites <- datos_iniciales$tableSites
projects_data <- datos_iniciales$projects
deployments_data <- datos_iniciales$deployments
gold_data <- datos_iniciales$gold

manifest_activo <- datos_iniciales$manifest
fuente_activa <- manifest_activo$source_archive$file
if (is.null(fuente_activa) || !nzchar(trimws(as.character(fuente_activa)))) {
  fuente_activa <- "fuente no registrada"
}
proyectos_activos <- suppressWarnings(as.integer(manifest_activo$project_outcome$published))
if (length(proyectos_activos) != 1 || is.na(proyectos_activos)) {
  proyectos_activos <- length(unique(projects_data$project_id))
}
registros_activos <- suppressWarnings(as.integer(manifest_activo$silver_counts$fact_observation))
if (length(registros_activos) != 1 || is.na(registros_activos)) {
  registros_activos <- nrow(iavhdata)
}
mensaje_dataset_activo <- sprintf(
  paste0(
    "Dashboard Red OTUS listo. Dataset activo: %s · fuente: %s · periodo: %s a %s · ",
    "%s proyectos · %s registros · ejecución: %s."
  ),
  NOMBRE_INICIATIVA,
  fuente_activa,
  manifest_activo$start_date,
  manifest_activo$cutoff_date,
  format(proyectos_activos, big.mark = ".", decimal.mark = ",", scientific = FALSE),
  format(registros_activos, big.mark = ".", decimal.mark = ",", scientific = FALSE),
  manifest_activo$run_id
)
message(mensaje_dataset_activo)
rm(
  manifest_activo, fuente_activa, proyectos_activos, registros_activos,
  mensaje_dataset_activo
)

# Normalizar campos categóricos usados por los filtros.
if ("subproject_name" %in% names(iavhdata)) {
  iavhdata$subproject_name <- as.character(iavhdata$subproject_name)
}

if ("subproject_name" %in% names(tableSites)) {
  tableSites$subproject_name <- as.character(tableSites$subproject_name)
}

if ("subproject_name" %in% names(deployments_data)) {
  deployments_data$subproject_name <- as.character(deployments_data$subproject_name)
}

if ("Corporacion" %in% names(deployments_data)) {
  deployments_data$Corporacion <- as.character(deployments_data$Corporacion)
}

if ("Corporacion" %in% names(iavhdata)) {
  iavhdata$Corporacion <- as.character(iavhdata$Corporacion)
}

if ("Corporacion" %in% names(tableSites)) {
  tableSites$Corporacion <- as.character(tableSites$Corporacion)
}

# Alias requerido por componentes de presentación.
if ("subproject_name" %in% names(iavhdata) && !("evento_muestreo" %in% names(iavhdata))) {
  iavhdata$evento_muestreo <- iavhdata$subproject_name
}

if ("subproject_name" %in% names(tableSites) && !("evento_muestreo" %in% names(tableSites))) {
  tableSites$evento_muestreo <- tableSites$subproject_name
}

# ===============================================================================
# PREPARACIÓN DE SELECTORES UI
# ===============================================================================

# Selector de temporadas de muestreo (subproject_name) - compartido por ambos modos.
# Los identificadores internos conservan el prefijo "evento" por compatibilidad.
if ("subproject_name" %in% names(iavhdata)) {
  eventos_unicos <- unique(as.character(iavhdata$subproject_name))
  eventos_unicos <- eventos_unicos[!is.na(eventos_unicos) & eventos_unicos != ""]
  eventos_unicos <- sort(eventos_unicos, decreasing = TRUE)
} else {
  eventos_unicos <- character(0)
}

eventos_choices <- c(
  setNames("", "-- Seleccione una temporada --"),
  setNames("TODOS", "Todas las temporadas"),
  setNames(eventos_unicos, eventos_unicos)
)

# Selector de corporaciones para la vista territorial.
if ("Corporacion" %in% names(iavhdata)) {
  corporaciones_df <- iavhdata %>%
    dplyr::select(Corporacion) %>%
    dplyr::distinct() %>%
    dplyr::filter(!is.na(Corporacion) & Corporacion != "")

  corporaciones_unicas <- corporaciones_df$Corporacion
  corporaciones_labels <- corporaciones_unicas

  orden <- order(corporaciones_labels)
  corporaciones_unicas <- corporaciones_unicas[orden]
  corporaciones_labels <- corporaciones_labels[orden]
} else if ("departamento" %in% names(tableSites)) {
  # Respaldo para publicaciones históricas sin la columna Corporacion.
  corporaciones_df <- tableSites %>%
    dplyr::select(departamento) %>%
    dplyr::distinct() %>%
    dplyr::filter(!is.na(departamento) & departamento != "")

  corporaciones_unicas <- corporaciones_df$departamento
  corporaciones_labels <- corporaciones_unicas

  orden <- order(corporaciones_labels)
  corporaciones_unicas <- corporaciones_unicas[orden]
  corporaciones_labels <- corporaciones_labels[orden]
} else {
  corporaciones_unicas <- character(0)
  corporaciones_labels <- character(0)
}

corporacion_choices <- c("", "TODAS", corporaciones_unicas)
names(corporacion_choices) <- c("-- Seleccione una corporación --", "Todas las corporaciones", corporaciones_labels)

# Selector de proyectos con etiqueta legible y búsqueda por ID o nombre.
if ("project_id" %in% names(iavhdata) && "project_short_name" %in% names(iavhdata)) {
  proyectos_df <- iavhdata %>%
    dplyr::select(project_id, project_short_name) %>%
    dplyr::distinct() %>%
    dplyr::filter(!is.na(project_id) & !is.na(project_short_name) &
                  project_id != "" & project_short_name != "")

  proyectos_unicos <- proyectos_df$project_id
  proyectos_nombres_busqueda <- gsub("[_-]+", " ", proyectos_df$project_short_name)
  proyectos_nombres_busqueda <- trimws(gsub("\\s+", " ", proyectos_nombres_busqueda))
  proyectos_labels <- paste(proyectos_df$project_id, proyectos_nombres_busqueda, sep = " · ")

  orden <- order(proyectos_labels)
  proyectos_unicos <- proyectos_unicos[orden]
  proyectos_labels <- proyectos_labels[orden]
} else {
  proyectos_unicos <- character(0)
  proyectos_labels <- character(0)
}

project_choices <- c("", "TODOS", proyectos_unicos)
names(project_choices) <- c("-- Seleccione un proyecto --", "Todos los proyectos", proyectos_labels)

# Ajustar numeración de filas si existe columna
if ("row" %in% names(tableSites)) {
  tableSites$row <- tableSites$row + 1
}

# ===============================================================================
# INTERFAZ DE USUARIO (UI)
# ===============================================================================

ayuda_dashboard <- function(id, titulo, texto) {
  panel_id <- paste0("ayuda-", id)
  tags$span(
    class = "dashboard-help",
    tags$button(
      type = "button",
      class = "dashboard-help-trigger",
      popovertarget = panel_id,
      `aria-label` = paste("Ayuda:", titulo),
      tags$span(`aria-hidden` = "true", "ℹ️")
    ),
    tags$span(
      id = panel_id,
      class = "dashboard-help-panel",
      popover = "auto",
      tags$strong(titulo),
      tags$span(texto)
    )
  )
}

body <- dashboardBody(
  # Inicializar shinyjs para control dinámico de UI
  shinyjs::useShinyjs(),

  # CSS personalizado y librerías JavaScript
  tags$head(
    tags$link(rel = "stylesheet", type = "text/css", href = "css/dashboard.css"),
    # Librería html2canvas para captura de pantalla
    tags$script(src = "js/html2canvas.min.js")
  ),

  # ===========================================================================
  # Encabezado
  # ===========================================================================
  # Título del reporte y nombre dinámico de la corporación/proyecto seleccionado
  fluidRow(
    column(12,
      box(
        width = NULL,
        title = NULL,
        tags$div(
          class = "section-box-title",
          tags$h1(
            class = "report-title",
            paste0("Reporte de Datos de Fototrampeo - ", NOMBRE_INICIATIVA)
          ),
          tags$h2(
            class = "report-subtitle",
            uiOutput("entity_label_ui", inline = TRUE),
            uiOutput("project_name", inline = TRUE)
          )
        )
      )
    )
  ),

  # ===========================================================================
  # Parámetros de visualización
  # ===========================================================================

  fluidRow(
    column(12,
      box(
        width = NULL,
        title = "1. Parámetros de visualización",
        class = "filters-section",

        # Alternador de modo: Corporaciones <-> Proyectos
        fluidRow(
          column(12,
            tags$div(
              class = "filter-item mode-toggle-item",
              tags$label(class = "filter-label", `for` = "modo_vista", "Tipo de vista"),
              radioButtons(
                "modo_vista",
                NULL,
                choices = c(
                  "Corporaciones (CAR)" = "corporaciones",
                  "Proyectos" = "proyectos"
                ),
                selected = "corporaciones",
                inline = TRUE
              )
            )
          )
        ),

        fluidRow(
          # Selector de corporación o proyecto según el modo activo.
          column(4,
            tags$div(
              class = "filter-item",
              conditionalPanel(
                condition = "input.modo_vista == 'corporaciones'",
                tags$label(class = "filter-label", `for` = "corporacion", "Corporación ambiental regional (CAR)"),
                tags$div(
                  class = "entity-search-select",
                  selectizeInput(
                    "corporacion",
                    NULL,
                    choices = corporacion_choices,
                    selected = "",  # Inicio sin selección
                    options = list(
                      placeholder = "Escriba una sigla o nombre…",
                      create = FALSE,
                      maxOptions = 1000,
                      closeAfterSelect = TRUE,
                      openOnFocus = TRUE,
                      selectOnTab = TRUE,
                      searchField = c("label", "text", "value")
                    )
                  )
                )
              ),
              conditionalPanel(
                condition = "input.modo_vista == 'proyectos'",
                tags$label(class = "filter-label", `for` = "project", "Proyecto"),
                tags$div(
                  class = "entity-search-select",
                  selectizeInput(
                    "project",
                    NULL,
                    choices = project_choices,
                    selected = "",  # Inicio sin selección
                    options = list(
                      placeholder = "Escriba un ID o nombre…",
                      create = FALSE,
                      maxOptions = 1000,
                      closeAfterSelect = TRUE,
                      openOnFocus = TRUE,
                      selectOnTab = TRUE
                    )
                  )
                )
              )
            )
          ),

          # Selector de temporada de muestreo compartido por ambas vistas.
          column(4,
            tags$div(
              class = "filter-item",
              tags$label(class = "filter-label", `for` = "evento", "Temporada de muestreo"),
              selectInput(
                "evento",
                NULL,
                choices = eventos_choices,
                selected = ""  # Inicio sin selección
              )
            )
          ),

          # Intervalo entre registros independientes compartido por ambas vistas.
          column(4,
            tags$div(
              class = "filter-item",
              tags$div(
                class = "filter-label-row",
                tags$label(
                  class = "filter-label",
                  `for` = "duplicateInterval",
                  "Intervalo entre registros independientes"
                ),
                ayuda_dashboard(
                  "intervalo", "Intervalo entre registros independientes",
                  paste(
                    "Define el tiempo mínimo que debe transcurrir entre registros de una misma especie en un mismo sitio para considerarlos eventos independientes.",
                    "Los registros dentro del intervalo seleccionado se agrupan como una sola detección, lo que ayuda a evitar el conteo repetido de fotografías o detecciones cercanas.",
                    "El intervalo de 30 minutos es una opción frecuente."
                  )
                )
              ),
              selectInput(
                "duplicateInterval",
                NULL,
                choices = intervalos_choices,
                selected = INTERVALO_DEFAULT
              )
            )
          )
        ),

        # Botones de control
        fluidRow(
          column(12,
            tags$div(
              class = "control-buttons-container",
              actionButton(
                "aplicarSeleccion",
                tags$span(class = "button-label", "Aplicar selección"),
                icon = icon("check-circle"),
                class = "btn-primary btn-apply-selection",
                disabled = TRUE  # Iniciar deshabilitado
              ),
              actionButton(
                "limpiarSeleccion",
                tags$span(class = "button-label", "Limpiar selección"),
                icon = icon("times-circle"),
                class = "btn-secondary btn-clear-selection",
                disabled = TRUE  # Iniciar deshabilitado
              )
            )
          )
        )
      )
    )
  ),

  # ===========================================================================
  # Indicadores operacionales y de biodiversidad
  # ===========================================================================
  fluidRow(
    column(12,
      box(
        width = NULL,
        title = "2. Indicadores operacionales y de biodiversidad",
        # Información de la corporación/proyecto (Administrador y Fechas)
        fluidRow(
          column(6,
            tags$div(
              class = "filter-item info-project-meta",
              tags$label(class = "filter-label", "Administrador"),
              tags$div(
                class = "info-text",
                tags$span(class = "info-label", "Datos gestionados por:"),
                tags$h4(class = "info-value", textOutput("collector"))
              )
            )
          ),
          column(6,
            tags$div(
              class = "filter-item info-project-meta",
              tags$label(class = "filter-label", "Rango de fechas"),
              tags$div(
                class = "info-text",
                tags$span(class = "info-label", "Fechas:"),
                tags$h4(class = "info-value", textOutput("dateRange"))
              )
            )
          )
        ),
        # Tabla de indicadores
        uiOutput("indicadores_table_ui"),
        tags$div(
          class = "download-button-container",
          downloadButton(
            "downloadIndicatorsTable",
            "Descargar indicadores en Excel",
            class = "btn-primary btn-sm",
            icon = icon("download")
          ) %>% tagAppendAttributes(disabled = NA)
        )
      )
    )
  ),

  # ===========================================================================
  # Mapa y gráficos de biodiversidad
  # ===========================================================================
  fluidRow(
    column(6,
      box(
        width = NULL,
        class = "box-xl graph-panel",
        title = tags$span(
          "2.1. Mapa de sitios de muestreo",
          ayuda_dashboard(
            "mapa", "Mapa de sitios de muestreo",
            paste(
              "Muestra la ubicación de los sitios de muestreo.",
              "Cada marcador permite consultar información del proyecto, contacto, imágenes, esfuerzo de muestreo y riqueza de especies registradas.",
              "En la vista por corporación, el límite de su jurisdicción se muestra detrás de los marcadores y puede ocultarse desde el control de capas."
            )
          )
        ),
        leafletOutput("map", height = "420px")
      )
    ),
    column(6,
      box(
        width = NULL,
        class = "box-xl graph-panel",
        title = tags$span(
          "2.2. Ocupación de especies",
          ayuda_dashboard(
            "ocupacion", "Ocupación de especies",
            paste(
              "Representa el porcentaje de sitios de muestreo en los que se registró cada especie, con respecto al total de sitios muestreados durante la temporada.",
              "Este indicador ofrece una aproximación a la ocupación espacial observada, pero puede subestimar la ocupación real, ya que la probabilidad de detección no es del 100 %.",
              "Para una temporada se muestra un gráfico de barras; para todas las temporadas, una matriz de color con las cinco temporadas más recientes.",
              "Se presentan las 15 especies con mayor número de registros independientes, ordenadas de mayor a menor ocupación observada.",
              "Un guion indica que no fue posible calcular el valor."
            )
          )
        ),
        plotOutput("occupancyPlot", height = "500px")
      )
    )
  ),

  # Actividad y diurnalidad.
  fluidRow(
    column(6,
      box(
        width = NULL,
        class = "box-xl graph-panel",
        title = tags$span(
          "2.3. Patrón de actividad por hora del día",
          ayuda_dashboard(
            "actividad", "Patrón de actividad por hora del día",
            paste(
              "Agrupa los registros de cada especie según la hora del día en que fueron obtenidos.",
              "Las curvas muestran cómo se distribuyen los registros a lo largo de las 24 horas y permiten identificar los horarios con mayor frecuencia de detecciones y comparar los patrones temporales entre especies.",
              "Estos patrones reflejan la actividad registrada por las cámaras y pueden estar influenciados por la probabilidad de detección."
            )
          )
        ),
        plotlyOutput("activityPattern")
      )
    ),
    column(6,
      box(
        width = NULL,
        class = "box-xl graph-panel",
        title = tags$span(
          "2.4. Diurnalidad de especies",
          ayuda_dashboard(
            "diurnalidad", "Diurnalidad de especies",
            paste(
              "Representa el porcentaje de registros independientes de cada especie que se obtienen durante el periodo diurno (06:00 a. m. a 06:00 p. m.), en relación con el total de registros del día.",
              "La gráfica muestra el promedio de esta proporción diaria: los valores cercanos al 100 % indican una mayor proporción de registros durante el día, mientras que los cercanos al 0 % indican una mayor proporción durante la noche.",
              "Para una temporada se muestra un gráfico de barras; para todas las temporadas, una matriz de color con las cinco temporadas más recientes y las 15 especies principales, ordenadas de mayor a menor diurnalidad promedio.",
              "Un guion indica que no fue posible calcular el valor."
            )
          )
        ),
        plotOutput("diurnalityPlot", height = "500px")
      )
    )
  ),

  # ===========================================================================
  # Ranking de especies
  # ===========================================================================
  fluidRow(
    column(12,
      box(
        width = NULL,
        title = "3. Ranking detallado de especies fotografiadas",
        # Contenedor de tabla con scroll
        tags$div(
          class = "species-table-container",
          DT::dataTableOutput("speciesTable")
        ),
        # Botón de descarga
        tags$div(
          class = "download-button-container",
          downloadButton(
            "downloadSpeciesTable",
            "Descargar ranking de especies en Excel",
            class = "btn-primary btn-sm",
            icon = icon("download")
          ) %>% tagAppendAttributes(disabled = NA)
        )
      )
    )
  ),

  # ===========================================================================
  # Galería de fotografías destacadas
  # ===========================================================================
  fluidRow(
    column(12,
      box(
        width = NULL,
        class = "box-md",
        title = "4. Imágenes destacadas del muestreo",
        uiOutput("galeria_ui")
      )
    )
  ),

  # ===========================================================================
  # Exportación de la vista y de los datos de las visualizaciones
  # ===========================================================================
  fluidRow(
    column(12,
      box(
        width = NULL,
        class = "export-section-compact",
        title = NULL,
        tags$div(
          class = "export-buttons-compact",
          actionButton(
            "captureScreen",
            "Exportar vista como imagen PNG",
            class = "btn-export-compact",
            icon = icon("camera"),
            disabled = TRUE,
            onclick = "window.captureDashboardFromButton && window.captureDashboardFromButton();"
          ),
          downloadButton(
            "downloadVisualData",
            "Descargar datos de las visualizaciones en Excel",
            class = "btn-export-compact",
            icon = icon("download")
          ) %>% tagAppendAttributes(disabled = NA)
        )
      )
    )
  ),

  # ===========================================================================
  # Créditos institucionales
  # ===========================================================================
  # Logos de instituciones colaboradoras
  fluidRow(
    column(12,
      box(
        width = NULL,
        title = NULL,
        class = "footer-logos-box",
        tags$div(
          class = "footer-credits",
          tags$img(
            src = "images/Logos/Logos_instituciones.png",
            alt = "Logos institucionales",
            class = "footer-logos-img"
          ),
          tags$p(
            class = "support-message",
            "Con el apoyo de ",
            tags$strong("Wildlife Insights"),
            " y ",
            tags$strong("Google")
          )
        )
      )
    )
  )
)

# ===============================================================================
# CONFIGURACIÓN DE COMPONENTES
# ===============================================================================

MAX_FAVORITES <- 40                    # Límite de imágenes en carrusel
IMG_PATTERN <- "\\.(jpe?g|png)$"        # Formato de archivos válidos

# ===============================================================================
# LÓGICA DEL SERVIDOR (REACTIVIDAD)
# ===============================================================================

# Coordina filtros, salidas analíticas, descargas y estado de la sesión.
server <- function(input, output, session) {

  # =============================================================================
  # ESTADO REACTIVO GLOBAL
  # =============================================================================

  # Almacena datos filtrados y estado de selección
  datos_actuales <- reactiveValues(
    tableSites = tableSites,
    iavhdata = iavhdata,
    deployments = deployments_data,
    projects = projects_data,
    gold = gold_data,
    datos_filtrados = FALSE
  )

  # Variables de control de filtros aplicados
  evento_aplicado <- reactiveVal("")
  corporacion_aplicada <- reactiveVal("")
  proyecto_aplicado <- reactiveVal("")
  intervalo_aplicado <- reactiveVal(INTERVALO_DEFAULT)
  modo_aplicado <- reactiveVal("corporaciones")
  ejecucion_aplicada <- reactiveVal(0L)

  # Contexto común para nombrar todas las descargas de forma trazable.
  entidad_descarga <- function() {
    modo <- modo_aplicado()
    valor <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (es_seleccion_global_entidad(valor, modo)) {
      return(if (identical(modo, "corporaciones")) "Todas las corporaciones" else "Todos los proyectos")
    }
    if (identical(modo, "proyectos")) {
      nombre <- proyectos_df$project_short_name[as.character(proyectos_df$project_id) == as.character(valor)]
      if (length(nombre) > 0 && !is.na(nombre[[1]]) && nzchar(nombre[[1]])) {
        return(paste0(valor, "_", nombre[[1]]))
      }
    }
    as.character(valor)
  }

  evento_descarga <- function() {
    if (es_seleccion_global_evento(evento_aplicado())) "Todas las temporadas" else as.character(evento_aplicado())
  }

  nombre_descarga <- function(seccion, extension) {
    construir_nombre_descarga(
      seccion = seccion,
      entidad = entidad_descarga(),
      evento = evento_descarga(),
      intervalo = intervalo_aplicado(),
      extension = extension
    )
  }

  parametros_descarga <- function(descripcion) {
    modo <- modo_aplicado()
    data.frame(
      Parametro = c(
        "Producto", "Tipo de vista", "Entidad seleccionada", "Temporada de muestreo",
        "Intervalo entre registros independientes", "Fecha y hora de generación", "Descripción"
      ),
      Valor = c(
        "Dashboard Red OTUS 2026",
        if (identical(modo, "corporaciones")) "Corporaciones (CAR)" else "Proyectos",
        entidad_descarga(),
        evento_descarga(),
        configurar_intervalo_independencia(intervalo_aplicado())$label,
        format(Sys.time(), "%Y-%m-%d %H:%M:%S %Z", tz = "America/Bogota"),
        descripcion
      ),
      stringsAsFactors = FALSE
    )
  }

  seleccion_filtros_valida <- reactive({
    modo <- input$modo_vista
    entidad_valor <- if (identical(modo, "corporaciones")) input$corporacion else input$project

    campos_completos <-
      !is.null(entidad_valor) && length(entidad_valor) == 1 && nzchar(entidad_valor) &&
        !is.null(input$evento) && length(input$evento) == 1 && nzchar(input$evento) &&
        !is.null(input$duplicateInterval) &&
        input$duplicateInterval %in% unname(intervalos_choices)

    if (!campos_completos) return(FALSE)

    # Una selección solo es válida si la combinación real entidad-temporada tiene
    # observaciones. Evita aplicar cruces existentes por separado pero vacíos.
    nrow(filtrar_datos_dashboard(
      datos_actuales$iavhdata,
      modo = modo,
      entidad = entidad_valor,
      evento = input$evento,
      columna_corporacion = "Corporacion"
    )) > 0
  })

  # =============================================================================
  # OBSERVADORES DE LA SELECCIÓN DE TEMPORADA
  # =============================================================================

  # Alternar modo de visualización: reinicia la selección para no mezclar
  # filtros de "corporación" con filtros de "proyecto" entre modos
  observeEvent(input$modo_vista, {
    modo_aplicado(input$modo_vista)
    updateSelectizeInput(session, "corporacion", selected = "", server = FALSE)
    updateSelectizeInput(session, "project", selected = "", server = FALSE)
    updateSelectInput(session, "evento", selected = "")
    updateSelectInput(session, "duplicateInterval", selected = INTERVALO_DEFAULT)

    evento_aplicado("")
    corporacion_aplicada("")
    proyecto_aplicado("")
    intervalo_aplicado(INTERVALO_DEFAULT)
    datos_actuales$datos_filtrados <- FALSE
    shinyjs::disable("aplicarSeleccion")
    shinyjs::disable("limpiarSeleccion")
    shinyjs::disable("downloadSpeciesTable")
    shinyjs::disable("downloadIndicatorsTable")
    shinyjs::disable("downloadVisualData")
    shinyjs::disable("captureScreen")
  }, ignoreInit = TRUE)

  # El catálogo de temporadas depende de la entidad activa. Para selecciones
  # nacionales conserva todas las temporadas publicadas.
  observeEvent(
    list(input$modo_vista, input$corporacion, input$project),
    {
      modo <- input$modo_vista
      entidad_valor <- if (identical(modo, "corporaciones")) input$corporacion else input$project
      eventos_entidad <- character(0)

      if (!is.null(entidad_valor) && nzchar(entidad_valor)) {
        eventos_entidad <- obtener_eventos_entidad(
          datos_actuales$iavhdata,
          modo = modo,
          entidad = entidad_valor
        )
      }

      opciones <- c(
        setNames("", "-- Seleccione una temporada --"),
        if (length(eventos_entidad) > 0) setNames("TODOS", "Todas las temporadas"),
        setNames(eventos_entidad, eventos_entidad)
      )
      seleccionado <- isolate(input$evento)
      if (is.null(seleccionado) || !seleccionado %in% unname(opciones)) seleccionado <- ""
      updateSelectInput(session, "evento", choices = opciones, selected = seleccionado)
    },
    ignoreInit = FALSE
  )

  # Habilitar acciones según el estado de los filtros.
  observe({
    if (seleccion_filtros_valida()) {
      shinyjs::enable("aplicarSeleccion")
    } else {
      shinyjs::disable("aplicarSeleccion")
    }

    modo <- input$modo_vista
    entidad_valor <- if (identical(modo, "corporaciones")) input$corporacion else input$project
    hay_seleccion <-
      (!is.null(entidad_valor) && length(entidad_valor) == 1 && nzchar(entidad_valor)) ||
        (!is.null(input$evento) && length(input$evento) == 1 && nzchar(input$evento)) ||
        (!is.null(input$duplicateInterval) && input$duplicateInterval != INTERVALO_DEFAULT) ||
        isTRUE(datos_actuales$datos_filtrados)
    if (hay_seleccion) {
      shinyjs::enable("limpiarSeleccion")
    } else {
      shinyjs::disable("limpiarSeleccion")
    }
  })

  observe({
    tiene_datos <- datos_actuales$datos_filtrados &&
                   (nrow(subRawData()) > 0 || nrow(subTableData()) > 0)

    if (tiene_datos) {
      shinyjs::enable("downloadSpeciesTable")
      shinyjs::enable("downloadIndicatorsTable")
      shinyjs::enable("downloadVisualData")
      shinyjs::enable("captureScreen")
    } else {
      shinyjs::disable("downloadSpeciesTable")
      shinyjs::disable("downloadIndicatorsTable")
      shinyjs::disable("downloadVisualData")
      shinyjs::disable("captureScreen")
    }
  })

  observeEvent(input$limpiarSeleccion, {
    updateSelectizeInput(session, "corporacion", selected = "", server = FALSE)
    updateSelectizeInput(session, "project", selected = "", server = FALSE)
    updateSelectInput(session, "evento", selected = "")
    updateSelectInput(session, "duplicateInterval", selected = INTERVALO_DEFAULT)

    evento_aplicado("")
    corporacion_aplicada("")
    proyecto_aplicado("")
    intervalo_aplicado(INTERVALO_DEFAULT)
    datos_actuales$datos_filtrados <- FALSE
    shinyjs::disable("aplicarSeleccion")
    shinyjs::disable("limpiarSeleccion")
    shinyjs::disable("downloadSpeciesTable")
    shinyjs::disable("downloadIndicatorsTable")
    shinyjs::disable("downloadVisualData")
    shinyjs::disable("captureScreen")

    showNotification(
      paste0("Selección limpiada. Seleccione ", texto_entidad_articulo(input$modo_vista), " y una temporada."),
      type = "message", duration = 3
    )
  })

  # Botón aplicar selección
  observeEvent(input$aplicarSeleccion, {
    modo <- input$modo_vista
    entidad_valor <- if (identical(modo, "corporaciones")) input$corporacion else input$project

    if (!seleccion_filtros_valida()) {
      showNotification(
        paste0(
          "Seleccione ", texto_entidad_articulo(modo),
          ", una temporada de muestreo y un intervalo válido antes de aplicar."
        ),
        type = "warning", duration = 4
      )
      return()
    }

    modo_aplicado(modo)
    evento_aplicado(input$evento)

    if (identical(modo, "corporaciones")) {
      corporacion_aplicada(input$corporacion)
      proyecto_aplicado("")
    } else {
      proyecto_aplicado(input$project)
      corporacion_aplicada("")
    }

    intervalo_aplicado(input$duplicateInterval)
    ejecucion_aplicada(ejecucion_aplicada() + 1L)
    datos_actuales$datos_filtrados <- TRUE

    interval_name <- configurar_intervalo_independencia(input$duplicateInterval)$label

    entidad_msg <- if (is.null(entidad_valor) || entidad_valor == "" || entidad_valor == valor_todos_entidad(modo)) {
      etiqueta_todos_entidad(modo)
    } else {
      paste0(if (identical(modo, "corporaciones")) "Corporación: " else "Proyecto: ", entidad_valor)
    }

    evento_msg <- if (is.null(input$evento) || input$evento == "" || input$evento == "TODOS") {
      "Todas las temporadas"
    } else {
      paste0("Temporada: ", input$evento)
    }

    showNotification(
      HTML(paste0(
        "<strong>✓ Selección aplicada</strong><br/>",
        entidad_msg, "<br/>", evento_msg, "<br/>",
        "Intervalo: ", interval_name
      )),
      type = "message", duration = 4
    )
  })

  # =============================================================================
  # VARIABLES AUXILIARES REACTIVAS
  # =============================================================================

  # Límites geográficos de Colombia para mapa
  bounds <- data.frame(
    lat = c(1.683247, 12.665921, 1.248316, -4.322823),
    lon = c(-79.137686, -71.675299, -66.744664, -69.937127)
  )

  # =============================================================================
  # DATOS FILTRADOS REACTIVOS
  # =============================================================================
  # Unificados para ambos modos: filtran por Corporacion/departamento (modo
  # "corporaciones") o por project_id (modo "proyectos"), según modo_aplicado().

  # Observaciones filtradas por corporación/proyecto y temporada
  subRawData <- reactive({
    ejecucion_aplicada()
    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (is.null(evento_actual) || is.null(entidad_actual) ||
        (evento_actual == "" && entidad_actual == "")) {
      return(data.frame())
    }

    filtrar_datos_dashboard(
      datos_actuales$iavhdata,
      modo = modo,
      entidad = entidad_actual,
      evento = evento_actual,
      columna_corporacion = "Corporacion"
    )
  })

  subDeploymentsData <- reactive({
    ejecucion_aplicada()
    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (is.null(evento_actual) || is.null(entidad_actual) ||
        (evento_actual == "" && entidad_actual == "")) {
      return(data.frame())
    }

    filtrar_datos_dashboard(
      datos_actuales$deployments,
      modo = modo,
      entidad = entidad_actual,
      evento = evento_actual,
      columna_corporacion = "Corporacion"
    )
  })

  subTableData <- reactive({
    ejecucion_aplicada()
    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (is.null(evento_actual) || is.null(entidad_actual) ||
        (evento_actual == "" && entidad_actual == "")) {
      return(data.frame())
    }

    datos_sitios <- filtrar_datos_dashboard(
      datos_actuales$tableSites,
      modo = modo,
      entidad = entidad_actual,
      evento = evento_actual,
      columna_corporacion = "departamento"
    )

    # Una selección entidad/temporada puede ser válida por separado pero no tener
    # intersección. No fabricar una fila de ceros: los outputs deben reconocer
    # correctamente el estado "sin datos".
    if (nrow(datos_sitios) == 0) {
      return(data.frame())
    }

    nombre_vista <- paste(
      if (es_seleccion_global_entidad(entidad_actual, modo)) {
        etiqueta_todos_entidad(modo)
      } else {
        entidad_actual
      },
      "-",
      if (es_seleccion_global_evento(evento_actual)) {
        "Todas las temporadas"
      } else {
        evento_actual
      }
    )

    consolidar_estadisticas_sitios(datos_sitios, nombre_vista)
  })

  # Reactivo para datos de sitios filtrados (para mapa)
  subSitesData <- reactive({
    ejecucion_aplicada()
    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (is.null(evento_actual) || is.null(entidad_actual) ||
        (evento_actual == "" && entidad_actual == "")) {
      return(data.frame())
    }

    filtrar_datos_dashboard(
      datos_actuales$tableSites,
      modo = modo,
      entidad = entidad_actual,
      evento = evento_actual,
      columna_corporacion = "departamento"
    )
  })

  # =============================================================================
  # SALIDAS ANALÍTICAS
  # =============================================================================

  tabla_especies_datos <- reactive({
    if (nrow(subRawData()) == 0 || nrow(subDeploymentsData()) == 0) {
      return(data.frame())
    }
    tabla_especies_gold(
      datos_actuales$gold$species,
      modo = modo_aplicado(),
      entidad = if (identical(modo_aplicado(), "corporaciones")) corporacion_aplicada() else proyecto_aplicado(),
      evento = evento_aplicado(),
      intervalo_minutos = intervalo_minutos(intervalo_aplicado())
    )
  })

  # Tabla interactiva de especies
  output$speciesTable <- DT::renderDataTable({
    if (nrow(subRawData()) == 0) {
      return(DT::datatable(
        data.frame(Mensaje = paste0("Seleccione ", texto_entidad_articulo(input$modo_vista), " y una temporada para ver el ranking de especies")),
        options = list(dom = 't', ordering = FALSE, searching = FALSE),
        rownames = FALSE,
        selection = 'none'
      ))
    }

    tabla_datos <- tabla_especies_datos()
    columnas_porcentaje <- grep(
      "^(Ocupaci|Frecuencia|Diurnalidad)",
      names(tabla_datos),
      value = TRUE
    )
    columnas_enteras <- setdiff(
      names(tabla_datos)[vapply(tabla_datos, is.numeric, logical(1))],
      columnas_porcentaje
    )
    porcentaje_targets <- as.integer(match(columnas_porcentaje, names(tabla_datos)) - 1L)
    porcentaje_renderer <- DT::JS(
      "function(data, type, row, meta) {",
      "  if (data === null || data === undefined || data === '' || isNaN(Number(data))) {",
      "    var columnTitle = (meta.settings.aoColumns[meta.col].sTitle || '').replace(/<[^>]*>/g, '');",
      "    var message = columnTitle.indexOf('Diurnalidad') === 0 ? 'Sin detecciones en la temporada' : 'Revisar fechas del evento de muestreo';",
      "    var detail = columnTitle.indexOf('Diurnalidad') === 0 ? 'La especie no tiene registros independientes en esta temporada.' : 'Existen detecciones fuera del periodo válido del evento de muestreo.';",
      "    if (type === 'display') return '<span class=\"metric-not-calculable\" title=\"' + detail + '\">' + message + '</span>';",
      "    if (type === 'filter') return message;",
      "    return null;",
      "  }",
      "  var value = Number(data);",
      "  if (type === 'display' || type === 'filter') {",
      "    return (value * 100).toLocaleString('es-CO', {minimumFractionDigits: 2, maximumFractionDigits: 2}) + ' %';",
      "  }",
      "  return value;",
      "}"
    )

    column_definitions <- list(
      list(className = 'dt-center', targets = '_all')
    )
    if (length(porcentaje_targets) > 0) {
      column_definitions <- append(
        column_definitions,
        list(list(targets = porcentaje_targets, render = porcentaje_renderer))
      )
    }

    tabla_dt <- DT::datatable(
      tabla_datos,
      options = list(
        pageLength = nrow(tabla_datos),
        searching = TRUE,
        ordering = TRUE,
        order = list(list(0, 'asc')),  # Ordenar por ranking ascendente
        scrollX = TRUE,
        scrollY = "340px",  # Permite ver al menos cinco especies
        scrollCollapse = FALSE,
        paging = FALSE,
        info = FALSE,
        dom = 'ft',
        columnDefs = column_definitions,
        language = list(
          search = "Buscar:",
          lengthMenu = "Mostrar _MENU_ registros",
          info = "Mostrando _START_ a _END_ de _TOTAL_ especies",
          infoEmpty = "No hay registros disponibles",
          infoFiltered = "(filtrado de _MAX_ especies totales)",
          paginate = list(
            first = "Primero",
            last = "Último",
            `next` = "Siguiente",
            previous = "Anterior"
          ),
          zeroRecords = "No se encontraron especies",
          emptyTable = "No hay datos disponibles en la tabla"
        )
      ),
      rownames = FALSE,
      class = 'cell-border stripe hover',
      selection = 'none'
    )

    if (length(columnas_enteras) > 0) {
      tabla_dt <- tabla_dt %>%
        DT::formatRound(
          columnas_enteras,
          digits = 0,
          mark = ".",
          dec.mark = ","
        )
    }

    tabla_dt
  })

  # Exportación: ranking de especies en Excel
  output$downloadSpeciesTable <- downloadHandler(
    filename = function() {
      nombre_descarga("Ranking_Especies", "xlsx")
    },
    content = function(file) {
      tabla_datos <- preparar_ranking_para_exportacion(tabla_especies_datos())
      shiny::req(nrow(tabla_datos) > 0)
      writeDashboardWorkbook(
        sheets = list("Ranking" = tabla_datos),
        file = file,
        parameters = parametros_descarga(
          paste(
            "Ranking taxonómico con número de imágenes, registros independientes y métricas",
            "de ocupación, frecuencia y diurnalidad por temporada."
          )
        )
      )
    },
    contentType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  )

  # Gráfico: Ocupación de especies
  output$occupancyPlot <- renderPlot({
    if (nrow(subRawData()) == 0) {
      plot.new()
      text(0.5, 0.5, paste0("Seleccione ", texto_entidad_articulo(modo_aplicado()), "\ny una temporada para ver la ocupación de especies"),
           cex = 1.5, col = "#7f8c8d", font = 2)
      return()
    }

    makeSpeciesMetricGraph(
      tabla_especies_datos(),
      metric = "ocupacion",
      selected_event = evento_aplicado(),
      all_events = es_seleccion_global_evento(evento_aplicado()),
      top_n = 15,
      max_events = 5,
      interval_label = configurar_intervalo_independencia(intervalo_aplicado())$label
    )
  })

  # Gráfico: Diurnalidad de especies
  output$diurnalityPlot <- renderPlot({
    if (nrow(subRawData()) == 0) {
      plot.new()
      text(0.5, 0.5, paste0("Seleccione ", texto_entidad_articulo(modo_aplicado()), "\ny una temporada para ver la diurnalidad de especies"),
           cex = 1.5, col = "#7f8c8d", font = 2)
      return()
    }

    makeSpeciesMetricGraph(
      tabla_especies_datos(),
      metric = "diurnalidad",
      selected_event = evento_aplicado(),
      all_events = es_seleccion_global_evento(evento_aplicado()),
      top_n = 15,
      max_events = 5,
      interval_label = configurar_intervalo_independencia(intervalo_aplicado())$label
    )
  })

  # Patrón de actividad interactivo.
  output$activityPattern <- renderPlotly({
    if (nrow(subRawData()) == 0) {
      return(
        plot_ly(type = 'scatter', mode = 'markers') %>%
          layout(
            title = list(text = paste0("Seleccione ", texto_entidad_articulo(input$modo_vista), " y una temporada para ver el patrón de actividad"),
                        font = list(size = 16, color = "#7f8c8d"))
          )
      )
    } else {
      activity_data <- actividad_gold(
        datos_actuales$gold$activity,
        modo = modo_aplicado(),
        entidad = if (identical(modo_aplicado(), "corporaciones")) corporacion_aplicada() else proyecto_aplicado(),
        evento = evento_aplicado(),
        intervalo_minutos = intervalo_minutos(intervalo_aplicado())
      )
      activity_plot_data <- activity_data %>%
        dplyr::group_by(sp_binomial, hour) %>%
        dplyr::summarise(count = sum(count, na.rm = TRUE), .groups = "drop")

      # Capturar la salida de consola al construir el gráfico interactivo.
      invisible(capture.output({
        invisible(capture.output({
          resultado <- suppressMessages(suppressWarnings({
            makeActivityPattern(
              subRawData(),
              top_n = 10,
              interval = 30,
              unit = "minutes",
              interactive = TRUE,
              activity_pattern = activity_plot_data
            )
          }))
        }, type = "message"))
      }, type = "output"))

      resultado
    }
  })

  # Mapa de eventos de muestreo (deployments).
  output$map <- renderLeaflet({
    if (nrow(subRawData()) == 0) {
      leaflet() %>%
        addTiles(options = tileOptions(crossOrigin = TRUE)) %>%
        setView(lng = -74.0721, lat = 4.7110, zoom = 5) %>%
        addControl(html = paste0("<div style='background-color: white; padding: 10px; border-radius: 5px;'>
                          <strong>Seleccione ", texto_entidad_articulo(input$modo_vista), " y una temporada para ver las ubicaciones</strong></div>"),
                   position = "topright")
    } else {
      modo <- modo_aplicado()
      evento_actual <- evento_aplicado()
      entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

      vista_descripcion <- paste(
        if (es_seleccion_global_entidad(entidad_actual, modo)) etiqueta_todos_entidad(modo) else entidad_actual,
        if (es_seleccion_global_evento(evento_actual)) "(todas las temporadas)" else paste0("(temporada ", evento_actual, ")")
      )

      mapa <- makeMapLeaflet(
        subSitesData(),
        subSitesData(),
        bounds,
        vista_descripcion,
        mode = modo
      )

      # Añadir el límite de la corporación seleccionada.
      if (identical(modo, "corporaciones") && !is.null(car_shapefile) &&
          !is.null(entidad_actual) && entidad_actual != "" && entidad_actual != "TODAS") {

        columna_car <- NULL
        if ("NOMBRE_CAR" %in% names(car_shapefile)) {
          columna_car <- "NOMBRE_CAR"
        } else if ("CAR" %in% names(car_shapefile)) {
          columna_car <- "CAR"
        } else if ("Nombre" %in% names(car_shapefile)) {
          columna_car <- "Nombre"
        } else if ("NOMBRE" %in% names(car_shapefile)) {
          columna_car <- "NOMBRE"
        } else if ("corporacion" %in% names(car_shapefile)) {
          columna_car <- "corporacion"
        }

        if (!is.null(columna_car)) {
          car_poligono <- car_shapefile[car_shapefile[[columna_car]] == entidad_actual, ]

          if (nrow(car_poligono) > 0) {
            mapa <- mapa %>%
              addPolygons(
                data = car_poligono,
                fillColor = "#F4A261",
                fillOpacity = 0.18,
                color = "#C96B17",
                weight = 2.5,
                opacity = 0.9,
                dashArray = "6, 5",
                group = "Límite CAR",
                label = paste0("Límite jurisdiccional: ", entidad_actual),
                labelOptions = labelOptions(
                  style = list("font-weight" = "bold", "font-size" = "14px"),
                  textsize = "14px",
                  direction = "auto"
                ),
                highlightOptions = highlightOptions(
                  weight = 3.5,
                  color = "#9A4B0D",
                  fillOpacity = 0.24,
                  bringToFront = FALSE
                ),
                options = pathOptions(
                  pane = "car-polygons",
                  bubblingMouseEvents = FALSE
                )
              ) %>%
              addLayersControl(
                overlayGroups = c("Límite CAR"),
                options = layersControlOptions(collapsed = FALSE)
              )
          }
        }
      }

      mapa
    }
  })

  # Selector de imágenes favoritas para galería
  favorite_images <- reactive({
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    www_root <- normalizePath(
      file.path(.dashboard_dir, "www"),
      winslash = "/",
      mustWork = FALSE
    )
    favorites_root <- file.path(www_root, "images", "favorites")
    rutas_web <- function(paths) {
      paths <- paths[file.exists(paths)]
      if (length(paths) == 0) return(character(0))
      paths <- normalizePath(paths, winslash = "/", mustWork = FALSE)
      prefix <- paste0(www_root, "/")
      paths <- paths[startsWith(paths, prefix)]
      substring(paths, nchar(prefix) + 1L)
    }

    # En vistas consolidadas se usa General. En proyectos se usa la carpeta
    # project_id; en corporaciones se reúnen las carpetas de sus proyectos.
    project_ids <- if (identical(modo, "corporaciones") &&
                       !es_seleccion_global_entidad(entidad_actual, modo)) {
      datos <- subRawData()
      if (nrow(datos) > 0 && "project_id" %in% names(datos)) datos$project_id else character(0)
    } else {
      character(0)
    }

    imgs <- listar_imagenes_galeria(
      favorites_root = favorites_root,
      modo = modo,
      entidad = entidad_actual,
      project_ids = project_ids,
      pattern = IMG_PATTERN
    )
    rutas_web(imgs)
  })

  # UI condicional para galería de imágenes
  output$galeria_ui <- renderUI({
    if (!datos_actuales$datos_filtrados || nrow(subRawData()) == 0) {
      return(
        tags$div(
          style = "text-align: center; padding: 80px 20px; color: #7f8c8d;",
          tags$p(
            style = "font-size: 16px; margin: 0;",
            paste0("Seleccione ", texto_entidad_articulo(input$modo_vista), " y una temporada para ver las imágenes destacadas")
          )
        )
      )
    } else {
      imgs <- favorite_images()

      if (is.null(imgs) || length(imgs) == 0) {
        modo <- modo_aplicado()
        entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()
        instruccion <- if (es_seleccion_global_entidad(entidad_actual, modo)) {
          "Agregue archivos JPG, JPEG o PNG en dashboard/www/images/favorites/General."
        } else if (identical(modo, "proyectos")) {
          paste0(
            "Aún no hay imágenes cargadas para este proyecto. Cree la carpeta ",
            "dashboard/www/images/favorites/", entidad_actual,
            " y agregue allí archivos JPG, JPEG o PNG."
          )
        } else {
          ids <- sort(unique(as.character(subRawData()$project_id)))
          ids <- ids[!is.na(ids) & nzchar(ids)]
          detalle <- if (length(ids) > 0) paste(ids, collapse = ", ") else "los proyectos asociados"
          paste0(
            "Aún no hay imágenes cargadas para los proyectos de esta corporación. ",
            "Agregue archivos JPG, JPEG o PNG en carpetas nombradas con estos project_id: ",
            detalle, "."
          )
        }
        return(
          tags$div(
            style = "text-align: center; padding: 80px 20px; color: #7f8c8d;",
            tags$p(
              style = "font-size: 16px; margin-bottom: 10px;",
              "📷 No hay imágenes destacadas disponibles para esta selección"
            ),
            tags$p(
              style = "font-size: 14px; color: #95a5a6; margin: 0;",
              instruccion
            )
          )
        )
      } else {
        return(slickROutput("cameraTrapImages", height = "240px"))
      }
    }
  })

  output$cameraTrapImages <- renderSlickR({
    imgs <- favorite_images()

    if (is.null(imgs) || length(imgs) == 0) {
      return(NULL)
    }

    imgs_existentes <- imgs[file.exists(file.path(.dashboard_dir, "www", imgs))]

    if (length(imgs_existentes) == 0) {
      return(NULL)
    }

    if (length(imgs_existentes) > MAX_FAVORITES) {
      imgs_existentes <- sample(imgs_existentes, MAX_FAVORITES)
    }

    tryCatch({
      slickR::slickR(imgs_existentes, slideId = "favoriteSlider") +
        slickR::settings(
          slidesToShow = 5,
          slidesToScroll = 5,
          autoplay = TRUE,
          autoplaySpeed = 4000,
          dots = TRUE,
          arrows = TRUE,
          adaptiveHeight = FALSE,
          infinite = TRUE,
          pauseOnHover = TRUE
        )
    }, error = function(e) {
      message("Error al crear carrusel: ", e$message)
      return(NULL)
    })
  })

  # =============================================================================
  # METADATOS
  # =============================================================================

  # Etiqueta del encabezado ("Corporación: " / "Proyecto: "), refleja el modo
  # activo en vivo (no requiere haber aplicado la selección)
  output$entity_label_ui <- renderUI({
    tags$strong(if (identical(input$modo_vista, "corporaciones")) "Corporación: " else "Proyecto: ")
  })

  # Administrador / Colector de la corporación o proyecto
  output$collector <- renderText({
    if (nrow(subTableData()) == 0) {
      return("–")
    }

    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    if (is.null(entidad_actual) || entidad_actual == "" || entidad_actual == valor_todos_entidad(modo)) {
      return(if (identical(modo, "corporaciones")) "Múltiples corporaciones - escala nacional" else "Múltiples proyectos - escala nacional")
    }

    if (identical(modo, "corporaciones")) {
      # Mostrar el nombre de la corporación seleccionada
      return(as.character(entidad_actual))
    }

    # Modo proyectos: buscar project_admin en projects_data
    project_admin <- datos_actuales$projects %>%
      dplyr::filter(as.character(project_id) == as.character(entidad_actual)) %>%
      dplyr::pull(project_admin) %>%
      unique() %>%
      head(1)

    # Si existe project_admin, mostrarlo; si no, mostrar colector desde tableSites
    if (length(project_admin) > 0 && !is.na(project_admin) && project_admin != "") {
      return(as.character(project_admin))
    } else {
      return(paste0(subTableData()$collector))
    }
  })

  # Rango temporal del muestreo
  output$dateRange <- renderText({
    if (nrow(subRawData()) == 0) {
      return("–")
    }
    d <- extract_date_ymd(subRawData())
    if (!length(d) || all(is.na(d))) return("–")
    paste0(
      formatear_fecha_es(min(d, na.rm = TRUE)),
      " a ",
      formatear_fecha_es(max(d, na.rm = TRUE))
    )
  })

  output$project_name <- renderUI({
    if (!isTRUE(datos_actuales$datos_filtrados) || nrow(subRawData()) == 0) {
      modo_pendiente <- input$modo_vista
      return(tags$span(
        style = "text-align: center !important; display: inline; color: #7f8c8d;",
        paste0(
          "Por favor seleccione ", texto_entidad_articulo(modo_pendiente),
          " y una temporada para visualizar datos"
        )
      ))
    }

    modo <- modo_aplicado()
    evento_actual <- evento_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    # Generar título descriptivo según filtros activos
    if (identical(modo, "corporaciones")) {
      titulo_entidad <- if (is.null(entidad_actual) || entidad_actual == "" || entidad_actual == "TODAS") {
        "Todas las corporaciones"
      } else {
        entidad_actual  # Mostrar nombre de la CAR (ej: "CORPOCALDAS")
      }
    } else {
      titulo_entidad <- if (is.null(entidad_actual) || entidad_actual == "" || entidad_actual == "TODOS") {
        "Todos los proyectos"
      } else {
        # Buscar el nombre del proyecto seleccionado
        if ("project_id" %in% names(iavhdata) && "project_short_name" %in% names(iavhdata)) {
          nombre <- iavhdata %>%
            dplyr::filter(as.character(project_id) == as.character(entidad_actual)) %>%
            dplyr::pull(project_short_name) %>%
            unique() %>%
            head(1)
          if (length(nombre) > 0) paste0(entidad_actual, "_", nombre) else entidad_actual
        } else {
          entidad_actual
        }
      }
    }

    # Identificador de la temporada aplicada.
    titulo_evento <- if (is.null(evento_actual) || evento_actual == "" || evento_actual == "TODOS") {
      "Todas las temporadas"
    } else {
      evento_actual
    }

    # La corporación se añade al título de la vista por proyecto.
    dpto <- ""
    if (identical(modo, "proyectos")) {
      mostrar_dpto <- !(es_seleccion_global_entidad(entidad_actual, modo) &&
                         es_seleccion_global_evento(evento_actual))
      if (mostrar_dpto && !is.null(subTableData()$departamento) && nrow(subTableData()) > 0) {
        dpto <- paste0(", ", subTableData()$departamento)
      }
    }

    tags$span(
      style = "text-align: center !important; display: inline;",
      paste0(titulo_entidad, " - ", titulo_evento, dpto)
    )
  })

  # =============================================================================
  # INDICADORES
  # =============================================================================
  # Indicadores por temporada y consolidado.

  output$indicadores_table_ui <- renderUI({
    tagList(
      tags$div(
        style = "overflow-x: auto; margin-bottom: 10px;",
        DT::dataTableOutput("indicadores_consolidado_table")
      )
    )
  })

  tabla_indicadores_datos <- reactive({
    if (!datos_actuales$datos_filtrados) {
      return(NULL)
    }

    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    tabla_indicadores_gold(
      datos_actuales$gold$indicators,
      modo = modo,
      entidad = entidad_actual,
      evento = evento_actual,
      intervalo_minutos = intervalo_minutos(intervalo_aplicado())
    )
  })

  # Tabla DT con indicadores por período
  output$indicadores_consolidado_table <- DT::renderDataTable({
    evento_actual <- evento_aplicado()
    modo <- modo_aplicado()
    entidad_actual <- if (identical(modo, "corporaciones")) corporacion_aplicada() else proyecto_aplicado()

    # Validar si hay selección
    if (is.null(evento_actual) || is.null(entidad_actual) ||
        (evento_actual == "" && entidad_actual == "")) {
      mensaje_df <- data.frame(
        Mensaje = paste0("Seleccione ", texto_entidad_articulo(modo), " y una temporada para ver los indicadores consolidados")
      )
      return(DT::datatable(
        mensaje_df,
        options = list(
          dom = 't',
          ordering = FALSE,
          paging = FALSE,
          info = FALSE
        ),
        rownames = FALSE,
        colnames = c("Sin seleccion" = "Mensaje"),
        selection = 'none'
      ))
    }

    tabla_periodos <- tabla_indicadores_datos()

    # Detectar si solo hay 1 período (sin fila CONSOLIDADO)
    num_filas <- nrow(tabla_periodos)

    # Una temporada: indicadores en una sola fila.
    if (num_filas == 1 && !es_seleccion_global_evento(evento_actual)) {
      # Eliminar columna Periodo para la vista de una temporada específica
      tabla_sin_periodo <- tabla_periodos %>% dplyr::select(-Periodo)
      names(tabla_sin_periodo) <- c(
        "Imágenes", "Registros independientes", "Eventos de muestreo", "Trampas/noche", "Especies", "Mamíferos",
        "Aves", "Hill 1", "Hill 2", "Hill 3"
      )

      return(DT::datatable(
        tabla_sin_periodo,
        options = list(
          pageLength = 1,
          searching = FALSE,
          ordering = FALSE,
          paging = FALSE,
          info = FALSE,
          dom = 't',
          scrollX = FALSE,
          scrollY = FALSE,
          autoWidth = TRUE,
          columnDefs = list(
            list(className = 'dt-center', targets = 0:9)
          )
        ),
        rownames = FALSE,
        class = 'cell-border stripe hover compact',
        selection = 'none'
      ) %>%
        DT::formatStyle(
          columns = 1:7,
          textAlign = 'center'
        ) %>%
        DT::formatCurrency(1:7,
                           currency = "",
                           digits = 0,
                           mark = ".",
                           dec.mark = ",") %>%
        DT::formatRound(8:10,
                        digits = 2,
                        mark = ".",
                        dec.mark = ","))
    }

    # Todas las temporadas: detalle por temporada y consolidado.
    tabla_periodos_vista <- tabla_periodos
    names(tabla_periodos_vista) <- c(
      "Temporada", "Imágenes", "Registros independientes", "Eventos de muestreo", "Trampas/noche", "Especies",
      "Mamíferos", "Aves", "Hill 1", "Hill 2", "Hill 3"
    )
    DT::datatable(
      tabla_periodos_vista,
      options = list(
        pageLength = nrow(tabla_periodos),
        searching = FALSE,
        ordering = FALSE,
        paging = FALSE,
        info = FALSE,
        dom = 't',
        scrollX = FALSE,
        scrollY = FALSE,
        autoWidth = TRUE,
        columnDefs = list(
          list(className = 'dt-center', targets = 1:10),
          list(className = 'dt-left', targets = 0),
          list(width = '11%', targets = 0),
          list(width = '12%', targets = 3),
          list(width = '8.55%', targets = c(1:2, 4:10))
        ),
        language = list(
          emptyTable = "No hay datos disponibles",
          zeroRecords = "No se encontraron temporadas"
        )
      ),
      rownames = FALSE,
      class = 'cell-border stripe hover compact',
      selection = 'none'
    ) %>%
      DT::formatStyle(
        1,
        target = 'row',
        fontWeight = DT::styleEqual('CONSOLIDADO', 'bold'),
        backgroundColor = DT::styleEqual('CONSOLIDADO', '#e8f4f8'),
        color = DT::styleEqual('CONSOLIDADO', '#1a5490')
      ) %>%
      DT::formatCurrency(2:8,
                         currency = "",
                         digits = 0,
                         mark = ".",
                         dec.mark = ",") %>%
      DT::formatRound(9:11,
                      digits = 2,
                      mark = ".",
                      dec.mark = ",")
  })

  output$downloadIndicatorsTable <- downloadHandler(
    filename = function() {
      nombre_descarga("Indicadores", "xlsx")
    },
    content = function(file) {
      tabla_exportar <- tabla_indicadores_datos()
      shiny::req(!is.null(tabla_exportar), nrow(tabla_exportar) > 0)
      names(tabla_exportar)[c(1L, 4L)] <- c("Temporada", "Eventos de muestreo")
      writeDashboardWorkbook(
        sheets = list("Indicadores" = tabla_exportar),
        file = file,
        parameters = parametros_descarga(
          "Indicadores operacionales y de biodiversidad para la selección aplicada en el dashboard."
        )
      )
    },
    contentType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  )

  # Datos consolidados de las cuatro visualizaciones. Cada reactivo reutiliza
  # exactamente los filtros, intervalos y límites empleados en pantalla.
  datos_metrica_exportacion <- function(metrica) {
    datos <- prepareSpeciesMetricData(
      species_table = tabla_especies_datos(),
      metric = metrica,
      selected_event = evento_aplicado(),
      all_events = es_seleccion_global_evento(evento_aplicado()),
      top_n = 15,
      max_events = 5
    )
    if (nrow(datos) == 0) return(data.frame())

    datos %>%
      dplyr::transmute(
        Ranking = as.integer(Ranking),
        Especie = as.character(Especie),
        Temporada = as.character(Evento),
        Valor = as.numeric(Valor),
        Estado = as.character(Estado)
      ) %>%
      dplyr::arrange(Ranking, dplyr::desc(Temporada))
  }

  datos_actividad_exportacion <- reactive({
    datos <- actividad_gold(
      datos_actuales$gold$activity,
      modo = modo_aplicado(),
      entidad = if (identical(modo_aplicado(), "corporaciones")) corporacion_aplicada() else proyecto_aplicado(),
      evento = evento_aplicado(),
      intervalo_minutos = intervalo_minutos(intervalo_aplicado())
    )
    if (nrow(datos) == 0) return(data.frame())

    datos %>%
      dplyr::transmute(
        Especie = as.character(sp_binomial),
        Temporada = as.character(subproject_name),
        Hora = as.integer(hour),
        Registros_independientes = as.integer(count),
        Ranking = as.integer(ranking)
      ) %>%
      dplyr::arrange(Ranking, Especie, Temporada, Hora)
  })

  datos_mapa_exportacion <- reactive({
    datos <- subSitesData()
    if (nrow(datos) == 0) return(data.frame())

    datos %>%
      dplyr::transmute(
        Proyecto_ID = as.character(project_id),
        Proyecto = as.character(project_short_name),
        Temporada = as.character(subproject_name),
        `ID del evento de muestreo` = as.character(site_name),
        Corporacion = as.character(departamento),
        Administrador = as.character(project_admin),
        Email = as.character(project_admin_email),
        Imagenes = as.integer(n),
        `Trampas/noche` = as.numeric(effort),
        Especies = as.integer(ospTot),
        Mamiferos = as.integer(ospMamiferos),
        Aves = as.integer(ospAves)
      ) %>%
      dplyr::arrange(Temporada, Proyecto_ID, `ID del evento de muestreo`)
  })

  output$downloadVisualData <- downloadHandler(
    filename = function() {
      nombre_descarga("Datos_visualizaciones", "xlsx")
    },
    content = function(file) {
      hojas <- list(
        "Mapa" = datos_mapa_exportacion(),
        "Ocupacion" = datos_metrica_exportacion("ocupacion"),
        "Patron actividad" = datos_actividad_exportacion(),
        "Diurnalidad" = datos_metrica_exportacion("diurnalidad")
      )
      writeVisualizationWorkbook(
        hojas,
        file,
        parameters = parametros_descarga(
          "Datos que sustentan el mapa y las visualizaciones de ocupación, actividad horaria y diurnalidad."
        )
      )
    },
    contentType = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
  )

  # =============================================================================
  # EXPORTACIÓN
  # =============================================================================

  observeEvent(input$capture_status, {
    if (grepl("^error:", input$capture_status)) {
      showNotification(
        paste("Error al capturar dashboard:", gsub("^error: ", "", input$capture_status)),
        type = "error",
        duration = 5
      )
    } else if (input$capture_status == "exitoso") {
      showNotification(
        "Dashboard exportado exitosamente como imagen PNG",
        type = "message",
        duration = 3
      )
    }
  }, ignoreInit = TRUE)
}

# ===============================================================================
# CÓDIGO JAVASCRIPT: CAPTURA DE PANTALLA CON HTML2CANVAS
# ===============================================================================
# Captura solo el contenido, congela las animaciones de Leaflet y libera el
# objeto de descarga después de que el navegador lo haya consumido.
# ===============================================================================

js_capture <- "
var dashboardCaptureInProgress = false;

function collectLeafletLayouts() {
  var selectors = [
    '.leaflet-tile',
    '.leaflet-pane > svg',
    '.leaflet-pane > canvas',
    '.leaflet-marker-icon',
    '.leaflet-marker-shadow'
  ];

  return Array.from(document.querySelectorAll('.leaflet-container')).map(function(map) {
    var mapRect = map.getBoundingClientRect();
    var elements = {};
    selectors.forEach(function(selector) {
      elements[selector] = Array.from(map.querySelectorAll(selector)).map(function(element) {
        var rect = element.getBoundingClientRect();
        var layout = {
          left: rect.left - mapRect.left,
          top: rect.top - mapRect.top,
          width: rect.width,
          height: rect.height
        };
        if (element.tagName.toLowerCase() === 'svg') {
          var svgCopy = element.cloneNode(true);
          svgCopy.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
          // La posición ya se conserva mediante getBoundingClientRect().
          // Eliminar la traslación de Leaflet evita aplicarla dos veces al
          // convertir el SVG en una imagen para html2canvas.
          svgCopy.classList.remove('leaflet-zoom-animated');
          svgCopy.style.transform = 'none';
          svgCopy.style.webkitTransform = 'none';
          layout.snapshot = 'data:image/svg+xml;charset=utf-8,' +
            encodeURIComponent(new XMLSerializer().serializeToString(svgCopy));
        } else if (element.tagName.toLowerCase() === 'canvas') {
          try { layout.snapshot = element.toDataURL('image/png'); } catch (canvasError) {}
        }
        return layout;
      });
    });
    return {elements: elements};
  });
}

function normalizeLeafletClone(clonedDocument, layouts) {
  var clonedMaps = clonedDocument.querySelectorAll('.leaflet-container');
  clonedMaps.forEach(function(map, mapIndex) {
    var layout = layouts[mapIndex];
    if (!layout) return;

    map.querySelectorAll('.leaflet-map-pane, .leaflet-pane').forEach(function(pane) {
      pane.style.transform = 'none';
    });

    Object.keys(layout.elements).forEach(function(selector) {
      var clonedElements = map.querySelectorAll(selector);
      layout.elements[selector].forEach(function(position, index) {
        var element = clonedElements[index];
        if (!element) return;
        if (position.snapshot) {
          var snapshot = clonedDocument.createElement('img');
          snapshot.src = position.snapshot;
          snapshot.alt = '';
          snapshot.style.position = 'absolute';
          snapshot.style.left = position.left + 'px';
          snapshot.style.top = position.top + 'px';
          snapshot.style.width = position.width + 'px';
          snapshot.style.height = position.height + 'px';
          snapshot.style.maxWidth = 'none';
          snapshot.style.margin = '0';
          snapshot.style.pointerEvents = 'none';
          element.replaceWith(snapshot);
          return;
        }
        element.style.transform = 'none';
        element.style.left = position.left + 'px';
        element.style.top = position.top + 'px';
        element.style.margin = '0';
        if (element.tagName === 'svg' || element.tagName === 'canvas') {
          element.style.width = position.width + 'px';
          element.style.height = position.height + 'px';
        }
      });
    });
  });
}

function executeDashboardCapture(message) {
  Shiny.setInputValue('capture_status', 'iniciando', {priority: 'event'});
  var target = document.querySelector('.content-wrapper') || document.body;
  var button = document.getElementById('captureScreen');
  var originalScrollY = window.scrollY;

  if (dashboardCaptureInProgress) return;

  if (typeof html2canvas !== 'function') {
    Shiny.setInputValue('capture_status', 'error: La librería de captura no está disponible', {priority: 'event'});
    return;
  }

  dashboardCaptureInProgress = true;
  if (button) button.classList.add('capture-in-progress');
  document.documentElement.classList.add('dashboard-capture-mode');
  window.dispatchEvent(new Event('resize'));
  try {
    var leafletWidget = window.HTMLWidgets && HTMLWidgets.find('#map');
    if (leafletWidget && typeof leafletWidget.getMap === 'function') {
      leafletWidget.getMap().invalidateSize(false);
    }
  } catch (leafletError) {
    console.warn('No fue posible recalcular el tamaño del mapa antes de exportar.', leafletError);
  }

  setTimeout(function() {
    Shiny.setInputValue('capture_status', 'capturando', {priority: 'event'});
    var leafletLayouts = collectLeafletLayouts();

    html2canvas(target, {
      scale: 1,
      useCORS: true,
      allowTaint: false,
      logging: false,
      backgroundColor: '#ecf0f5',
      imageTimeout: 15000,
      removeContainer: true,
      width: target.scrollWidth,
      height: target.scrollHeight,
      windowWidth: document.documentElement.clientWidth,
      windowHeight: target.scrollHeight,
      scrollX: 0,
      scrollY: -originalScrollY,
      onclone: function(clonedDocument) {
        clonedDocument.documentElement.classList.add('dashboard-capture-mode');
        clonedDocument.querySelectorAll('.leaflet-container').forEach(function(map) {
          map.classList.remove('leaflet-fade-anim', 'leaflet-zoom-anim');
        });
        normalizeLeafletClone(clonedDocument, leafletLayouts);
      }
    }).then(function(canvas) {
      canvas.toBlob(function(blob) {
        if (blob) {
          var url = URL.createObjectURL(blob);
          var link = document.createElement('a');
          link.download = message.filename + '.png';
          link.href = url;
          link.style.display = 'none';
          document.body.appendChild(link);
          link.click();
          setTimeout(function() {
            link.remove();
            URL.revokeObjectURL(url);
          }, 1500);
          Shiny.setInputValue('capture_status', 'exitoso', {priority: 'event'});
        } else {
          Shiny.setInputValue('capture_status', 'error: No se pudo generar imagen', {priority: 'event'});
        }
      }, 'image/png');
    }).catch(function(error) {
      console.error('Error al exportar el dashboard:', error);
      Shiny.setInputValue('capture_status', 'error: ' + error.message, {priority: 'event'});
    }).finally(function() {
      document.documentElement.classList.remove('dashboard-capture-mode');
      dashboardCaptureInProgress = false;
      if (button) button.classList.remove('capture-in-progress');
    });
  }, 900);
}

window.captureDashboardFromButton = function() {
  function safePart(value, fallback) {
    value = String(value || fallback)
      .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
      .replace(/[<>:\"/\\\\|?*]/g, '_')
      .replace(/\\s+/g, ' ')
      .trim()
      .replace(/[. ]+$/g, '');
    return value || fallback;
  }
  function selectedText(element, fallback) {
    if (!element || element.selectedIndex < 0 || !element.options) return fallback;
    return element.options[element.selectedIndex].text || element.value || fallback;
  }
  var modeInput = document.querySelector('input[name=\"modo_vista\"]:checked');
  var mode = modeInput ? modeInput.value : 'corporaciones';
  var entityInput = document.getElementById(mode === 'corporaciones' ? 'corporacion' : 'project');
  var eventInput = document.getElementById('evento');
  var intervalInput = document.getElementById('duplicateInterval');
  var entity = safePart(selectedText(entityInput, 'Entidad'), 'Entidad');
  var eventName = safePart(selectedText(eventInput, 'Temporada'), 'Temporada');
  var intervalName = safePart(intervalInput && intervalInput.value, 'intervalo');
  var now = new Date();
  var stamp = String(now.getDate()).padStart(2, '0') + '_' +
    String(now.getMonth() + 1).padStart(2, '0') + '_' +
    now.getFullYear().toString() + '-' +
    String(now.getHours()).padStart(2, '0') + '_' +
    String(now.getMinutes()).padStart(2, '0');
  executeDashboardCapture({
    filename: 'Dashboard-' + entity + '-' + eventName + '-' + intervalName + '-' + stamp
  });
};
"

# ===============================================================================
# INICIALIZACIÓN DE LA APLICACIÓN SHINY
# ===============================================================================

shinyApp(
  ui = dashboardPage(
    dashboardHeader(disable = TRUE),
    dashboardSidebar(disable = TRUE),
    # El controlador debe vivir dentro del body para que el navegador lo
    # ejecute; como hermano de dashboardPage solo aparecía en el DOM.
    htmltools::tagAppendChild(body, tags$script(HTML(js_capture)))
  ),
  server = server
)
