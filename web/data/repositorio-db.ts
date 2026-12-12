'use client';

/**
 * Implementación de `Repositorio` contra la API real (`/api/nucleo/*`), que a
 * su vez lee las vistas de la migración 112.
 *
 * FORMA: se conserva `almacen.ts` como caché de cliente y `useSyncExternalStore`
 * como mecanismo de notificación, igual que con el mock. Lo que cambia es de
 * dónde sale la instantánea: en vez de generarse en memoria, se hidrata de
 * `/api/nucleo/instantanea` y se refresca cada 60 s (y al volver a foco).
 *
 * QUÉ *NO* TRAE la instantánea: observaciones, documentos y revisiones
 * completos (11.768 / 14.488 / >100.000 filas). Esos tres arreglos quedan
 * vacíos y se llenan por detalle, así que `armarDetalle*` NO puede derivarlos
 * de la instantánea como hace el mock: acá cada detalle es un fetch propio con
 * caché por id.
 */
import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import * as almacen from './almacen';
import { filtrarYOrdenar } from './filtros';
import type { Repositorio } from './repositorio';
import type {
  AmenazaNucleo,
  CambiosEdicion,
  FirmaEdicion,
  CargaManual,
  DetalleDocumento,
  DetalleEvento,
  DetalleFuente,
  EventoNucleo,
  FiltrosEventos,
  FuenteNucleo,
  Instantanea,
  ObservacionNucleo,
  ResultadoCarga,
  SaludSistema,
} from './tipos-front';
import type { DocumentoCrudo, EstadoAmenaza, VentanaHoras } from './tipos';

const BASE = '/api/nucleo';
const MS_REFRESCO = 60_000;

async function consultar(ruta: string, init?: RequestInit): Promise<Response> {
  let respuesta: Response;
  try {
    respuesta = await consultarTablero(`${BASE}${ruta}`, {
      cache: 'no-store',
      signal: AbortSignal.timeout(init?.body ? 30000 : 25000),
      ...init,
      headers: init?.body ? { 'content-type': 'application/json', ...init?.headers } : init?.headers,
    });
  } catch {
    throw new Error(init?.body ?
      'Se perdió la conexión. Verificá en otra pestaña si quedó guardado antes de reintentar.' :
      'No se pudo conectar con el tablero. Revisá la conexión.');
  }
  return respuesta;
}

async function pedir<T>(ruta: string, init?: RequestInit): Promise<T> {
  const respuesta = await consultar(ruta, init);
  if (!respuesta.ok) {
    const cuerpo = await respuesta.json().catch(() => null);
    throw new Error(cuerpo?.error || 'No se pudo completar la operación. Volvé a intentar.');
  }
  return (await respuesta.json()) as T;
}

/** 404 ⇒ `null` (no existe), cualquier otro error se propaga. */
async function pedirOpcional<T>(ruta: string): Promise<T | null> {
  const respuesta = await consultar(ruta);
  if (respuesta.status === 404) return null;
  if (!respuesta.ok) throw new Error('No se pudo cargar el detalle.');
  return (await respuesta.json()) as T;
}

// ---------------------------------------------------------------------------
// Cachés de detalle
// ---------------------------------------------------------------------------

/**
 * `undefined` = todavía no se pidió o está en vuelo; `null` = la API dijo que
 * no existe. La distinción no es cosmética: `null` pinta un "no encontrado" y
 * mostrarlo mientras la respuesta viaja sería mentir.
 */
const detallesEvento = new Map<number, DetalleEvento | null>();
const detallesFuente = new Map<number, DetalleFuente | null>();
const detallesDocumento = new Map<number, DetalleDocumento | null>();
// Renovar en segundo plano sin desmontar formularios a mitad de una nota.
// Un fallo se informa y se reintenta en la próxima recarga, sin convertirlo en 404.
let corte = 0;
const solicitados = new Map<string, number>();
const solicitudes = new Map<string, symbol>();

function guardar<T>(mapa: Map<number,T | null>, id: number, valor: T | null): void {
  mapa.set(id,valor);
  if (mapa.size>80) {
    const viejo = mapa.keys().next().value!;
    mapa.delete(viejo);
    const ruta = Object.is(mapa,detallesEvento) ? "eventos" : Object.is(mapa,detallesFuente) ? "fuentes" : "documentos";
    solicitados.delete(`/${ruta}/${viejo}`);
  }
  almacen.mutar((anterior) => anterior);
}

