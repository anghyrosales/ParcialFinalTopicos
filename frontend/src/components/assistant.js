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
const rutas = {resena: 'Reseña', lote: 'Varias reseñas', metricas: 'Modelo', falta_informacion: 'Falta información', fuera_de_alcance: 'Fuera de tema'};
let ocupado = false;

const escapar = (t) => String(t ?? '').replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const pct = (p, d = 1) => `${(Number(p) * 100).toFixed(d).replace('.', ',')} %`;
const parrafos = (t) => escapar(t).split(/\n{2,}/).map((b) => `<p>${b.replace(/\n/g, '<br>')}</p>`).join('');

// ---------------------------------------------------------------- registro de ejecución
function describir(e) {
  switch (e.tipo) {
    case 'inicio': return ['Solicitud recibida', ''];
    case 'ruta': return ['Router', `eligió <code>${escapar(e.intencion)}</code> con confianza ${Number(e.confianza).toFixed(2)}. ${escapar(e.motivo)}`];
    case 'ruta_ajustada': return ['Ruta ajustada', `<code>${escapar(e.intencion)}</code>: ${escapar(e.motivo)}`];
    case 'decision_llm': return ['El LLM decide', e.herramientas.length ? `usar <code>${escapar(e.herramientas.join(', '))}</code>` : 'responder'];
    case 'herramienta': return e.ok
      ? ['Herramienta', `<code>${escapar(e.nombre)}</code> respondió${e.resultado?.sentimiento ? `: ${escapar(e.resultado.sentimiento)} (${pct(e.resultado.probabilidad)})` : ''}`]
      : ['Herramienta con error', `<code>${escapar(e.nombre)}</code>: ${escapar(e.error)}`];
    case 'compuerta': return [e.continuar === false ? 'Compuerta: corte' : 'Compuerta: continúa', escapar(e.detalle)];
    case 'eslabon': return ['Eslabón', `<code>${escapar(e.nombre)}</code> completado`];
    case 'pedir_informacion': return ['Pide información', ''];
    case 'rechazo': return ['Fuera de alcance', ''];
    case 'error': return [`Error (${escapar(e.origen)})`, escapar(e.detalle)];
    case 'fin': return ['Fin', `<code>${escapar(e.estado)}</code> · ${e.llamadas_herramientas} llamada(s) a herramientas`];
    default: return [escapar(e.tipo), ''];
  }
}

// ---------------------------------------------------------------- bloques de la respuesta
function sentimiento(r) {
  const positivo = r.sentimiento === 'Positivo';
  return `<div class="sentiment ${positivo ? 'is-positive' : 'is-negative'}">
    <div class="sentiment-row"><span class="sentiment-label">${escapar(r.sentimiento)}</span><span class="sentiment-value">${pct(r.probabilidad)}</span></div>
    <div class="sentiment-bar"><span style="width:${(Number(r.probabilidad) * 100).toFixed(1)}%"></span></div>
    <span class="sentiment-note">Seguridad del clasificador${r.ambigua ? ' · posible opinión mixta' : ''}</span>
  </div>`;
}

function aspectos(a) {
  const chips = (lista, clase) => lista.map((x) => `<span class="aspect ${clase}">${escapar(x)}</span>`).join('');
  const todos = chips(a.positivos || [], 'good') + chips(a.negativos || [], 'bad');
  return `<section class="answer-block"><h4>Resumen</h4><p>${escapar(a.resumen)}</p>${todos ? `<div class="aspects">${todos}</div>` : ''}</section>`;
}

function borrador(texto) {
  return `<section class="draft"><div class="draft-head"><h4>Borrador de respuesta</h4><button type="button" class="copy" data-copy>Copiar</button></div><div class="draft-body">${parrafos(texto)}</div></section>`;
}

function aviso(tipo, titulo, texto) {
  return `<div class="notice notice-${tipo}"><strong>${escapar(titulo)}</strong>${parrafos(texto)}</div>`;
}

function cifras(items) {
  return `<div class="stats">${items.map(([v, l, c]) => `<div class="stat ${c || ''}"><strong>${escapar(v)}</strong><span>${escapar(l)}</span></div>`).join('')}</div>`;
}

function contenido(datos) {
  const r = datos.resultado || {};
  switch (datos.estado) {
    case 'completado':
      if (datos.ruta === 'resena') return sentimiento(r) + aspectos(r.aspectos) + borrador(r.borrador);
      if (datos.ruta === 'lote') {
        const filas = (r.resultados || []).map((x) => `<li><span>Reseña ${x.indice}</span><span class="${x.sentimiento === 'Positivo' ? 'good' : 'bad'}">${escapar(x.sentimiento)} · ${pct(x.probabilidad, 0)}</span></li>`).join('');
        return cifras([[r.total, 'reseñas'], [r.positivos, 'positivas', 'good'], [r.negativos, 'negativas', 'bad']])
          + `<ul class="batch-list">${filas}</ul><section class="answer-block"><h4>Resumen para el hotel</h4>${parrafos(datos.respuesta)}</section>`;
      }
      if (datos.ruta === 'metricas' && r.accuracy != null) {
        return cifras([[pct(r.accuracy), 'exactitud'], [Number(r.f1_weighted).toFixed(3).replace('.', ','), 'F1 ponderado'], [r.muestras_test, 'reseñas de prueba']])
          + `<section class="answer-block">${parrafos(datos.respuesta)}</section>`;
      }
      return `<section class="answer-block">${parrafos(datos.respuesta)}</section>`;
    case 'cortado_por_compuerta':
      return sentimiento(r) + aviso('warn', 'El agente se detuvo', `La seguridad del clasificador es menor que el mínimo exigido (${pct(r.umbral_corte, 0)}). No se redactó una respuesta para no contestar con un tono equivocado. Revisa la reseña manualmente o envíala con más detalle.`);
    case 'pide_informacion': return aviso('info', 'Necesito un dato más', datos.respuesta);
    case 'fuera_de_alcance': return aviso('info', 'Fuera de mi tema', datos.respuesta);
    case 'entrada_invalida': return aviso('warn', 'Revisa el mensaje', datos.respuesta);
    default: return aviso('error', 'No se pudo completar', datos.respuesta);
  }
}

