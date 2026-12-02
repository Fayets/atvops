/**
 * FRONTERA DE DATOS.
 *
 * Todo lo que el dashboard muestra entra por acá, y todo sale de una fuente real.
 * Lo que todavía no tiene fuente conectada se muestra en cero: nunca datos inventados.
 *
 *   getFulfillment()  → GET /api/clientes (transcripts de Discord + score)
 *   getVentas()       → GET /api/ventas (base de ATV Ops: llamadas, cierres, cash)
 *   getMisLlamadas()  → GET /api/ventas/mis-llamadas (las llamadas del closer)
 *   getSetterDashboard() → GET /api/ventas/mi-setting (reportes diarios del setter)
 *   getVentasDirectorHome() → CRM general + -- en segmentos sin fuente (calif./descalif.)
 *   getMarketing()    → GET /api/ventas/marketing (Ads, reels, YouTube, historias, setting)
 *   getCobranza()     → GET /api/ventas/cobranza (cuotas del esquema clients)
 *   getFulfillmentOps() → GET /api/ventas/cartera-ops (altas, bajas, vencimientos)
 *   getMetasMes()     → decreto del equipo + avance real
 *   getHome()         → composición de las anteriores
 *
 * Sin fuente todavía: onboarding, grietas de datos, upsells y recompras, NPS y quejas.
 * Esas funciones devuelven cero o listas vacías a propósito.
 *
 * @typedef {import('./types.js').Metric} Metric
 * @typedef {import('./types.js').ResumenArea} ResumenArea
 */

import {
  calcularAvance,
  calcularDiagnostico,
  decretoPlantilla,
  leerDecretoGuardado,
  tasasImplicitas,
  ponerDecretos,
} from '../lib/metasMes.js';
import { contextoDeMes } from '../lib/mes.js';
import {
  calcularCloseRate,
  calcularShowRate,
  esShow,
  resumenCalendarioHoy,
} from '../lib/dispositions.js';
import { chatsDelMes } from '../lib/chats.js';
import {
  cuotasCloserDesdeProyeccion,
  cuotasSetterDesdeProyeccion,
  estadoVsRitmo,
} from '../lib/cuotasMes.js';
import { coberturaAutomatizacion, DATA_FIELDS, SOURCE_LIST, SOURCES } from './sources.js';
import { ahora, diasEntre, formatValue, hoyIso, mesId, nombreMesAnio, formatFecha } from '../lib/format.js';
import { diaDentroDelMes, diasDelMes, ritmo, semanaIso } from '../lib/pacing.js';
import {
  accionMarketing,
  accionVentas,
  accionesCobranza,
  accionesFulfillment,
  accionesOperativas,
  grietasOperativas,
  ordenarAcciones,
} from '../lib/acciones.js';
import { clearSession, getStoredUser, getToken, renovarToken } from '../lib/auth.js';
import { calcularSalud, BLOCKERS, SEMAFORO, VENTANA_ONBOARDING } from '../lib/scoring.js';

/** Latencia simulada: obliga a que los componentes manejen el estado de carga. */
/** @template T @param {T} data @returns {Promise<T>} */
function responder(data) {
  return Promise.resolve(data);
}

/** El acumulado puede venir hasta fin de mes; el ritmo usa solo hasta hoy. */
function recortarAcumulado(acumulado, diaHoy) {
  if (!acumulado?.length || diaHoy <= 0) return [];
  return acumulado.slice(0, Math.min(diaHoy, acumulado.length));
}


/* ---------------------------------------------------------------- clientes */

/** Cartera real: un canal de Discord (boost/advantage/avanzados/principiantes) = un cliente. */
async function cargarCarteraDiscord() {
  return pedir('/api/clientes');
}

function notaPorCategoria(por) {
  const p = por ?? {};
  const partes = [
    p.boost != null ? `${p.boost} Boost` : null,
    p.advantage != null ? `${p.advantage} Advantage` : null,
    p.avanzados != null ? `${p.avanzados} Avanzados` : null,
    p.principiantes != null ? `${p.principiantes} Principiantes` : null,
    p.mentoria != null ? `${p.mentoria} Mentoría (legacy)` : null,
  ].filter(Boolean);
  return partes.length ? `${partes.join(' · ')}. Salen de Discord.` : 'Canales de Discord.';
}

export async function getClientes() {
  const cartera = await cargarCarteraDiscord();
  const activos = cartera.clientes.filter((c) => c.estado === 'activo');
  const ahoraIso = ahora().toISOString();

  /** @type {Metric[]} */
  const kpis = [
    {
      id: 'clientes_activos',
      label: 'Clientes activos',
      value: activos.length,
      format: 'count',
      previous: null,
      sourceId: 'discord_transcripts',
      updatedAt: ahoraIso,
      nota: notaPorCategoria(cartera.resumen.por_categoria),
    },
    {
      id: 'pct_activados',
      detalle: detalleDe(activos.filter((c) => c.activacion?.activado), (c) => (c.activacion?.primerResultadoAt ? formatFecha(c.activacion.primerResultadoAt) : null), () => 'ok', 'Clientes con resultado detectado en el canal.'),
      label: 'Con win en el canal',
      value: activos.length
        ? (activos.filter((c) => c.activacion?.activado).length / activos.length) * 100
        : 0,
      format: 'pct',
      previous: null,
      sourceId: 'discord_transcripts',
      updatedAt: ahoraIso,
      nota: 'Heurística sobre el transcript (venta/cierre/cobro).',
    },
    {
      id: 'canales_con_mensajes',
      label: 'Mensajes en transcripts',
      value: cartera.resumen.mensajes,
      format: 'count',
      previous: null,
      sourceId: 'discord_transcripts',
      updatedAt: ahoraIso,
      nota: cartera.base_disponible
        ? 'Suma de los .txt que escribe el bot.'
        : 'No se encontró el directorio de transcripts.',
    },
    {
      id: 'silencio_7d',
      detalle: detalleDe(activos.filter((c) => c.engagement.diasSinMensaje >= 7).sort((a, b) => b.engagement.diasSinMensaje - a.engagement.diasSinMensaje), (c) => `${c.engagement.diasSinMensaje} d sin mensaje`, (c) => (c.engagement.diasSinMensaje >= 14 ? 'alert' : 'warn'), 'Canales sin mensaje del cliente hace 7 días o más.'),
      label: 'En silencio ≥ 7 días',
      value: activos.filter((c) => c.engagement.diasSinMensaje >= 7).length,
      format: 'count',
      previous: null,
      sourceId: 'discord_transcripts',
      updatedAt: ahoraIso,
      good: 'down',
    },
  ];

  return {
    clientes: cartera.clientes,
    coaches: cartera.coaches,
    actividad: cartera.actividad,
    semanas: cartera.semanas,
    resumen: cartera.resumen,
    kpis,
  };
}


/* ------------------------------------------------------------- fulfillment */

/** Mediana de una lista de números (ignora null/undefined). */
function mediana(xs) {
  const vals = xs.filter((x) => x != null && !Number.isNaN(x));
  if (!vals.length) return 0;
  const o = [...vals].sort((a, b) => a - b);
  const m = Math.floor(o.length / 2);
  return o.length % 2 ? o[m] : (o[m - 1] + o[m]) / 2;
}

function clientesConSalud(clientes) {
  return clientes.map((c) => ({ ...c, salud: calcularSalud(c) }));
}

/** Cohortes por mes de entrada: cuántos ya salieron de onboarding (≥31 d). */
function cohortesOnboarding(clientes, hoy) {
  /** @type {Record<string, { mes: string, entraron: number, salieron: number, dias: number[] }>} */
  const porMes = {};
  for (const c of clientes) {
    const mes = (c.entradaAt ?? '').slice(0, 7);
    if (!mes) continue;
    if (!porMes[mes]) porMes[mes] = { mes, entraron: 0, salieron: 0, dias: [] };
    porMes[mes].entraron += 1;
    const dias = c.onboarding?.dias ?? diasEntre(c.entradaAt, hoy);
    if (dias >= VENTANA_ONBOARDING) {
      porMes[mes].salieron += 1;
      porMes[mes].dias.push(VENTANA_ONBOARDING);
    } else {
      porMes[mes].dias.push(dias);
    }
  }
  return Object.values(porMes)
    .sort((a, b) => a.mes.localeCompare(b.mes))
    .map((c) => ({
      mes: c.mes,
      entraron: c.entraron,
      salieron: c.salieron,
      activados30: c.salieron, // compat con pantallas viejas
      medianaDias: c.dias.length ? mediana(c.dias) : 0,
    }));
}

/**
 * Reloj de onboarding: arranca en la entrada al canal y dura 31 días.
 * @param {object} c
 * @param {string} hoy
 */
function conOnboarding(c, hoy) {
  const dias = c.entradaAt ? diasEntre(c.entradaAt, hoy) : 0;
  const enFase = dias < VENTANA_ONBOARDING;
  return {
    ...c,
    onboardingDias: enFase ? dias : VENTANA_ONBOARDING,
    onboarding: {
      inicioAt: c.entradaAt,
      dias,
      enFase,
      salio: !enFase,
      diasRestantes: Math.max(0, VENTANA_ONBOARDING - dias),
    },
  };
}

/** Señales derivadas del canal (sin clasificador NLP todavía). */
function senalesDesdeActivos(activos) {
  return activos
    .filter((c) => c.engagement.diasSinMensaje >= 7)
    .sort((a, b) => b.engagement.diasSinMensaje - a.engagement.diasSinMensaje)
    .map((c) => ({
      id: `silencio_${c.id}`,
      clienteId: c.id,
      tipo: 'silencio',
      peso: 'negativa',
      extracto: `${c.nombre} lleva ${c.engagement.diasSinMensaje} días sin escribir en #${c.canal ?? c.id}.`,
      fechaAt: c.ultimaActividadAt ?? ahora().toISOString(),
    }));
}

function metricasCoaches(clientes, coaches) {
  return coaches.map((coach) => {
    const suyos = clientes.filter((c) => c.coachId === coach.id && c.estado === 'activo');
    const activados = suyos.filter((c) => c.activacion.activado);
    const enVentana = activados.filter((c) => (c.activacion.diasHastaResultado ?? 99) <= 30);
    const elegibles = suyos.filter(
      (c) => c.activacion.activado || diasEntre(c.entradaAt, ahora().toISOString()) > 30,
    );

    return {
      ...coach,
      clientes: suyos.length,
      mrrGestionadoUsd: null,
      scorePromedio: suyos.length ? Math.round(suyos.reduce((s, c) => s + c.salud.score, 0) / suyos.length) : 0,
      respuestaHs: mediana(suyos.map((c) => c.engagement.respuestaCoachHs)),
      activacion30: elegibles.length ? (enVentana.length / elegibles.length) * 100 : 0,
      medianaActivacionDias: mediana(activados.map((c) => c.activacion.diasHastaResultado ?? 0)),
      semaforo: {
        verde: suyos.filter((c) => c.salud.semaforo === 'verde').length,
        amarillo: suyos.filter((c) => c.salud.semaforo === 'amarillo').length,
        rojo: suyos.filter((c) => c.salud.semaforo === 'rojo').length,
      },
      mensajesCoachSemana: suyos.reduce((s, c) => s + c.engagement.mensajesCoachSemana, 0),
    };
  });
}


/**
 * Lista de canales detrás de un número, para que cualquier KPI pueda mostrar
 * de dónde sale. @param {any[]} clientes @param {(c: any) => string | null} [valor] @param {(c: any) => string} [tono]
 */
function detalleDe(clientes, valor, tono, titulo) {
  return {
    titulo,
    items: clientes.map((c) => ({
      id: c.id,
      nombre: c.nombre,
      canalId: c.canalId,
      categoria: c.categoria,
      valor: valor ? valor(c) : null,
      tono: tono ? tono(c) : 'plain',
    })),
  };
}

const tonoSemaforo = (c) => (c.salud?.semaforo === 'verde' ? 'ok' : c.salud?.semaforo === 'amarillo' ? 'warn' : 'alert');

