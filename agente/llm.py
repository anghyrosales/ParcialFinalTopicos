"""Clientes del modelo de lenguaje, sin frameworks.

- ClienteOllama (por defecto): modelo local y gratuito servido por Ollama (qwen3).
- ClienteAnthropic: API de Anthropic (de pago), opcional.

Los dos ofrecen la misma interfaz, así el agente no depende del proveedor
y las pruebas pueden reemplazarlo por un cliente simulado.
"""
import json
from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agente.config import (LLM_PROVEEDOR, MODELO_PRINCIPAL, MODELO_RAPIDO, OLLAMA_MODELO, OLLAMA_URL,
                           TIMEOUT_LLM_S)

Intencion = Literal['resena', 'lote', 'metricas', 'falta_informacion', 'fuera_de_alcance']


class Ruta(BaseModel):
    """Decisión del enrutador: qué especialista atiende la solicitud."""
    intencion: Intencion
    confianza: float = Field(description='Entre 0 y 1.')
    motivo: str = Field(description='Una frase que justifica la ruta.')
    resenas: list[str] = Field(description='Reseñas copiadas textualmente del mensaje; vacía si no hay.')
    pregunta_aclaratoria: Optional[str] = Field(
        default=None, description='Solo si falta información: qué debe enviar el usuario.')


class Aspectos(BaseModel):
    """Eslabón 2 de la cadena: aspectos que menciona la reseña."""
    positivos: list[str] = Field(description='Aspectos elogiados (ej. limpieza, personal, ubicación).')
    negativos: list[str] = Field(description='Aspectos criticados.')
    resumen: str = Field(description='Una frase que resume la reseña.')


class LLMError(Exception):
    """El modelo de lenguaje no respondió o devolvió algo inutilizable."""


@dataclass
class LlamadaHerramienta:
    id: str
    nombre: str
    entrada: dict


@dataclass
class RespuestaLLM:
    texto: str
    llamadas: list[LlamadaHerramienta] = field(default_factory=list)
    contenido: object = None  # mensaje original del proveedor, se devuelve tal cual al historial
    stop_reason: str = 'end_turn'
    modelo: str = ''


SISTEMA_ENRUTADOR = """Eres el enrutador del Opinómetro, un asistente para encargados de hoteles que analiza reseñas de huéspedes en español.
Clasifica el mensaje del usuario en UNA intención:
- resena: trae el texto de UNA reseña de hotel para analizar o responder.
- lote: trae DOS o más reseñas (por ejemplo, una por línea o numeradas) y quiere un resumen.
- metricas: pregunta por el desempeño o la precisión del modelo clasificador.
- falta_informacion: pide analizar o responder una reseña pero no incluye el texto, o el texto es demasiado vago.
- fuera_de_alcance: cualquier otra cosa (tareas generales, otros dominios, reservas, código, etc.).
Copia las reseñas textualmente en "resenas", sin corregirlas ni resumirlas. Si la intención es falta_informacion,
escribe en "pregunta_aclaratoria" qué debe enviar el usuario. Usa una confianza baja si dudas."""


SISTEMA_REDACTOR = ('Redactas, en nombre del hotel, respuestas breves (60 a 110 palabras) y cordiales a reseñas de '
                    'huéspedes, en español. Menciona los aspectos concretos. Si hubo quejas, discúlpate y ofrece una '
                    'acción concreta sin prometer compensaciones. Devuelve solo el texto de la respuesta.')


def indicaciones_redaccion(resena, sentimiento, probabilidad, aspectos, ambigua) -> str:
    indicacion = ('El clasificador tiene poca seguridad: la reseña puede ser mixta. Agradece lo positivo y '
                  'atiende lo negativo sin asumir un tono único.' if ambigua else '')
    return (f'Reseña:\n{resena}\n\nSentimiento (modelo del primer parcial): {sentimiento} ({probabilidad:.0%})\n'
            f'Aspectos positivos: {", ".join(aspectos.positivos) or "ninguno"}\n'
            f'Aspectos negativos: {", ".join(aspectos.negativos) or "ninguno"}\n{indicacion}')


