/**
 * Últimas 24 h de corridas por fuente, coherentes con `estado_salud` fijado en `fuentes.ts`.
 * ESTO LO HACE EL BACKEND (tabla `ingestion_runs`); acá es un stand-in determinista.
 */
import type { CorridaIngesta } from '../tipos';
import type { FuenteNucleo } from '../tipos-front';
import type { Aleatorio } from './semilla';
import { haceMin } from './tiempo';

const TOPE_POR_FUENTE = 48;

export function crearCorridas(fuentes: readonly FuenteNucleo[], ahora: Date, aleatorio: Aleatorio): CorridaIngesta[] {
  const corridas: CorridaIngesta[] = [];
  let siguienteId = 1;

  for (const fuente of fuentes) {
    // manual no se programa: no genera corridas de ingestion_runs
    if (fuente.clave === 'manual') continue;

    const frecuencia = fuente.frecuencia_minutos > 0 ? fuente.frecuencia_minutos : 60;
    const cantidad = Math.min(TOPE_POR_FUENTE, Math.floor((24 * 60) / frecuencia));

    for (let i = 0; i < cantidad; i++) {
      // i=0 es la corrida más reciente
      const minutosAtras = i * frecuencia;
      const iniciada = haceMin(ahora, minutosAtras + 1);
      const duracionMs = aleatorio.entero(400, 6000);

      let corrida: CorridaIngesta = {
        id: siguienteId++,
        source_id: fuente.id,
        iniciada_en: iniciada,
        terminada_en: haceMin(ahora, minutosAtras),
        estado: 'ok',
        items_encontrados: aleatorio.entero(0, 12),
        items_nuevos: aleatorio.entero(0, 4),
        items_repetidos: aleatorio.entero(0, 8),
        error_mensaje: null,
        duracion_ms: duracionMs,
        costo_llm_usd: fuente.tipo === 'pdf' || aleatorio.probabilidad(0.3) ? Number((aleatorio.siguiente() * 0.02).toFixed(4)) : null,
        clase_fallo: null,
        dry_run: false,
      };

      corrida = ajustarPorFuente(corrida, fuente, i);
      corridas.push(corrida);
    }
  }

  return corridas;
}

function ajustarPorFuente(corrida: CorridaIngesta, fuente: FuenteNucleo, indice: number): CorridaIngesta {
  switch (fuente.clave) {
    case 'tomtom': {
      // TomTom dejó de responder hace 26 h (401 desde entonces); a 180 min/corrida
      // son ~9 corridas 401 consecutivas, 8 de ellas dentro de las últimas 24 h
      if (indice < 9) {
        return {
          ...corrida,
          estado: 'error',
          items_encontrados: null,
          items_nuevos: null,
          items_repetidos: null,
          error_mensaje: '401 Unauthorized',
          clase_fallo: 'AUTH',
        };
      }
      return corrida;
    }
    case 'smn_cap': {
      // corre OK pero hace 32 h que no entra nada nuevo: re-emite las mismas 3 alertas CAP
      return { ...corrida, estado: 'ok', items_nuevos: 0, items_encontrados: Math.max(1, corrida.items_encontrados ?? 0) };
    }
    case 'ina': {
      // la más reciente (indice 0) está sin cerrar
      if (indice === 0) {
        return { ...corrida, terminada_en: null, estado: null, items_encontrados: null, items_nuevos: null, items_repetidos: null };
      }
      return corrida;
    }
    case 'dvba': {
      // 2 corridas con esquema roto (DLQ), no consecutivas
      if (indice === 3 || indice === 11) {
        return {
          ...corrida,
          estado: 'parcial',
          items_nuevos: 0,
          error_mensaje: 'no se pudo parsear el encabezado de la planilla',
          clase_fallo: 'SCHEMA',
        };
      }
      return corrida;
    }
    case 'siname_eventos': {
      // 4 corridas recientes con RATE_LIMIT que dispararon el cortacircuito
      if (indice < 4) {
        return {
          ...corrida,
          estado: 'error',
          items_encontrados: null,
          items_nuevos: null,
          items_repetidos: null,
          error_mensaje: '429 Too Many Requests',
          clase_fallo: 'RATE_LIMIT',
        };
      }
      return corrida;
    }
    default:
      return corrida;
  }
}