export async function getFulfillment() {
  const cartera = await cargarCarteraDiscord();
  const hoy = ahora().toISOString();
  const computedAt = hoy;
  const clientes = clientesConSalud(cartera.clientes).map((c) => conOnboarding(c, hoy));
  const activos = clientes.filter((c) => c.estado === 'activo');

  const enOnboarding = activos.filter((c) => c.onboarding.enFase);
  const salieronOnboarding = activos.filter((c) => c.onboarding.salio);
  const porCompletar = enOnboarding.filter((c) => c.onboarding.diasRestantes <= 7);
  const medianaDiaOnb = mediana(enOnboarding.map((c) => c.onboarding.dias));
  const pctEnOnboarding = activos.length ? (enOnboarding.length / activos.length) * 100 : 0;

  const elegibles = activos.filter(
    (c) => c.activacion.activado || diasEntre(c.entradaAt, hoy) > 30,
  );
  const activadosEnVentana = elegibles.filter(
    (c) => c.activacion.activado && (c.activacion.diasHastaResultado ?? 99) <= 30,
  );
  const sinActivar = activos.filter((c) => !c.activacion.activado);
  const medianaActivacion = mediana(
    activos.filter((c) => c.activacion.activado).map((c) => c.activacion.diasHastaResultado ?? 0),
  );

  const verdes = activos.filter((c) => c.salud.semaforo === 'verde');
  const rojos = activos.filter((c) => c.salud.semaforo === 'rojo');
  const amarillos = activos.filter((c) => c.salud.semaforo === 'amarillo');
  const mixGlobal = ['implementacion', 'soporte', 'queja', 'celebracion'].reduce((acc, k) => {
    acc[k] = 0;
    return acc;
  }, {});
  const mixDisponible = activos.some((c) => !c.engagement.mixPendiente && Object.values(c.engagement.mix ?? {}).some((v) => v > 0));
  if (mixDisponible) {
    for (const k of Object.keys(mixGlobal)) {
      mixGlobal[k] = Math.round(activos.reduce((s, c) => s + (c.engagement.mix?.[k] ?? 0), 0) / activos.length);
    }
  }

  const coaches = metricasCoaches(clientes, cartera.coaches);

  const silencio = activos.filter((c) => c.engagement.diasSinMensaje >= 7);
  const caidaFuerte = activos.filter((c) => (c.engagement.tendencia ?? 0) <= -30);
  const sinActivarFuera = activos.filter(
    (c) => !c.activacion.activado && diasEntre(c.entradaAt, hoy) > 30,
  );
  const churnIntent = activos.filter((c) => c.churnIntent?.detectado);
  const enRiesgo = activos.filter((c) => c.salud.semaforo !== 'verde');
  const activados = activos.filter((c) => c.activacion.activado);
  const winsRecientes = activados.filter((c) => {
    const at = c.activacion.primerResultadoAt;
    if (!at) return false;
    return diasEntre(at, hoy) <= 30;
  });
  const momentumPos = activos.filter((c) => (c.engagement.tendencia ?? 0) >= 20);
  const candidatos = activos.filter((c) => c.expansion?.candidatoUpsell);
  const pctQueja = mixDisponible ? (mixGlobal.queja ?? 0) : null;

  // Ficha viva de Claude (cerebro): fases, riesgo y wins con fecha.
  const conFicha = activos.filter((c) => c.ficha);
  const fases = (cartera.fases ?? []).map((f) => ({
    ...f,
    clientes: activos.filter((c) => c.fase?.id === f.id),
  }));
  const sinFase = activos.filter((c) => !c.fase);
  const riesgoAlto = conFicha.filter((c) => c.ficha.riesgo === 'alto').sort((a, b) => a.salud.score - b.salud.score);
  const riesgoMedio = conFicha.filter((c) => c.ficha.riesgo === 'medio');
  const winsIA = conFicha
    .flatMap((c) => (c.ficha.wins ?? []).map((w) => ({ ...w, clienteId: c.id, nombre: c.nombre, canal: c.canal, categoria: c.categoria })))
    .filter((w) => w.fecha && diasEntre(w.fecha, hoy) <= 30)
    .sort((a, b) => (b.fecha || '').localeCompare(a.fecha || ''));

  /** @type {Record<string, import('./types.js').Metric[]>} */
  const kpis = {
    onboarding: [
      {
        id: 'en_onboarding',
        detalle: detalleDe(
          [...enOnboarding].sort((a, b) => b.onboarding.dias - a.onboarding.dias),
          (c) => `día ${c.onboarding.dias}/${VENTANA_ONBOARDING}`,
          (c) => (c.onboarding.diasRestantes <= 7 ? 'warn' : 'ok'),
          `Clientes en fase onboarding (día 0–${VENTANA_ONBOARDING - 1}).`,
        ),
        label: 'En onboarding',
        value: enOnboarding.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        objetivo: null,
        nota: `${enOnboarding.length} de ${activos.length} activos · ${formatValue(pctEnOnboarding, 'pct')} de la cartera`,
      },
      {
        id: 'dia_mediano_onboarding',
        detalle: detalleDe(
          [...enOnboarding].sort((a, b) => a.onboarding.dias - b.onboarding.dias),
          (c) => `día ${c.onboarding.dias}`,
          (c) => (c.onboarding.dias >= 21 ? 'warn' : 'ok'),
          'Día actual dentro de la ventana de 31 días.',
        ),
        label: 'Día mediano en la fase',
        value: medianaDiaOnb,
        format: 'days',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        objetivo: Math.floor(VENTANA_ONBOARDING / 2),
        nota: `Reloj desde la entrada al canal · salen al día ${VENTANA_ONBOARDING}.`,
      },
      {
        id: 'por_salir_onboarding',
        detalle: detalleDe(
          [...porCompletar].sort((a, b) => a.onboarding.diasRestantes - b.onboarding.diasRestantes),
          (c) => `${c.onboarding.diasRestantes} d restantes`,
          () => 'warn',
          `Quedan ≤7 días para salir de onboarding.`,
        ),
        label: 'Por salir (≤7 d)',
        value: porCompletar.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        objetivo: 0,
        nota: `Dentro de la última semana de la ventana de ${VENTANA_ONBOARDING} días.`,
      },
    ],
    activacion: [
      {
        id: 'activacion_30d',
        detalle: detalleDe(activadosEnVentana, (c) => `${c.activacion.diasHastaResultado ?? '?'} d`, () => 'ok', 'Clientes con win detectado dentro de los 30 días de entrada.'),
        label: 'Activados en 30 días',
        value: elegibles.length ? (activadosEnVentana.length / elegibles.length) * 100 : 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        objetivo: 85,
        nota: `${activadosEnVentana.length} de ${elegibles.length || 0} elegibles · win en el transcript.`,
      },
      {
        id: 'tiempo_primer_resultado',
        detalle: detalleDe([...activados].sort((a, b) => (a.activacion.diasHastaResultado ?? 0) - (b.activacion.diasHastaResultado ?? 0)), (c) => `${c.activacion.diasHastaResultado ?? '?'} d`, (c) => ((c.activacion.diasHastaResultado ?? 99) <= 14 ? 'ok' : 'warn'), 'Días desde el primer mensaje del canal hasta el primer resultado.'),
        label: 'Mediana hasta primer resultado',
        value: medianaActivacion,
        format: 'days',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        objetivo: 14,
        nota: 'Días desde el primer mensaje del canal hasta el win detectado.',
      },
      {
        id: 'sin_activar',
        detalle: detalleDe([...sinActivar].sort((a, b) => diasEntre(a.entradaAt, hoy) - diasEntre(b.entradaAt, hoy)).reverse(), (c) => `${diasEntre(c.entradaAt, hoy)} d en el programa`, (c) => (diasEntre(c.entradaAt, hoy) > 30 ? 'alert' : 'warn'), 'Sin frase de resultado (venta / cierre / cobro) en el canal.'),
        label: 'Sin activar',
        value: sinActivar.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        objetivo: 0,
        nota: 'Sin frase de resultado (venta/cierre/cobro) en el canal todavía.',
      },
    ],
    engagement: [
      {
        id: 'score_verde',
        detalle: detalleDe([...verdes].sort((a, b) => b.salud.score - a.salud.score), (c) => `score ${c.salud.score}`, () => 'ok', 'Clientes con score de salud en verde.'),
        label: 'Clientes en verde',
        value: activos.length ? (verdes.length / activos.length) * 100 : 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        objetivo: 80,
        nota: `${verdes.length} verdes · ${amarillos.length} en atención · ${rojos.length} en riesgo.`,
      },
      {
        id: 'mensajes_semana',
        detalle: detalleDe([...activos].sort((a, b) => b.engagement.mensajesClienteSemana - a.engagement.mensajesClienteSemana), (c) => `${formatValue(c.engagement.mensajesClienteSemana, 'ratio')}/sem`, (c) => (c.engagement.mensajesClienteSemana >= 2 ? 'ok' : c.engagement.mensajesClienteSemana > 0 ? 'warn' : 'alert'), 'Mensajes del cliente por semana, últimas 4 semanas.'),
        label: 'Mensajes del cliente / semana',
        value: activos.length
          ? activos.reduce((s, c) => s + c.engagement.mensajesClienteSemana, 0) / activos.length
          : 0,
        format: 'ratio',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        nota: 'Promedio de la cartera en las últimas 4 semanas del transcript.',
      },
      {
        id: 'silencio_7d',
        detalle: detalleDe([...silencio].sort((a, b) => b.engagement.diasSinMensaje - a.engagement.diasSinMensaje), (c) => `${c.engagement.diasSinMensaje} d sin mensaje`, (c) => (c.engagement.diasSinMensaje >= 14 ? 'alert' : 'warn'), 'Canales sin mensaje del cliente hace 7 días o más.'),
        label: 'Silencio ≥ 7 días',
        value: silencio.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: silencio.slice(0, 4).map((c) => c.nombre).join(' · ') || 'Ninguno.',
      },
      {
        id: 'mix_queja',
        detalle: detalleDe([...activos].filter((c) => (c.engagement.mix?.queja ?? 0) > 0).sort((a, b) => (b.engagement.mix?.queja ?? 0) - (a.engagement.mix?.queja ?? 0)), (c) => `${c.engagement.mix?.queja ?? 0}% queja`, (c) => ((c.engagement.mix?.queja ?? 0) >= 30 ? 'alert' : 'warn'), 'Canales con mensajes de queja en el mix de conversación.'),
        label: 'Queja en el mix',
        value: pctQueja ?? 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: mixDisponible
          ? `Promedio cartera · implementación ${mixGlobal.implementacion}% · celebración ${mixGlobal.celebracion}%.`
          : 'Aún no hay mensajes etiquetables en mix.',
      },
    ],
    retencion: [
      {
        id: 'en_riesgo',
        detalle: detalleDe([...enRiesgo].sort((a, b) => a.salud.score - b.salud.score), (c) => `score ${c.salud.score}`, tonoSemaforo, 'Clientes fuera de verde, peor score primero.'),
        label: 'Fuera de verde',
        value: activos.length ? (enRiesgo.length / activos.length) * 100 : 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        objetivo: 20,
        nota: `${enRiesgo.length} canales · ${rojos.length} rojos · ${amarillos.length} amarillos.`,
      },
      {
        id: 'silencio_retencion',
        detalle: detalleDe([...silencio].sort((a, b) => b.engagement.diasSinMensaje - a.engagement.diasSinMensaje), (c) => `${c.engagement.diasSinMensaje} d`, (c) => (c.engagement.diasSinMensaje >= 14 ? 'alert' : 'warn')),
        label: 'Silencio ≥ 7 días',
        value: silencio.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: 'Señal dura de churn anunciado desde el canal.',
      },
      {
        id: 'sin_activar_fuera',
        detalle: detalleDe([...sinActivarFuera].sort((a, b) => diasEntre(b.entradaAt, hoy) - diasEntre(a.entradaAt, hoy)), (c) => `${diasEntre(c.entradaAt, hoy)} d sin win`, () => 'alert', 'Pasaron la ventana de 30 días sin resultado detectable.'),
        label: 'Sin activar (>30d)',
        value: sinActivarFuera.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: 'Pasaron la ventana sin win detectable.',
      },
      {
        id: 'intencion_baja',
        detalle: detalleDe(churnIntent, (c) => (c.churnIntent?.extracto ? c.churnIntent.extracto.slice(0, 60) : 'intención de baja'), () => 'alert', 'Frases de reembolso / baja en mensajes recientes.'),
        label: 'Intención de baja',
        value: churnIntent.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: churnIntent.length
          ? churnIntent.slice(0, 3).map((c) => c.nombre).join(' · ')
          : 'Sin frases de reembolso / baja en mensajes recientes.',
      },
    ],
    outcomes: [
      {
        id: 'pct_activados',
        detalle: detalleDe([...activados].sort((a, b) => (b.activacion.primerResultadoAt ?? '').localeCompare(a.activacion.primerResultadoAt ?? '')), (c) => (c.activacion.primerResultadoAt ? formatFecha(c.activacion.primerResultadoAt) : null), () => 'ok', 'Clientes con resultado detectado en el canal.'),
        label: 'Con win en el canal',
        value: activos.length ? (activados.length / activos.length) * 100 : 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        objetivo: 70,
        nota: `${activados.length} de ${activos.length} con resultado detectado.`,
      },
      {
        id: 'wins_30d',
        detalle: detalleDe(winsRecientes, (c) => (c.activacion.primerResultadoAt ? formatFecha(c.activacion.primerResultadoAt) : null), () => 'ok', 'Primer resultado detectado en los últimos 30 días.'),
        label: 'Wins últimos 30 días',
        value: winsRecientes.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        nota: 'Primer resultado detectado en la ventana móvil de 30 días.',
      },
      {
        id: 'momentum_positivo',
        detalle: detalleDe([...momentumPos].sort((a, b) => (b.engagement.tendencia ?? 0) - (a.engagement.tendencia ?? 0)), (c) => `+${Math.round(c.engagement.tendencia ?? 0)}%`, () => 'ok', 'Tendencia de actividad ≥ +20% vs semanas previas.'),
        label: 'Momentum positivo',
        value: activos.length ? (momentumPos.length / activos.length) * 100 : 0,
        format: 'pct',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        nota: `${momentumPos.length} canales con tendencia ≥ +20%.`,
      },
    ],
    expansion: [
      {
        id: 'candidatos_upsell',
        detalle: detalleDe(candidatos, (c) => 'señal de techo', () => 'ok', 'Señal léxica de techo / siguiente nivel en el canal.'),
        label: 'Candidatos a upsell',
        value: candidatos.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        nota: 'Señal léxica de techo / siguiente nivel en el canal.',
      },
      {
        id: 'caida_actividad',
        detalle: detalleDe([...caidaFuerte].sort((a, b) => (a.engagement.tendencia ?? 0) - (b.engagement.tendencia ?? 0)), (c) => `${Math.round(c.engagement.tendencia ?? 0)}%`, () => 'alert', 'Tendencia ≤ −30% vs semanas previas.'),
        label: 'Caída fuerte de actividad',
        value: caidaFuerte.length,
        format: 'count',
        previous: null,
        sourceId: 'discord_transcripts',
        updatedAt: computedAt,
        good: 'down',
        nota: 'Tendencia ≤ −30% vs semanas previas.',
      },
    ],
  };

  const senales = senalesDesdeActivos(activos);
  for (const c of churnIntent) {
    senales.unshift({
      id: `churn_${c.id}`,
      clienteId: c.id,
      tipo: 'queja',
      peso: 'negativa',
      extracto: c.churnIntent.extracto || `${c.nombre}: intención de baja/reembolso.`,
      fechaAt: c.churnIntent.fechaAt ?? c.ultimaActividadAt ?? computedAt,
    });
  }
  for (const c of winsRecientes) {
    senales.push({
      id: `win_${c.id}`,
      clienteId: c.id,
      tipo: 'primer_resultado',
      peso: 'positiva',
      extracto: c.activacion?.descripcion || `${c.nombre}: primer resultado.`,
      fechaAt: c.activacion?.primerResultadoAt ?? c.ultimaActividadAt ?? computedAt,
    });
  }
  for (const c of candidatos.slice(0, 8)) {
    senales.push({
      id: `upsell_${c.id}`,
      clienteId: c.id,
      tipo: 'senal_upsell',
      peso: 'positiva',
      extracto: c.expansion?.motivo || `${c.nombre}: señal de upsell.`,
      fechaAt: c.ultimaActividadAt ?? computedAt,
    });
  }

  const ultimoMensajeAt =
    activos
      .map((c) => c.ultimaActividadAt)
      .filter(Boolean)
      .sort()
      .at(-1) ?? hoy;

  return {
    clientes,
    activos,
    coaches,
    actividad: cartera.actividad,
    semanas: cartera.semanas,
    senales,
    nrr: [],
    cohortes: cohortesOnboarding(clientes, hoy),
    blockers: {},
    candidatos,
    sinActivar,
    enOnboarding,
    salieronOnboarding,
    porCompletarOnboarding: porCompletar,
    silencio,
    caidaFuerte,
    sinActivarFuera,
    churnIntent,
    winsRecientes,
    momentumPos,
    fases,
    sinFase,
    conFicha,
    riesgoAlto,
    riesgoMedio,
    winsIA,
    kpis,
    mixGlobal,
    mixDisponible,
    syncAt: ultimoMensajeAt,
    resumen: cartera.resumen,
    semaforoTotales: {
      verde: verdes.length,
      amarillo: amarillos.length,
      rojo: rojos.length,
    },
    revision: [
      silencio.length
        ? `${silencio.length} canales con ≥7 días sin mensaje del cliente.`
        : 'Ningún cliente con silencio largo esta semana.',
      `${activos.length} canales de cliente leídos desde Discord (${cartera.resumen.mensajes} mensajes).`,
      churnIntent.length ? `${churnIntent.length} con intención de baja/reembolso en el texto.` : null,
    ].filter(Boolean),
  };
}

/**
 * Ficha completa de un cliente: su score con el desglose, su serie semanal y
 * las señales que salieron de su canal.
 * @param {string} clienteId
 */
export async function getFulfillmentCliente(clienteId) {
  const data = await pedir(`/api/clientes/${encodeURIComponent(clienteId)}`);
  const cliente = conOnboarding({ ...data.cliente, salud: calcularSalud(data.cliente) }, ahora().toISOString());
  const senales =
    data.senales?.length
      ? data.senales
      : senalesDesdeActivos([cliente]).filter((s) => s.clienteId === cliente.id);
  if (cliente.churnIntent?.detectado) {
    senales.unshift({
      id: `churn_${cliente.id}`,
      clienteId: cliente.id,
      tipo: 'queja',
      peso: 'negativa',
      extracto: cliente.churnIntent.extracto,
      fechaAt: cliente.churnIntent.fechaAt ?? cliente.ultimaActividadAt,
    });
  }
  const blockerId = cliente.activacion?.blocker;
  const blocker = blockerId && BLOCKERS[blockerId]
    ? { id: blockerId, ...BLOCKERS[blockerId] }
    : null;
  return {
    cliente,
    coach: data.coach,
    datos: data.datos ?? null,
    eventos: data.eventos ?? [],
    actividad: data.actividad,
    actividadDiaria: data.actividadDiaria ?? [],
    senales,
    blocker,
    semaforo: SEMAFORO[cliente.salud.semaforo],
  };
}

/* ------------------------------------------------------------------ ventas */

/** Métricas reales del CRM de Marketing (leads, llamadas, cierres, reportes diarios). */
export async function getVentasReal(mes, { refrescar = false } = {}) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  if (refrescar) q.set('refrescar', 'true');
  return pedir(`/api/ventas${q.toString() ? `?${q}` : ''}`);
}

/** Todas las llamadas del mes, de todos los closers: la lista del director. */
export async function getLlamadasDelMes(mes) {
  return pedir(`/api/ventas/llamadas-del-mes${mes ? `?mes=${mes}` : ''}`);
}

/** Las llamadas del closer logueado, con lo que ya reportó y lo que le falta. */
export async function getMisLlamadas(closer, mes) {
  // Sin mes trae la ventana alrededor de hoy, que es la que usa el bloqueo por llamadas sin cargar.
  const q = new URLSearchParams();
  if (closer) q.set('closer', closer);
  if (mes) q.set('mes', mes);
  const cola = q.toString();
  return pedir(`/api/ventas/mis-llamadas${cola ? `?${cola}` : ''}`);
}

/** El closer marca cómo salió la llamada, qué programa compró y cuánto cash dejó. */
/** Quién tomó la llamada, sin cargarle el resultado. Con el nombre vacío la deja sin dueño. */
/** `segundo`: el closer con el que la tomó en conjunto (cuenta para los dos; la plata no). */
export async function asignarCloserLlamada(leadId, closer, mes, { lista = true, segundo = false } = {}) {
  const p = new URLSearchParams();
  if (mes) p.set('mes', mes);
  if (!lista) p.set('lista', 'false');
  const q = p.toString() ? `?${p}` : '';
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/closer${q}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(segundo ? { closer2: closer } : { closer }),
  });
}

/** El programa que se ofreció en la llamada, sin cargarle el resultado. Vacío lo borra. */
/** El link de Fathom de la llamada, pegado a mano. Vacío lo borra. */
export async function guardarFathomLlamada(leadId, url, mes, { lista = true } = {}) {
  const p = new URLSearchParams();
  if (mes) p.set('mes', mes);
  if (!lista) p.set('lista', 'false');
  const q = p.toString() ? `?${p}` : '';
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/fathom${q}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url }),
  });
}

export async function ofrecerProgramaLlamada(leadId, programa, mes, { lista = true } = {}) {
  const p = new URLSearchParams();
  if (mes) p.set('mes', mes);
  if (!lista) p.set('lista', 'false');
  const q = p.toString() ? `?${p}` : '';
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/programa-ofrecido${q}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ programa }),
  });
}

export async function guardarResultadoLlamada(leadId, payload, mes, { lista = true } = {}) {
  // El id puede ser "cal:<evento>": una reunión del calendario que el backend crea en el CRM al guardar.
  // El mes viaja para que la lista que vuelve sea la del período que se está mirando.
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  if (!lista) q.set('lista', 'false');  // el calendario recarga solo: no hace falta rearmarla
  const cola = q.toString();
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/resultado${cola ? `?${cola}` : ''}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/**
 * Saca del calendario una reunión que no es de venta (un 1a1, una weekly), o la devuelve.
 * No borra nada en Google: solo deja de mostrarse en ATV Ops.
 */
/**
 * Deja la llamada en otro día dentro de ATV Ops. No toca Google Calendar: allá sigue
 * siendo cierto que se había agendado ese día.
 */
export async function moverReunion(eventoId, fecha) {
  return pedir(`/api/ventas/reuniones/${encodeURIComponent(eventoId)}/mover`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fecha }),
  });
}

