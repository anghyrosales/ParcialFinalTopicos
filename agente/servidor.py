"""Servidor del agente (puerto 8001). Llama por HTTP a la API de predicción original (puerto 8000)."""
import os
import sys

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from agente.agente import AgenteResenas
from agente.config import (MAX_CARACTERES_MENSAJE, MAX_LLAMADAS_HERRAMIENTAS, MODELO_PRINCIPAL, MODELO_RAPIDO,
                           ORIGENES_PERMITIDOS, URL_SERVICIO_PREDICCION)
from agente.herramientas import ClienteServicio, ErrorServicio
from agente.traza import leer_traza

app = FastAPI(title='Agente del Opinómetro',
              description='Asistente de respuesta a reseñas hoteleras que usa el clasificador del primer parcial.',
              version='1.0.0')
app.add_middleware(CORSMiddleware, allow_origins=ORIGENES_PERMITIDOS, allow_methods=['GET', 'POST'],
                   allow_headers=['*'])

_agente: AgenteResenas | None = None


def obtener_agente() -> AgenteResenas:
    """Crea el agente al primer uso, para que el servidor arranque aunque falten credenciales."""
    global _agente
    if _agente is None:
        from agente.llm import ClienteLLM
        _agente = AgenteResenas(ClienteLLM(), ClienteServicio())
    return _agente


class Solicitud(BaseModel):
    mensaje: str = Field(..., max_length=MAX_CARACTERES_MENSAJE,
                         examples=['Respóndele a este huésped: "La habitación estaba sucia y nadie nos ayudó."'])


@app.get('/agente/status')
def status():
    try:
        servicio = ClienteServicio().estado()
        servicio_ok = True
    except ErrorServicio as e:
        servicio, servicio_ok = {'detalle': str(e)}, False
    credenciales = bool(os.getenv('ANTHROPIC_API_KEY') or os.getenv('ANTHROPIC_AUTH_TOKEN')
                        or os.getenv('ANTHROPIC_PROFILE'))
    return {
        'estado': 'ok',
        'servicio_prediccion': {'url': URL_SERVICIO_PREDICCION, 'disponible': servicio_ok, **servicio},
        'llm': {'modelo_principal': MODELO_PRINCIPAL, 'modelo_rapido': MODELO_RAPIDO,
                'credenciales_en_entorno': credenciales},
        'limites': {'max_caracteres': MAX_CARACTERES_MENSAJE, 'max_llamadas_herramientas': MAX_LLAMADAS_HERRAMIENTAS},
    }


@app.post('/agente')
def agente(solicitud: Solicitud):
    try:
        agente = obtener_agente()
    except Exception as e:
        raise HTTPException(503, f'No se pudo iniciar el modelo de lenguaje: {e}')
    return agente.atender(solicitud.mensaje)


@app.get('/agente/trazas/{run_id}')
def traza(run_id: str):
    try:
        return leer_traza(run_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, 'No existe una traza con ese identificador.')
