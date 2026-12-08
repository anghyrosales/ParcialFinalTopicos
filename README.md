# Opinómetro + Agente IA (proyecto final individual)

Aplicación web para clasificar el sentimiento de reseñas de hoteles en español,
ahora con un **agente de IA** que usa ese clasificador como herramienta.
Proyecto final individual de Tópicos y Programación Avanzada.

**Versión del proyecto base:** etiqueta `base-parcial1` = commit `a687f36` de la
rama `anghy` del repositorio grupal del primer parcial
(github.com/keny123x/proyecto_nlp_cascada). Todo lo posterior a esa etiqueta es
trabajo individual: `git log base-parcial1..HEAD`.

## El agente: asistente de respuesta a reseñas

**Caso de uso.** El encargado de un hotel pega la reseña de un huésped. El agente
consulta el clasificador del primer parcial y entrega un resultado verificable:
sentimiento y probabilidad reales del modelo, aspectos mencionados y un borrador
de respuesta para el huésped. También resume lotes de reseñas y responde
preguntas sobre la precisión del modelo. Si falta la reseña, la pide; si la
solicitud no es de su dominio, la rechaza.

```text
mensaje ─► validación ─► ROUTER (LLM rápido, salida estructurada)
                           ├─ resena ─► especialista ─tool use─► clasificar_resena ─► API :8000 /predict
                           │              └─► compuerta (prob < 0.6 = CORTE) ─► LLM: aspectos ─► LLM: borrador
                           ├─ lote ───► especialista ─tool use─► clasificar_lote ──► API :8000 /predict/lote
                           ├─ metricas ► especialista ─tool use─► consultar_metricas ► API :8000 /metrics
                           ├─ falta_informacion ─► pregunta al usuario
                           └─ fuera_de_alcance ─► rechazo
               traza JSONL: ruta, decisiones del LLM, herramientas, resultados, errores
```

| Patrón | Dónde interviene |
|---|---|
| Router y especialistas | `agente/llm.py` (`enrutar`) y `AgenteResenas.atender` en `agente/agente.py` |
| Tool use | `agente/herramientas.py` y `AgenteResenas._bucle_herramientas` |
| Prompt chaining | `AgenteResenas._ruta_resena`: clasificador → compuerta → aspectos → borrador |

**Límites.** Mensaje de hasta 6000 caracteres; los argumentos de las
herramientas se validan con las mismas reglas que la API; cada ruta solo ve sus
herramientas; como máximo 4 llamadas a herramientas y 4 vueltas del LLM por
ejecución. Con confianza del router menor que 0.6 el agente pide aclaración.
En la ruta «resena», si la probabilidad del clasificador es menor que 0.6
(`UMBRAL_CORTE_CADENA`), la compuerta corta la cadena: no se extraen aspectos ni
se redacta borrador, y el corte queda en la traza.

Entre 0.6 y 0.7 (`UMBRAL_PROBABILIDAD_AMBIGUA`) la cadena continúa, pero el
borrador trata la reseña como una posible opinión mixta.

**Registro.** Cada ejecución guarda `agente/trazas/<run_id>.jsonl` y la devuelve
en la respuesta; el panel «Asistente» la muestra como línea de tiempo en
«Cómo lo resolvió el agente».

### Configuración del agente

Las variables se leen del entorno de la terminal donde se inicia el agente
(valores por defecto en `agente/config.py`; ejemplo en `agente/.env.example`):

| Variable | Por defecto | Uso |
|---|---|---|
| `URL_SERVICIO_PREDICCION` | `http://127.0.0.1:8000` | API de predicción usada como herramienta |
| `LLM_PROVEEDOR` | `ollama` | `ollama` (local) o `anthropic` (de pago) |
| `OLLAMA_MODELO` | `qwen3:8b` | Modelo de lenguaje local |
| `MAX_LLAMADAS_HERRAMIENTAS` | `4` | Tope de herramientas por ejecución |
| `MAX_VUELTAS_LLM` | `4` | Tope de vueltas del bucle de tool use |
| `UMBRAL_CONFIANZA_RUTA` | `0.6` | Por debajo, el router pide aclaración |
| `UMBRAL_CORTE_CADENA` | `0.6` | Por debajo, la compuerta corta la cadena |
| `UMBRAL_PROBABILIDAD_AMBIGUA` | `0.7` | Por debajo, la reseña se trata como mixta |