export async function ocultarReunion(eventoId, { titulo, fechaAt, mostrar = false } = {}) {
  return pedir(`/api/ventas/reuniones/${encodeURIComponent(eventoId)}/ocultar${mostrar ? '?mostrar=true' : ''}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ titulo, fechaAt }),
  });
}

/** Reels y secuencias de historias del mes, traídos de Instagram con el token propio. */
export async function getInstagramPropio(mes) {
  return pedir(`/api/ventas/instagram${mes ? `?mes=${mes}` : ''}`);
}

/** Marca si un día de historias tenía CTA: solo las marcadas suman chats al embudo. */
export async function marcarCtaSecuencia(fecha, cta) {
  return pedir('/api/ventas/instagram/cta', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fecha, cta }),
  });
}

/** Marca si un reel suma chats al contador manual, y cuántos. */
export async function marcarReelChats(mediaId, sumaChats, chats) {
  return pedir('/api/ventas/instagram/reels/chats', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      mediaId,
      sumaChats,
      ...(chats == null ? {} : { chats }),
    }),
  });
}

/** Marca si un video de YouTube suma chats al contador manual, y cuántos. */
export async function marcarVideoChats(videoId, sumaChats, chats) {
  return pedir('/api/ventas/youtube/videos/chats', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      videoId,
      sumaChats,
      ...(chats == null ? {} : { chats }),
    }),
  });
}

/** Trae ahora lo último de Instagram, sin esperar la pasada de cada tres horas. */
export async function sincronizarInstagram() {
  return pedir('/api/ventas/instagram/sincronizar', { method: 'POST' });
}

/** Los decretos de todos los meses, como los dejó dirección. */
export async function getDecretos() {
  const r = await pedir('/api/ventas/metas');
  ponerDecretos(r?.decretos ?? {});
  return r?.decretos ?? {};
}

/** Decreta las metas de un mes. Valen para todo el equipo. */
export async function guardarDecretoEnServidor(mes, decreto) {
  const guardado = await pedir(`/api/ventas/metas/${mes}`, {
    method: 'PUT',
    body: JSON.stringify(decreto),
  });
  await getDecretos();
  return guardado;
}

/** El embudo de setting del mes: chats, pitches, agendas y shows. */
/** El embudo del director con las llamadas de un closer (sin `closer`, el logueado). */
export async function getMiEmbudo(mes, closer) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  if (closer) q.set('closer', closer);
  return pedir(`/api/ventas/mi-embudo${q.toString() ? `?${q}` : ''}`);
}

export async function getEmbudoSetting(mes) {
  return pedir(`/api/ventas/setting${mes ? `?mes=${mes}` : ''}`);
}

/** El setter marca que mandó el link de agenda por un canal que no se lee solo. */
export async function marcarPitch(datos) {
  return pedir('/api/ventas/setting/pitch', {
    method: 'POST',
    body: JSON.stringify(datos),
  });
}

/** Vuelve a mirar el calendario y el CRM ahora mismo, sin esperar al reloj. */
export async function sincronizarLlamadas() {
  return pedir('/api/ventas/llamadas/sincronizar', { method: 'POST' });
}

// ------------------------------------------------------------ sistema del setter

/** Todos los pitches del setter (o de todos, si mira dirección), con lo derivado. */
export async function getPitches() {
  return pedir('/api/setting/pitches');
}

export async function crearPitch(datos) {
  return pedir('/api/setting/pitches', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
}

export async function actualizarPitch(id, datos) {
  return pedir(`/api/setting/pitches/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
}

export async function borrarPitch(id) {
  return pedir(`/api/setting/pitches/${id}`, { method: 'DELETE' });
}

export async function borrarTodosLosPitches() {
  return pedir('/api/setting/pitches?confirmar=todo', { method: 'DELETE' });
}

/** Las tasas, el embudo y las semanas, sobre los pitches del período. */
export async function getMetricasSetting({ desde, hasta, canal } = {}) {
  const q = new URLSearchParams();
  if (desde) q.set('desde', desde);
  if (hasta) q.set('hasta', hasta);
  if (canal) q.set('canal', canal);
  const qs = q.toString();
  return pedir(`/api/setting/metricas${qs ? `?${qs}` : ''}`);
}

/** El respaldo entero: pitches y sesiones con transcripción y notas. */
export async function getRespaldoSetting() {
  return pedir('/api/setting/respaldo?refrescar=true');
}

export async function restaurarRespaldoSetting(payload) {
  return pedir('/api/setting/respaldo', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
}

export async function getSesionesNotas() {
  return pedir('/api/setting/sesiones');
}

export async function getSesionNota(id, refrescar = false) {
  return pedir(`/api/setting/sesiones/${id}${refrescar ? '?refrescar=true' : ''}`);
}

export async function crearSesionNota(datos) {
  return pedir('/api/setting/sesiones', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
}

export async function actualizarSesionNota(id, datos) {
  return pedir(`/api/setting/sesiones/${id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(datos) });
}

export async function borrarSesionNota(id) {
  return pedir(`/api/setting/sesiones/${id}`, { method: 'DELETE' });
}

/** El audio va crudo, como lo entrega el grabador. `pista` = 'mic' para la segunda pista. */
export async function subirAudioSesion(id, blob, { pista = '', nombre = '' } = {}) {
  const q = new URLSearchParams();
  if (pista) q.set('pista', pista);
  if (nombre) q.set('nombre', nombre);
  const qs = q.toString();
  return pedir(`/api/setting/sesiones/${id}/audio${qs ? `?${qs}` : ''}`, {
    method: 'PUT', headers: { 'Content-Type': blob.type || 'audio/webm' }, body: blob,
  });
}

/** El audio como URL de objeto: el <audio> no puede mandar el token, así que se baja acá. */
export async function bajarAudioSesion(id, pista = '') {
  const token = getToken();
  const r = await fetch(`${API_BASE}/api/setting/sesiones/${id}/audio${pista ? `?pista=${pista}` : ''}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!r.ok) throw new Error('No se pudo recuperar el audio.');
  return URL.createObjectURL(await r.blob());
}

export async function procesarSesionNota(id, notasTambien = true) {
  return pedir(`/api/setting/sesiones/${id}/procesar?notas_tambien=${notasTambien}`, { method: 'POST' });
}

export async function refinarSesionNota(id, pedido) {
  return pedir(`/api/setting/sesiones/${id}/refinar`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ pedido }) });
}

/** Las conversaciones que abrió Instagram y los Calendly enviados, de la base propia. */
export async function getConversaciones(mes) {
  return pedir(`/api/ventas/conversaciones${mes ? `?mes=${mes}` : ''}`);
}

/** Los videos del canal, de la base de ATV Ops. */
export async function getYouTubePropio(mes) {
  return pedir(`/api/ventas/youtube${mes ? `?mes=${mes}` : ''}`);
}

/** Trae ahora lo último del canal, sin esperar la pasada de cada tres horas. */
export async function sincronizarYouTube() {
  return pedir('/api/ventas/youtube/sincronizar', { method: 'POST' });
}

/** Cargar a mano una reunión que nunca pasó por el calendario (un referido, un chat). */
export async function crearLlamada(payload) {
  return pedir('/api/ventas/llamadas', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/**
 * Para cada reunión del calendario, si ya tiene el resultado cargado y con qué id.
 * El calendario del equipo lo usa para pintar lo cargado y para editarlo ahí mismo.
 */
export async function getEstadoReuniones({ desde, hasta } = {}) {
  const q = new URLSearchParams();
  if (desde) q.set('desde', desde);
  if (hasta) q.set('hasta', hasta);
  const cola = q.toString();
  return pedir(`/api/ventas/reuniones${cola ? `?${cola}` : ''}`);
}

/**
 * Saca una llamada de la lista y de las métricas, o la devuelve con recuperar=true.
 * No borra la fila del CRM: la llamada queda en el filtro "Descartadas" con todo lo que tenía.
 */
export async function descartarLlamada(leadId, { recuperar = false, mes, lista = true } = {}) {
  const q = new URLSearchParams();
  if (recuperar) q.set('recuperar', 'true');
  if (mes) q.set('mes', mes);
  if (!lista) q.set('lista', 'false');
  const cola = q.toString();
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/descartar${cola ? `?${cola}` : ''}`, {
    method: 'POST',
  });
}

/**
 * Una seña que terminó de cerrar: el cash se anota en el mes en que entró.
 *
 * La llamada no se toca —sigue siendo la seña del mes en que pasó— así que cerrar algo
 * de septiembre en octubre no reescribe septiembre. `abrir: true` deshace el cierre.
 */
export async function cerrarSena(leadId, { cierreMes, cashUsd, evento, abrir = false, mes, lista = true } = {}) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  if (!lista) q.set('lista', 'false');
  const cola = q.toString();
  return pedir(`/api/ventas/llamadas/${encodeURIComponent(leadId)}/cerrar${cola ? `?${cola}` : ''}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(abrir ? { abrir: true } : { cierreMes, cashUsd, evento }),
  });
}

/** Caja 1 del mes: lo que entró de ventas nuevas, lo que vence y lo atrasado. */
export async function getCajaUno(mes, { desde, hasta } = {}) {
  if (desde && hasta) {
    return pedir(`/api/cobranza/caja-1?desde=${encodeURIComponent(desde)}&hasta=${encodeURIComponent(hasta)}`);
  }
  return pedir(`/api/cobranza/caja-1${mes ? `?month=${encodeURIComponent(mes)}` : ''}`);
}

/** El home del director para cualquier período (hasta inclusivo), programa y closer. */
export async function getVentasDirector({ desde, hasta, programa, closer }) {
  const q = new URLSearchParams({ desde, hasta });
  if (programa) q.set('programa', programa);
  if (closer) q.set('closer', closer);
  return pedir(`/api/ventas/director?${q}`);
}

/** Los clientes cuyo acceso vence en los próximos `dias`, agrupados por urgencia. */
export async function getProximosAVencer(dias = 90) {
  return pedir(`/api/cobranza/proximos-a-vencer?dias=${encodeURIComponent(dias)}`);
}

/** Las llamadas que hay detrás de los números de la fase 3 de un webinar. */
export async function getLlamadasDelPost(webinarId) {
  return pedir(`/api/webinars/${encodeURIComponent(webinarId)}/llamadas`);
}

/** El reporte de una semana: marketing, ventas, cartera y ads en un solo lugar. */
export async function getReporteSemanal(semana, { refrescar = false } = {}) {
  const q = new URLSearchParams();
  if (semana) q.set('semana', semana);
  if (refrescar) q.set('refrescar', 'true');
  return pedir(`/api/ventas/reporte-semanal${q.toString() ? `?${q}` : ''}`);
}

/** Los días del mes con y sin reporte cargado (rojo / verde en el calendario). */
export async function getMisReportes({ mes, rol = 'setter' } = {}) {
  const q = new URLSearchParams({ rol });
  if (mes) q.set('mes', mes);
  return pedir(`/api/ventas/mis-reportes?${q}`);
}

