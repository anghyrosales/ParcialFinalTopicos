import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))

# Servicio de predicción del primer parcial (se usa como herramienta, por HTTP)
URL_SERVICIO_PREDICCION = os.getenv('URL_SERVICIO_PREDICCION', 'http://127.0.0.1:8000').rstrip('/')
TIMEOUT_SERVICIO_S = float(os.getenv('TIMEOUT_SERVICIO_S', '10'))

# Modelos de lenguaje: uno principal (decide herramientas y redacta) y uno rápido (enruta y extrae)
MODELO_PRINCIPAL = os.getenv('MODELO_PRINCIPAL', 'claude-opus-5-5')
MODELO_RAPIDO = os.getenv('MODELO_RAPIDO', 'claude-haiku-5-5')

# Límites del agente
MAX_CARACTERES_MENSAJE = int(os.getenv('MAX_CARACTERES_MENSAJE', '6000'))
MAX_LLAMADAS_HERRAMIENTAS = int(os.getenv('MAX_LLAMADAS_HERRAMIENTAS', '4'))
MAX_VUELTAS_LLM = int(os.getenv('MAX_VUELTAS_LLM', '4'))
UMBRAL_CONFIANZA_RUTA = float(os.getenv('UMBRAL_CONFIANZA_RUTA', '0.6'))
UMBRAL_PROBABILIDAD_AMBIGUA = float(os.getenv('UMBRAL_PROBABILIDAD_AMBIGUA', '0.6'))

# Carpeta donde se guarda una traza JSONL por ejecución
DIR_TRAZAS = os.getenv('DIR_TRAZAS', os.path.join(BASE_DIR, 'agente', 'trazas'))

ORIGENES_PERMITIDOS = [o.strip() for o in os.getenv('ORIGENES_PERMITIDOS', '*').split(',') if o.strip()]
