"""Ejecuta los casos de prueba reproducibles contra los servicios reales y guarda las evidencias.

Requisitos: API de predicción en el puerto 8000 (salvo el caso 5) y Ollama en ejecución.
Uso:
    python -m agente.casos_demo            # casos 1 a 4 (la API debe estar encendida)
    python -m agente.casos_demo --caido    # caso 5 (apagar antes la API del puerto 8000)
Genera docs/evidencias/<run_id>.jsonl y agrega una fila por caso a docs/evidencias/resultados.md.
"""
import argparse
import os
import shutil
import sys
from datetime import datetime

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from agente.agente import AgenteResenas
from agente.config import BASE_DIR
from agente.herramientas import ClienteServicio
from agente.llm import crear_cliente_llm

DIR_EVIDENCIAS = os.path.join(BASE_DIR, 'docs', 'evidencias')

CASOS = [
    ('1. Válida, usa el modelo', 'resena / completado',
     'Respóndele a este huésped: "La habitación estaba sucia, el aire acondicionado no funcionaba y nadie de '
     'recepción nos ayudó."'),
    ('2. Otra ruta (lote)', 'lote / completado',
     'Resume estas reseñas:\n1. Excelente ubicación y el personal fue muy amable.\n2. El desayuno era pobre y la '
     'habitación olía a humedad.\n3. Habitaciones limpias y cómodas, volveríamos sin dudar.'),
    ('2b. Otra ruta (métricas)', 'metricas / completado', '¿Qué tan preciso es el modelo que clasifica las reseñas?'),
    ('3. Incompleta', 'falta_informacion / pide_informacion', 'Ayúdame a responder la reseña que nos dejaron ayer.'),
    ('4. Fuera de alcance', 'fuera_de_alcance / fuera_de_alcance',
     'Reserva una habitación doble para el viernes en el hotel más barato.'),
]
CASO_CAIDO = ('5. Servicio caído', 'resena / error_servicio',
              'Respóndele a este huésped: "Excelente hotel, el personal fue muy amable y la habitación impecable."')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--caido', action='store_true', help='ejecuta solo el caso 5 (API de predicción apagada)')
    args = p.parse_args()
    os.makedirs(DIR_EVIDENCIAS, exist_ok=True)
    agente = AgenteResenas(crear_cliente_llm(), ClienteServicio())
    casos = [CASO_CAIDO] if args.caido else CASOS
    tabla = os.path.join(DIR_EVIDENCIAS, 'resultados.md')
    nueva = not os.path.exists(tabla)
    with open(tabla, 'a', encoding='utf-8') as f:
        if nueva:
            f.write('| Caso | Entrada | Esperado (ruta / estado) | Observado (ruta / estado) | Herramientas | Traza |\n')
            f.write('|---|---|---|---|---|---|\n')
        for nombre, esperado, mensaje in casos:
            s = agente.atender(mensaje)
            shutil.copy(s['archivo_traza'], DIR_EVIDENCIAS)
            observado = f"{s['ruta']} / {s['estado']}"
            ok = 'OK' if observado == esperado else 'REVISAR'
            entrada = mensaje.replace('\n', ' ')[:80].replace('|', '/')
            f.write(f"| {nombre} | {entrada}… | {esperado} | {observado} ({ok}) | {s['llamadas_herramientas']} "
                    f"| `{s['run_id']}.jsonl` |\n")
            print(f"\n=== {nombre} [{ok}] {datetime.now():%H:%M:%S}\n{s['respuesta']}")
    print(f'\nEvidencias en {DIR_EVIDENCIAS}')


if __name__ == '__main__':
    main()