function detalle<T>(mapa: Map<number,T | null>, id: number, ruta: string) {
  const clave = `/${ruta}/${id}`;
  if (solicitados.get(clave) !== corte) {
    solicitados.set(clave,corte);
    const token = Symbol();
    solicitudes.set(clave,token);
    void pedirOpcional<T>(clave).then((valor) => {
      if (solicitudes.get(clave) === token) guardar(mapa,id,valor);
    }).catch(() => {
      if (solicitudes.get(clave) === token) {
        almacen.mutar((s) => ({ ...s, errorCarga: "No se pudo actualizar el detalle. Puede haber datos anteriores." }));
      }
    }).finally(() => {
      if (solicitudes.get(clave) === token) solicitudes.delete(clave);
    });
  }
  return mapa.get(id);
}

export function armarDetalleEvento(_inst: Instantanea, id: number): DetalleEvento | null | undefined {
  return detalle(detallesEvento,id,"eventos");
}

export function armarDetalleFuente(_inst: Instantanea, id: number): DetalleFuente | null | undefined {
  return detalle(detallesFuente,id,"fuentes");
}

export function armarDetalleDocumento(_inst: Instantanea, id: number): DetalleDocumento | null | undefined {
  return detalle(detallesDocumento,id,"documentos");
}

export { filtrarYOrdenar };

// ---------------------------------------------------------------------------
// Hidratación
// ---------------------------------------------------------------------------

let temporizador: ReturnType<typeof setInterval> | null = null;

let pedido = 0;
async function hidratar(): Promise<void> {
  const numero = ++pedido;
  try {
    const instantanea = await pedir<Instantanea>('/instantanea');
    if (numero !== pedido) return;
    corte++;
    solicitados.clear();
    solicitudes.clear();
    almacen.mutar(() => ({ ...instantanea, cargando: false }));
  } catch {
    if (numero !== pedido) return;
    almacen.mutar((s) => ({ ...s, errorCarga: s.cargando ?
      "No se pudo cargar el tablero." : "No se pudo actualizar el tablero. Se conservan los datos anteriores." }));
  }
}

function programarRefresco(): void {
  if (temporizador !== null || typeof window === 'undefined') return;
  const refrescar = () => {
    if (location.pathname !== "/" && !/^\/(amenazas|metricas|revision|seguimiento|cobertura)(\/|$)/.test(location.pathname)
        && document.visibilityState === "visible") {
      void hidratar().catch(() => {});
    }
  };
  temporizador = setInterval(refrescar, MS_REFRESCO);
  // Volver a la pestaña después de un rato es el momento en que el dato viejo
  // más se nota; el intervalo solo dejaría hasta 60 s de desfasaje visible.
  window.addEventListener('focus', refrescar);
}

/** Actualiza un evento ya presente en la instantánea (respuesta de una mutación). */
function reemplazarEvento(evento: EventoNucleo): void {
  solicitados.delete(`/eventos/${evento.id}`);
  solicitudes.delete(`/eventos/${evento.id}`);
  almacen.mutar((anterior) => ({
    ...anterior,
    eventos: evento.vigente === false
      ? anterior.eventos.filter((e) => e.id !== evento.id)
      : anterior.eventos.some((e) => e.id === evento.id)
      ? anterior.eventos.map((e) => (e.id === evento.id ? evento : e))
      : [...anterior.eventos, evento],
  }));
}

// ---------------------------------------------------------------------------
// Repositorio
// ---------------------------------------------------------------------------

