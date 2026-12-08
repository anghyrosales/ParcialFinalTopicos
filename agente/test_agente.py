"""Pruebas del agente con un LLM simulado y el servicio de predicción REAL (api.main en memoria).

Cubren los cinco escenarios del enunciado más límites y validación. No gastan llamadas al LLM.
"""
import json
import os
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
import api.main as api_main
from agente.agente import AgenteResenas, MENSAJE_ERROR_SERVICIO, MENSAJE_FUERA_DE_ALCANCE
from agente.config import MAX_LLAMADAS_HERRAMIENTAS
from agente.herramientas import ClienteServicio
from agente.llm import Aspectos, LlamadaHerramienta, RespuestaLLM, Ruta

RESENA_NEG = 'La habitación estaba sucia, el aire acondicionado no funcionaba y nadie de recepción nos ayudó.'
RESENA_POS = 'Excelente hotel, el personal fue muy amable y la habitación estaba impecable.'


class LLMSimulado:
    """Devuelve decisiones guionadas; registra qué recibió cada eslabón."""

    def __init__(self, ruta: Ruta, decisiones: list[list[tuple[str, dict]]] | None = None, texto_final='listo'):
        self.ruta = ruta
        self.decisiones = list(decisiones or [])
        self.texto_final = texto_final
        self.recibido = {}

    def enrutar(self, mensaje):
        return self.ruta

    def completar(self, sistema, mensajes, herramientas):
        self.recibido.setdefault('herramientas_ofrecidas', [h['name'] for h in herramientas])
        if self.decisiones:
            llamadas = [LlamadaHerramienta(f'id{i}', n, e) for i, (n, e) in enumerate(self.decisiones.pop(0))]
            return RespuestaLLM('', llamadas, [{'type': 'text', 'text': '...'}], 'tool_use', 'simulado')
        return RespuestaLLM(self.texto_final, [], [], 'end_turn', 'simulado')

    @staticmethod
    def mensajes_de_resultados(r, resultados):
        return [{'role': 'assistant', 'content': r.texto}, {'role': 'user', 'content': resultados}]

    def extraer_aspectos(self, resena, sentimiento):
        self.recibido['sentimiento_eslabon2'] = sentimiento
        return Aspectos(positivos=[], negativos=['limpieza', 'aire acondicionado', 'recepción'],
                        resumen='Queja por limpieza y atención.')

    def redactar_respuesta(self, resena, sentimiento, probabilidad, aspectos, ambigua):
        self.recibido['eslabon3'] = (sentimiento, probabilidad, aspectos.negativos, ambigua)
        return 'Lamentamos mucho su experiencia...'


@pytest.fixture
def servicio_real():
    s = ClienteServicio()
    s.http = TestClient(api_main.app)
    return s


@pytest.fixture
def servicio_caido():
    def caido(request):
        raise httpx.ConnectError('Connection refused', request=request)
    return ClienteServicio(transporte=httpx.MockTransport(caido))


def ruta(intencion, resenas=(), confianza=0.95, pregunta=None):
    return Ruta(intencion=intencion, confianza=confianza, motivo='prueba', resenas=list(resenas),
                pregunta_aclaratoria=pregunta)


def crear(llm, servicio, tmp_path):
    return AgenteResenas(llm, servicio, dir_trazas=str(tmp_path))


def tipos(salida):
    return [e['tipo'] for e in salida['traza']]


# Caso 1: solicitud válida que usa el modelo del primer parcial
def test_caso1_resena_usa_clasificador_real(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), [[('clasificar_resena', {'texto': RESENA_NEG})]])
    salida = crear(llm, servicio_real, tmp_path).atender(f'Respóndele a este huésped: {RESENA_NEG}')
    esperado = api_main.clasificar(RESENA_NEG)
    assert salida['estado'] == 'completado' and salida['ruta'] == 'resena'
    assert salida['resultado']['sentimiento'] == esperado['sentimiento']
    assert salida['resultado']['probabilidad'] == esperado['probabilidad']
    # Prompt chaining: la salida del clasificador es la entrada de los eslabones siguientes
    assert llm.recibido['sentimiento_eslabon2'] == esperado['sentimiento']
    assert llm.recibido['eslabon3'][0] == esperado['sentimiento']
    assert tipos(salida) == ['inicio', 'ruta', 'decision_llm', 'herramienta', 'decision_llm', 'compuerta',
                             'eslabon', 'eslabon', 'fin']
    assert llm.recibido['herramientas_ofrecidas'] == ['clasificar_resena']
    assert os.path.exists(salida['archivo_traza'])
    with open(salida['archivo_traza'], encoding='utf-8') as f:
        assert len([json.loads(l) for l in f]) == len(salida['traza'])


