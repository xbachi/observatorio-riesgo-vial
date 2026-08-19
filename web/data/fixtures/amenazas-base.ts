/**
 * ESTO LO HACE EL BACKEND (`core/probabilidad.py` + `amenazas calcular`); acá es un stand-in
 * determinista. ~40 tramos de 10 km sobre RN9/RN33/RN7, con 2 tramos forzados por el cierre
 * del evento 1 y evidencia que referencia eventos/observaciones reales donde corresponde.
 */
import type { AmenazaNucleo } from '../tipos-front';
import type { EstadoAmenaza, GeometriaGeoJSON, Posicion, VentanaHoras } from '../tipos';
import { provinciaAproximada, segmentoEntreKm } from './trazas-rutas';
import type { Aleatorio } from './semilla';
import { dentroDeHoras, haceMin } from './tiempo';

const VERSION_REGLAS = 'v1.4.0';

function linea(p: Posicion[]): GeometriaGeoJSON {
  return { type: 'LineString', coordinates: p };
}

function estadoPorProbabilidad(p: number): EstadoAmenaza {
  if (p >= 0.75) return 'CRITICAL';
  if (p >= 0.5) return 'WARNING';
  if (p >= 0.25) return 'WATCH';
  return 'INFO';
}

const SENALES_POSIBLES = ['lluvia_pronostico', 'viento_pronostico', 'nieve_pronostico', 'evento_reporte', 'tmda_historico', 'rio_nivel', 'frecuencia_historica'] as const;
const FENOMENO_POR_SENAL: Record<(typeof SENALES_POSIBLES)[number], 'lluvia' | 'viento' | 'nieve' | 'crecida' | 'bloqueo'> = {
  lluvia_pronostico: 'lluvia',
  viento_pronostico: 'viento',
  nieve_pronostico: 'nieve',
  evento_reporte: 'bloqueo',
  tmda_historico: 'bloqueo',
  rio_nivel: 'crecida',
  frecuencia_historica: 'bloqueo',
};
const CATEGORIA_POR_FENOMENO: Record<'lluvia' | 'viento' | 'nieve' | 'crecida' | 'bloqueo', 'meteorologia' | 'hidrologia' | 'transporte'> = {
  lluvia: 'meteorologia',
  viento: 'meteorologia',
  nieve: 'meteorologia',
  crecida: 'hidrologia',
  bloqueo: 'transporte',
};