/** Carga o corrige el reporte de un día. */
export async function guardarReporteDia(fecha, payload, rol = 'setter') {
  return pedir(`/api/ventas/mis-reportes/${fecha}?rol=${rol}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/** Catálogo de programas con su precio (la facturación de cada venta). */
export async function getProgramas() {
  return pedir('/api/ventas/programas');
}

export async function guardarPrograma(programa) {
  return pedir('/api/ventas/programas', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(programa),
  });
}

export async function borrarPrograma(id) {
  return pedir(`/api/ventas/programas/${id}`, { method: 'DELETE' });
}

/** Meta del mes: el decreto que carga el equipo; si no hay, los objetivos por defecto. */
const META_VACIA = {
  conversaciones: 0, aplicaciones: 0, agendas: 0, shows: 0, cierres: 0,
  cashUsd: 0, showRate: 0, closeRate: 0, averageSaleUsd: 0,
};

function metaDelMes(mes) {
  const guardado = leerDecretoGuardado?.(mes) ?? null;
  // Sin decreto cargado no hay meta: se muestra en cero, no un número inventado.
  if (!guardado) return { ...META_VACIA, fuente: 'sin_decreto' };
  return {
    conversaciones: guardado.conversaciones ?? 0,
    aplicaciones: guardado.aplicaciones ?? 0,
    agendas: guardado.agendas ?? 0,
    shows: guardado.shows ?? 0,
    cierres: guardado.cierres ?? 0,
    cashUsd: guardado.cashMeta ?? 0,
    showRate: guardado.showRate ?? 0,
    closeRate: guardado.closeRate ?? 0,
    averageSaleUsd: guardado.averageSaleUsd ?? 0,
    fuente: 'decreto',
  };
}

/** Feed del día armado con lo que pasó de verdad en el CRM. */
export async function getVentas(mes) {
  const real = await getVentasReal(mes);
  const { actual, previo, semanas, contexto } = real;
  const meta = metaDelMes(real.mes);

  const serie = (campo) => semanas.map((s) => s[campo] ?? 0);
  const kpi = (id, label, value, previous, format, objetivo, campoSerie, nota, sourceId = 'manual') => ({
    id, label, value: value ?? 0, format, previous: previous ?? null, objetivo,
    serie: serie(campoSerie), sourceId, updatedAt: real.generadoAt, nota,
  });

  const kpis = [
    kpi('show_rate', 'Show rate', actual.showRate, previo.showRate, 'pct', meta.showRate, 'showRate',
      'Llamadas con resultado cargado sobre las que ya pasaron.', 'calendly'),
    kpi('close_rate', 'Close rate', actual.closeRate, previo.closeRate, 'pct', meta.closeRate, 'closeRate',
      'Cierres sobre llamadas con show.'),
    kpi('cash_collected', 'Cash collected', actual.cashUsd, previo.cashUsd, 'usd', meta.cashUsd, 'cashUsd',
      `Cobrado en el mes. Pendiente de cobro: ${formatValue(actual.deudaUsd, 'usd')}.`),
    kpi('average_sale', 'Average sale', actual.averageSaleUsd, previo.averageSaleUsd, 'usd', meta.averageSaleUsd, 'averageSaleUsd',
      'Ticket promedio de los cierres del mes.'),
  ];

  const perfClosers = (real.porCloser ?? []).map((c) => ({
    id: c.nombre, nombre: c.nombre, llamadas: c.agendados, shows: c.shows, cierres: c.cierres,
    cashUsd: c.cashUsd, noShows: c.noShows, sinReportar: c.sinReportar,
    closeRate: c.closeRate ?? 0, showRate: c.showRate ?? 0,
    averageSaleUsd: c.averageSaleUsd, promedioVentaUsd: c.averageSaleUsd,
  }));
  const perfSetters = (real.settersMes ?? []).map((s) => ({
    id: s.nombre, nombre: s.nombre, conversaciones: s.conversaciones, aplicaciones: s.links_enviados,
    agendadas: s.agendas, seguimientos: s.seguimientos, reportes: s.reportes,
    tasaApp: s.conversaciones ? (s.links_enviados / s.conversaciones) * 100 : 0,
    tasaAgendado: s.links_enviados ? (s.agendas / s.links_enviados) * 100 : 0,
  }));

  const fraccion = contexto.diaHoy / contexto.diasMes;
  const proyectado = fraccion > 0 ? actual.cashUsd / fraccion : actual.cashUsd;
  const gap = meta.cashUsd - actual.cashUsd;
  const pctMeta = meta.cashUsd ? (actual.cashUsd / meta.cashUsd) * 100 : 0;
  const pctRitmoEsperado = fraccion * 100;
  let proyeccionEstado = 'en_camino';
  if (pctMeta < pctRitmoEsperado - 15) proyeccionEstado = 'critico';
  else if (pctMeta < pctRitmoEsperado - 5) proyeccionEstado = 'atencion';

  return {
    real,
    semanas: semanas.map((s) => ({ ...s, semana: s.label, desdeAt: `${s.semana}T00:00:00-03:00` })),
    llamados: real.proximas ?? [],
    closers: (real.equipo ?? []).filter((m) => m.rol === 'closer'),
    setters: (real.equipo ?? []).filter((m) => m.rol === 'setter'),
    reportesClosers: (real.reportesClosers ?? []).map((r) => ({
      ...r,
      metricas: {
        llamadas: r.metricas?.llamadas_agendadas ?? 0,
        shows: r.metricas?.shows ?? 0,
        cierres: r.metricas?.cierres ?? 0,
        cashUsd: r.metricas?.ingreso ?? 0,
      },
    })),
    reportesSetters: (real.reportesSetters ?? []).map((r) => ({
      ...r,
      metricas: {
        conversaciones: r.metricas?.conversaciones ?? 0,
        aplicaciones: r.metricas?.links_enviados ?? 0,
        agendadas: r.metricas?.agendas ?? 0,
      },
    })),
    sinReportar: real.sinReportar ?? [],
    perfClosers,
    perfSetters,
    metaMes: {
      mes: real.mes, diaHoy: contexto.diaHoy, diasMes: contexto.diasMes,
      revenueMetaUsd: meta.cashUsd, revenueActualUsd: actual.cashUsd,
      cierresMeta: meta.cierres, cierresActual: actual.cierres,
      gap, proyectado, pctMeta, pctRitmoEsperado, estado: proyeccionEstado, fuenteMeta: meta.fuente,
    },
    kpis,
    syncAt: real.generadoAt,
  };
}

/**
 * Vista OPS de Ventas: proyección vs meta, funnel math y salud de rates.
 * Para admin / operaciones / founder — no es el día a día del Director.
 * Todo sale del CRM real; la meta, del decreto del mes.
 */
export async function getVentasOps(mes) {
  const real = await getVentasReal(mes);
  const meta = metaDelMes(real.mes);
  const ctxMes = contextoDeMes(real.mes);
  const ctx = {
    mes: real.mes,
    nombreMes: ctxMes?.nombreMes ?? real.mes,
    diaHoy: real.contexto.diaHoy,
    diasMes: real.contexto.diasMes,
    syncAt: real.generadoAt,
  };
  const top = real.topFunnel ?? {};
  const actual = {
    chats: top.conversaciones ?? 0,
    conversaciones: top.conversaciones ?? 0,
    aplicaciones: top.links_enviados ?? 0,
    agendas: real.actual.agendados,
    shows: real.actual.shows,
    cierres: real.actual.cierres,
    cashUsd: real.actual.cashUsd,
  };
  const semanas = (real.semanas ?? []).map((s) => ({
    semana: s.label,
    showRate: s.showRate ?? 0,
    closeRate: s.closeRate ?? 0,
    averageSaleUsd: s.averageSaleUsd ?? 0,
  }));

  const fraccion = ctx.diaHoy / ctx.diasMes;
  const proyectado = fraccion > 0 ? (actual.cashUsd / ctx.diaHoy) * ctx.diasMes : actual.cashUsd;
  const gap = meta.cashUsd - actual.cashUsd;
  const pctMeta = meta.cashUsd ? (actual.cashUsd / meta.cashUsd) * 100 : 0;
  const pctRitmo = fraccion * 100;
  const ritmoActualSemana = ctx.diaHoy > 0 ? (actual.cashUsd / ctx.diaHoy) * 7 : 0;
  const ritmoNecesarioSemana = ((meta.cashUsd - actual.cashUsd) / Math.max(1, ctx.diasMes - ctx.diaHoy)) * 7;
  const probabilidad = Math.max(0, Math.min(100, meta.cashUsd ? (proyectado / meta.cashUsd) * 100 : 0));

  let estado = 'en_camino';
  if (pctMeta < pctRitmo - 15) estado = 'critico';
  else if (pctMeta < pctRitmo - 5) estado = 'atencion';

  const adelantoPct = pctMeta - pctRitmo;
  let insight = '';
  if (estado === 'en_camino' && adelantoPct >= 0) {
    insight = `Vamos ${Math.round(adelantoPct)}% adelantados al ritmo del mes; el ritmo actual nos lleva a ${formatValue(proyectado, 'usd')}.`;
  } else if (actual.conversaciones === 0) {
    insight = `Nadie cargó reportes de setting este mes, así que el techo del funnel no se puede medir. Con ${actual.agendas} llamadas agendadas y ${formatValue(actual.cashUsd, 'usd')} cobrados, el ritmo proyecta ${formatValue(proyectado, 'usd')}.`;
  } else {
    const convFaltan = Math.max(0, meta.conversaciones - actual.conversaciones);
    const semanasRest = Math.max(1, (ctx.diasMes - ctx.diaHoy) / 7);
    insight = `Necesitamos ${Math.ceil(convFaltan / semanasRest)} conversaciones más por semana para sostener el funnel hacia la meta de ${formatValue(meta.cashUsd, 'usd')}.`;
  }

  const etapa = (id, label, metaV, actualV, format = 'count') => {
    const gapE = metaV - actualV;
    const pct = metaV ? (actualV / metaV) * 100 : 0;
    const diasRest = Math.max(1, ctx.diasMes - ctx.diaHoy);
    let est = 'ok';
    if (pct < pctRitmo - 15) est = 'alert';
    else if (pct < pctRitmo - 5) est = 'warn';
    return { id, label, meta: metaV, actual: actualV, gap: gapE, pctCompletado: pct, ritmoSemana: Math.round(Math.max(0, (gapE / diasRest) * 7)), estado: est, format };
  };

  const funnel = [
    etapa('conversaciones', 'Conversaciones', meta.conversaciones, actual.conversaciones),
    etapa('aplicaciones', 'Links enviados', meta.aplicaciones, actual.aplicaciones),
    etapa('agendas', 'Llamadas agendadas', meta.agendas, actual.agendas),
    etapa('shows', 'Llamadas mostradas', meta.shows, actual.shows),
    etapa('cierres', 'Ventas cerradas', meta.cierres, actual.cierres),
    etapa('cash', 'Cash collected', meta.cashUsd, actual.cashUsd, 'usd'),
  ];

  const peor = [...funnel].sort((a, b) => a.pctCompletado - b.pctCompletado)[0];
  let diagnostico = '';
  if (real.actual.sinReportar > 0) {
    diagnostico = `Hay ${real.actual.sinReportar} llamadas del mes sin resultado cargado: hasta que se reporten, el show rate y el close rate quedan cortos. `;
  }
  if (real.actual.sinCrm > 0) {
    // El CRM guarda una sola fecha por lead, así que las segundas reuniones se leen del calendario.
    diagnostico += `${real.actual.sinCrm} de las reuniones del mes están en el calendario y no en el CRM: cuentan como agendadas, pero sin resultado no entran al show rate. `;
  }
  if (peor?.id === 'conversaciones' && actual.conversaciones === 0) {
    diagnostico += 'No hay reportes de setting cargados este mes, así que el techo del funnel está a ciegas.';
  } else if (peor) {
    diagnostico += `El cuello de botella está en ${peor.label.toLowerCase()}: ${formatValue(peor.actual, peor.format)} de ${formatValue(peor.meta, peor.format)} (${formatValue(peor.pctCompletado, 'pct')} del mes).`;
  }

  const ult = semanas[semanas.length - 1] ?? { showRate: 0, closeRate: 0, averageSaleUsd: 0 };
  const prev = semanas[semanas.length - 2] ?? ult;
  const kpiEstado = (valor, objetivo, good = 'up') => {
    const ok = good === 'down' ? valor <= objetivo : valor >= objetivo;
    const cerca = good === 'down' ? valor <= objetivo * 1.1 : valor >= objetivo * 0.9;
    if (ok) return 'ok';
    if (cerca) return 'warn';
    return 'alert';
  };

  const kpis = [
    { id: 'show_rate', label: 'Show rate', value: ult.showRate, format: 'pct', previous: prev.showRate, objetivo: meta.showRate, serie: semanas.map((s) => s.showRate), estado: kpiEstado(ult.showRate, meta.showRate), sourceId: 'calendly', updatedAt: ctx.syncAt },
    { id: 'close_rate', label: 'Close rate', value: ult.closeRate, format: 'pct', previous: prev.closeRate, objetivo: meta.closeRate, serie: semanas.map((s) => s.closeRate), estado: kpiEstado(ult.closeRate, meta.closeRate), sourceId: 'manual', updatedAt: ctx.syncAt },
    { id: 'average_sale', label: 'Average sale', value: ult.averageSaleUsd, format: 'usd', previous: prev.averageSaleUsd, objetivo: meta.averageSaleUsd, serie: semanas.map((s) => s.averageSaleUsd), estado: kpiEstado(ult.averageSaleUsd, meta.averageSaleUsd), sourceId: 'manual', updatedAt: ctx.syncAt },
  ];

  const closeCaida = prev.closeRate - ult.closeRate;
  let alertaKpis = null;
  if (closeCaida >= 10) {
    const showsRestantes = Math.max(0, meta.shows - actual.shows);
    const impacto = showsRestantes * (closeCaida / 100) * (ult.averageSaleUsd || meta.averageSaleUsd);
    alertaKpis = `Close rate bajó de ${formatValue(prev.closeRate, 'pct')} a ${formatValue(ult.closeRate, 'pct')}, impacto estimado en meta: -${formatValue(impacto, 'usd')}.`;
  } else if (ult.showRate < meta.showRate - 10) {
    alertaKpis = `Show rate en ${formatValue(ult.showRate, 'pct')} vs meta ${formatValue(meta.showRate, 'pct')}. Revisar confirmación de agendas.`;
  }

  return {
    contexto: ctx,
    proyeccion: { metaUsd: meta.cashUsd, actualUsd: actual.cashUsd, gapUsd: gap, proyectadoUsd: proyectado, probabilidad, pctMeta, pctRitmo, ritmoActualSemana, ritmoNecesarioSemana, estado, insight },
    funnel,
    diagnostico,
    kpis,
    alertaKpis,
    chats: actual.chats,
    fuenteMeta: meta.fuente,
    real,
    syncAt: ctx.syncAt,
  };
}

export async function getFulfillmentOps(mes) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  const [ops, fulfillment] = await Promise.all([
    pedir(`/api/ventas/cartera-ops${q.toString() ? `?${q}` : ''}`),
    getFulfillment().catch(() => null),
  ]);
  const ctx = contextoDeMes(mes || ops.mes || mesId());
  const r = ops.resumen;
  const salud = ops.salud;
  const totalEstado = salud.vigentes + salud.proximosAVencer + salud.vencidos;

  const programas = (ops.programas ?? []).map((x) => ({
    id: x.nombre,
    label: x.nombre.charAt(0).toUpperCase() + x.nombre.slice(1),
    clientes: x.clientes,
    activos: x.activos,
    revenueUsd: x.cobradoUsd,
    deudaUsd: x.deudaUsd,
    ticketUsd: x.clientes ? Math.round(x.cobradoUsd / x.clientes) : 0,
  }));

  const distribucion = [
    { id: 'vigentes', label: 'Vigentes', valor: salud.vigentes, pct: totalEstado ? (salud.vigentes / totalEstado) * 100 : 0, color: 'var(--ok)' },
    { id: 'proximos', label: 'Próximos a vencer', valor: salud.proximosAVencer, pct: totalEstado ? (salud.proximosAVencer / totalEstado) * 100 : 0, color: 'var(--warn)' },
    { id: 'vencidos', label: 'Vencidos', valor: salud.vencidos, pct: totalEstado ? (salud.vencidos / totalEstado) * 100 : 0, color: 'var(--brand-hi)' },
  ];

  const alertaSalud = salud.vencenProximos7d
    ? `${salud.vencenProximos7d} clientes vencen en los próximos 7 días · revenue en riesgo: ${formatValue(salud.revenueRiesgo7dUsd, 'usd')}.`
    : null;

  const verdes = fulfillment?.semaforoTotales?.verde ?? 0;
  const totalSemaforo = fulfillment ? (fulfillment.activos?.length ?? 0) : 0;

  return {
    contexto: { ...ctx, mes: ops.mes, syncAt: ops.generadoAt },
    conectado: ops.conectado,
    resumen: {
      ...r,
      onboardingsMes: r.altasMes,
      onboardingsMesAnterior: r.altasMesAnterior,
      metaOnboarding: 0,
      churnMes: r.bajasMes,
      caja2MesUsd: r.caja2MesUsd ?? 0,
      deltaOnboarding: r.altasMes - r.altasMesAnterior,
      programas,
    },
    // Upsells, recompras y downsells no tienen fuente todavía: van en cero. La Caja 2
    // sí es real: es la que muestra ATV Clients, no las cuotas que vencen en el mes.
    expansion: {
      upsells: { cantidad: 0, revenueUsd: 0 },
      recompras: { cantidad: 0, revenueUsd: 0 },
      downsells: { cantidad: 0, revenueUsd: 0 },
      caja2Usd: r.caja2MesUsd ?? 0,
      metaCaja2Usd: 0,
      gapCaja2: 0,
      pctCaja2: 0,
      estadoCaja2: 'sin_meta',
      porSemana: [],
      candidatos: fulfillment?.candidatos?.length ?? 0,
    },
    salud: {
      ...salud,
      programas,
      porEstado: distribucion,
      distribucion,
      enPausa: 0,
      noRenuevan: salud.vencidos,
      enLlamadaRecompra: 0,
      alerta: alertaSalud,
    },
    calidad: {
      enVerde: verdes,
      totalCartera: totalSemaforo,
      pctVerde: totalSemaforo ? (verdes / totalSemaforo) * 100 : 0,
      silencio7d: fulfillment?.silencio?.length ?? 0,
      sinActivar: fulfillment?.sinActivar?.length ?? 0,
      // Wins reales del fulfillment; quejas y NPS no tienen fuente todavía.
      wins: (fulfillment?.winsRecientes ?? []).map((c) => ({
        id: c.id, cliente: c.nombre, texto: c.activacion?.descripcion ?? '', fechaAt: c.activacion?.primerResultadoAt,
      })),
      winsMes: fulfillment?.winsRecientes?.length ?? 0,
      deltaWins: 0,
      quejas: [],
      quejasMes: 0,
      deltaQuejas: 0,
      ratioWinsQuejas: 0,
      nps: 0,
      diasOnboardingPromedio: 0,
      tasaActivacion7d: 0,
    },
    programas: ops.programas,
    syncAt: ops.generadoAt,
    mes: ops.mes,
  };
}

/**
 * Dashboard personal del Closer: su día, sus números, follow-ups y dispositions.
 * Metas personales y de equipo salen de la proyección/decreto del mes.
 */
export async function getCloserDashboard(mes) {
  const real = await pedir('/api/ventas/mis-llamadas');
  const ctx = contextoDeMes(mes || mesId());
  const cuotas = cuotasCloserDesdeProyeccion(ctx.mes);
  const m = real.mes ?? {};
  const meta = cuotas.personalMes ?? {};
  const pctDe = (v, x) => (x ? (v / x) * 100 : 0);
  const ritmoEsperado = (ctx.diaHoy / ctx.diasMes) * 100;
  const estado = (pct) => (pct >= ritmoEsperado - 2 ? 'ok' : pct >= ritmoEsperado - 15 ? 'warn' : 'alert');
  const kpi = (id, label, value, objetivo, format = 'count') => ({
    id, label, value, meta: objetivo, format, pct: pctDe(value, objetivo), estado: estado(pctDe(value, objetivo)),
  });

  return {
    perfil: { id: 'closer', nombre: real.closer ?? 'Closer' },
    contexto: { ...ctx, ritmoEsperado, syncAt: real.generadoAt },
    conectado: Boolean(real.closer),
    kpisMes: [
      kpi('cash_mes', 'Cash del mes', m.cashUsd ?? 0, meta.cashUsd ?? 0, 'usd'),
      kpi('cierres_mes', 'Ventas', m.cierres ?? 0, meta.cierres ?? 0),
      kpi('shows_mes', 'Shows', m.shows ?? 0, meta.shows ?? 0),
      kpi('agendadas_mes', 'Agendas', m.agendadas ?? 0, meta.agendadas ?? 0),
    ],
    metaMes: { ...meta, actualCash: m.cashUsd ?? 0, actualCierres: m.cierres ?? 0 },
    llamadas: real.llamadas ?? [],
    mesReal: m,
    syncAt: real.generadoAt,
    mes: ctx.mes,
  };
}

/**
 * Dashboard personal del Setter: día, mes, equipo y Calendlys enviados.
 * Metas diarias/mensuales y de equipo salen de la proyección/decreto del mes.
 */
export async function getSetterDashboard(mes) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  const real = await pedir(`/api/ventas/mi-setting${q.toString() ? `?${q}` : ''}`);
  const ctx = contextoDeMes(real.mes);
  const cuotas = cuotasSetterDesdeProyeccion(real.mes, { diasMes: ctx.diasMes });
  const metaDia = cuotas.personalDia;
  const metaMes = cuotas.personalMes;

  const pctDe = (v, m) => (m ? (v / m) * 100 : 0);
  const estadoDia = (pct) => (pct >= 100 ? 'ok' : pct >= 60 ? 'warn' : 'alert');
  const ritmoEsperado = (ctx.diaHoy / ctx.diasMes) * 100;
  const estadoMes = (pct) => (pct >= ritmoEsperado - 2 ? 'ok' : pct >= ritmoEsperado - 15 ? 'warn' : 'alert');

  const kpi = (id, label, value, meta, format = 'count', mensual = false) => ({
    id, label, value, meta, format,
    // Cuánto le falta o le sobra contra la meta: sin esto la vista mostraba "Varianza NaN".
    varianza: (Number(value) || 0) - (Number(meta) || 0),
    pct: pctDe(value, meta),
    estado: mensual ? estadoMes(pctDe(value, meta)) : estadoDia(pctDe(value, meta)),
  });

  const dia = real.dia;
  const mesT = real.mesTotales;

  return {
    perfil: { id: 'setter', nombre: real.miembro?.nombre ?? 'Setter' },
    contexto: { ...ctx, mes: real.mes, ritmoEsperado, syncAt: real.generadoAt },
    conectado: Boolean(real.miembro),
    detalle: real.detalle,
    dia: {
      cargado: dia.cargado,
      kpis: [
        kpi('conversaciones_hoy', 'Conversaciones hoy', dia.conversaciones, metaDia.conversaciones ?? 0),
        kpi('agendadas_hoy', 'Llamadas agendadas hoy', dia.agendas, metaDia.agendadas),
        kpi('apps_hoy', 'Calendlys enviados hoy', dia.linksEnviados, metaDia.calendlys),
      ],
    },
    kpisMes: [
      kpi('conversaciones_mes', 'Conversaciones del mes', mesT.conversaciones, metaMes.conversaciones ?? 0, 'count', true),
      kpi('agendadas_mes', 'Agendas del mes', mesT.agendas, metaMes.agendadas, 'count', true),
      kpi('apps_mes', 'Calendlys del mes', mesT.linksEnviados, metaMes.calendlys, 'count', true),
      kpi('dias_cargados', 'Días reportados', mesT.diasCargados, mesT.diasCargados + mesT.diasSinCargar, 'count', true),
    ],
    metaMes: {
      ...metaMes,
      // La vista lee la cuota por mes y por día con estos nombres.
      cuotaMes: {
        aplicaciones: metaMes.calendlys ?? 0,
        agendadas: metaMes.agendadas ?? 0,
        conversaciones: metaMes.conversaciones ?? 0,
        tasaAgendado: metaMes.tasaAgendado ?? 0,
      },
      cuotaDia: {
        aplicaciones: metaDia.calendlys ?? 0,
        agendadas: metaDia.agendadas ?? 0,
        conversaciones: metaDia.conversaciones ?? 0,
      },
      proyeccion: cuotas.proyeccion,
      ritmoEsperado,
      actualCalendlys: mesT.linksEnviados,
      actualAgendadas: mesT.agendas,
      tasaAgendado: mesT.linksEnviados ? (mesT.agendas / mesT.linksEnviados) * 100 : 0,
    },
    equipo: {
      metaConversaciones: cuotas.equipo?.metaConversaciones ?? 0,
      actualConversaciones: real.equipo.conversaciones,
      metaAplicaciones: cuotas.equipo?.metaAgendas ?? 0,
      actualAplicaciones: real.equipo.agendas,
      gap: Math.max(0, (cuotas.equipo?.metaAgendas ?? 0) - real.equipo.agendas),
      estado: estadoMes(pctDe(real.equipo.agendas, cuotas.equipo?.metaAgendas ?? 0)),
      insight: `El equipo lleva ${real.equipo.conversaciones} conversaciones y ${real.equipo.agendas} agendas este mes.`,
    },
    aplicaciones: (real.agendadas ?? []).map((a) => ({
      id: a.id,
      prospecto: a.prospecto,
      fechaAt: a.fechaAt,
      closer: a.closer,
      origen: a.origen,
      facturaHoy: a.facturaHoy,
      estado: a.estado === 'cierre' ? 'cerrado' : a.estado === 'no_show' ? 'no_show' : a.estado === 'sin_reportar' ? 'pendiente' : 'agendado',
    })),
    reporte: { cargado: dia.cargado, payload: null },
    syncAt: real.generadoAt,
    mes: real.mes,
  };
}

/** El reporte del día del setter: se guarda en el CRM, igual que desde el calendario. */
export async function completarReporteSetter(payload = {}) {
  const hoy = new Date().toISOString().slice(0, 10);
  await guardarReporteDia(hoy, {
    conversaciones: payload.conversaciones ?? 0,
    links_enviados: payload.calendlysEnviados ?? payload.links_enviados ?? 0,
    agendas: payload.agendas ?? 0,
    seguimientos: payload.seguimientos ?? 0,
    outbounds: payload.outbounds ?? 0,
    leads_nuevos: payload.leadsNuevos ?? 0,
    nota: payload.nota ?? '',
  });
  return getSetterDashboard();
}

/* --------------------------------------------------------------- marketing */

/** Solo Ads Manager (sin Instagram) — liviano para metas / gasto. */
/** Ads, contenido, historias y setting del mes: todo del CRM de Marketing. */
export async function getMarketingReal(mes, { refrescar = false } = {}) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  if (refrescar) q.set('refrescar', 'true');
  return pedir(`/api/ventas/marketing${q.toString() ? `?${q}` : ''}`);
}

/**
 * Lo que Meta dice del mes: campañas, gasto por día y por canal.
 *
 * Sale de `/api/meta/ads`, que ya trae el estado traducido ("activa"/"pausada"), los leads
 * y el ROAS por canal y el gasto día por día. Antes esto se armaba a mano con el bloque de
 * ads de `/api/ventas/marketing`, y en esa traducción se perdían tres cosas: el estado se
 * comparaba contra "active" cuando el backend ya mandaba "activa" —así que toda campaña
 * figuraba pausada aunque estuviera corriendo—, el gasto diario salía vacío y el gasto por
 * canal no llevaba leads, que es el "undefined leads" que se veía en pantalla
 * (Franco, 02-11-2026).
 */
export async function getMetaAds(mes) {
  const q = mes ? `?month=${encodeURIComponent(mes)}` : '';
  const d = await pedir(`/api/meta/ads${q}`);
  return {
    campanias: d.campanias ?? [],
    gastoCanal: d.gastoCanal ?? [],
    gastoDiario: d.gastoDiario ?? [],
    umbrales: d.umbrales ?? { objetivo: 1.4, quemado: 1.6 },
    kpis: d.kpis ?? [],
    inversionAds: d.inversionAds ?? 0,
    syncAt: d.syncAt ?? null,
    fuente: d.fuente ?? 'meta_ads',
    mes: d.mes ?? mes,
  };
}

export async function getInstagram(mes) {
  const raw = await getMarketingReal(mes);
  return {
    publicaciones: raw.contenido.publicaciones,
    totales: {
      reels: raw.contenido.reels,
      reproducciones: raw.contenido.reproducciones,
      alcance: raw.contenido.alcance,
      interacciones: raw.contenido.interacciones,
    },
    syncAt: raw.generadoAt,
    mes: raw.mes,
  };
}

export async function getMarketing(mes) {
  // Dos fuentes distintas, ninguna depende de la otra: se piden juntas.
  const [raw, ads] = await Promise.all([getMarketingReal(mes), getMetaAds(mes)]);
  const c = raw.contenido;
  // Ninguno de estos números pasa ya por el CRM de atv-mkt —esa base se borró—: el
  // contenido sale de Instagram con el token propio y el setting de los reportes que
  // carga el equipo en Ops. La etiqueta decía lo contrario (Franco, 02-11-2026).
  const kpi = (id, label, value, format, nota, sourceId = 'ventas_ops') => ({
    id, label, value, format, previous: null, sourceId, updatedAt: raw.generadoAt, nota,
  });

  return {
    campanias: ads.campanias,
    gastoCanal: ads.gastoCanal,
    gastoDiario: ads.gastoDiario,
    umbrales: ads.umbrales,
    // De dónde salieron las campañas. `fuente`, más abajo, es la del resto de la página.
    fuenteAds: ads.fuente,
    inversionAds: raw.ads.gastoUsd,
    instagram: {
      publicaciones: c.publicaciones,
      totales: { reels: c.reels, reproducciones: c.reproducciones, alcance: c.alcance, interacciones: c.interacciones },
    },
    contenido: c,
    // Las conversaciones que Instagram abrió solo, con el contenido que las trajo.
    conversaciones: raw.conversaciones ?? { total: 0, porPalabra: {}, sinPalabra: 0 },
    historias: raw.historias,
    setting: raw.setting,
    storiesActivas: raw.historias.secuencias,
    publicaciones: c.publicaciones,
    kpis: [
      kpi('reproducciones', 'Reproducciones', c.reproducciones, 'count', `${c.reels} reels publicados este mes`, 'instagram_ops'),
      kpi('alcance_ig', 'Alcance', c.alcance, 'count', `${formatValue(c.interacciones, 'count')} interacciones`, 'instagram_ops'),
      kpi('chats_historias', 'Chats de historias', raw.historias.chats, 'count', `${raw.historias.secuencias} secuencias cargadas`, 'instagram_ops'),
      kpi(
        'conversaciones_ig', 'Conversaciones abiertas',
        raw.conversaciones?.total ?? 0, 'count',
        'Instagram · el bot las abrió solo, sin reportarlas a mano', 'instagram_ops',
      ),
      kpi('conversaciones_setting', 'Reportadas por setting', raw.setting.conversaciones, 'count', `${raw.setting.agendas} agendas`),
      kpi('inversion_ads', 'Inversión en Ads', raw.ads.gastoUsd, 'usd', `${raw.ads.conversiones} conversiones`, 'ads_manager'),
    ],
    conectado: raw.conectado,
    detalle: raw.detalle,
    syncAt: raw.generadoAt,
    fuente: 'ventas_ops',
    mes: raw.mes,
  };
}

/** Los onboardings reales de ATV Onboarding: quién entró y en qué etapa está. */
export async function getOnboarding(mes) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  const raw = await pedir(`/api/ventas/onboarding${q.toString() ? `?${q}` : ''}`);
  const m = raw.delMes;
  const h = raw.historico;

  const procesos = (m.sesiones ?? []).map((s) => ({
    id: s.id,
    tipo: 'cliente',
    nombre: s.cliente,
    plan: s.plan,
    etapa: s.etapa,
    iniciadoAt: s.creadoAt,
    cerradoAt: s.llamadaHechaAt,
    diasTranscurridos: s.diasHastaLlamada ?? s.diasHastaFormulario ?? 0,
    formulario: s.formulario,
    discord: s.discord,
    skool: s.skool,
  }));

  const kpi = (id, label, value, objetivo, nota) => ({
    id, label, value: value ?? 0, format: 'days', previous: null, objetivo,
    sourceId: 'atv_clients', updatedAt: raw.generadoAt, good: 'down', serie: [], nota,
  });

  return {
    procesos,
    duracion: [],
    delMes: m,
    historico: h,
    conectado: raw.conectado,
    detalle: raw.detalle,
    kpis: [
      kpi('onboarding_cliente', 'Acceso → formulario', h.medianaFormularioDias, 1,
        `Mediana histórica sobre ${h.conFormulario} onboardings.`),
      kpi('onboarding_llamada', 'Acceso → llamada hecha', h.medianaLlamadaDias, 7,
        `${h.conLlamadaHecha} de ${h.total} llegaron a la llamada.`),
      // El onboarding de staff no tiene fuente todavía.
      kpi('onboarding_staff', 'Contrato → primer día productivo', 0, 10, 'Sin fuente conectada.'),
    ],
    syncAt: raw.generadoAt,
    mes: raw.mes,
  };
}

export async function getSistemas() {
  const cobertura = coberturaAutomatizacion();
  return responder({
    fuentes: SOURCE_LIST,
    campos: DATA_FIELDS,
    cobertura,
  });
}

export async function getMetas() {
  const hoy = ahora();
  const mes = mesId(hoy);
  const diasMes = diasDelMes(mes);
  const diaHoy = diaDentroDelMes(hoy, mes);
  const mkt = await getMktResumen(mes).catch(() => null);

  // El embudo sale del CRM; las metas por área viven en el decreto (vista Metas).
  const embudo = [
    { id: 'conversaciones', label: 'Conversaciones', valor: mkt?.conversaciones ?? 0 },
    { id: 'aplicaciones', label: 'Links enviados', valor: mkt?.aplicaciones ?? 0 },
    { id: 'agendas', label: 'Agendas', valor: mkt?.agendas ?? 0 },
    { id: 'shows', label: 'Shows', valor: mkt?.shows ?? 0 },
    { id: 'cierres', label: 'Cierres', valor: mkt?.cierres ?? 0 },
  ];

  return {
    mes: { id: mes, nombre: nombreMesAnio(hoy), dia: diaHoy, dias: diasMes, fraccion: diaHoy / diasMes },
    semana: `S${semanaIso(hoy)}`,
    metas: [],
    embudo,
    syncAt: mkt?.syncAt ?? null,
  };
}

export async function getMetasMes(mesSel, opts = {}) {
  const ctx = contextoDeMes(mesSel || mesId());
  const guardado = leerDecretoGuardado(ctx.mes);
  const decreto = guardado
    ? { ...guardado, mes: ctx.mes }
    : decretoPlantilla(ctx.mes);

  let real = {
    chats: 0,
    conversaciones: 0,
    agendas: 0,
    agendasOrganicas: 0,
    agendasAds: 0,
    shows: 0,
    cierres: 0,
    inversionAds: 0,
    cash: 0,
    cashAds: 0,
    cashOrganico: 0,
    syncAt: null,
    fuente: null,
  };

  // El resumen de ventas está cerrado para marketing, y el decreto no lo necesita: pedirlo
  // solo devuelve un 403 en cada carga y tapa los errores que sí importan.
  const esMarketing = getStoredUser()?.rol === 'marketing';
  // Meta no depende del CRM: se le pide a la vez y se espera después. Antes iba en
  // serie y la Home sumaba los dos tiempos.
  const adsPromesa = opts.incluirAds ? getMetaAds(ctx.mes).catch(() => null) : null;

  try {
    const mkt = esMarketing ? {} : await getMktResumen(ctx.mes);
    real = {
      ...real,
      chats: mkt.chats ?? 0,
      conversaciones: mkt.conversaciones ?? 0,
      agendas: mkt.agendas ?? 0,
      shows: mkt.shows ?? 0,
      cierres: mkt.cierres ?? 0,
      cash: mkt.cash ?? 0,
      syncAt: mkt.syncAt ?? null,
      fuente: mkt.fuente ?? 'atv_mkt',
    };
  } catch {
    /* sin MKT: real en cero */
  }

  if (adsPromesa) {
    const ads = await adsPromesa;
    if (ads) {
      real = {
        ...real,
        inversionAds: ads.inversionAds ?? 0,
        syncAt: ads.syncAt || real.syncAt,
      };
    }
  }

  const avance = calcularAvance(decreto, real, ctx, 'full');
  const avanceMarketing = calcularAvance(decreto, real, ctx, 'marketing');
  const avanceAds = calcularAvance(decreto, real, ctx, 'ads');
  const diagnostico = calcularDiagnostico(decreto, real, ctx);

  return responder({
    contexto: ctx,
    decreto,
    real,
    tasasMeta: tasasImplicitas(decreto),
    avance,
    avanceMarketing,
    avanceAds,
    diagnostico,
  });
}

/**
 * Resumen comercial del mes con datos reales: el setting sale de los reportes diarios,
 * y las agendas, cierres y cash del CRM. Los chats son los mismos que ve Marketing:
 * historias con CTA + reels marcados a mano (+ otras puertas).
 */
export async function getMktResumen(mes) {
  const [ventas, marketing, conversaciones] = await Promise.all([
    getVentasReal(mes).catch(() => null),
    getMarketingReal(mes).catch(() => null),
    getConversaciones(mes).catch(() => null),
  ]);
  const v = ventas?.actual ?? {};
  const chats = chatsDelMes(conversaciones);
  return {
    mes: ventas?.mes ?? marketing?.mes ?? mes,
    // Misma métrica que el resumen de Marketing / embudo de Ventas.
    chats: chats.total,
    chatsFuente: chats.fuente,
    conversaciones: marketing?.setting?.conversaciones ?? 0,
    aplicaciones: marketing?.setting?.linksEnviados ?? 0,
    agendas: v.agendados ?? 0,
    shows: v.shows ?? 0,
    cierres: v.cierres ?? 0,
    cash: v.cashUsd ?? 0,
    inversionAds: marketing?.ads?.gastoUsd ?? 0,
    syncAt: ventas?.generadoAt ?? marketing?.generadoAt ?? conversaciones?.ultimaAt ?? null,
    fuente: 'Base de ATV Ops',
  };
}

/**
 * Serie diaria simple hasta el valor actual (para burn-up en Home).
 * @param {number} actual
 * @param {number} diaHoy
 */
function serieHasta(actual, diaHoy) {
  const n = Math.max(1, diaHoy);
  return Array.from({ length: n }, (_, i) => Math.round(actual * ((i + 1) / n)));
}

/**
 * @param {{
 *   id: string,
 *   area: string,
 *   nombre: string,
 *   meta: number,
 *   format: string,
 *   actual: number,
 *   diaHoy: number,
 *   diasMes: number,
 *   mes: string,
 *   dueno: string,
 *   sourceId: string,
 *   principal?: boolean,
 * }} p
 */
function bloqueMeta(p) {
  const acumulado = serieHasta(p.actual, p.diaHoy);
  return {
    meta: {
      id: p.id,
      area: p.area,
      nombre: p.nombre,
      meta: p.meta,
      format: p.format,
      mes: p.mes,
      dueno: p.dueno,
      sourceId: p.sourceId,
      principal: Boolean(p.principal),
      acumulado,
    },
    ritmo: ritmo({
      meta: p.meta,
      actual: p.actual,
      diasMes: p.diasMes,
      diaHoy: p.diaHoy,
    }),
  };
}

/* ---------------------------------------------------------------- cobranza */

/** Payload vacío cuando ATV Clients no responde — la home no puede caerse por esto. */
export function cobranzaVacia(motivo = 'Cobranza no disponible') {
  const ahoraFecha = ahora();
  const diasMes = diasDelMes(mesId(ahoraFecha));
  const diaHoy = diaDentroDelMes(ahoraFecha, mesId(ahoraFecha));
  return {
    cuotas: [],
    cobrado: 0,
    esperadoHoy: 0,
    totalMes: 0,
    vencidas: { n: 0, usd: 0, detalle: motivo },
    porVencerSemana: { n: 0, usd: 0 },
    ritmoCobro: ritmo({ meta: 0, actual: 0, diasMes, diaHoy }),
    pctSobreVencido: 100,
    kpis: [],
    syncAt: null,
    mes: null,
    fuente: null,
    unavailable: true,
    error: motivo,
  };
}

export async function getCobranza(mes) {
  const q = new URLSearchParams();
  if (mes) q.set('mes', mes);
  const raw = await pedir(`/api/ventas/cobranza${q.toString() ? `?${q}` : ''}`);
  const ctx = contextoDeMes(mes || raw.mes || mesId());
  const m = raw.delMes;

  const cuotas = (raw.cuotas ?? []).map((c) => ({
    id: c.id,
    cliente: c.cliente,
    plan: c.plan,
    montoUsd: c.montoUsd,
    venceAt: c.venceAt,
    estado: c.estado === 'pagada' ? 'pagada' : c.estado,
    pagadaAt: c.pagoAt,
    diasAtraso: c.diasVencida ?? 0,
    responsable: c.responsable,
  }));

  const proximasSemana = (raw.proximas ?? []).filter(
    (c) => diasEntre(new Date().toISOString(), c.venceAt) <= 7,
  );

  const kpi = (id, label, value, format, nota, objetivo) => ({
    id, label, value, format, previous: null, objetivo,
    sourceId: 'atv_clients', updatedAt: raw.generadoAt, nota,
  });

  return {
    cuotas,
    vencidas: { n: raw.vencidas.length, usd: m.vencidoUsd, detalle: `${raw.vencidas.length} cuotas vencidas sin pagar` },
    porVencerSemana: {
      n: proximasSemana.length,
      usd: proximasSemana.reduce((s, c) => s + c.montoUsd, 0),
    },
    // Las mismas filas que suma el número de arriba: sin esto el total no se puede abrir.
    proximasSemana,
    cobrado: m.cobradoUsd,
    // "Falta cobrar" son dos cosas: lo que ya se pasó de fecha y lo que todavía no
    // venció. Van separadas porque se accionan distinto y porque el número junto se
    // lee como si todo fuera deuda.
    faltaVencido: m.pendienteVencidoUsd ?? 0,
    faltaPorVencer: m.pendientePorVencerUsd ?? 0,
    // La caja es la plata que entró en el mes, por fecha de pago: es el número que
    // tiene que coincidir con "Plata del mes" de ATV Clients. `cobrado` contesta otra
    // cosa —de lo que vencía este mes, cuánto está pagado— y por eso no dan igual.
    caja: raw.caja ?? { usd: 0, pagos: 0, caja1: null, caja2: null, otros: 0,
                        sinImputar: { usd: 0, pagos: 0 } },
    esperadoHoy: Math.round((m.totalUsd * ctx.diaHoy) / ctx.diasMes),
    totalMes: m.totalUsd,
    ritmoCobro: ritmo({ meta: m.totalUsd, actual: m.cobradoUsd, diasMes: ctx.diasMes, diaHoy: ctx.diaHoy }),
    pctSobreVencido: m.pctCobrado,
    kpis: [
      kpi('caja_mes', 'Entró en el mes', raw.caja?.usd ?? 0, 'usd', `${raw.caja?.pagos ?? 0} pagos con fecha en el mes · igual que ATV Clients`),
      kpi('cobrado_mes', 'De lo que vencía, entró', m.cobradoUsd, 'usd', `${m.pctCobrado}% de ${formatValue(m.totalUsd, 'usd')} que vencían`, m.totalUsd),
      kpi('pendiente_mes', 'Pendiente del mes', m.pendienteUsd, 'usd', `${m.cuotas} cuotas con vencimiento este mes`),
      kpi('vencido', 'Vencido sin cobrar', m.vencidoUsd, 'usd', `${raw.vencidas.length} cuotas pasadas de fecha`),
      kpi('deuda_cartera', 'Deuda de la cartera', raw.cartera.deudaUsd, 'usd', `${raw.cartera.vigentes} clientes vigentes de ${raw.cartera.clientes}`),
    ],
    cartera: raw.cartera,
    // Cada pago imputado del mes, con la caja a la que va: es el detalle de la caja.
    cajaFilas: raw.cajaFilas ?? [],
    proximas: raw.proximas ?? [],
    listaVencidas: raw.vencidas ?? [],
    conectado: raw.conectado,
    detalle: raw.detalle,
    syncAt: raw.generadoAt,
    mes: raw.mes,
    fuente: 'ATV Clients',
  };
}

export async function getGrietas() {
  // Sin fuente conectada: se muestran en cero en vez de datos inventados.
  return { grietas: [], pedidos: [], pedidosSemana: [] };
}

/* ----------------------------------------------------------- home */

/**
 * El cuadro de mando: metas con ritmo, acciones prescriptas para la semana y
 * un bloque por área. Marketing/Ventas/Cobranza salen de ATV MKT + ATV Clients.
 */
export async function getHome(mesSel) {
  const [fulfillment, clientes, sistemas, decretoData, cobranza, mkt, transcripts] =
    await Promise.all([
      getFulfillment(),
      getClientes(),
      getSistemas(),
      getMetasMes(mesSel),
      getCobranza(mesSel).catch((err) => cobranzaVacia(err?.message || 'ATV Clients no responde')),
      getMktResumen(mesSel).catch(() => null),
      // Iba después, en serie: la Home esperaba primero a todo lo demás y recién
      // entonces pedía los transcripts, que son 110 KB. Ahora viaja con el resto.
      getTranscripts().catch(() => null),
    ]);

  const hoy = ahora();
  const ctx = contextoDeMes(mesSel || decretoData.contexto?.mes || mesId(), hoy);
  const mes = ctx.mes;
  const diasMes = ctx.diasMes;
  const diaHoy = ctx.diaHoy;
  const decreto = decretoData.decreto;

  const chatsActual = mkt?.chats ?? 0;
  const agendasActual = mkt?.agendas ?? 0;
  const cierresActual = mkt?.cierres ?? 0;
  const cashActual = mkt?.cash ?? 0;
  const showsEsperados = Math.round(decreto.agendas * (decreto.showUpRate / 100));
  const cierresMeta = Math.round(showsEsperados * (decreto.closeRateBueno / 100));

  const marketingMetas = [
    bloqueMeta({
      id: 'mkt_chats',
      area: 'marketing',
      nombre: 'Chats abiertos',
      meta: decreto.chats,
      format: 'count',
      actual: chatsActual,
      diaHoy,
      diasMes,
      mes,
      dueno: 'Juan Cruz',
      sourceId: 'mkt_crm',
      principal: true,
    }),
    bloqueMeta({
      id: 'mkt_agendas',
      area: 'marketing',
      nombre: 'Llamadas agendadas',
      meta: decreto.agendas,
      format: 'count',
      actual: agendasActual,
      diaHoy,
      diasMes,
      mes,
      dueno: 'Juan Cruz',
      sourceId: 'mkt_crm',
    }),
  ];

  const ventasMetas = [
    bloqueMeta({
      id: 'ven_cierres',
      area: 'ventas',
      nombre: 'Cierres',
      meta: cierresMeta,
      format: 'count',
      actual: cierresActual,
      diaHoy,
      diasMes,
      mes,
      dueno: 'Lucas',
      sourceId: 'mkt_crm',
      principal: true,
    }),
    bloqueMeta({
      id: 'ven_cash',
      area: 'ventas',
      nombre: 'Cash collected',
      meta: decreto.cashMeta,
      format: 'usd',
      actual: cashActual,
      diaHoy,
      diasMes,
      mes,
      dueno: 'Lucas',
      sourceId: 'mkt_crm',
    }),
  ];

  const mktPrincipal = marketingMetas[0];
  const venPrincipal = ventasMetas[0];
  const embudo = {
    chats: chatsActual,
    conversaciones: mkt?.conversaciones ?? 0,
    agendas: agendasActual,
    shows: mkt?.shows ?? 0,
    cierres: cierresActual,
    cash: cashActual,
  };

  const { plan: planMkt } = accionMarketing(mktPrincipal);
  const { plan: planVen } = accionVentas(venPrincipal, embudo);

  const enRiesgo = fulfillment.activos
    .filter((c) => c.salud.semaforo !== 'verde')
    .sort((a, b) => a.salud.score - b.salud.score);

  const backendOk = transcripts !== null;
  const grietas = grietasOperativas({ cobranza, transcripts, backendOk });

  const acciones = ordenarAcciones(
    [
      ...accionesFulfillment({
        enRiesgo,
        silencio: fulfillment.silencio ?? [],
        churnIntent: fulfillment.churnIntent ?? [],
        sinActivarFuera: fulfillment.sinActivarFuera ?? [],
        candidatos: fulfillment.candidatos ?? [],
      }),
      ...accionesCobranza(cobranza),
      ...accionesOperativas({ transcripts, backendOk }),
    ].filter(Boolean),
  );

  const k = (grupo, id) => fulfillment.kpis[grupo]?.find((x) => x.id === id);
  const silencio = k('engagement', 'silencio_7d');
  const scoreVerde = k('engagement', 'score_verde');
  const revision = [
    ...(fulfillment.revision ?? []),
    silencio && `${formatValue(silencio.value, silencio.format)} canales con ≥7 días sin mensaje del cliente.`,
    scoreVerde && `${formatValue(scoreVerde.value, scoreVerde.format)} de la cartera en verde según el score del canal.`,
  ].filter(Boolean);

  const kpiClientes = clientes.kpis.find((x) => x.id === 'clientes_activos');
  const kpiEnRiesgo = k('retencion', 'en_riesgo');
  const kpiActivados = k('outcomes', 'pct_activados');

  return responder({
    mes: {
      id: mes,
      nombre: ctx.nombreMes,
      dia: diaHoy,
      dias: diasMes,
      fraccion: diaHoy / diasMes,
    },
    semana: `S${semanaIso(hoy)}`,
    northStar: [
      kpiClientes,
      kpiActivados,
      kpiEnRiesgo,
      {
        id: 'pct_automatizado',
        label: 'Automatizado',
        value: sistemas.cobertura.pct,
        format: 'pct',
        sourceId: 'manual',
        updatedAt: new Date().toISOString(),
      },
    ].filter(Boolean),
    acciones,
    marketing: {
      metas: marketingMetas,
      principal: mktPrincipal,
      plan: planMkt,
      dueno: 'Juan Cruz',
      fuente: mkt?.fuente ?? null,
      unavailable: !mkt,
    },
    ventas: {
      metas: ventasMetas,
      principal: venPrincipal,
      plan: planVen,
      embudo,
      dueno: 'Lucas',
      fuente: mkt?.fuente ?? null,
      unavailable: !mkt,
    },
    fulfillment: {
      semaforoTotales: fulfillment.semaforoTotales,
      enRiesgo: enRiesgo.slice(0, 5),
      revision,
      activos: fulfillment.activos.length,
      // Quiénes son los de cada color, para que el número del semáforo se pueda abrir.
      // Peor score arriba: el que hay que mirar primero.
      porSemaforo: ['rojo', 'amarillo', 'verde'].reduce((acc, color) => {
        acc[color] = fulfillment.activos
          .filter((c) => c.salud.semaforo === color)
          .sort((a, b) => a.salud.score - b.salud.score)
          .map((c) => ({
            id: c.id,
            nombre: c.nombre,
            plan: c.categoria,
            score: c.salud.score,
            ultimo: c.engagement.diasSinMensaje != null ? `hace ${c.engagement.diasSinMensaje} d` : 'sin datos',
          }));
        return acc;
      }, {}),
    },
    sistemas: {
      fuentes: SOURCE_LIST,
      cobertura: sistemas.cobertura,
      grietas,
      pedidosSemana: 0,
      backendOk,
      botUltimaEscritura: transcripts?.resumen.ultimo_mensaje_at ?? null,
      transcriptsCanales: transcripts?.resumen.canales ?? null,
      transcriptsParcial: transcripts?.resumen.parcial ?? null,
    },
    cobranza,
  });
}


/* --------------------------------------------------------------- reales */

/** Base del backend de ATV Ops. Configurable con VITE_API_URL. */
export const API_BASE = import.meta.env?.VITE_API_URL ?? 'http://localhost:8010';

/**
 * La URL absoluta de ATV Ops, para los snippets que se pegan en OTRO dominio.
 *
 * `API_BASE` va vacío en producción a propósito: el frontend y la API comparten origen y
 * nginx resuelve `/api`. Pero un script de tracking pegado en una landing de otro dominio
 * con `src="/api/track/sdk.js"` lo busca en esa landing, no acá —da 404 y no se trackea
 * nada—. Para eso hay que decirle dónde vive ATV Ops, y `window.location.origin` lo sabe:
 * quien está mirando el panel lo está mirando desde este dominio.
 */
export function urlPublica() {
  if (API_BASE) return API_BASE.replace(/\/+$/, '');
  return typeof window !== 'undefined' ? window.location.origin : '';
}

/**
 * @param {string} path
 * @returns {Promise<any>}
 */
/**
 * Lo que ya se pidió, para no volver a pedirlo.
 *
 * Volver atrás desmonta y vuelve a montar la vista, y sin esto cada regreso disparaba de
 * nuevo todas las consultas: el resumen de ventas tarda cuatro segundos, así que la
 * pantalla se quedaba clavada en el esqueleto como si se hubiera colgado. Además varias
 * tarjetas de la misma pantalla piden el mismo endpoint a la vez.
 *
 * `_enVuelo` junta los pedidos simultáneos en uno solo. `_cache` guarda la respuesta unos
 * segundos, que es el tiempo en el que uno navega y vuelve.
 */
const _enVuelo = new Map();
const _cache = new Map();
const CACHE_MS = 60_000;

/** Al escribir algo, lo leído deja de valer. */
export function invalidarCache() {
  _cache.clear();
  // Los pedidos en vuelo también: uno que salió antes de guardar trae lo de antes, y si
  // la recarga se colgaba de él volvía a mostrar el valor viejo como si no se hubiera
  // guardado nada.
  _enVuelo.clear();
  _generacion += 1;
}

// Cada vez que se tira lo leído sube la generación. Una respuesta que salió antes no se
// guarda al llegar: si no, metía lo de antes en el caché por otro minuto.
let _generacion = 0;

/**
 * Un guardado en una pestaña avisa a las otras del mismo navegador. Lucas carga la
 * llamada en la planilla y mira el embudo en otra pestaña: sin esto, esa otra seguía con
 * lo que tenía en memoria hasta el próximo refresco.
 */
export const DATOS_CAMBIARON = 'atv-ops:datos-cambiaron';
let _canal = null;
try {
  _canal = new BroadcastChannel('atv-ops');
  _canal.onmessage = (e) => {
    if (e.data !== 'escritura') return;
    invalidarCache();
    window.dispatchEvent(new Event(DATOS_CAMBIARON));
  };
} catch {
  /* sin BroadcastChannel cada pestaña se entera en su próximo refresco */
}

/** El botón "Actualizar" manda `refrescar=true`: es el mismo recurso, traído a la fuerza. */
const esRefresco = (path) => /[?&]refrescar=true/.test(path);
// La clave lleva la sesión: después de "Salir" y entrar con otra cuenta en la misma pestaña,
// lo guardado de la anterior (su daily, por ejemplo) no se le puede mostrar a la nueva.
const claveDe = (path) => `${getToken() ?? ''}|${path.replace(/([?&])refrescar=true&?/, '$1').replace(/[?&]$/, '')}`;

async function pedir(path, options = {}) {
  const metodo = (options.method ?? 'GET').toUpperCase();
  if (metodo === 'GET') {
    const clave = claveDe(path);
    // Un refresco no lee del caché pero sí lo pisa: si guardara aparte, al volver atrás
    // se vería otra vez lo viejo justo después de haber pedido lo nuevo.
    if (!esRefresco(path)) {
      const guardado = _cache.get(clave);
      if (guardado && Date.now() - guardado.at < CACHE_MS) return guardado.data;
      const enVuelo = _enVuelo.get(clave);
      if (enVuelo) return enVuelo;
    }
    const generacion = _generacion;
    const promesa = pedirDeVerdad(path, options)
      .then((data) => {
        if (generacion === _generacion) _cache.set(clave, { at: Date.now(), data });
        return data;
      })
      .finally(() => {
        // Después de tirar lo leído puede haber otro pedido nuevo con la misma clave.
        if (_enVuelo.get(clave) === promesa) _enVuelo.delete(clave);
      });
    if (!esRefresco(path)) _enVuelo.set(clave, promesa);
    return promesa;
  }
  // Escribir invalida lo leído: si no, la vista muestra lo de antes del guardado.
  const r = await pedirDeVerdad(path, options);
  invalidarCache();
  _canal?.postMessage('escritura');
  return r;
}

/**
 * El `detail` de FastAPI no siempre es un string: una validación fallida manda una lista
 * de objetos, y tirarla dentro de `new Error` la convierte en "[object Object]", que no
 * le dice nada a nadie. Acá se arma una frase legible con lo que haya.
 */
function comoTexto(detalle) {
  if (!detalle) return '';
  if (typeof detalle === 'string') return detalle;
  if (Array.isArray(detalle)) {
    return detalle
      .map((d) => (typeof d === 'string' ? d : d?.msg || JSON.stringify(d)))
      .join(' · ');
  }
  return detalle.msg || JSON.stringify(detalle);
}

async function pedirDeVerdad(path, options = {}) {
  const token = getToken();
  let respuesta;
  try {
    respuesta = await fetch(`${API_BASE}${path}`, {
      ...options,
      headers: {
        ...(options.headers ?? {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
  } catch {
    throw new Error(
      `No se pudo hablar con el backend (${API_BASE}). ¿Está levantado en ese puerto?`,
    );
  }
  // El backend renueva la sesión sola cuando al token le queda poco.
  const renovado = respuesta.headers.get('X-Token-Nuevo');
  if (renovado) renovarToken(renovado);
  if (!respuesta.ok) {
    if (respuesta.status === 401 && !ES_LOGIN.test(path)) sesionVencida();
    const detalle = await respuesta.json().catch(() => null);
    throw new Error(comoTexto(detalle?.detail) || `El backend respondió ${respuesta.status}`);
  }
  return respuesta.json();
}

// Entrar con la clave mal también contesta 401: ahí no hay sesión que cerrar.
const ES_LOGIN = /^\/api\/auth\/(login|google)/;

/**
 * Se venció el token (o la cuenta dejó de tener acceso): se borra y se va al login.
 *
 * Sin esto el token muerto quedaba guardado, la pantalla mostraba "Sesión inválida o
 * vencida" como si fuera un error del sistema, y recargar no arreglaba nada: había que
 * adivinar que la salida era tocar Salir.
 */
let yendoAlLogin = false;
function sesionVencida() {
  if (yendoAlLogin || typeof window === 'undefined') return;
  yendoAlLogin = true;
  clearSession();
  invalidarCache();
  if (!window.location.pathname.startsWith('/login')) {
    window.location.assign('/login?vencida=1');
  }
}

export async function login(username, password) {
  return pedir('/api/auth/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username, password }),
  });
}

export async function getMe() {
  return pedir('/api/auth/me');
}

/**
 * Todos los transcripts de Discord con su actividad agregada.
 * Fuente: los .txt del bot de ATV Clients. Solo lectura, sin conexión propia
 * a Discord.
 * @returns {Promise<{ resumen: object, canales: object[] }>}
 */
export async function getTranscripts() {
  return pedir('/api/transcripts');
}

/**
 * Un canal con todos sus mensajes. Se relee cada 15 s desde el visor en vivo;
 * el backend cachea por mtime, así que solo cuesta cuando el bot escribió.
 * @param {string} categoria
 * @param {string} canal
 */
/** Baja varios .txt en un .zip. `ids` son "categoria/canal". */
export async function bajarZipCanales(ids) {
  const token = getToken();
  const r = await fetch(`${API_BASE}/api/transcripts/zip`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify({ canales: ids }),
  });
  if (!r.ok) throw new Error('No se pudo armar el .zip.');
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a');
  a.href = url; a.download = `canales-${new Date().toISOString().slice(0, 10)}.zip`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/**
 * Baja el contenido del mes en PDF: los reels o las secuencias de historias, como se
 * publicaron y con sus números. El <a download> no puede mandar el token: se baja acá.
 */
export async function bajarContenidoPdf(meses, tipo) {
  const lista = (Array.isArray(meses) ? meses : [meses]).filter(Boolean);
  const token = getToken();
  const r = await fetch(`${API_BASE}/api/ventas/instagram/pdf?meses=${encodeURIComponent(lista.join(','))}&tipo=${tipo}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!r.ok) {
    const detalle = await r.json().catch(() => null);
    throw new Error(comoTexto(detalle?.detail) || 'No se pudo armar el PDF.');
  }
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a');
  const rango = lista.length === 1 ? lista[0] : `${lista[lista.length - 1]}_a_${lista[0]}`;
  a.href = url; a.download = `${tipo}-${rango}.pdf`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** Los meses que tienen reels y los que tienen historias, para elegir cuáles van al PDF. */
export const getMesesContenido = () => pedir('/api/ventas/instagram/meses');

/** Baja el .txt de un canal. El <a download> no puede mandar el token, así que se baja acá. */
export async function bajarTxtCanal(categoria, canal) {
  const token = getToken();
  const r = await fetch(`${API_BASE}/api/transcripts/${encodeURIComponent(categoria)}/${encodeURIComponent(canal)}/txt`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!r.ok) throw new Error('No se pudo bajar el transcript.');
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement('a');
  a.href = url; a.download = `${canal}.txt`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export async function getTranscriptCanal(categoria, canal) {
  return pedir(`/api/transcripts/${encodeURIComponent(categoria)}/${encodeURIComponent(canal)}`);
}

export function mediaUrl(path) {
  if (!path) return null;
  return path.startsWith('http') ? path : `${API_BASE}${path}`;
}

export async function getIntegrantes() {
  return pedir('/api/integrantes');
}

export async function crearIntegrante(nombre) {
  return pedir('/api/integrantes', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ nombre }),
  });
}