class ClienteAnthropic:
    """API de Anthropic (de pago). Se activa con LLM_PROVEEDOR=anthropic."""

    def __init__(self, modelo_principal: str = MODELO_PRINCIPAL, modelo_rapido: str = MODELO_RAPIDO):
        import anthropic  # importación diferida: el resto del proyecto funciona sin el SDK
        self.anthropic = anthropic
        self.cliente = anthropic.Anthropic()
        self.modelo_principal = modelo_principal
        self.modelo_rapido = modelo_rapido
        self.llamadas = 0

    # ---------- Router: llamada barata con salida estructurada ----------
    def enrutar(self, mensaje: str) -> Ruta:
        self.llamadas += 1
        r = self.cliente.messages.parse(
            model=self.modelo_rapido,
            max_tokens=2000,
            system=SISTEMA_ENRUTADOR,
            output_config={'effort': 'low'},
            messages=[{'role': 'user', 'content': f'Mensaje del usuario:\n{mensaje}'}],
            output_format=Ruta,
        )
        self._revisar_rechazo(r)
        return r.parsed_output

    # ---------- Tool use: el modelo principal decide qué herramienta pedir ----------
    def completar(self, sistema: str, mensajes: list, herramientas: list[dict]) -> RespuestaLLM:
        self.llamadas += 1
        r = self.cliente.beta.messages.create(
            model=self.modelo_principal,
            max_tokens=8000,
            system=sistema,
            messages=mensajes,
            tools=herramientas,
            output_config={'effort': 'low'},
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
        )
        self._revisar_rechazo(r)
        llamadas = [LlamadaHerramienta(b.id, b.name, dict(b.input)) for b in r.content if b.type == 'tool_use']
        texto = '\n'.join(b.text for b in r.content if b.type == 'text').strip()
        return RespuestaLLM(texto, llamadas, list(r.content), r.stop_reason, r.model)

    @staticmethod
    def mensajes_de_resultados(r: RespuestaLLM, resultados: list[dict]) -> list[dict]:
        """Historial a agregar tras ejecutar herramientas: turno del asistente + resultados."""
        return [
            {'role': 'assistant', 'content': r.contenido},
            {'role': 'user', 'content': [
                {'type': 'tool_result', 'tool_use_id': x['id'], 'content': x['contenido'], 'is_error': x['error']}
                for x in resultados]},
        ]

    # ---------- Prompt chaining: eslabones 2 y 3 ----------
    def extraer_aspectos(self, resena: str, sentimiento: str) -> Aspectos:
        self.llamadas += 1
        r = self.cliente.messages.parse(
            model=self.modelo_rapido,
            max_tokens=2000,
            system='Extraes aspectos concretos de reseñas de hotel en español. No inventes aspectos que no estén en el texto.',
            output_config={'effort': 'low'},
            messages=[{'role': 'user', 'content':
                       f'Sentimiento según el clasificador: {sentimiento}\n\nReseña:\n{resena}'}],
            output_format=Aspectos,
        )
        self._revisar_rechazo(r)
        return r.parsed_output

    def redactar_respuesta(self, resena: str, sentimiento: str, probabilidad: float,
                           aspectos: Aspectos, ambigua: bool) -> str:
        self.llamadas += 1
        r = self.cliente.beta.messages.create(
            model=self.modelo_principal,
            max_tokens=4000,
            system=SISTEMA_REDACTOR,
            output_config={'effort': 'low'},
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
            messages=[{'role': 'user', 'content': indicaciones_redaccion(resena, sentimiento, probabilidad,
                                                                          aspectos, ambigua)}],
        )
        self._revisar_rechazo(r)
        return '\n'.join(b.text for b in r.content if b.type == 'text').strip()

    @staticmethod
    def _revisar_rechazo(r):
        if r.stop_reason == 'refusal':
            raise LLMError('El modelo de lenguaje rechazó la solicitud.')


INSTRUCCION_JSON = '\nResponde únicamente con un objeto JSON válido que cumpla el esquema indicado.'


