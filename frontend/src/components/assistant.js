// Panel del agente IA. Habla con el servidor del agente (puerto 8001), no con la API de predicción.
export const AGENTE_URL = 'http://127.0.0.1:8001';
const $ = (selector) => document.querySelector(selector);
const input = $('#assistant-input');
const casos = {
  valida: 'Respóndele a este huésped: "La habitación estaba sucia, el aire acondicionado no funcionaba y nadie de recepción nos ayudó."',
  lote: 'Resume estas reseñas:\n1. Excelente ubicación y el personal fue muy amable.\n2. El desayuno era pobre y la habitación olía a humedad.\n3. Habitaciones limpias y cómodas, volveríamos sin dudar.',
  metricas: '¿Qué tan preciso es el modelo que clasifica las reseñas?',
  incompleta: 'Ayúdame a responder la reseña que nos dejaron ayer.',
  fuera: 'Reserva una habitación doble para el viernes en el hotel más barato.',
};
const rutas = {resena: 'Reseña', lote: 'Lote', metricas: 'Métricas', falta_informacion: 'Pide información', fuera_de_alcance: 'Fuera de alcance'};
let ocupado = false;

const escapar = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

function describir(e) {
  switch (e.tipo) {
    case 'inicio': return 'Solicitud recibida';
    case 'ruta': return `Router → <code>${escapar(e.intencion)}</code> (confianza ${Number(e.confianza).toFixed(2)}): ${escapar(e.motivo)}`;
    case 'ruta_ajustada': return `Ruta ajustada → <code>${escapar(e.intencion)}</code>: ${escapar(e.motivo)}`;
    case 'decision_llm': return `LLM decide: <code>${escapar(e.accion)}</code>${e.herramientas.length ? ' ' + escapar(e.herramientas.join(', ')) : ''}`;
    case 'herramienta': return e.ok ? `Herramienta <code>${escapar(e.nombre)}</code> → ${escapar(JSON.stringify(e.resultado))}` : `Herramienta <code>${escapar(e.nombre)}</code> falló: ${escapar(e.error)}`;
    case 'compuerta': return `Compuerta <code>${escapar(e.nombre)}</code>: ${escapar(e.detalle)}`;
    case 'eslabon': return `Eslabón <code>${escapar(e.nombre)}</code> completado`;
    case 'pedir_informacion': return 'El agente pide información adicional';
    case 'rechazo': return 'Solicitud fuera del alcance del agente';
    case 'error': return `Error (${escapar(e.origen)}): ${escapar(e.detalle)}`;
    case 'fin': return `Fin: <code>${escapar(e.estado)}</code> · ${e.llamadas_herramientas} llamada(s) a herramientas`;
    default: return escapar(e.tipo);
  }
}

function mostrar(datos) {
  const badge = $('#assistant-route');
  badge.textContent = datos.ruta ? rutas[datos.ruta] || datos.ruta : datos.estado;
  badge.dataset.estado = datos.estado;
  const r = datos.resultado;
  const cabecera = r && r.sentimiento ? `<strong>${escapar(r.sentimiento)} · ${(r.probabilidad * 100).toFixed(1)}%</strong> (modelo del primer parcial, modo ${escapar(r.modo_modelo)})\n\n` : '';
  $('#assistant-answer').innerHTML = cabecera + escapar(datos.respuesta);
  $('#assistant-run').textContent = `· ${datos.run_id}`;
  $('#assistant-trace').innerHTML = datos.traza.map((e) => `<li>${describir(e)}</li>`).join('');
}

async function enviar() {
  const mensaje = input.value.trim();
  if (ocupado) return;
  if (!mensaje) { $('#assistant-message').textContent = 'Escribe una solicitud para el asistente.'; input.focus(); return; }
  ocupado = true;
  $('#assistant-send').disabled = true;
  $('#assistant-message').textContent = 'El agente está trabajando…';
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 300000); // un modelo local puede tardar
  try {
    const res = await fetch(`${AGENTE_URL}/agente`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mensaje}), signal: controller.signal});
    const datos = await res.json();
    if (!res.ok) throw new Error(datos.detail?.[0]?.msg || datos.detail || `El agente respondió con código ${res.status}.`);
    mostrar(datos);
    $('#assistant-message').textContent = `Listo. Traza guardada como ${datos.run_id}.jsonl`;
  } catch (error) {
    const texto = error.name === 'AbortError' ? 'El agente tardó demasiado.' : error instanceof TypeError ? 'No se pudo conectar con el agente. Comprueba que esté iniciado en el puerto 8001.' : error.message;
    $('#assistant-message').textContent = texto;
  } finally {
    clearTimeout(timeout);
    ocupado = false;
    $('#assistant-send').disabled = false;
  }
}

async function comprobar() {
  try {
    const res = await fetch(`${AGENTE_URL}/agente/status`);
    const datos = await res.json();
    const partes = [datos.servicio_prediccion.disponible ? 'CLASIFICADOR OK' : 'CLASIFICADOR NO DISPONIBLE'];
    if (datos.llm.proveedor === 'ollama') partes.push(!datos.llm.disponible ? 'OLLAMA APAGADO' : datos.llm.modelo_descargado ? `OLLAMA ${datos.llm.modelo.toUpperCase()}` : `FALTA DESCARGAR ${datos.llm.modelo.toUpperCase()}`);
    else partes.push(`LLM ${datos.llm.proveedor.toUpperCase()}`);
    $('#assistant-status').textContent = partes.join(' · ');
  } catch {
    $('#assistant-status').textContent = 'AGENTE NO INICIADO (PUERTO 8001)';
  }
}

input.addEventListener('input', () => { $('#assistant-counter').textContent = `${input.value.length} / 6000`; });
input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) enviar(); });
$('#assistant-send').addEventListener('click', enviar);
$('#assistant-clear').addEventListener('click', () => { input.value = ''; input.dispatchEvent(new Event('input')); input.focus(); });
document.querySelectorAll('[data-case]').forEach((b) => b.addEventListener('click', () => { input.value = casos[b.dataset.case]; input.dispatchEvent(new Event('input')); input.focus(); }));
comprobar();