export async function subirFotoIntegrante(id, file) {
  const body = new FormData();
  body.append('archivo', file);
  return pedir(`/api/integrantes/${id}/foto`, { method: 'POST', body });
}

export async function borrarIntegrante(id) {
  return pedir(`/api/integrantes/${id}`, { method: 'DELETE' });
}

export async function getReunionesMes(anio, mes) {
  return pedir(`/api/reuniones?anio=${anio}&mes=${mes}`);
}

export async function crearReunion(payload) {
  return pedir('/api/reuniones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function borrarReunion(id) {
  return pedir(`/api/reuniones/${id}`, { method: 'DELETE' });
}

/* --------------------------------------------------------------- webinars */

export async function getWebinars() {
  const d = await pedir('/api/webinars');
  return d.webinars ?? [];
}

export async function getWebinar(id) {
  return pedir(`/api/webinars/${id}`);
}

export async function crearWebinar(payload) {
  return pedir('/api/webinars', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function actualizarWebinar(id, payload) {
  return pedir(`/api/webinars/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function duplicarWebinar(id, payload = {}) {
  return pedir(`/api/webinars/${id}/duplicar`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function borrarWebinar(id) {
  return pedir(`/api/webinars/${id}`, { method: 'DELETE' });
}

/* ----------------------------------------------------------- integraciones */

export async function getIntegracionesPanel() {
  return pedir('/api/integraciones/panel');
}

export async function getIntegraciones() {
  const d = await pedir('/api/integraciones');
  return d.integraciones ?? [];
}

export async function asegurarTrackingWebinar(webinarId) {
  return pedir(`/api/integraciones/asegurar/${webinarId}`, { method: 'POST' });
}

// ── Claves API ────────────────────────────────────────────────────────────────────
// El servidor nunca devuelve un secreto entero: solo los últimos caracteres y el largo.

export async function getClaves() {
  return pedir('/api/claves');
}

/** Solo los campos con algo se pisan; los vacíos quedan como estaban. */
export async function guardarClave(plataforma, campos) {
  return pedir(`/api/claves/${plataforma}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(campos),
  });
}

export async function probarClave(plataforma) {
  return pedir(`/api/claves/${plataforma}/probar`, { method: 'POST' });
}

/** Deja los contadores de tracking en cero. El token y los scripts pegados no se tocan. */
export async function reiniciarTracking(integracionId) {
  return pedir(`/api/integraciones/${integracionId}/reiniciar`, { method: 'POST' });
}

/** Deja en cero lo que el script cuenta para ese webinar. Lo cargado a mano no se toca. */
export async function reiniciarTrackingWebinar(webinarId) {
  return pedir(`/api/integraciones/webinar/${webinarId}/reiniciar`, { method: 'POST' });
}

export async function getAgendasWebinar() {
  return pedir('/api/webinars/agendas');
}

export async function getZoomDisponibles() {
  return pedir('/api/webinars/zoom/disponibles');
}

export async function getWebinarVivo(webinarId) {
  return pedir(`/api/webinars/${webinarId}/vivo`);
}

export async function traerAgendas(webinarId) {
  return pedir(`/api/webinars/${webinarId}/traer-agendas`, { method: 'POST' });
}

export async function sincronizarZoom(webinarId) {
  return pedir(`/api/webinars/${webinarId}/sincronizar-zoom`, { method: 'POST' });
}

export async function crearIntegracion(payload) {
  return pedir('/api/integraciones', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

export async function actualizarIntegracion(id, patch) {
  return pedir(`/api/integraciones/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(patch),
  });
}

export async function borrarIntegracion(id) {
  return pedir(`/api/integraciones/${id}`, { method: 'DELETE' });
}

/** Campañas Meta con id real (para vincular a un webinar). */
/**
 * Campañas para elegir cuáles alimentan un webinar. Pide también las que todavía no
 * gastaron: una campaña se vincula antes de largarla, no después.
 */
export async function getCampaniasMeta(mes) {
  const q = mes ? `?month=${encodeURIComponent(mes)}&todas=1` : '?todas=1';
  const d = await pedir(`/api/meta/ads${q}`);
  return d.campanias ?? [];
}

/** Estado del análisis de activación con Claude Code (corridas, costo del mes). */
export async function getActivacionIa() {
  return pedir('/api/activacion-ia/estado');
}

/** Dispara una corrida ahora (admin / founder). */
export async function ejecutarActivacionIa() {
  return pedir('/api/activacion-ia/ejecutar', { method: 'POST' });
}

/** Asistente del equipo: pregunta libre sobre cartera, transcripts y vistas. */
export async function preguntarAsistente(pregunta, historial = []) {
  return pedir('/api/asistente/preguntar', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ pregunta, historial }),
  });
}

/** Datos del cliente que carga el CSM (objetivo, ICP, contacto, su equipo). */
export async function guardarDatosCliente(clienteId, payload) {
  return pedir(`/api/clientes/${encodeURIComponent(clienteId)}/datos`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

/** Agenda real del Google Calendar de ATV (vista de Ventas). */
export async function getAgendaVentas({ dias = 14, diasAtras = 1, refrescar = false, desde, hasta } = {}) {
  // Con desde/hasta se pide el rango que la vista está mostrando; si no, una ventana alrededor de hoy.
  const rango = desde && hasta ? `&desde=${desde}&hasta=${hasta}` : '';
  return pedir(`/api/calendario-ventas?dias=${dias}&diasAtras=${diasAtras}${rango}${refrescar ? '&refrescar=true' : ''}`);
}

/** Del título de Calendly ("2da reu DANILO and Aumenta Tu Valor") sale el nombre del prospecto. */
function prospectoDesde(titulo, invitados) {
  const limpio = (titulo ?? '').replace(/\s+/g, ' ').trim();
  const m = limpio.match(/^(.*?)\s*(?:and|y|&|con)\s+aumenta tu valor\b/i)
    ?? limpio.match(/^aumenta tu valor\s*(?:and|y|&|con)\s*(.*)$/i);
  if (m) {
    const nombre = m[1]
      .replace(/^(?:\d+\s*(?:ra|da|er|ta|va|°|º)?\s*)?(?:reuni[oó]n|reu|llamada|call|meet|sesi[oó]n)\s+/i, '')
      .trim();
    if (nombre) return nombre;
  }
  // Sin el patrón de Calendly, el título dice más que el usuario del mail del invitado.
  if (limpio) return limpio;
  const externo = (invitados ?? []).find((i) => !i.equipo);
  return externo?.nombre || 'Sin título';
}

const ESTADO_POR_RESPUESTA = { accepted: 'confirmado', declined: 'rechazado', tentative: 'tentativo' };

/**
 * Llamadas reales del Google Calendar de ATV, con la forma que espera el calendario
 * del equipo. Los datos del formulario de Calendly (teléfono, Instagram, facturación)
 * vienen ya parseados del backend.
 */
export async function getLlamadosAgenda({ dias = 21, diasAtras = 7, refrescar = false, desde, hasta } = {}) {
  const agenda = await getAgendaVentas({ dias, diasAtras, refrescar, desde, hasta });
  const llamados = (agenda.eventos ?? []).map((e) => {
    const externos = (e.invitados ?? []).filter((i) => !i.equipo);
    const principal = externos[0] ?? null;
    const estado = externos.length === 0
      ? 'interno'
      : (ESTADO_POR_RESPUESTA[principal?.estado] ?? 'pendiente');
    return {
      id: e.id,
      prospecto: prospectoDesde(e.titulo, e.invitados),
      titulo: e.titulo,
      email: principal?.email ?? '',
      telefono: e.telefono ?? '',
      instagram: e.instagram ?? '',
      facturacion: e.facturacion ?? '',
      respuestas: e.respuestas ?? [],
      fechaAt: e.inicioAt,
      duracionMin: e.duracionMin,
      todoElDia: e.todoElDia,
      estado,
      oferta: e.tipo ?? (externos.length ? 'Llamada' : 'Interno'),
      closer: (e.invitados ?? []).filter((i) => i.equipo).map((i) => i.nombre).join(', ') || '',
      invitados: e.invitados ?? [],
      zoomUrl: e.zoomUrl ?? null,
      meetUrl: e.meetUrl ?? null,
      url: e.url ?? null,
      notasSetter: e.notas ?? '',
      montoUsd: null,
      origen: 'calendly',
    };
  });
  return { ...agenda, llamados };
}

/** Log de eventos: por cliente, tipo, tag, estado, responsable o antigüedad. */
export async function getEventos(filtros = {}) {
  const q = new URLSearchParams(Object.entries(filtros).filter(([, v]) => v !== null && v !== undefined && v !== ''));
  return pedir(`/api/eventos${q.toString() ? `?${q}` : ''}`);
}

export async function getResumenEventos() {
  return pedir('/api/eventos/resumen');
}

/**
 * Home del Director de Ventas: cash collected + métricas por segmento.
 * General sale del CRM (`/api/ventas`). Calificadas / descalificadas
 * y periodos distintos de mes quedan en null (UI muestra --) hasta tener fuente.
 */
export async function getVentasDirectorHome(mes) {
  const {
    VENTAS_DIRECTOR_PERIODOS,
    segmentoGeneralDesdeBloque,
    segmentosPendientes,
  } = await import('./mock/ventasDirector.js');

  const [real, programasRes] = await Promise.all([
    getVentasReal(mes),
    getProgramas().catch(() => ({ programas: [] })),
  ]);

  const listaProgramas = Array.isArray(programasRes)
    ? programasRes
    : (programasRes?.programas ?? []);

  const programas = [
    { value: 'todos', label: 'Todos' },
    ...listaProgramas.map((p) => ({
      value: String(p.id ?? p.slug ?? p.nombre ?? '').toLowerCase().replace(/\s+/g, '_'),
      label: p.nombre ?? p.label ?? String(p.id),
    })).filter((p) => p.value && p.value !== 'todos'),
  ];

  const closers = [
    { value: 'todos', label: 'Todos' },
    ...(real.porCloser ?? []).map((c) => ({
      value: c.nombre,
      label: c.nombre,
    })),
  ];

  const general = segmentoGeneralDesdeBloque(real.actual);
  const pendientes = segmentosPendientes();
  const segmentosMes = [general, ...pendientes];

  const segmentosPorCloser = {};
  const cashPorCloser = {};
  for (const c of real.porCloser ?? []) {
    segmentosPorCloser[c.nombre] = [
      segmentoGeneralDesdeBloque(c),
      ...segmentosPendientes(),
    ];
    cashPorCloser[c.nombre] = c.cashUsd ?? 0;
  }

  return {
    contexto: {
      mes: real.mes,
      syncAt: real.generadoAt,
    },
    filtros: {
      periodos: VENTAS_DIRECTOR_PERIODOS,
      programas,
      closers,
    },
    cashPorPeriodo: {
      hoy: null,
      semana: null,
      mes: real.actual?.cashUsd ?? null,
      anio: null,
      rango: null,
    },
    cashPorCloser,
    segmentosPorPeriodo: {
      // Solo el mes tiene fuente en el CRM hoy.
      mes: segmentosMes,
    },
    segmentosPorCloser,
    segmentosVacios: [
      segmentoGeneralDesdeBloque(null),
      ...segmentosPendientes(),
    ],
  };
}

// ------------------------------------------------------------ reporte de producto

/** Lo que hace falta para armar el reporte del mes: upsells, recompras y vencidos. */
export async function getReporteProducto(periodo) {
  return pedir(`/api/reportes-producto/${periodo}`);
}

/** Los reportes ya armados, del más nuevo al más viejo. */
export async function getReportesProducto({ refrescar = false } = {}) {
  return pedir(`/api/reportes-producto${refrescar ? '?refrescar=true' : ''}`);
}

/** Guarda el reporte del mes. `cerrar` lo marca como el que se entregó. */
export async function guardarReporteProducto(periodo, datos, cerrar = false) {
  return pedir(`/api/reportes-producto/${periodo}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ datos, cerrar }),
  });
}

/** Deja la nota del paso 2 en la ficha del cliente, en ATV Clients. */
export async function anotarClienteReporte(clienteId, texto) {
  return pedir(`/api/reportes-producto/cliente/${clienteId}/nota`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ texto }),
  });
}