export function crearAmenazas(ahora: Date, aleatorio: Aleatorio): AmenazaNucleo[] {
  const amenazas: AmenazaNucleo[] = [];
  let siguienteId = 1;

  function agregar(params: {
    ruta: string;
    kmDesde: number;
    ventanaHoras: VentanaHoras;
    forzadaPorCierre?: boolean;
    coberturaDegradada?: boolean | null;
    eventoEvidencia?: number | null;
    observacionEvidencia?: number | null;
  }): void {
    const kmHasta = params.kmDesde + 10;
    const puntos = segmentoEntreKm(params.ruta, params.kmDesde, kmHasta);
    if (!puntos) return; // fuera de traza, se descarta
    const geom = linea(puntos);

    const cantidadSenales = aleatorio.entero(1, 3);
    const senales: Record<string, { aporte: number }> = {};
    let probabilidad = 0;
    let fenomenoPrincipal: 'lluvia' | 'viento' | 'nieve' | 'crecida' | 'bloqueo' = 'lluvia';
    for (let i = 0; i < cantidadSenales; i++) {
      const senal = aleatorio.elegir(SENALES_POSIBLES);
      const aporte = Number((aleatorio.siguiente() * 0.35 + 0.05).toFixed(2));
      senales[senal] = { aporte };
      probabilidad += aporte;
      if (i === 0) fenomenoPrincipal = FENOMENO_POR_SENAL[senal];
    }
    probabilidad = params.forzadaPorCierre ? 0.97 : Math.min(0.95, Number(probabilidad.toFixed(2)));
    const estado = params.forzadaPorCierre ? 'CRITICAL' : estadoPorProbabilidad(probabilidad);

    const idActual = siguienteId;
    const evidencia = [];
    let evidenciaId = 1;
    for (const senal of Object.keys(senales)) {
      evidencia.push({
        id: idActual * 100 + evidenciaId++,
        amenaza_id: idActual,
        senal,
        event_id: params.eventoEvidencia ?? null,
        observation_id: params.observacionEvidencia ?? null,
        aporte: senales[senal]!.aporte,
        calibracion: aleatorio.probabilidad(0.4) ? 'percentil_climatologico' : null,
        fenomeno: FENOMENO_POR_SENAL[senal as (typeof SENALES_POSIBLES)[number]],
        rol: params.eventoEvidencia || params.observacionEvidencia ? 'evidencia_directa' : 'senal_climatica',
      });
    }

    amenazas.push({
      id: idActual,
      tramo_id: 5000 + idActual,
      ventana_horas: params.ventanaHoras,
      calculado_en: haceMin(ahora, 12),
      desde: ahora.toISOString(),
      hasta: dentroDeHoras(ahora, params.ventanaHoras),
      probabilidad,
      estado,
      forzada_por_cierre: params.forzadaPorCierre ?? false,
      senales,
      version_reglas: VERSION_REGLAS,
      exposicion: aleatorio.probabilidad(0.5) ? Number(aleatorio.siguiente().toFixed(2)) : null,
      vulnerabilidad: aleatorio.probabilidad(0.5) ? Number(aleatorio.siguiente().toFixed(2)) : null,
      riesgo: aleatorio.probabilidad(0.5) ? Number((probabilidad * aleatorio.siguiente()).toFixed(2)) : null,
      composicion: aleatorio.probabilidad(0.3) ? 'probabilidad = 1 - Π(1 - aporte_i)' : null,
      cobertura_degradada: params.coberturaDegradada ?? null,
      geom,
      fenomeno: fenomenoPrincipal,
      categoria: CATEGORIA_POR_FENOMENO[fenomenoPrincipal],
      ruta: params.ruta,
      km_desde: params.kmDesde,
      km_hasta: kmHasta,
      provincia: provinciaAproximada(params.ruta, params.kmDesde),
      evidencia,
    });
    siguienteId++;
  }

  // -- Los 2 tramos forzados por el cierre confirmado del evento 1 (RN9 km 285-290) --
  agregar({ ruta: 'RN9', kmDesde: 280, ventanaHoras: 24, forzadaPorCierre: true, eventoEvidencia: 1 });
  agregar({ ruta: 'RN9', kmDesde: 290, ventanaHoras: 24, forzadaPorCierre: true, eventoEvidencia: 1 });

  // -- 2 tramos con cobertura degradada (red_vial tocada después de la última reconstrucción del match) --
  agregar({ ruta: 'RN9', kmDesde: 520, ventanaHoras: 24, coberturaDegradada: true });
  agregar({ ruta: 'RN33', kmDesde: 220, ventanaHoras: 24, coberturaDegradada: true });

  // -- tramos con evidencia real de otros eventos (obra 5, restricción 11) --
  agregar({ ruta: 'RN33', kmDesde: 40, ventanaHoras: 24, eventoEvidencia: 5 });
  agregar({ ruta: 'RN9', kmDesde: 60, ventanaHoras: 24, eventoEvidencia: 11 });

  // -- ventanas cortas (6h) y largas (72h), 3 cada una --
  agregar({ ruta: 'RN7', kmDesde: 0, ventanaHoras: 6 });
  agregar({ ruta: 'RN7', kmDesde: 260, ventanaHoras: 6 });
  agregar({ ruta: 'RN33', kmDesde: 100, ventanaHoras: 6 });
  agregar({ ruta: 'RN9', kmDesde: 0, ventanaHoras: 72 });
  agregar({ ruta: 'RN9', kmDesde: 350, ventanaHoras: 72 });
  agregar({ ruta: 'RN7', kmDesde: 780, ventanaHoras: 72 });

  // -- resto, ventana 24h, distribuido entre las 3 rutas hasta completar ~40 --
  const kmMaxPorRuta: Record<string, number> = { RN9: 685, RN33: 550, RN7: 1030 };
  const rutas = ['RN9', 'RN33', 'RN7'] as const;
  let indiceRuta = 0;
  let intentos = 0;
  while (amenazas.length < 40 && intentos < 500) {
    intentos++;
    const ruta = rutas[indiceRuta % rutas.length]!;
    indiceRuta++;
    const kmDesde = aleatorio.entero(0, Math.floor(kmMaxPorRuta[ruta]! / 10)) * 10;
    // evita duplicar exactamente un tramo ya agregado
    if (amenazas.some((a) => a.ruta === ruta && a.km_desde === kmDesde)) continue;
    agregar({ ruta, kmDesde, ventanaHoras: 24 });
  }

  return amenazas;
}