function mostrar(datos) {
  const badge = $('#assistant-route');
  badge.hidden = false;
  badge.textContent = datos.ruta ? rutas[datos.ruta] || datos.ruta : 'Sin ruta';
  badge.dataset.estado = datos.estado;
  $('#assistant-answer').innerHTML = contenido(datos);
  $('#assistant-run').textContent = `${(datos.traza || []).length} pasos`;
  $('#assistant-trace').innerHTML = (datos.traza || []).map((e) => {
    const [titulo, detalle] = describir(e);
    return `<li data-tipo="${escapar(e.tipo)}"${e.continuar === false || e.tipo === 'error' ? ' data-alerta' : ''}><b>${titulo}</b>${detalle ? `<span>${detalle}</span>` : ''}</li>`;
  }).join('');
  $('.assistant-trace').hidden = !(datos.traza || []).length;
}

function cargando() {
  $('#assistant-route').hidden = true;
  $('.assistant-trace').hidden = true;
  $('#assistant-answer').innerHTML = '<div class="answer-loading"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span><p>El agente está trabajando. Con un modelo local puede tardar hasta un minuto.</p></div>';
}

async function enviar() {
  const mensaje = input.value.trim();
  if (ocupado) return;
  if (!mensaje) { $('#assistant-message').textContent = 'Escribe una solicitud o elige un caso.'; input.focus(); return; }
  ocupado = true;
  $('#assistant-send').disabled = true;
  $('#assistant-message').textContent = '';
  $('.assistant-card').setAttribute('aria-busy', 'true');
  cargando();
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 300000); // un modelo local puede tardar
  try {
    const res = await fetch(`${AGENTE_URL}/agente`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({mensaje}), signal: controller.signal});
    const datos = await res.json();
    if (!res.ok) throw new Error(datos.detail?.[0]?.msg || datos.detail || `El agente respondió con código ${res.status}.`);
    mostrar(datos);
  } catch (error) {
    const texto = error.name === 'AbortError' ? 'El agente tardó demasiado.' : error instanceof TypeError ? 'No se pudo conectar con el agente. Comprueba que esté iniciado en el puerto 8001.' : error.message;
    $('#assistant-answer').innerHTML = aviso('error', 'Sin respuesta', texto);
  } finally {
    clearTimeout(timeout);
    ocupado = false;
    $('#assistant-send').disabled = false;
    $('.assistant-card').setAttribute('aria-busy', 'false');
  }
}

async function comprobar() {
  const [clasificador, llm] = document.querySelectorAll('#assistant-status li');
  const marcar = (li, estado, texto) => { li.dataset.estado = estado; li.textContent = texto; };
  try {
    const res = await fetch(`${AGENTE_URL}/agente/status`);
    const datos = await res.json();
    marcar(clasificador, datos.servicio_prediccion.disponible ? 'ok' : 'error', datos.servicio_prediccion.disponible ? 'Agente Opinómetro' : 'Agente Opinómetro: clasificador apagado');
    if (datos.llm.proveedor === 'ollama') {
      if (!datos.llm.disponible) marcar(llm, 'error', 'Ollama apagado');
      else if (!datos.llm.modelo_descargado) marcar(llm, 'error', `Falta ${datos.llm.modelo}`);
      else marcar(llm, 'ok', datos.llm.modelo);
    } else marcar(llm, datos.llm.disponible ? 'ok' : 'error', datos.llm.proveedor);
  } catch {
    marcar(clasificador, 'error', 'Agente apagado (puerto 8001)');
    llm.hidden = true;
  }
}

input.addEventListener('input', () => { $('#assistant-counter').textContent = `${input.value.length} / 6000`; });
input.addEventListener('keydown', (e) => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) enviar(); });
$('#assistant-send').addEventListener('click', enviar);
$('#assistant-clear').addEventListener('click', () => { input.value = ''; input.dispatchEvent(new Event('input')); $('#assistant-message').textContent = ''; input.focus(); });
document.querySelectorAll('[data-case]').forEach((b) => b.addEventListener('click', () => { input.value = casos[b.dataset.case]; input.dispatchEvent(new Event('input')); input.focus(); }));
$('#assistant-answer').addEventListener('click', async (e) => {
  const boton = e.target.closest('[data-copy]');
  if (!boton) return;
  const texto = boton.closest('.draft').querySelector('.draft-body').innerText.trim();
  try { await navigator.clipboard.writeText(texto); boton.textContent = 'Copiado'; } catch { boton.textContent = 'No se pudo copiar'; }
  setTimeout(() => { boton.textContent = 'Copiar'; }, 1800);
});
comprobar();
