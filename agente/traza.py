"""Registro de cada ejecución: ruta elegida, herramientas, resultados y errores (JSONL)."""
import json
import os
import uuid
from datetime import datetime

from agente.config import DIR_TRAZAS


class Traza:
    def __init__(self, mensaje: str, dir_trazas: str = DIR_TRAZAS):
        self.run_id = datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:6]
        self.eventos: list[dict] = []
        self.dir_trazas = dir_trazas
        self.registrar('inicio', mensaje=mensaje)

    def registrar(self, tipo: str, **datos) -> dict:
        evento = {
            'run_id': self.run_id,
            'n': len(self.eventos) + 1,
            'hora': datetime.now().isoformat(timespec='milliseconds'),
            'tipo': tipo,
            **datos,
        }
        self.eventos.append(evento)
        return evento

    @property
    def ruta_archivo(self) -> str:
        return os.path.join(self.dir_trazas, f'{self.run_id}.jsonl')

    def guardar(self) -> str:
        os.makedirs(self.dir_trazas, exist_ok=True)
        with open(self.ruta_archivo, 'w', encoding='utf-8') as f:
            for evento in self.eventos:
                f.write(json.dumps(evento, ensure_ascii=False, default=str) + '\n')
        return self.ruta_archivo


def leer_traza(run_id: str, dir_trazas: str = DIR_TRAZAS) -> list[dict]:
    if not run_id.replace('-', '').isalnum():
        raise ValueError('Identificador de ejecución inválido.')
    ruta = os.path.join(dir_trazas, f'{run_id}.jsonl')
    with open(ruta, encoding='utf-8') as f:
        return [json.loads(linea) for linea in f if linea.strip()]