# Caso 2: otra ruta (lote) que evidencia el router
def test_caso2_lote_activa_otra_ruta(servicio_real, tmp_path):
    textos = [RESENA_NEG, RESENA_POS, 'Pésima atención, no vuelvo.']
    llm = LLMSimulado(ruta('lote', textos), [[('clasificar_lote', {'textos': textos})]],
                      texto_final='De 3 reseñas, 1 es positiva y 2 negativas.')
    salida = crear(llm, servicio_real, tmp_path).atender('\n'.join(textos))
    assert salida['ruta'] == 'lote' and salida['estado'] == 'completado'
    assert salida['resultado']['total'] == 3
    assert salida['resultado']['positivos'] + salida['resultado']['negativos'] == 3
    assert llm.recibido['herramientas_ofrecidas'] == ['clasificar_lote']


def test_caso2b_metricas(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('metricas'), [[('consultar_metricas', {})]], texto_final='Accuracy 93,5 %.')
    salida = crear(llm, servicio_real, tmp_path).atender('¿Qué tan preciso es el modelo?')
    assert salida['ruta'] == 'metricas' and salida['resultado']['accuracy'] > 0


# Caso 3: solicitud incompleta -> pide información
def test_caso3_incompleta_pide_informacion(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('falta_informacion', pregunta='¿Puedes pegar el texto de la reseña?'))
    salida = crear(llm, servicio_real, tmp_path).atender('Ayúdame a responder la reseña que nos dejaron ayer')
    assert salida['estado'] == 'pide_informacion'
    assert 'reseña' in salida['respuesta']
    assert salida['llamadas_herramientas'] == 0


def test_caso3b_confianza_baja_se_convierte_en_pregunta(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('resena', ['ok'], confianza=0.3))
    salida = crear(llm, servicio_real, tmp_path).atender('ok')
    assert salida['estado'] == 'pide_informacion' and 'ruta_ajustada' in tipos(salida)


# Caso 4: fuera de alcance
# Prompt chaining: la compuerta corta la cadena si el clasificador tiene poca seguridad
def test_compuerta_corta_la_cadena_con_poca_seguridad(servicio_real, tmp_path, monkeypatch):
    import agente.agente as modulo_agente
    monkeypatch.setattr(modulo_agente, 'UMBRAL_CORTE_CADENA', 0.999)  # ninguna probabilidad real llega a 0.999
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), [[('clasificar_resena', {'texto': RESENA_NEG})]])
    salida = crear(llm, servicio_real, tmp_path).atender(f'Respóndele a este huésped: {RESENA_NEG}')
    assert salida['estado'] == 'cortado_por_compuerta' and salida['ruta'] == 'resena'
    assert salida['resultado']['cortado'] is True
    assert salida['resultado']['probabilidad'] == api_main.clasificar(RESENA_NEG)['probabilidad']
    assert 'Detuve el proceso' in salida['respuesta']
    # Los eslabones 2 y 3 no se ejecutan
    assert 'sentimiento_eslabon2' not in llm.recibido and 'eslabon3' not in llm.recibido
    assert tipos(salida) == ['inicio', 'ruta', 'decision_llm', 'herramienta', 'decision_llm', 'compuerta', 'fin']
    compuerta = next(e for e in salida['traza'] if e['tipo'] == 'compuerta')
    assert compuerta['continuar'] is False and 'umbral de corte' in compuerta['detalle']


def test_compuerta_deja_pasar_con_seguridad_suficiente(servicio_real, tmp_path, monkeypatch):
    import agente.agente as modulo_agente
    monkeypatch.setattr(modulo_agente, 'UMBRAL_CORTE_CADENA', 0.5)
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), [[('clasificar_resena', {'texto': RESENA_NEG})]])
    salida = crear(llm, servicio_real, tmp_path).atender(f'Respóndele a este huésped: {RESENA_NEG}')
    assert salida['estado'] == 'completado'
    compuerta = next(e for e in salida['traza'] if e['tipo'] == 'compuerta')
    assert compuerta['continuar'] is True


def test_caso4_fuera_de_alcance(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('fuera_de_alcance'))
    salida = crear(llm, servicio_real, tmp_path).atender('Escríbeme un poema sobre la luna')
    assert salida['estado'] == 'fuera_de_alcance'
    assert salida['respuesta'] == MENSAJE_FUERA_DE_ALCANCE
    assert salida['llamadas_herramientas'] == 0


# Caso 5: fallo del servicio de predicción
def test_caso5_servicio_caido_respuesta_clara(servicio_caido, tmp_path):
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), [[('clasificar_resena', {'texto': RESENA_NEG})]])
    salida = crear(llm, servicio_caido, tmp_path).atender(RESENA_NEG)
    assert salida['estado'] == 'error_servicio'
    assert salida['respuesta'] == MENSAJE_ERROR_SERVICIO
    errores = [e for e in salida['traza'] if e['tipo'] == 'error']
    assert errores and errores[0]['origen'] == 'servicio_prediccion'