## Instalación en Windows

Requisito: Python 3.12 y conexión para instalar dependencias y stop words la
primera vez. Ejecutar desde la raíz del repositorio:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r api/requirements.txt
$env:NLTK_DATA = Join-Path (Get-Location) '.venv\nltk_data'
.\.venv\Scripts\python.exe -c "import nltk,os; nltk.download('stopwords', download_dir=os.environ['NLTK_DATA'], raise_on_error=True)"
```

El modelo y las métricas se incluyen en `src/models/`. No hace falta reentrenar
para usar la aplicación. El frontend no requiere Node.js ni instalación de npm.

### Modelo de lenguaje: Ollama (gratuito, local)

El agente usa por defecto un modelo de lenguaje que corre en la propia PC con
[Ollama](https://ollama.com). No requiere clave ni pagos y funciona sin internet
una vez descargado el modelo.

1. Descargar e instalar Ollama para Windows desde https://ollama.com/download.
   Queda ejecutándose en segundo plano (ícono junto al reloj).
2. En PowerShell, descargar el modelo (unos 5 GB, solo la primera vez):

```powershell
ollama pull qwen3:8b
```

Con poca memoria (menos de 16 GB de RAM) se puede usar uno más liviano:
`ollama pull qwen3:4b` y, en la terminal del agente, `$env:OLLAMA_MODELO = 'qwen3:4b'`.

Opcional: para usar la API de Anthropic (de pago) en lugar de Ollama, definir
`$env:LLM_PROVEEDOR = 'anthropic'` y `$env:ANTHROPIC_API_KEY` en la terminal
del agente. Otras variables: `agente/.env.example`.

## Iniciar la aplicación

Abrir tres terminales PowerShell en la raíz. Mantenerlas abiertas:

```powershell
# Terminal 1: backend
.\iniciar.ps1 api
```

```powershell
# Terminal 2: agente (puerto 8001)
.\iniciar.ps1 agente
```

```powershell
# Terminal 3: frontend
.\iniciar.ps1 frontend
```

Abrir http://127.0.0.1:5173 (sección «Asistente»). API: http://127.0.0.1:8000/docs.
Agente: http://127.0.0.1:8001/docs.
Ctrl+C detiene cada servidor. Si la página no muestra los últimos cambios,
recargar con Ctrl+F5.

### Demostración en la web

En la sección «Asistente», los botones de «Prueba un caso» cargan cada escenario:

| Escenario | Qué se pega | Resultado esperado |
|---|---|---|
| Reseña válida | «Responder una reseña» | Sentimiento real, resumen, aspectos y borrador |
| Otra ruta | «Resumir varias» o «Precisión del modelo» | Conteo por reseña o métricas reales |
| Incompleta | «Falta la reseña» | El agente pide el texto |
| Fuera de alcance | «Fuera de tema» | El agente rechaza la solicitud |
| Servicio caído | Detener la terminal 1 y reenviar una reseña | Mensaje claro, sin inventar resultados |
| Compuerta | Reseña mixta: «La ubicación era excelente, pero la habitación era pequeña y el desayuno no estaba incluido.» | Seguridad cercana a 52 %: el agente se detiene |

Si PowerShell no permite ejecutar scripts, usar estos comandos sin modificar
su política de ejecución:

```powershell
# Terminal 1
$env:NLTK_DATA = Join-Path (Get-Location) '.venv\nltk_data'
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
# Terminal 2
$env:NLTK_DATA = Join-Path (Get-Location) '.venv\nltk_data'
.\.venv\Scripts\python.exe -m uvicorn agente.servidor:app --host 127.0.0.1 --port 8001
# Terminal 3
.\.venv\Scripts\python.exe -m http.server 5173 --bind 127.0.0.1 --directory frontend
```

## Funciones

- Predicción individual con probabilidades positiva y negativa.
- Lotes de hasta 50 reseñas: una por línea, hasta 2000 caracteres cada una.
- Detalle: normalización, tokens, stop words y pares palabra/raíz.
- Reproducción visual del NLP; no representa procesamiento en vivo.
- Métricas, matriz de confusión, experimentos y configuración final.
- Teclado, adaptación móvil y opción de pausar el movimiento.
- Ctrl+Enter envía texto. No se guarda historial en el navegador.

## Modelo y datos

Muestra balanceada de 1000 reseñas hoteleras de Rest-Mex 2025; el script
`descargar_datos.py` contiene el origen y preparación. Se usan 800 reseñas para
entrenamiento y 200 para prueba, semilla 42.

Pipeline final: stemming + TF-IDF (unigramas) + Regresión Logística.
Evaluación reproducida: accuracy 0.935, F1 ponderado redondeado 0.935;
matriz `[[92, 8], [5, 95]]` (orden negativo, positivo). Los cuatro experimentos
comparativos usan lematización; la optimización final es separada con GridSearchCV.

El clasificador es binario: no tiene clase neutral ni mide intensidad emocional.
Puede fallar con opiniones mixtas y otros dominios. La probabilidad de una reseña
no es la exactitud general del modelo.

## Pruebas y evidencias del agente

`.\iniciar.ps1 tests` ejecuta las pruebas de la API y las del agente
(`agente/test_agente.py`). Las del agente usan un LLM simulado y el clasificador
real en memoria: cubren los cinco escenarios del enunciado, la compuerta (corta
y deja pasar), el tope de llamadas, herramientas no permitidas, la validación y
el formato de mensajes de Ollama.
No necesitan Ollama encendido.

Casos reproducibles con el LLM real (requieren Ollama en ejecución):

```powershell
.\iniciar.ps1 casos        # casos 1 a 4, con la API y Ollama activos
# Detener la API (terminal 1) y luego:
.\iniciar.ps1 caso-caido   # caso 5: fallo del servicio de predicción
```

Las trazas y la tabla `docs/evidencias/resultados.md` quedan en `docs/evidencias/`.

## Pruebas y entrenamiento

```powershell
.\iniciar.ps1 tests
# Opcional: reentrenar y reemplazar los artefactos (puede tardar)
$env:NLTK_DATA = Join-Path (Get-Location) '.venv\nltk_data'
.\.venv\Scripts\python.exe src/models/train.py
```

Reiniciar el backend después de reentrenar: carga el pipeline al arrancar.
Si falta el modelo, las predicciones son simuladas; si faltan las métricas, ese
endpoint devuelve valores de prueba. La interfaz distingue ambos modos.

## Organización

```text
data/                 Dataset
notebooks/            Análisis exploratorio
src/nlp/              Preprocesamiento
src/models/           Entrenamiento, pipeline y métricas
api/                  FastAPI, validación y pruebas (servicio original)
agente/               Agente IA: router, herramientas, cadena, trazas y servidor :8001
frontend/             HTML, CSS (styles, assistant, refinamiento) y JavaScript modular
docs/                 Integración y guía de demostración
iniciar.ps1           Inicio y pruebas en Windows
CONTRIBUCIONES.md      Responsabilidades y estado
```

URL del backend: `frontend/src/services/api.js`. Configuración: `api/config.py`.
Si se cambia `MAX_CARACTERES` del backend, ajustar el límite del frontend (2000).
Google Fonts es opcional: sin conexión se usan fuentes locales alternativas.
El modelo no depende de servicios de IA externos.

Ver `docs/guia_demostracion.md` y `frontend/README.md`.

**Uso de asistentes de IA.** Durante el desarrollo se usaron asistentes de
inteligencia artificial (Codex y Claude) como apoyo complementario.