class ClienteOllama:
    """Modelo local servido por Ollama (https://ollama.com). Gratuito y sin conexión a internet."""

    def __init__(self, modelo: str = OLLAMA_MODELO, url: str = OLLAMA_URL, timeout: float = TIMEOUT_LLM_S):
        import httpx
        self.httpx = httpx
        self.modelo, self.url, self.timeout = modelo, url, timeout
        self.llamadas = 0

    def _chat(self, mensajes: list, herramientas: list | None = None, formato: dict | None = None) -> dict:
        self.llamadas += 1
        cuerpo = {'model': self.modelo, 'stream': False, 'think': False, 'keep_alive': '30m',
                  'options': {'temperature': 0}, 'messages': mensajes}
        if herramientas:
            cuerpo['tools'] = herramientas
        if formato:
            cuerpo['format'] = formato
        try:
            r = self.httpx.post(f'{self.url}/api/chat', json=cuerpo, timeout=self.timeout)
            r.raise_for_status()
            return r.json()['message']
        except (self.httpx.HTTPError, KeyError, ValueError) as e:
            raise LLMError(f'Ollama no respondió correctamente ({self.url}, modelo {self.modelo}): {e}') from e

    def _estructurado(self, sistema: str, usuario: str, clase):
        """Salida JSON restringida por el esquema de `clase`, validada con Pydantic (un reintento)."""
        error = None
        for _ in range(2):
            m = self._chat([{'role': 'system', 'content': sistema + INSTRUCCION_JSON},
                            {'role': 'user', 'content': usuario}], formato=clase.model_json_schema())
            try:
                return clase.model_validate(json.loads(m.get('content', '')))
            except ValueError as e:
                error = e
        raise LLMError(f'El modelo no devolvió un JSON válido para {clase.__name__}: {error}')

    def enrutar(self, mensaje: str) -> Ruta:
        return self._estructurado(SISTEMA_ENRUTADOR, f'Mensaje del usuario:\n{mensaje}', Ruta)

    def completar(self, sistema: str, mensajes: list, herramientas: list[dict]) -> RespuestaLLM:
        tools = [{'type': 'function', 'function': {
            'name': h['name'], 'description': h['description'], 'parameters': h['input_schema']}}
            for h in herramientas]
        m = self._chat([{'role': 'system', 'content': sistema}, *mensajes], herramientas=tools)
        llamadas = []
        for i, ll in enumerate(m.get('tool_calls') or []):
            f = ll.get('function', {})
            argumentos = f.get('arguments') or {}
            if isinstance(argumentos, str):
                try:
                    argumentos = json.loads(argumentos)
                except ValueError:
                    argumentos = {'_sin_interpretar': argumentos}
            llamadas.append(LlamadaHerramienta(f'llamada-{self.llamadas}-{i}', f.get('name', ''), argumentos))
        texto = (m.get('content') or '').strip()
        return RespuestaLLM(texto, llamadas, m, 'tool_use' if llamadas else 'end_turn', self.modelo)

    @staticmethod
    def mensajes_de_resultados(r: RespuestaLLM, resultados: list[dict]) -> list[dict]:
        asistente = {'role': 'assistant', 'content': r.contenido.get('content', ''),
                     'tool_calls': r.contenido.get('tool_calls', [])}
        return [asistente] + [
            {'role': 'tool', 'tool_name': x['nombre'],
             'content': ('ERROR: ' if x['error'] else '') + x['contenido']} for x in resultados]

    def extraer_aspectos(self, resena: str, sentimiento: str) -> Aspectos:
        return self._estructurado(
            'Extraes aspectos concretos de reseñas de hotel en español. No inventes aspectos que no estén en el texto.',
            f'Sentimiento según el clasificador: {sentimiento}\n\nReseña:\n{resena}', Aspectos)

    def redactar_respuesta(self, resena: str, sentimiento: str, probabilidad: float,
                           aspectos: Aspectos, ambigua: bool) -> str:
        m = self._chat([{'role': 'system', 'content': SISTEMA_REDACTOR},
                        {'role': 'user', 'content': indicaciones_redaccion(resena, sentimiento, probabilidad,
                                                                          aspectos, ambigua)}])
        texto = (m.get('content') or '').strip()
        if not texto:
            raise LLMError('El modelo no redactó la respuesta.')
        return texto


def crear_cliente_llm(proveedor: str = LLM_PROVEEDOR):
    if proveedor == 'ollama':
        return ClienteOllama()
    if proveedor == 'anthropic':
        return ClienteAnthropic()
    raise ValueError(f'LLM_PROVEEDOR desconocido: {proveedor!r} (usa ollama o anthropic).')