# Límites y validación
def test_limite_de_llamadas_a_herramientas(servicio_real, tmp_path):
    muchas = [[('clasificar_resena', {'texto': RESENA_NEG})]] * 10
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), muchas)
    salida = crear(llm, servicio_real, tmp_path).atender(RESENA_NEG)
    assert salida['estado'] == 'limite_alcanzado'
    assert salida['llamadas_herramientas'] <= MAX_LLAMADAS_HERRAMIENTAS


def test_herramienta_no_permitida_se_rechaza(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('metricas'), [[('clasificar_lote', {'textos': ['a b']})]], texto_final='No pude.')
    salida = crear(llm, servicio_real, tmp_path).atender('¿Accuracy?')
    fallidas = [e for e in salida['traza'] if e['tipo'] == 'herramienta' and not e['ok']]
    assert fallidas and 'no está permitida' in fallidas[0]['error']
    assert salida['llamadas_herramientas'] == 0


def test_argumentos_invalidos_no_llegan_al_servicio(servicio_real, tmp_path):
    llm = LLMSimulado(ruta('resena', [RESENA_NEG]), [[('clasificar_resena', {'texto': '12345'})]])
    salida = crear(llm, servicio_real, tmp_path).atender(RESENA_NEG)
    # El argumento inválido se rechaza; la compuerta garantiza el uso del clasificador con la reseña real
    assert salida['estado'] == 'completado'
    assert salida['llamadas_herramientas'] == 1


@pytest.mark.parametrize('mensaje', ['', '   ', 'x' * 7000])
def test_mensaje_invalido(servicio_real, tmp_path, mensaje):
    salida = crear(LLMSimulado(ruta('resena')), servicio_real, tmp_path).atender(mensaje)
    assert salida['estado'] == 'entrada_invalida'


# ---------- Cliente de Ollama con un servidor simulado (formato real de /api/chat) ----------
class OllamaFalso:
    def __init__(self, intencion='resena'):
        self.intencion = intencion
        self.peticiones = []

    def post(self, url, json=None, timeout=None):
        import json as _json
        self.peticiones.append(json)
        assert url.endswith('/api/chat') and json['stream'] is False
        esquema = (json.get('format') or {}).get('title')
        if esquema == 'Ruta':
            contenido = _json.dumps({'intencion': self.intencion, 'confianza': 0.9, 'motivo': 'prueba',
                                     'resenas': [RESENA_NEG], 'pregunta_aclaratoria': None})
            mensaje = {'role': 'assistant', 'content': contenido}
        elif esquema == 'Aspectos':
            mensaje = {'role': 'assistant', 'content': _json.dumps(
                {'positivos': [], 'negativos': ['limpieza'], 'resumen': 'Queja por limpieza.'})}
        elif json.get('tools') and not any(m['role'] == 'tool' for m in json['messages']):
            mensaje = {'role': 'assistant', 'content': '', 'tool_calls': [
                {'function': {'name': 'clasificar_resena', 'arguments': {'texto': RESENA_NEG}}}]}
        elif json.get('tools'):
            mensaje = {'role': 'assistant', 'content': 'listo'}
        else:
            mensaje = {'role': 'assistant', 'content': 'Lamentamos lo ocurrido con la limpieza...'}
        return httpx.Response(200, json={'message': mensaje}, request=httpx.Request('POST', url))


def test_cliente_ollama_flujo_completo(servicio_real, tmp_path, monkeypatch):
    from agente.llm import ClienteOllama
    falso = OllamaFalso()
    llm = ClienteOllama(modelo='qwen3:8b', url='http://ollama')
    monkeypatch.setattr(llm.httpx, 'post', falso.post)
    salida = crear(llm, servicio_real, tmp_path).atender(f'Respóndele: {RESENA_NEG}')
    assert salida['estado'] == 'completado'
    assert salida['resultado']['sentimiento'] == api_main.clasificar(RESENA_NEG)['sentimiento']
    # El resultado de la herramienta vuelve al modelo como mensaje role=tool
    segunda = [p for p in falso.peticiones if p.get('tools')][1]
    assert segunda['messages'][-1]['role'] == 'tool'
    assert segunda['messages'][-1]['tool_name'] == 'clasificar_resena'
    assert segunda['tools'][0]['function']['name'] == 'clasificar_resena'


def test_ollama_apagado_respuesta_clara(servicio_real, tmp_path):
    from agente.llm import ClienteOllama
    llm = ClienteOllama(url='http://127.0.0.1:9', timeout=2)
    salida = crear(llm, servicio_real, tmp_path).atender(RESENA_NEG)
    assert salida['estado'] == 'error_llm' and 'Ollama' in salida['respuesta']
