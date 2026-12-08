"""Asistente de respuesta a reseñas hoteleras.

Patrones agénticos:
  1. Router y especialistas: un LLM rápido clasifica la intención y elige el flujo.
  2. Tool use: los especialistas piden herramientas que llaman al servicio de predicción real.
  3. Prompt chaining (ruta «resena»): clasificador -> compuerta -> aspectos -> borrador de respuesta.
     La compuerta corta la cadena si la probabilidad del clasificador es menor que UMBRAL_CORTE_CADENA.
"""
from agente.config import (DIR_TRAZAS, MAX_CARACTERES_MENSAJE, MAX_VUELTAS_LLM, UMBRAL_CONFIANZA_RUTA,
                           UMBRAL_CORTE_CADENA, UMBRAL_PROBABILIDAD_AMBIGUA)
from agente.herramientas import (ClienteServicio, ErrorServicio, LimiteHerramientas, RegistroHerramientas,
                                 crear_herramientas)
from agente.llm import LLMError
from agente.traza import Traza


class EntradaInvalida(ValueError):
    pass


MENSAJE_FUERA_DE_ALCANCE = (
    'Solo puedo ayudarte con reseñas de hotel: analizar el sentimiento de una reseña y redactar una respuesta, '
    'resumir un lote de reseñas o explicar qué tan preciso es el clasificador. Pega una reseña para empezar.')
PREGUNTA_POR_DEFECTO = 'Para ayudarte necesito el texto completo de la reseña del huésped. ¿Puedes pegarlo?'
MENSAJE_ERROR_SERVICIO = (
    'No pude consultar el clasificador de sentimiento: el servicio de predicción no está disponible en este '
    'momento. No voy a adivinar el resultado. Comprueba que la API esté iniciada (puerto 8000) e inténtalo de nuevo.')

SISTEMA_RESENA = """Eres el especialista en reseñas individuales del Opinómetro.
Llama a la herramienta clasificar_resena una sola vez, con el texto completo de la reseña, sin resumirlo.
Cuando recibas el resultado, contesta solo con la palabra: listo."""

SISTEMA_LOTE = """Eres el especialista en lotes de reseñas del Opinómetro.
Llama a clasificar_lote una sola vez con todas las reseñas recibidas. Con el resultado, escribe en español un resumen
breve para el encargado del hotel: cuántas son positivas y negativas (cifras exactas de la herramienta), las
fortalezas y los problemas que se repiten, y una recomendación. No inventes datos."""

SISTEMA_METRICAS = """Eres el especialista en el modelo clasificador del Opinómetro.
Llama a consultar_metricas y responde en español la pregunta del usuario con las cifras reales que devuelve.
Explica en lenguaje sencillo qué significan y recuerda que el clasificador es binario (Positivo/Negativo)."""


def validar_mensaje(mensaje) -> str:
    if not isinstance(mensaje, str):
        raise EntradaInvalida('El mensaje debe ser un texto.')
    mensaje = mensaje.strip()
    if not mensaje:
        raise EntradaInvalida('El mensaje no puede estar vacío.')
    if len(mensaje) > MAX_CARACTERES_MENSAJE:
        raise EntradaInvalida(f'El mensaje no puede superar los {MAX_CARACTERES_MENSAJE} caracteres.')
    return mensaje