/** Busca clientes en ATV Clients, para sumar al reporte lo que el CRM no marcó. */
export async function buscarClientesReporte(q) {
  return pedir(`/api/reportes-producto/clientes?q=${encodeURIComponent(q)}`);
}

// ------------------------------------------------------------- reporte de closing

/** El mes entero: métricas, laboratorio y las llamadas con su análisis. */
/** Pega un link de Fathom a una llamada y la manda a analizar. Invalida el caché al volver. */
export async function analizarFathom(llamadaId, url) {
  return pedir('/api/ventas/lab-closing/analizar', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ llamadaId, url }),
  });
}

/** Las llamadas grabadas por Fathom del mes, con lo que la IA sacó de cada una. */
export async function getLabClosing(mes) {
  return pedir(`/api/ventas/lab-closing${mes ? `?mes=${encodeURIComponent(mes)}` : ''}`);
}

/* ------------------------------------------------------- audiencia */

/** `refrescar`: sin pasar por el caché de un minuto, para seguir un análisis en marcha. */
export async function getAudiencia({ refrescar = false } = {}) {
  return pedir(`/api/audiencia${refrescar ? '?refrescar=true' : ''}`);
}
export async function audienciaCorrer() {
  return pedir('/api/audiencia/correr', { method: 'POST' });
}
/** A mano: analiza a todos los que comentaron un reel, también de meses anteriores. */
export async function audienciaAnalizarReel(mediaId) {
  return pedir(`/api/audiencia/reels/${mediaId}/analizar`, { method: 'POST' });
}
/** Usuarios pegados a mano; con `reel` quedan atados a ese reel y el reel queda seguido. */
/** Cómo va el análisis de un reel: para el banner de arriba, desde cualquier pantalla. */
export async function getProgresoReel(mediaId) {
  return pedir(`/api/audiencia/reels/${mediaId}/progreso`);
}

