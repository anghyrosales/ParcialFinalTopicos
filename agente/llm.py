"""Cliente del modelo de lenguaje (SDK oficial de Anthropic, sin frameworks).

Concentra todas las llamadas al LLM para que el resto del agente no dependa del SDK
y las pruebas puedan reemplazarlo por un cliente simulado.
"""
from dataclasses import dataclass, field
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agente.config import MODELO_PRINCIPAL, MODELO_RAPIDO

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


@dataclass
class LlamadaHerramienta:
    id: str
    nombre: str
    entrada: dict


@dataclass
class RespuestaLLM:
    texto: str
    llamadas: list[LlamadaHerramienta] = field(default_factory=list)
    contenido: list = field(default_factory=list)  # bloques originales, se devuelven tal cual al historial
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


class ClienteLLM:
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
        indicacion = ('El clasificador tiene poca seguridad: la reseña puede ser mixta. Agradece lo positivo y '
                      'atiende lo negativo sin asumir un tono único.' if ambigua else '')
        r = self.cliente.beta.messages.create(
            model=self.modelo_principal,
            max_tokens=4000,
            system=('Redactas, en nombre del hotel, respuestas breves (60 a 110 palabras) y cordiales a reseñas de '
                    'huéspedes, en español. Menciona los aspectos concretos. Si hubo quejas, discúlpate y ofrece una '
                    'acción concreta sin prometer compensaciones. Devuelve solo el texto de la respuesta.'),
            output_config={'effort': 'low'},
            betas=['server-side-fallback-2026-07-01'],
            fallbacks='default',
            messages=[{'role': 'user', 'content': (
                f'Reseña:\n{resena}\n\nSentimiento (modelo del primer parcial): {sentimiento} '
                f'({probabilidad:.0%})\nAspectos positivos: {", ".join(aspectos.positivos) or "ninguno"}\n'
                f'Aspectos negativos: {", ".join(aspectos.negativos) or "ninguno"}\n{indicacion}')}],
        )
        self._revisar_rechazo(r)
        return '\n'.join(b.text for b in r.content if b.type == 'text').strip()

    @staticmethod
    def _revisar_rechazo(r):
        if r.stop_reason == 'refusal':
            raise RuntimeError('El modelo de lenguaje rechazó la solicitud.')