class AgenteResenas:
    def __init__(self, llm, servicio: ClienteServicio | None = None, dir_trazas: str = DIR_TRAZAS):
        self.llm = llm
        self.servicio = servicio or ClienteServicio()
        self.dir_trazas = dir_trazas

    # ------------------------------------------------------------------ entrada
    def atender(self, mensaje: str) -> dict:
        traza = Traza(mensaje if isinstance(mensaje, str) else repr(mensaje), self.dir_trazas)
        registro = RegistroHerramientas(crear_herramientas(self.servicio))
        salida = {'run_id': traza.run_id, 'ruta': None, 'resultado': None}
        try:
            mensaje = validar_mensaje(mensaje)
            ruta = self.llm.enrutar(mensaje)
            traza.registrar('ruta', intencion=ruta.intencion, confianza=ruta.confianza, motivo=ruta.motivo,
                            resenas_detectadas=len(ruta.resenas))
            intencion = ruta.intencion
            if intencion in ('resena', 'lote', 'metricas') and ruta.confianza < UMBRAL_CONFIANZA_RUTA:
                intencion = 'falta_informacion'
                traza.registrar('ruta_ajustada', intencion=intencion,
                                motivo=f'confianza {ruta.confianza:.2f} < {UMBRAL_CONFIANZA_RUTA}')
            if intencion == 'resena' and not ruta.resenas:
                intencion = 'falta_informacion'
                traza.registrar('ruta_ajustada', intencion=intencion, motivo='no se encontró el texto de la reseña')
            if intencion == 'lote' and len(ruta.resenas) < 2:
                intencion = 'resena' if ruta.resenas else 'falta_informacion'
                traza.registrar('ruta_ajustada', intencion=intencion, motivo='el lote tiene menos de 2 reseñas')
            salida['ruta'] = intencion
            especialista = {
                'resena': self._ruta_resena,
                'lote': self._ruta_lote,
                'metricas': self._ruta_metricas,
                'falta_informacion': self._ruta_falta_informacion,
                'fuera_de_alcance': self._ruta_fuera_de_alcance,
            }[intencion]
            salida.update(especialista(mensaje, ruta, registro, traza))
        except EntradaInvalida as e:
            traza.registrar('error', origen='validacion', detalle=str(e))
            salida.update(estado='entrada_invalida', respuesta=str(e))
        except ErrorServicio as e:
            traza.registrar('error', origen='servicio_prediccion', detalle=str(e))
            salida.update(estado='error_servicio', respuesta=MENSAJE_ERROR_SERVICIO)
        except LimiteHerramientas as e:
            traza.registrar('error', origen='limite', detalle=str(e))
            salida.update(estado='limite_alcanzado',
                          respuesta='La solicitud necesitó más pasos de los permitidos. Intenta con un pedido más concreto.')
        except LLMError as e:
            traza.registrar('error', origen='llm', detalle=str(e))
            salida.update(estado='error_llm',
                          respuesta='No pude contactar al modelo de lenguaje. Verifica que Ollama esté en ejecución '
                                    'con el modelo configurado e inténtalo de nuevo.')
        except Exception as e:  # credenciales, red u otros errores inesperados
            traza.registrar('error', origen='agente', excepcion=type(e).__name__, detalle=str(e))
            salida.update(estado='error_agente',
                          respuesta='El asistente no pudo completar la solicitud. Revisa la configuración del modelo de lenguaje.')
        traza.registrar('fin', estado=salida['estado'], ruta=salida['ruta'],
                        llamadas_herramientas=registro.llamadas, respuesta=salida['respuesta'])
        salida['llamadas_herramientas'] = registro.llamadas
        salida['archivo_traza'] = traza.guardar()
        salida['traza'] = traza.eventos
        return salida

    # ------------------------------------------------------------------ tool use
    def _bucle_herramientas(self, sistema: str, contenido: str, permitidas: list[str],
                            registro: RegistroHerramientas, traza: Traza):
        """El LLM decide en cada vuelta si pide una herramienta permitida o responde."""
        api = [registro.herramientas[n].a_api() for n in permitidas]
        mensajes = [{'role': 'user', 'content': contenido}]
        observaciones: dict[str, dict] = {}
        for vuelta in range(1, MAX_VUELTAS_LLM + 1):
            r = self.llm.completar(sistema, mensajes, api)
            traza.registrar('decision_llm', vuelta=vuelta, modelo=r.modelo, stop_reason=r.stop_reason,
                            accion='herramienta' if r.llamadas else 'responder',
                            herramientas=[ll.nombre for ll in r.llamadas], texto=r.texto[:500])
            if not r.llamadas:
                return r.texto, observaciones
            resultados = [self._ejecutar(ll.id, ll.nombre, ll.entrada, permitidas, registro, traza, observaciones)
                          for ll in r.llamadas]
            mensajes.extend(self.llm.mensajes_de_resultados(r, resultados))
        raise LimiteHerramientas(f'El modelo no terminó en {MAX_VUELTAS_LLM} vueltas.')

    def _ejecutar(self, id_llamada, nombre, entrada, permitidas, registro, traza, observaciones) -> dict:
        import json
        try:
            resultado = registro.ejecutar(nombre, entrada, permitidas)
        except ErrorServicio:
            traza.registrar('herramienta', nombre=nombre, argumentos=entrada, ok=False, error='servicio no disponible')
            raise
        except (ValueError, LimiteHerramientas) as e:
            traza.registrar('herramienta', nombre=nombre, argumentos=entrada, ok=False, error=str(e))
            return {'id': id_llamada, 'nombre': nombre, 'error': True, 'contenido': str(e)}
        traza.registrar('herramienta', nombre=nombre, argumentos=entrada, ok=True, resultado=resultado)
        observaciones[nombre] = resultado
        return {'id': id_llamada, 'nombre': nombre, 'error': False,
                'contenido': json.dumps(resultado, ensure_ascii=False)}

    # ------------------------------------------------------------------ especialistas
    def _ruta_resena(self, mensaje, ruta, registro, traza) -> dict:
        resena = ruta.resenas[0]
        # Eslabón 1: el especialista pide el clasificador del primer parcial
        _, obs = self._bucle_herramientas(SISTEMA_RESENA, f'Reseña:\n{resena}', ['clasificar_resena'],
                                          registro, traza)
        clasificacion = obs.get('clasificar_resena')
        if clasificacion is None:
            # Compuerta: el flujo principal siempre usa el resultado real del modelo
            traza.registrar('compuerta', nombre='uso_del_clasificador', continuar=True,
                            detalle='el LLM no pidió la herramienta; se ejecuta desde el código')
            self._ejecutar('directa', 'clasificar_resena', {'texto': resena}, ['clasificar_resena'],
                           registro, traza, obs)
            clasificacion = obs.get('clasificar_resena')
            if clasificacion is None:
                raise ValueError('No se pudo clasificar la reseña.')
        sentimiento, probabilidad = clasificacion['sentimiento'], clasificacion['probabilidad']
        # Compuerta: con poca seguridad del clasificador la cadena se detiene; no se redacta sobre una etiqueta dudosa
        if probabilidad < UMBRAL_CORTE_CADENA:
            motivo = (f'probabilidad {probabilidad:.3f} < umbral de corte {UMBRAL_CORTE_CADENA}: '
                      'no se extraen aspectos ni se redacta borrador')
            traza.registrar('compuerta', nombre='seguridad_del_clasificador', continuar=False, detalle=motivo)
            respuesta = (f'Sentimiento según el modelo: {sentimiento} ({probabilidad:.1%}).\n'
                         f'Detuve el proceso: la seguridad del clasificador es menor que el mínimo exigido '
                         f'({UMBRAL_CORTE_CADENA:.0%}), así que no redacté una respuesta para no contestar al huésped '
                         'con un tono equivocado. Revisa la reseña manualmente o envíala con más detalle.')
            return {'estado': 'cortado_por_compuerta', 'respuesta': respuesta, 'resultado': {
                'sentimiento': sentimiento, 'probabilidad': probabilidad, 'modo_modelo': clasificacion.get('modo'),
                'cortado': True, 'motivo_corte': motivo, 'umbral_corte': UMBRAL_CORTE_CADENA}}
        ambigua = probabilidad < UMBRAL_PROBABILIDAD_AMBIGUA
        traza.registrar('compuerta', nombre='seguridad_del_clasificador', continuar=True, ambigua=ambigua,
                        detalle=f'probabilidad {probabilidad:.3f} >= umbral de corte {UMBRAL_CORTE_CADENA}'
                                f' (ambigua si < {UMBRAL_PROBABILIDAD_AMBIGUA})')
        # Eslabón 2: aspectos mencionados, usando la etiqueta del clasificador como entrada
        aspectos = self.llm.extraer_aspectos(resena, sentimiento)
        traza.registrar('eslabon', nombre='extraer_aspectos', salida=aspectos.model_dump())
        # Eslabón 3: borrador de respuesta, usando la salida de los eslabones anteriores
        borrador = self.llm.redactar_respuesta(resena, sentimiento, probabilidad, aspectos, ambigua)
        traza.registrar('eslabon', nombre='redactar_respuesta', salida=borrador)
        aviso = ' La seguridad es baja: puede ser una opinión mixta.' if ambigua else ''
        respuesta = (f'Sentimiento según el modelo: {sentimiento} ({probabilidad:.1%}).{aviso}\n'
                     f'Resumen: {aspectos.resumen}\n\nBorrador de respuesta al huésped:\n{borrador}')
        return {'estado': 'completado', 'respuesta': respuesta, 'resultado': {
            'sentimiento': sentimiento, 'probabilidad': probabilidad, 'modo_modelo': clasificacion.get('modo'),
            'ambigua': ambigua, 'aspectos': aspectos.model_dump(), 'borrador': borrador}}

    def _ruta_lote(self, mensaje, ruta, registro, traza) -> dict:
        lista = '\n'.join(f'{i}. {t}' for i, t in enumerate(ruta.resenas, start=1))
        texto, obs = self._bucle_herramientas(SISTEMA_LOTE, f'Reseñas recibidas:\n{lista}', ['clasificar_lote'],
                                              registro, traza)
        if 'clasificar_lote' not in obs:
            raise ValueError('El especialista de lotes no consultó el clasificador.')
        return {'estado': 'completado', 'respuesta': texto, 'resultado': obs['clasificar_lote']}

    def _ruta_metricas(self, mensaje, ruta, registro, traza) -> dict:
        texto, obs = self._bucle_herramientas(SISTEMA_METRICAS, mensaje, ['consultar_metricas'], registro, traza)
        return {'estado': 'completado', 'respuesta': texto, 'resultado': obs.get('consultar_metricas')}

    def _ruta_falta_informacion(self, mensaje, ruta, registro, traza) -> dict:
        pregunta = ruta.pregunta_aclaratoria or PREGUNTA_POR_DEFECTO
        traza.registrar('pedir_informacion', pregunta=pregunta)
        return {'estado': 'pide_informacion', 'respuesta': pregunta}

    def _ruta_fuera_de_alcance(self, mensaje, ruta, registro, traza) -> dict:
        traza.registrar('rechazo', motivo=ruta.motivo)
        return {'estado': 'fuera_de_alcance', 'respuesta': MENSAJE_FUERA_DE_ALCANCE}