export async function audienciaCargar(texto, reel = null) {
  return pedir('/api/audiencia/cargar', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texto, reel }) });
}
export async function guardarCriterioAudiencia(texto) {
  return pedir('/api/audiencia/criterio', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texto }) });
}
export async function audienciaMarcar(id, estado) {
  return pedir(`/api/audiencia/${id}/estado`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ estado }) });
}
export async function audienciaReanalizar(id) {
  return pedir(`/api/audiencia/${id}/reanalizar`, { method: 'POST' });
}

/* ------------------------------------------------------- reporte de dirección */

export async function getReporteAreas() {
  return pedir('/api/reporte/areas');
}

/** Arma la hoja: período, áreas y, si `lecturas`, el texto propuesto por la IA. No se cachea. */
export async function armarReporte({ desde, hasta, areas, lecturas = true }) {
  return pedir('/api/reporte/armar', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ desde, hasta, areas, lecturas }),
  });
}

export async function pedirLecturas(hoja) {
  return pedir('/api/reporte/lecturas', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ hoja }),
  });
}

export async function guardarReporte({ id, hoja, titulo, cerrar = false }) {
  return pedir('/api/reporte', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ id, hoja, titulo, cerrar }),
  });
}

export async function getReportesGuardados() {
  return pedir('/api/reporte');
}

export async function getReporteGuardado(id) {
  return pedir(`/api/reporte/${encodeURIComponent(id)}`);
}

