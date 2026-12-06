"""Tool use: el servicio de predicción del primer parcial expuesto como herramientas del agente.

El modelo de lenguaje solo pide la herramienta (nombre + argumentos); este código valida,
ejecuta la petición HTTP real contra la API original y devuelve el resultado.
"""
from dataclasses import dataclass, field
from typing import Any, Callable

import httpx

from agente.config import URL_SERVICIO_PREDICCION, TIMEOUT_SERVICIO_S, MAX_LLAMADAS_HERRAMIENTAS


class ErrorServicio(Exception):
    """El servicio de predicción no respondió o respondió con error."""


class LimiteHerramientas(Exception):
    """Se alcanzó el tope de llamadas a herramientas de una ejecución."""


@dataclass
class Herramienta:
    nombre: str
    descripcion: str
    parametros: dict
    requeridos: list[str]
    funcion: Callable[..., Any]

    def a_api(self) -> dict:
        return {
            'name': self.nombre,
            'description': self.descripcion,
            'strict': True,
            'input_schema': {
                'type': 'object',
                'properties': self.parametros,
                'required': self.requeridos,
                'additionalProperties': False,
            },
        }


class ClienteServicio:
    """Cliente HTTP de la API de sentimiento (FastAPI del primer parcial)."""

    def __init__(self, url: str = URL_SERVICIO_PREDICCION, transporte: httpx.BaseTransport | None = None):
        self.http = httpx.Client(base_url=url, timeout=TIMEOUT_SERVICIO_S, transport=transporte)

    def _pedir(self, metodo: str, ruta: str, **kwargs) -> dict:
        try:
            r = self.http.request(metodo, ruta, **kwargs)
        except httpx.TimeoutException as e:
            raise ErrorServicio(f'El servicio de predicción no respondió a tiempo ({ruta}).') from e
        except httpx.HTTPError as e:
            raise ErrorServicio(f'No se pudo conectar con el servicio de predicción ({ruta}): {e}') from e
        if r.status_code >= 400:
            try:
                detalle = r.json()
            except ValueError:
                detalle = r.text[:200]
            raise ErrorServicio(f'El servicio de predicción respondió {r.status_code} en {ruta}: {detalle}')
        return r.json()

    def predecir(self, texto: str) -> dict:
        datos = self._pedir('POST', '/predict', json={'texto': texto})
        # Se devuelve lo que el agente necesita; el paso a paso del NLP se omite para no inflar el contexto
        return {k: datos[k] for k in ('sentimiento', 'probabilidad', 'probabilidades', 'modo')}

    def predecir_lote(self, textos: list[str]) -> dict:
        datos = self._pedir('POST', '/predict/lote', json={'textos': textos})
        return {
            'total': datos['total'],
            'positivos': datos['positivos'],
            'negativos': datos['negativos'],
            'resultados': [
                {'indice': i, 'sentimiento': r['sentimiento'], 'probabilidad': r['probabilidad']}
                for i, r in enumerate(datos['resultados'], start=1)
            ],
            'modo': datos['resultados'][0]['modo'] if datos['resultados'] else None,
        }

    def metricas(self) -> dict:
        datos = self._pedir('GET', '/metrics')
        claves = ('modelo', 'accuracy', 'f1_weighted', 'matriz_confusion', 'muestras_test', 'modo')
        return {k: datos.get(k) for k in claves}

    def estado(self) -> dict:
        return self._pedir('GET', '/status')


def crear_herramientas(servicio: ClienteServicio) -> dict[str, Herramienta]:
    return {h.nombre: h for h in [
        Herramienta(
            nombre='clasificar_resena',
            descripcion=('Clasifica el sentimiento (Positivo o Negativo) de UNA reseña de hotel en español con el '
                         'modelo del primer parcial (TF-IDF + regresión logística). Devuelve la etiqueta y la '
                         'probabilidad. Úsala siempre antes de opinar sobre el sentimiento de una reseña.'),
            parametros={'texto': {'type': 'string', 'description': 'Texto completo de la reseña, sin resumir.'}},
            requeridos=['texto'],
            funcion=lambda texto: servicio.predecir(texto),
        ),
        Herramienta(
            nombre='clasificar_lote',
            descripcion=('Clasifica de una sola vez entre 2 y 50 reseñas de hotel con el modelo del primer parcial. '
                         'Devuelve el conteo de positivas y negativas y el resultado de cada reseña por índice.'),
            parametros={'textos': {'type': 'array', 'items': {'type': 'string'},
                                   'description': 'Lista de reseñas completas, una por elemento.'}},
            requeridos=['textos'],
            funcion=lambda textos: servicio.predecir_lote(textos),
        ),
        Herramienta(
            nombre='consultar_metricas',
            descripcion=('Devuelve las métricas reales del clasificador en el conjunto de prueba: accuracy, F1, '
                         'matriz de confusión y cantidad de muestras. Úsala para preguntas sobre el modelo.'),
            parametros={},
            requeridos=[],
            funcion=lambda: servicio.metricas(),
        ),
    ]}


@dataclass
class RegistroHerramientas:
    """Ejecuta herramientas permitidas, valida argumentos y acota la cantidad de llamadas."""
    herramientas: dict[str, Herramienta]
    max_llamadas: int = MAX_LLAMADAS_HERRAMIENTAS
    llamadas: int = 0
    historial: list[dict] = field(default_factory=list)

    def ejecutar(self, nombre: str, entrada: dict, permitidas: list[str]) -> dict:
        if nombre not in permitidas or nombre not in self.herramientas:
            raise ValueError(f'La herramienta "{nombre}" no está permitida en esta ruta.')
        if self.llamadas >= self.max_llamadas:
            raise LimiteHerramientas(f'Se alcanzó el máximo de {self.max_llamadas} llamadas a herramientas.')
        self._validar(nombre, entrada)
        self.llamadas += 1
        return self.herramientas[nombre].funcion(**entrada)

    @staticmethod
    def _validar(nombre: str, entrada: dict):
        # Las mismas reglas que la API original, para fallar antes de gastar una llamada
        from api.config import MAX_CARACTERES
        from api.schemas import MAX_RESENAS_LOTE, validar_resena
        if nombre == 'clasificar_resena':
            texto = entrada.get('texto')
            if not isinstance(texto, str) or len(texto) > MAX_CARACTERES:
                raise ValueError(f'"texto" debe ser una reseña de hasta {MAX_CARACTERES} caracteres.')
            validar_resena(texto)
        elif nombre == 'clasificar_lote':
            textos = entrada.get('textos')
            if not isinstance(textos, list) or not 1 <= len(textos) <= MAX_RESENAS_LOTE:
                raise ValueError(f'"textos" debe tener entre 1 y {MAX_RESENAS_LOTE} reseñas.')
            for t in textos:
                if not isinstance(t, str) or len(t) > MAX_CARACTERES:
                    raise ValueError(f'Cada reseña debe tener hasta {MAX_CARACTERES} caracteres.')
                validar_resena(t)
        elif entrada:
            raise ValueError(f'"{nombre}" no recibe argumentos.')