export const repositorio: Repositorio = {
  /**
   * `nombre` se ignora a propósito: con datos reales no hay escenarios. El
   * selector de escenario sólo se muestra con `NUCLEO_DATOS=mock`.
   */
  async cargarEscenario(): Promise<void> {
    await hidratar();
    programarRefresco();
  },

  async listarEventos(filtros?: FiltrosEventos): Promise<EventoNucleo[]> {
    return filtrarYOrdenar(almacen.leer(), filtros);
  },

  async obtenerEvento(id: number): Promise<DetalleEvento | null> {
    const detalle = await pedirOpcional<DetalleEvento>(`/eventos/${id}`);
    solicitudes.delete(`/eventos/${id}`);
    guardar(detallesEvento, id, detalle);
    return detalle;
  },

  async listarObservaciones(f?: { eventId?: number; sourceId?: number; desde?: string }): Promise<ObservacionNucleo[]> {
    // La instantánea no trae observaciones; las únicas que se pueden listar
    // sin inventar un endpoint nuevo son las de un evento o las de una fuente.
    if (f?.eventId !== undefined) {
      const detalle = await this.obtenerEvento(f.eventId);
      return (detalle?.observaciones ?? []).filter((o) => (f.desde === undefined ? true : o.creado_en >= f.desde));
    }
    if (f?.sourceId !== undefined) {
      const detalle = await this.obtenerFuente(f.sourceId);
      return (detalle?.observaciones_hoy ?? []).filter((o) => (f.desde === undefined ? true : o.creado_en >= f.desde));
    }
    return [];
  },

  async listarAmenazas(f?: { ventana?: VentanaHoras; estados?: EstadoAmenaza[] }): Promise<AmenazaNucleo[]> {
    const amenazas = f?.ventana !== undefined && f.ventana !== 24
      ? await pedir<AmenazaNucleo[]>(`/amenazas?ventana=${f.ventana}`)
      : almacen.leer().amenazas;
    if (!f?.estados || f.estados.length === 0) return amenazas;
    const estados = f.estados;
    return amenazas.filter((a) => estados.includes(a.estado));
  },

  async listarFuentes(): Promise<FuenteNucleo[]> {
    return almacen.leer().fuentes;
  },

  async obtenerFuente(id: number): Promise<DetalleFuente | null> {
    const detalle = await pedirOpcional<DetalleFuente>(`/fuentes/${id}`);
    guardar(detallesFuente, id, detalle);
    return detalle;
  },

  async listarDocumentosCrudos(f?: { sourceId?: number; limite?: number }): Promise<DocumentoCrudo[]> {
    // Sin endpoint de listado de crudos: lo único que el panel necesita es el
    // último documento de una fuente, y eso viaja en su detalle.
    if (f?.sourceId === undefined) return [];
    const detalle = await this.obtenerFuente(f.sourceId);
    return detalle?.ultimo_documento ? [detalle.ultimo_documento] : [];
  },

  async obtenerDocumentoCrudo(id: number): Promise<DetalleDocumento | null> {
    const detalle = await pedirOpcional<DetalleDocumento>(`/documentos/${id}`);
    guardar(detallesDocumento, id, detalle);
    return detalle;
  },

  async saludSistema(): Promise<SaludSistema> {
    return almacen.leer().salud;
  },

  validacion: {
    async confirmar(id: number, nota?: string): Promise<EventoNucleo> {
      const evento = await pedir<EventoNucleo>(`/eventos/${id}/confirmar`, {
        method: 'POST',
        body: JSON.stringify({ nota: nota ?? null }),
      });
      reemplazarEvento(evento);
      void hidratar();
      return evento;
    },

    async editar(id: number, cambios: CambiosEdicion, firma: FirmaEdicion): Promise<EventoNucleo> {
      const evento = await pedir<EventoNucleo>(`/eventos/${id}/editar`, {
        method: 'POST',
        body: JSON.stringify({ cambios, firma }),
      });
      reemplazarEvento(evento);
      void hidratar();
      return evento;
    },

    async descartar(id: number, veredicto: 'incorrecto' | 'no_es_vial', nota?: string): Promise<EventoNucleo> {
      const evento = await pedir<EventoNucleo>(`/eventos/${id}/descartar`, {
        method: 'POST',
        body: JSON.stringify({ veredicto, nota: nota ?? null }),
      });
      reemplazarEvento(evento);
      void hidratar();
      return evento;
    },

    async combinar(idOrigen: number, idDestino: number, firma: FirmaEdicion): Promise<EventoNucleo> {
      const destino = await pedir<EventoNucleo>(`/eventos/${idOrigen}/combinar`, {
        method: 'POST',
        body: JSON.stringify({ idDestino, firma }),
      });
      solicitudes.delete(`/eventos/${idOrigen}`);
      solicitados.delete(`/eventos/${idOrigen}`);
      reemplazarEvento(destino);
      // El origen quedó `desmentido` del otro lado; se relee entero en vez de
      // adivinar su nueva situación acá.
      await hidratar();
      return destino;
    },
  },

  async crearCargaManual(carga: CargaManual): Promise<ResultadoCarga> {
    const resultado = await pedir<ResultadoCarga>('/cargas', {
      method: 'POST',
      body: JSON.stringify(carga),
    });
    if (resultado.evento) reemplazarEvento(resultado.evento);
    void hidratar();
    return resultado;
  },

  suscribir(cb: () => void): () => void {
    return almacen.suscribir(cb);
  },

  instantanea(): Instantanea {
    return almacen.leer();
  },
};