export async function getReporteClosing(periodo, closer) {
  return pedir(`/api/reportes-closing/${periodo}${closer ? `?closer=${encodeURIComponent(closer)}` : ''}`);
}

/** Los reportes de closing ya armados. */
export async function getReportesClosing({ refrescar = false } = {}) {
  return pedir(`/api/reportes-closing${refrescar ? '?refrescar=true' : ''}`);
}

/** Le pasa una transcripción a la IA y guarda el avatar y la objeción en la llamada. */
export async function analizarLlamada({ eventoId, prospecto, transcripcion, contexto }) {
  return pedir('/api/reportes-closing/analizar', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ eventoId, prospecto, transcripcion, contexto }),
  });
}

/** Guarda el reporte de closing del mes. */
export async function guardarReporteClosing(periodo, datos, { closer, cerrar = false } = {}) {
  return pedir(`/api/reportes-closing/${periodo}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ datos, closer, cerrar }),
  });
}

// ---------------------------------------------------------------- reporte de setting

/** El reporte de setting de un mes: métricas, laboratorio y los pitches que lo componen. */
export async function getReporteSetting(periodo, setter) {
  return pedir(`/api/reportes-setting/${periodo}${setter ? `?setter=${encodeURIComponent(setter)}` : ''}`);
}

/** Los reportes de setting ya armados. */
export async function getReportesSetting({ refrescar = false } = {}) {
  return pedir(`/api/reportes-setting${refrescar ? '?refrescar=true' : ''}`);
}

/** Guarda el reporte del mes. `cerrar` lo marca como el que se entregó. */
export async function guardarReporteSetting(periodo, datos, { setter, cerrar = false } = {}) {
  return pedir(`/api/reportes-setting/${periodo}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ datos, setter, cerrar }),
  });
}

/* ------------------------------------------------------------ equipo y daily */

/** Lo público del login: el client id de Google. */
export async function getAuthConfig() {
  return pedir('/api/auth/config');
}

/** Ingreso con la cuenta de Google: `credencial` es el ID token que da Google. */
export async function loginGoogle(credencial) {
  return pedir('/api/auth/google', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ credencial }),
  });
}

/** Un admin entra a la cuenta de otra persona. Devuelve la sesión de esa persona. */
export async function entrarComo(username) {
  return pedir('/api/auth/entrar-como', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ username }),
  });
}

/** Mi semana: tareas del rol + propias, con lo marcado cada día. `semana` = lunes. */
export async function getDailySemana(semana) {
  return pedir(`/api/daily/semana${semana ? `?semana=${semana}` : ''}`);
}

/** `dia`: 0 (lunes) a 4 (viernes); sin día queda abierta en la semana. */
export async function agregarTareaDaily(semana, texto, tipo, dia = null) {
  return pedir('/api/daily/tareas', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ semana, texto, tipo, dia }),
  });
}

/** Lee el documento del domingo y propone las tareas por día. No guarda nada. */
export async function importarDaily({ url, texto }) {
  return pedir('/api/daily/importar', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ url: url || null, texto: texto || null }),
  });
}

/** Carga de una las tareas ya revisadas. Devuelve cuántas entraron y la semana al día. */
export async function cargarTareasDaily(semana, tareas) {
  return pedir('/api/daily/tareas/lote', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ semana, tareas }),
  });
}

export async function editarTareaDaily(id, cambios) {
  return pedir(`/api/daily/tareas/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cambios),
  });
}

export async function borrarTareaDaily(id) {
  return pedir(`/api/daily/tareas/${id}`, { method: 'DELETE' });
}

/** Guarda la daily de un día: `marcas` = [{ tarea_id, estado, motivo }]. */
export async function guardarDiaDaily(fecha, marcas, parcial = false) {
  return pedir('/api/daily/dia', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ fecha, marcas, parcial }),
  });
}

/** Backbone: el equipo de una semana, con cumplimiento, faltas y entregas. */
export async function getBackbone(semana) {
  return pedir(`/api/daily/backbone${semana ? `?semana=${semana}` : ''}`);
}

export async function getEquipoDaily(todos = false) {
  return pedir(`/api/daily/equipo${todos ? '?todos=1' : ''}`);
}

export async function crearPersonaDaily(datos) {
  return pedir('/api/daily/equipo', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(datos),
  });
}

export async function editarPersonaDaily(username, cambios) {
  return pedir(`/api/daily/equipo/${username}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(cambios),
  });
}

export async function getTareasRol(username) {
  return pedir(`/api/daily/equipo/${username}/rol`);
}

export async function guardarTareasRol(username, tareas) {
  return pedir(`/api/daily/equipo/${username}/rol`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(tareas),
  });
}

/* ------------------------------------------------------------ vista Theo */

export async function getTheoMensajes(vista, { envio, q } = {}) {
  const p = new URLSearchParams({ vista });
  if (envio) p.set('envio', envio);
  if (q) p.set('q', q);
  return pedirDeVerdad(`/api/theo/mensajes?${p}`);
}

export async function editarTheoMensaje(id, texto) {
  return pedirDeVerdad(`/api/theo/mensajes/${encodeURIComponent(id)}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ texto }),
  });
}

/** accion: frenar | volver | ahora */
export async function accionTheoMensaje(id, accion) {
  return pedirDeVerdad(`/api/theo/mensajes/${encodeURIComponent(id)}/${accion}`, { method: 'POST' });
}

export async function vaciarColaTheo() {
  return pedirDeVerdad('/api/theo/vaciar', { method: 'POST' });
}

export async function empezarTheoDeCero() {
  return pedirDeVerdad('/api/theo/empezar-de-cero', { method: 'POST' });
}

export async function getTheoEnvios() {
  return pedirDeVerdad('/api/theo/envios');
}

export async function editarTheoEnvio(clave, cambios) {
  return pedirDeVerdad(`/api/theo/envios/${clave}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cambios),
  });
}

/* ------------------------------------------------------------ anuncios de Meta */

/** Cada anuncio de la cuenta (primero los que corren) con lo que hizo en el mes. */
export async function getAnunciosMeta(mes, { refrescar = false } = {}) {
  const p = new URLSearchParams();
  if (mes) p.set('month', mes);
  if (refrescar) p.set('refrescar', 'true');
  return pedir(`/api/meta/anuncios?${p}`);
}

/** El detalle de un anuncio: texto, números del mes, día por día y de toda su vida. */
export async function getAnuncioMeta(id, mes) {
  return pedir(`/api/meta/anuncios/${id}${mes ? `?month=${mes}` : ''}`);
}

/** Las campañas de la cuenta, primero las que corren, con lo que gastaron en su vida. */
export async function getCampanias({ refrescar = false } = {}) {
  return pedir(`/api/meta/campanias${refrescar ? '?refrescar=true' : ''}`);
}

/** El total de seguidores ahora y su serie de fotos de las últimas `horas`. */
export async function getSeguidoresVivo(horas = 48) {
  return pedir(`/api/meta/seguidores-vivo?horas=${horas}`);
}

/** Las personas de un reel o del post de un anuncio, con su perfil y veredicto de Audiencia. */
export async function getPerfilesReel(mediaId) {
  return pedir(`/api/audiencia/reels/${mediaId}/perfiles`);
}

/** Qué tipo de campañas corren y, si hay de seguidores, sus números de audiencia. */
export async function getCampaniasMetas({ refrescar = false } = {}) {
  return pedir(`/api/meta/campanias-metas${refrescar ? '?refrescar=true' : ''}`);
}

/** Una campaña de punta a punta: creativos con veredicto, seguidores por día y calificados. */
export async function getCampania(id, { refrescar = false } = {}) {
  return pedir(`/api/meta/campanias/${id}${refrescar ? '?refrescar=true' : ''}`);
}

/** Corrige si un reel tiene CTA. `esCta`: true, false o null (que decida Ops solo). */
export async function corregirCtaReel(mediaId, esCta, palabra = null) {
  return pedir('/api/ventas/instagram/reels/cta', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ mediaId, esCta, palabra }),
  });
}

/** La semana de Theo (domingo a sábado): qué automatización salió cada día. */
export async function getTheoSemana(desde) {
  return pedirDeVerdad(`/api/theo/semana${desde ? `?desde=${desde}` : ''}`);
}

/** Un mensaje escrito a mano a un grupo de Theo: sale en el próximo minuto. */
export async function enviarTheoAhora(envio, texto, etiquetar = false) {
  return pedirDeVerdad('/api/theo/enviar', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ envio, texto, etiquetar }),
  });
}

/** Carga el ID de WhatsApp (…@g.us) de un grupo en todos sus envíos. */
export async function guardarJidGrupoTheo(grupo, jid) {
  return pedirDeVerdad('/api/theo/grupos', {
    method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ grupo, jid }),
  });
}

export async function getTheoMensaje(id) {
  return pedirDeVerdad(`/api/theo/mensajes/${encodeURIComponent(id)}`);
}

/** El equipo de ventas con sus roles (setter / closer), para que el director los asigne. */
export async function getEquipoRoles() {
  return pedir('/api/ventas/equipo-roles');
}

export async function asignarRolesVentas(username, roles) {
  return pedir(`/api/ventas/equipo-roles/${encodeURIComponent(username)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ roles }),
  });
}

/* ------------------------------------------------------- pizarra de contenido */

const JSON_H = { 'Content-Type': 'application/json' };
export async function getPizarra(refrescar = false) {
  return pedir(`/api/pizarra${refrescar ? '?refrescar=true' : ''}`);
}
export async function getPizarraLlamada(id, refrescar = false) {
  return pedir(`/api/pizarra/llamadas/${id}${refrescar ? '?refrescar=true' : ''}`);
}
export async function getPizarraVault(refrescar = false) {
  return pedir(`/api/pizarra/vault${refrescar ? '?refrescar=true' : ''}`);
}
export async function pizarraCrearLlamada({ link, texto, titulo, tipo }) {
  return pedir('/api/pizarra/llamadas', { method: 'POST', headers: JSON_H, body: JSON.stringify({ link, texto, titulo, tipo }) });
}
export async function pizarraCrearSinLlamada(origen, valor) {
  return pedir('/api/pizarra/sin-llamada', { method: 'POST', headers: JSON_H, body: JSON.stringify({ origen, valor }) });
}
export async function getSecuenciasPublicadas() {
  return pedir('/api/pizarra/secuencias-publicadas');
}
export async function pizarraSubirArchivos(archivos, tipo) {
  const body = new FormData();
  [...archivos].forEach((a) => body.append('archivos', a));
  body.append('tipo', tipo);
  return pedir('/api/pizarra/llamadas/archivos', { method: 'POST', body });
}
export async function pizarraBorrarLlamada(id, forzar = false) {
  return pedir(`/api/pizarra/llamadas/${id}${forzar ? '?forzar=true' : ''}`, { method: 'DELETE' });
}
export async function pizarraGenerarGeneral(llamadaId) {
  return pedir(`/api/pizarra/llamadas/${llamadaId}/general`, { method: 'POST' });
}
export async function pizarraEditarGeneral(id, cambios) {
  return pedir(`/api/pizarra/generales/${id}`, { method: 'PATCH', headers: JSON_H, body: JSON.stringify(cambios) });
}
export async function pizarraAprobarGeneral(id) {
  return pedir(`/api/pizarra/generales/${id}/aprobar`, { method: 'POST' });
}
export async function pizarraRegenerarVariantes(id) {
  return pedir(`/api/pizarra/generales/${id}/variantes`, { method: 'POST' });
}
export async function pizarraActualizarVariante(id, cambios) {
  return pedir(`/api/pizarra/variantes/${id}`, { method: 'PATCH', headers: JSON_H, body: JSON.stringify(cambios) });
}
export async function pizarraBuscarDibujos(llamadaId) {
  return pedir(`/api/pizarra/llamadas/${llamadaId}/dibujos`, { method: 'POST' });
}
export async function pizarraMoverDibujo(id, segundos) {
  return pedir(`/api/pizarra/dibujos/${id}`, { method: 'PATCH', headers: JSON_H, body: JSON.stringify({ mover: segundos }) });
}
export async function pizarraEstadoDibujo(id, estado) {
  return pedir(`/api/pizarra/dibujos/${id}`, { method: 'PATCH', headers: JSON_H, body: JSON.stringify({ estado }) });
}
export async function pizarraBorrarVariante(id) {
  return pedir(`/api/pizarra/variantes/${id}`, { method: 'DELETE' });
}
export async function pizarraGenerarSecuencias(id, objetivos) {
  return pedir(`/api/pizarra/variantes/${id}/secuencias`, { method: 'POST', headers: JSON_H, body: JSON.stringify({ objetivos }) });
}
/** La secuencia editada a mano. Devuelve {llamada, cambios, usa}: lo que la pizarra aprendió. */
export async function pizarraGuardarSecuencia(id, historias) {
  return pedir(`/api/pizarra/secuencias/${id}`, { method: 'PUT', headers: JSON_H, body: JSON.stringify({ historias }) });
}
/** Las fotos del álbum de ATV para usar de fondo, buscadas por lo que se ve en ellas. */
export async function getFondos(q = '') {
  return pedir(`/api/pizarra/fondos${q ? `?q=${encodeURIComponent(q)}` : ''}`);
}
export async function pizarraSincronizarFondos() {
  return pedir('/api/pizarra/fondos/sincronizar', { method: 'POST' });
}
export async function pizarraGuardarContexto(clave, texto) {
  return pedir(`/api/pizarra/contexto/${clave}`, { method: 'PUT', headers: JSON_H, body: JSON.stringify({ texto }) });
}
export async function getNarrativaPropuestas(refrescar = false) {
  return pedir(`/api/pizarra/narrativa/propuestas${refrescar ? '?refrescar=true' : ''}`);
}
export async function narrativaRevisar() {
  return pedir('/api/pizarra/narrativa/revisar', { method: 'POST' });
}
export async function narrativaDecidir(propuestaId, cambioId, estado) {
  return pedir(`/api/pizarra/narrativa/propuestas/${propuestaId}/cambios/${cambioId}`, {
    method: 'PATCH', headers: JSON_H, body: JSON.stringify({ estado }),
  });
}
export async function getEstructurasHistorias(refrescar = false) {
  return pedir(`/api/pizarra/estructuras${refrescar ? '?refrescar=true' : ''}`);
}
export async function estructurasRevisar() {
  return pedir('/api/pizarra/estructuras/revisar', { method: 'POST' });
}
export async function estructuraDecidir(clave, estado) {
  return pedir(`/api/pizarra/estructuras/${clave}`, { method: 'PATCH', headers: JSON_H, body: JSON.stringify({ estado }) });
}

/* ---------------------------------------------------------------- línea de pagos */

/** La línea de pagos de Mauri: vigencia y pagos de cada cliente, armada con Clients en vivo. */
export async function getLineaPagos(refrescar = false) {
  return pedir(`/api/linea-pagos${refrescar ? '?refrescar=true' : ''}`);
}

/** Las notas o los ajustes compartidos: [{ id: 'c<clienteId>', data }]. */
export async function getLineaPagosDocs(coleccion) {
  // Siempre fresco: lo que cargó otra persona tiene que aparecer en la vuelta siguiente,
  // no un minuto después por el caché.
  return pedir(`/api/linea-pagos/${coleccion}?refrescar=true`);
}

// El PUT y el DELETE responden 204 sin cuerpo y pedir() siempre lee JSON: ese error de
// lectura no es un fallo del guardado.
const sinCuerpo = (e) => {
  if (!(e instanceof SyntaxError)) throw e;
  invalidarCache();
  return null;
};

export async function guardarLineaPagosDoc(coleccion, id, data) {
  return pedir(`/api/linea-pagos/${coleccion}/${encodeURIComponent(id)}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  }).catch(sinCuerpo);
}

export async function borrarLineaPagosDoc(coleccion, id) {
  return pedir(`/api/linea-pagos/${coleccion}/${encodeURIComponent(id)}`, { method: 'DELETE' }).catch(sinCuerpo);
}

/* ------------------------------------------------------- recursos de Juan */

export async function getRecursos(dias = 30) {
  return pedir(`/api/recursos?dias=${dias}`);
}
const _json = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) });
export async function crearRecurso(datos) {
  return pedir('/api/recursos', _json('POST', datos));
}
export async function editarRecurso(id, datos) {
  return pedir(`/api/recursos/${id}`, _json('PUT', datos));
}
export async function destacarRecurso(id, datos) {
  return pedir(`/api/recursos/${id}/destacar`, _json('POST', datos));
}
export async function guardarAjustesRecursos(datos) {
  return pedir('/api/recursos/ajustes', _json('PUT', datos));
}
export async function getRecursosContenido() {
  return pedir('/api/recursos/contenido');
}

/* ------------------------------------------- clases de Juan (recursos.atvos.io) */

export async function getClases(dias = 30) {
  return pedir(`/api/clases?dias=${dias}`);
}
export async function guardarClasesPagina(datos) {
  return pedir('/api/clases/pagina', _json('PUT', datos));
}
export async function sembrarClases() {
  return pedir('/api/clases/sembrar', _json('POST', {}));
}
export async function crearClaseSerie(datos) {
  return pedir('/api/clases/series', _json('POST', datos));
}
export async function editarClaseSerie(id, datos) {
  return pedir(`/api/clases/series/${id}`, _json('PUT', datos));
}
export async function borrarClaseSerie(id) {
  return pedir(`/api/clases/series/${id}`, { method: 'DELETE' });
}
export async function crearClaseRecurso(datos) {
  return pedir('/api/clases/recursos', _json('POST', datos));
}
export async function editarClaseRecurso(id, datos) {
  return pedir(`/api/clases/recursos/${id}`, _json('PUT', datos));
}
export async function borrarClaseRecurso(id) {
  return pedir(`/api/clases/recursos/${id}`, { method: 'DELETE' });
}
