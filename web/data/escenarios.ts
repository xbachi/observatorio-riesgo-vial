/**
 * ESTO LO HACE EL BACKEND; el front sólo lo consume. Compone los 5 escenarios conmutables
 * a partir de los fixtures. `salud: SaludSistema` se agrega acá porque es agregación de
 * datos (lo resolvería el endpoint `/salud`), no un campo que viva en ninguna tabla.
 */
import type { EstadoSalud, FuenteNucleo, Instantanea, NombreEscenario, SaludSistema } from './tipos-front';
import { crearAmenazas } from './fixtures/amenazas-base';
import { crearCorridas } from './fixtures/corridas-base';
import { crearDocumentosBase } from './fixtures/documentos-base';
import { crearEventosBase } from './fixtures/eventos-base';
import { crearFuentes } from './fixtures/fuentes';
import { generarEventos } from './fixtures/generador-masivo';
import { crearObservacionesBase } from './fixtures/observaciones-base';
import { crearRevisionesBase } from './fixtures/revisiones-base';
import { crearAleatorio } from './fixtures/semilla';

export type DatosEscenario = Omit<Instantanea, 'version' | 'cargando'>;

const SEMILLA_QUINIENTOS = 20260818;
const SEMILLA_CORRIDAS = 1;
const SEMILLA_AMENAZAS = 2;

function todasSanas(fuentes: readonly FuenteNucleo[]): FuenteNucleo[] {
  return fuentes.map((f) => ({
    ...f,
    estado_salud: 'sana',
    pausada: false,
    pausada_hasta: null,
    pausada_motivo: null,
    activa: true,
    ultima_clase_fallo: null,
    fallidas_24h: 0,
    corridas_sin_cerrar: 0,
    ultimo_dato_nuevo_en: f.ultima_corrida_ok ?? f.ultima_corrida,
  }));
}

function forzarEstadoSalud(fuentes: readonly FuenteNucleo[], mapa: Record<string, EstadoSalud>): FuenteNucleo[] {
  return fuentes.map((f) => {
    const estado = mapa[f.clave];
    if (!estado) return f;
    return {
      ...f,
      estado_salud: estado,
      pausada: estado === 'pausada',
      ultima_clase_fallo: estado === 'caida' ? 'NETWORK' : f.ultima_clase_fallo,
    };
  });
}

/** Agregación que en producción haría el endpoint `/salud`; el mock la recalcula tras cada mutación. */
export function calcularSalud(datos: Omit<DatosEscenario, 'salud'>): SaludSistema {
  const fuentesConProblema = datos.fuentes.filter((f) => f.estado_salud !== 'sana' && f.estado_salud !== 'apagada');
  return {
    calculado_en: datos.ahora,
    eventos_activos: datos.eventos.filter((e) => e.estado === 'activo').length,
    fuentes_online: datos.fuentes.filter((f) => f.estado_salud === 'sana').length,
    fuentes_con_error: datos.fuentes.filter((f) => ['caida', 'atrasada', 'ok_sin_dato_nuevo', 'sin_cerrar'].includes(f.estado_salud)).length,
    fuentes_total: datos.fuentes.length,
    observaciones_24h: datos.observaciones.length,
    pendientes_revision: datos.eventos.filter((e) => e.pendiente_validacion).length,
    fuentes_con_problema: fuentesConProblema,
  };
}

function construirBase(ahora: Date): DatosEscenario {
  const fuentes = crearFuentes(ahora);
  const corridas = crearCorridas(fuentes, ahora, crearAleatorio(SEMILLA_CORRIDAS));
  const eventos = crearEventosBase(ahora);
  const observaciones = crearObservacionesBase(ahora);
  const documentos = crearDocumentosBase(ahora);
  const revisiones = crearRevisionesBase(ahora);
  const amenazas = crearAmenazas(ahora, crearAleatorio(SEMILLA_AMENAZAS));

  const sinSalud = { escenario: 'base' as NombreEscenario, ahora: ahora.toISOString(), eventos, observaciones, documentos, revisiones, amenazas, fuentes, corridas };
  return { ...sinSalud, salud: calcularSalud(sinSalud) };
}

export function crearEscenario(nombre: NombreEscenario, ahora: Date): DatosEscenario {
  switch (nombre) {
    case 'base': {
      return construirBase(ahora);
    }

    case 'quinientos': {
      const base = construirBase(ahora);
      const masivo = generarEventos(500, SEMILLA_QUINIENTOS, ahora, base.fuentes);
      const sinSalud = {
        escenario: 'quinientos' as NombreEscenario,
        ahora: base.ahora,
        eventos: [...base.eventos, ...masivo.eventos],
        observaciones: [...base.observaciones, ...masivo.observaciones],
        documentos: [...base.documentos, ...masivo.documentos],
        revisiones: [...base.revisiones, ...masivo.revisiones],
        amenazas: base.amenazas,
        fuentes: base.fuentes,
        corridas: base.corridas,
      };
      return { ...sinSalud, salud: calcularSalud(sinSalud) };
    }

    case 'vacio': {
      const fuentes = todasSanas(crearFuentes(ahora));
      const corridas = crearCorridas(fuentes, ahora, crearAleatorio(SEMILLA_CORRIDAS));
      const sinSalud = {
        escenario: 'vacio' as NombreEscenario,
        ahora: ahora.toISOString(),
        eventos: [],
        observaciones: [],
        documentos: [],
        revisiones: [],
        amenazas: [],
        fuentes,
        corridas,
      };
      return { ...sinSalud, salud: calcularSalud(sinSalud) };
    }

    case 'apagon': {
      const fuentes = forzarEstadoSalud(crearFuentes(ahora), {
        dnv: 'caida',
        dvba: 'caida',
        smn_cap: 'atrasada',
        // tomtom ya está 'caida' y pasos_cl ya está 'atrasada' en el fixture base: con estas 3 suman 5.
      });
      const corridas = crearCorridas(fuentes, ahora, crearAleatorio(SEMILLA_CORRIDAS));
      const sinSalud = {
        escenario: 'apagon' as NombreEscenario,
        ahora: ahora.toISOString(),
        eventos: [],
        observaciones: [],
        documentos: [],
        revisiones: [],
        amenazas: [],
        fuentes,
        corridas,
      };
      return { ...sinSalud, salud: calcularSalud(sinSalud) };
    }

    case 'sano': {
      const base = construirBase(ahora);
      const fuentes = todasSanas(base.fuentes);
      const sinSalud = { ...base, escenario: 'sano' as NombreEscenario, fuentes };
      return { ...sinSalud, salud: calcularSalud(sinSalud) };
    }
  }
}
