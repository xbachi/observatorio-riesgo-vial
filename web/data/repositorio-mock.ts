/**
 * Implementación mock de `Repositorio` sobre `almacen` + `bitacora`. Cuando llegue la API
 * real, esto se reemplaza por una versión con `fetch` y nada más del paquete cambia
 * (ver la cuarta sección de `docs/REQUERIMIENTOS-BACKEND.md`).
 */
import * as almacen from './almacen';
import * as bitacora from './bitacora';
import { crearHitosPorEvento } from './fixtures/eventos-base';
import { hashFalso } from './fixtures/documentos-base';
import { cajaDe, puntoEnKm, provinciaAproximada, segmentoEntreKm } from './fixtures/trazas-rutas';
import { calcularSalud, crearEscenario } from './escenarios';
import { compararEventos } from './orden';
import { TAXONOMIA_POR_TIPO } from './taxonomia';
import type { Repositorio } from './repositorio';
import type {
  AmenazaNucleo,
  CambiosEdicion,
  CargaManual,
  DetalleDocumento,
  DetalleEvento,
  DetalleFuente,
  EventoNucleo,
  FiltrosEventos,
  FuenteNucleo,
  HitoEvento,
  Instantanea,
  NombreEscenario,
  ObservacionNucleo,
  ResultadoCarga,
  SaludSistema,
} from './tipos-front';
import type { DocumentoCrudo, EstadoAmenaza, EventoRevision, GeometriaGeoJSON, VentanaHoras } from './tipos';

// ---------------------------------------------------------------------------
// Helpers puros de texto / filtrado (también usados por `hooks.ts`)
// ---------------------------------------------------------------------------

function normalizarTexto(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}

function coincideTexto(evento: EventoNucleo, textoBuscado: string): boolean {
  const candidatos = [evento.ruta, evento.localidad, evento.provincia, evento.resumen, String(evento.id)];
  const normalizado = normalizarTexto(textoBuscado);
  return candidatos.some((c) => c !== null && normalizarTexto(c).includes(normalizado));
}

/** filtra y ORDENA (severidad → urgencia → certeza → confianza desc → id). */
export function filtrarYOrdenar(inst: Instantanea, filtros?: FiltrosEventos): EventoNucleo[] {
  let resultado = inst.eventos;

  if (filtros?.situaciones && filtros.situaciones.length > 0) {
    const set = new Set(filtros.situaciones);
    resultado = resultado.filter((e) => set.has(e.situacion));
  }
  if (filtros?.severidades && filtros.severidades.length > 0) {
    const set = new Set(filtros.severidades);
    resultado = resultado.filter((e) => e.severidad !== null && set.has(e.severidad));
  }
  if (filtros?.categorias && filtros.categorias.length > 0) {
    const set = new Set(filtros.categorias);
    resultado = resultado.filter((e) => set.has(e.categoria));
  }
  if (filtros?.subcategorias && filtros.subcategorias.length > 0) {
    const set = new Set(filtros.subcategorias);
    resultado = resultado.filter((e) => set.has(e.subcategoria));
  }
  if (filtros?.soloPendientes) {
    resultado = resultado.filter((e) => e.pendiente_validacion);
  }
  if (filtros?.texto && filtros.texto.trim().length > 0) {
    resultado = resultado.filter((e) => coincideTexto(e, filtros.texto!));
  }
  if (filtros?.idsVisibles) {
    const ids = filtros.idsVisibles;
    // "sólo en vista" no debe esconder lo no geolocalizable: se conservan además los eventos sin `geom`.
    resultado = resultado.filter((e) => ids.has(e.id) || e.geom === null);
  }

  return [...resultado].sort(compararEventos);
}

function sintetizarHitoCreacion(evento: EventoNucleo, fuenteClave: string | null): HitoEvento {
  return {
    id: `h${evento.id}-creacion`,
    en: evento.primera_vez_visto,
    clase: 'creacion',
    titulo: 'Evento creado',
    detalle: null,
    fuente_clave: fuenteClave,
    antes: null,
    despues: null,
  };
}

function hitosDeMutaciones(inst: Instantanea, eventoId: number): HitoEvento[] {
  const mutaciones = bitacora.leer(inst.escenario);
  const hitos: HitoEvento[] = [];
  for (const m of mutaciones) {
    if (m.tipo === 'confirmar' && m.eventoId === eventoId) {
      hitos.push({ id: `hm-${eventoId}-confirmar-${m.en}`, en: m.en, clase: 'confirmacion', titulo: 'Confirmado por un operador', detalle: m.nota, fuente_clave: null, antes: null, despues: null });
    } else if (m.tipo === 'editar' && m.eventoId === eventoId) {
      hitos.push({ id: `hm-${eventoId}-editar-${m.en}`, en: m.en, clase: 'revision', titulo: 'Editado por un operador', detalle: Object.keys(m.cambios).join(', '), fuente_clave: null, antes: null, despues: null });
    } else if (m.tipo === 'descartar' && m.eventoId === eventoId) {
      hitos.push({ id: `hm-${eventoId}-descartar-${m.en}`, en: m.en, clase: 'cambio_estado', titulo: 'Descartado por un operador', detalle: m.nota, fuente_clave: null, antes: 'activo', despues: 'desmentido' });
    } else if (m.tipo === 'combinar' && (m.idOrigen === eventoId || m.idDestino === eventoId)) {
      hitos.push({
        id: `hm-${eventoId}-combinar-${m.en}`,
        en: m.en,
        clase: 'revision',
        titulo: m.idDestino === eventoId ? `Se combinó el evento #${m.idOrigen}` : `Combinado en #${m.idDestino}`,
        detalle: null,
        fuente_clave: null,
        antes: null,
        despues: null,
      });
    }
  }
  return hitos;
}

export function armarDetalleEvento(inst: Instantanea, id: number): DetalleEvento | null {
  const evento = inst.eventos.find((e) => e.id === id);
  if (!evento) return null;

  const observaciones = inst.observaciones.filter((o) => o.event_id === id);
  const idsDocumentos = new Set(observaciones.map((o) => o.raw_document_id).filter((x): x is number => x !== null));
  const documentos = inst.documentos.filter((d) => idsDocumentos.has(d.id));
  const revisiones = inst.revisiones.filter((r) => r.event_id === id);
  const amenazas = inst.amenazas.filter((a) => a.evidencia.some((ev) => ev.event_id === id));

  const hitosBase = crearHitosPorEvento(new Date(inst.ahora))[id] ?? [sintetizarHitoCreacion(evento, observaciones[0]?.fuente_clave ?? null)];
  const hitos = [...hitosBase, ...hitosDeMutaciones(inst, id)].sort((a, b) => a.en.localeCompare(b.en));

  const clavesFuente = new Set(observaciones.map((o) => o.fuente_clave));
  const fuentes = inst.fuentes.filter((f) => clavesFuente.has(f.clave));

  return { evento, observaciones, documentos, revisiones, amenazas, hitos, fuentes };
}

export function armarDetalleFuente(inst: Instantanea, id: number): DetalleFuente | null {
  const fuente = inst.fuentes.find((f) => f.id === id);
  if (!fuente) return null;

  const corridas = inst.corridas.filter((c) => c.source_id === id);
  const documentosFuente = inst.documentos.filter((d) => d.source_id === id);
  const ultimo_documento = [...documentosFuente].sort((a, b) => b.capturado_en.localeCompare(a.capturado_en))[0] ?? null;

  const haceUnDia = new Date(new Date(inst.ahora).getTime() - 86_400_000).toISOString();
  const observaciones_hoy = inst.observaciones.filter((o) => o.source_id === id && o.creado_en >= haceUnDia);

  const repetidoras = inst.fuentes.filter((f) => f.linaje_raiz === fuente.clave && f.clave !== fuente.clave);
  const originadora = fuente.linaje_raiz !== fuente.clave ? (inst.fuentes.find((f) => f.clave === fuente.linaje_raiz) ?? null) : null;

  return { fuente, corridas, ultimo_documento, observaciones_hoy, repetidoras, originadora };
}

export function armarDetalleDocumento(inst: Instantanea, id: number): DetalleDocumento | null {
  const documento = inst.documentos.find((d) => d.id === id);
  if (!documento) return null;
  const fuente = inst.fuentes.find((f) => f.id === documento.source_id);
  if (!fuente) return null;

  const observaciones = inst.observaciones.filter((o) => o.raw_document_id === id);
  const idsEventos = new Set(observaciones.map((o) => o.event_id).filter((x): x is number => x !== null));
  const eventos = inst.eventos.filter((e) => idsEventos.has(e.id));

  return { documento, fuente, observaciones, eventos };
}

// ---------------------------------------------------------------------------
// Helpers de mutación (puros: Instantanea → Instantanea). Usados tanto por las
// acciones "en vivo" como por el reproceso de la bitácora al recargar el escenario.
// ---------------------------------------------------------------------------

function siguienteId<T extends { id: number }>(items: readonly T[]): number {
  return items.reduce((max, item) => Math.max(max, item.id), 0) + 1;
}

/** cierra la revisión abierta del evento (si hay) y agrega una nueva con `motivo='cambio'` */
function agregarRevisionCambio(inst: Instantanea, evento: EventoNucleo, en: string, camposCambiados: string[]): EventoRevision[] {
  const revisiones = inst.revisiones.map((r) => (r.event_id === evento.id && r.conocido_hasta === null ? { ...r, conocido_hasta: en } : r));
  const nueva: EventoRevision = {
    id: siguienteId(inst.revisiones),
    event_id: evento.id,
    conocido_desde: en,
    conocido_hasta: null,
    motivo: 'cambio',
    campos_cambiados: camposCambiados,
    ingestion_run_id: null,
    tipo: evento.tipo,
    severidad: evento.severidad,
    estado: evento.estado,
    naturaleza_ventana: evento.naturaleza_ventana,
    ruta: evento.ruta,
    km_desde: evento.km_desde,
    km_hasta: evento.km_hasta,
    confianza: evento.confianza,
    probabilidad_ocurrencia: evento.probabilidad_ocurrencia,
    cantidad_fuentes: evento.cantidad_fuentes,
    contradicho: evento.contradicciones.length > 0,
    ocurrido_desde: evento.ocurrido_desde,
    ocurrido_hasta: evento.ocurrido_hasta,
    publicado_en: evento.publicado_en,
    primera_vez_visto: evento.primera_vez_visto,
    ultima_actualizacion: evento.ultima_actualizacion,
  };
  return [...revisiones, nueva];
}

function reemplazarEvento(inst: Instantanea, actualizado: EventoNucleo): EventoNucleo[] {
  return inst.eventos.map((e) => (e.id === actualizado.id ? actualizado : e));
}

function aplicarConfirmar(inst: Instantanea, eventoId: number, nota: string | null, en: string): Instantanea {
  const actual = inst.eventos.find((e) => e.id === eventoId);
  if (!actual) throw new Error(`no existe el evento ${eventoId}`);

  const actualizado: EventoNucleo = {
    ...actual,
    revisado_por_humano: true,
    veredicto_humano: 'correcto',
    pendiente_validacion: false,
    situacion: actual.situacion === 'SIN_CONFIRMAR' ? 'ACTIVO' : actual.situacion,
    notas_revision: nota ?? actual.notas_revision,
    revisado_en: en,
    ultima_actualizacion: en,
  };

  return {
    ...inst,
    eventos: reemplazarEvento(inst, actualizado),
    revisiones: agregarRevisionCambio(inst, actualizado, en, ['confianza']),
  };
}

function aplicarEditar(inst: Instantanea, eventoId: number, cambios: CambiosEdicion, en: string): Instantanea {
  const actual = inst.eventos.find((e) => e.id === eventoId);
  if (!actual) throw new Error(`no existe el evento ${eventoId}`);

  let geom: GeometriaGeoJSON | null = actual.geom;
  let geomDerivada = actual.geom_derivada;
  const rutaCambio = cambios.ruta !== undefined || cambios.km_desde !== undefined || cambios.km_hasta !== undefined;
  if (rutaCambio) {
    const ruta = cambios.ruta ?? actual.ruta;
    const kmDesde = cambios.km_desde ?? actual.km_desde;
    const kmHasta = cambios.km_hasta ?? actual.km_hasta;
    if (ruta && kmDesde !== null && kmHasta !== null && kmHasta !== kmDesde) {
      const puntos = segmentoEntreKm(ruta, kmDesde, kmHasta);
      geom = puntos ? { type: 'LineString', coordinates: puntos } : null;
      geomDerivada = true;
    } else if (ruta && kmDesde !== null) {
      const p = puntoEnKm(ruta, kmDesde);
      geom = p ? { type: 'Point', coordinates: p } : null;
      geomDerivada = true;
    }
  }

  const actualizado: EventoNucleo = {
    ...actual,
    ...cambios,
    geom,
    geom_derivada: geomDerivada,
    caja: cajaDe(geom),
    ultima_actualizacion: en,
  };

  return {
    ...inst,
    eventos: reemplazarEvento(inst, actualizado),
    revisiones: agregarRevisionCambio(inst, actualizado, en, Object.keys(cambios)),
  };
}

function aplicarDescartar(inst: Instantanea, eventoId: number, veredicto: 'incorrecto' | 'no_es_vial', nota: string | null, en: string): Instantanea {
  const actual = inst.eventos.find((e) => e.id === eventoId);
  if (!actual) throw new Error(`no existe el evento ${eventoId}`);

  const actualizado: EventoNucleo = {
    ...actual,
    estado: 'desmentido',
    veredicto_humano: veredicto,
    situacion: 'REVOCADO',
    pendiente_validacion: false,
    revisado_por_humano: true,
    notas_revision: nota ?? actual.notas_revision,
    revisado_en: en,
    ultima_actualizacion: en,
  };

  return {
    ...inst,
    eventos: reemplazarEvento(inst, actualizado),
    revisiones: agregarRevisionCambio(inst, actualizado, en, ['estado']),
  };
}

function aplicarCombinar(inst: Instantanea, idOrigen: number, idDestino: number, en: string): Instantanea {
  const origen = inst.eventos.find((e) => e.id === idOrigen);
  const destino = inst.eventos.find((e) => e.id === idDestino);
  if (!origen) throw new Error(`no existe el evento origen ${idOrigen}`);
  if (!destino) throw new Error(`no existe el evento destino ${idDestino}`);

  const observaciones = inst.observaciones.map((o) => (o.event_id === idOrigen ? { ...o, event_id: idDestino } : o));
  const linajesDestino = new Set(observaciones.filter((o) => o.event_id === idDestino).map((o) => o.linaje_raiz));

  const destinoActualizado: EventoNucleo = { ...destino, cantidad_fuentes: linajesDestino.size, ultima_actualizacion: en };
  const origenActualizado: EventoNucleo = {
    ...origen,
    estado: 'desmentido',
    veredicto_humano: 'incorrecto',
    situacion: 'REVOCADO',
    pendiente_validacion: false,
    notas_revision: `combinado en #${idDestino}`,
    ultima_actualizacion: en,
  };

  const eventos = inst.eventos.map((e) => (e.id === idDestino ? destinoActualizado : e.id === idOrigen ? origenActualizado : e));

  let revisiones = agregarRevisionCambio({ ...inst, eventos }, destinoActualizado, en, ['cantidad_fuentes']);
  revisiones = agregarRevisionCambio({ ...inst, eventos, revisiones }, origenActualizado, en, ['estado']);

  return { ...inst, eventos, observaciones, revisiones };
}

function contentTypeDeEvidencia(carga: CargaManual): string {
  const primera = carga.evidencia[0];
  if (!primera) return 'text/plain';
  switch (primera.tipo) {
    case 'pdf':
      return 'application/pdf';
    case 'imagen':
      return 'image/*';
    case 'url':
      return 'text/uri-list';
    case 'video':
      return 'video/*';
    default:
      return 'text/plain';
  }
}

function geomDeUbicacion(carga: CargaManual): { geom: GeometriaGeoJSON | null; ruta: string | null; km_desde: number | null; km_hasta: number | null; localidad: string | null; provincia: string | null } {
  const u = carga.ubicacion;
  switch (u.modo) {
    case 'pin':
    case 'punto':
      return { geom: { type: 'Point', coordinates: u.coordenadas }, ruta: null, km_desde: null, km_hasta: null, localidad: null, provincia: null };
    case 'linea':
      return { geom: { type: 'LineString', coordinates: u.coordenadas }, ruta: null, km_desde: null, km_hasta: null, localidad: null, provincia: null };
    case 'poligono': {
      const anillo = u.anillo;
      const cerrado = anillo.length > 0 && anillo[0]![0] === anillo[anillo.length - 1]![0] && anillo[0]![1] === anillo[anillo.length - 1]![1] ? anillo : [...anillo, anillo[0]!];
      return { geom: { type: 'Polygon', coordinates: [cerrado] }, ruta: null, km_desde: null, km_hasta: null, localidad: null, provincia: null };
    }
    case 'ruta_km': {
      const provincia = provinciaAproximada(u.ruta, u.km_desde);
      if (u.km_hasta !== null && u.km_hasta !== u.km_desde) {
        const puntos = segmentoEntreKm(u.ruta, u.km_desde, u.km_hasta);
        return { geom: puntos ? { type: 'LineString', coordinates: puntos } : null, ruta: u.ruta, km_desde: u.km_desde, km_hasta: u.km_hasta, localidad: null, provincia };
      }
      const p = puntoEnKm(u.ruta, u.km_desde);
      return { geom: p ? { type: 'Point', coordinates: p } : null, ruta: u.ruta, km_desde: u.km_desde, km_hasta: null, localidad: null, provincia };
    }
    case 'localidad':
      return { geom: null, ruta: null, km_desde: null, km_hasta: null, localidad: u.localidad, provincia: u.provincia };
  }
}

function aplicarCarga(inst: Instantanea, carga: CargaManual, en: string): { instantanea: Instantanea; resultado: ResultadoCarga } {
  const fuenteManual = inst.fuentes.find((f) => f.clave === 'manual');
  if (!fuenteManual) throw new Error("no existe la fuente 'manual'");

  const { geom, ruta, km_desde, km_hasta, localidad, provincia } = geomDeUbicacion(carga);
  const sentido = carga.ubicacion.modo === 'ruta_km' ? carga.ubicacion.sentido : 'desconocido';

  const docId = siguienteId(inst.documentos);
  const urls = carga.evidencia.filter((e) => e.url !== null).map((e) => e.url as string);
  const documento: DocumentoCrudo = {
    id: docId,
    source_id: fuenteManual.id,
    ingestion_run_id: null,
    url: urls[0] ?? null,
    contenido_hash: hashFalso(`carga-${docId}-${en}`),
    contenido_texto: [carga.descripcion, ...urls].join(' | '),
    contenido_binario_path: null,
    capturado_en: en,
    content_type: contentTypeDeEvidencia(carga),
    metadatos: { cargado_por: carga.cargado_por, origen: carga.origen },
  };

  const taxonomia = TAXONOMIA_POR_TIPO[carga.tipo];
  const obsId = siguienteId(inst.observaciones);

  let evento: EventoNucleo | null = null;
  let eventos = inst.eventos;
  let revisiones = inst.revisiones;

  if (carga.clase !== 'observacion') {
    const situacion = carga.clase === 'evento_confirmado' ? 'ACTIVO' : carga.clase === 'prediccion' ? 'PRONOSTICADO' : 'SIN_CONFIRMAR';
    const revisadoPorHumano = carga.clase === 'evento_confirmado';
    const pendienteValidacion = carga.clase === 'reporte_sin_verificar';
    const confianza = carga.clase === 'reporte_sin_verificar' ? 0.3 : carga.clase === 'evento_confirmado' ? 0.9 : 0.6;
    const eventoId = siguienteId(inst.eventos);

    // la situación por clase la fija el backend; acá es stand-in
    evento = {
      id: eventoId,
      tipo: carga.tipo,
      ruta,
      jurisdiccion: ruta ? 'nacional' : null,
      km_desde,
      km_hasta,
      sentido,
      localidad,
      provincia,
      causa: carga.causa,
      resumen: carga.descripcion,
      severidad: carga.severidad,
      estado: 'activo',
      confianza,
      cantidad_fuentes: 1,
      corredores: [],
      geom,
      geom_derivada: carga.ubicacion.modo === 'ruta_km',
      primera_vez_visto: en,
      ultima_actualizacion: en,
      revisado_por_humano: revisadoPorHumano,
      veredicto_humano: revisadoPorHumano ? 'correcto' : null,
      notas_revision: null,
      revisado_en: revisadoPorHumano ? en : null,
      ocurrido_desde: carga.ocurrido_desde,
      ocurrido_hasta: carga.ocurrido_hasta,
      publicado_en: en,
      naturaleza_ventana: carga.clase === 'prediccion' ? 'anunciada' : 'observada',
      contradicciones: [],
      probabilidad_ocurrencia: null,
      clave_estable: null,
      restriccion_tonelaje_max_kg: null,
      restriccion_cadenas: null,
      restriccion_clase_vehiculo: null,
      situacion,
      urgencia: situacion === 'PRONOSTICADO' ? 'futura' : 'inmediata',
      certeza: situacion === 'ACTIVO' ? 'observada' : situacion === 'PRONOSTICADO' ? 'probable' : 'posible',
      categoria: carga.categoria,
      subcategoria: carga.subcategoria,
      fenomeno: taxonomia.fenomeno,
      pendiente_validacion: pendienteValidacion,
      caja: cajaDe(geom),
    };
    eventos = [...inst.eventos, evento];
    revisiones = agregarRevisionCambio({ ...inst, eventos, revisiones: inst.revisiones }, evento, en, []).map((r) =>
      r.event_id === evento!.id && r.conocido_desde === en ? { ...r, motivo: 'alta' as const } : r,
    );
  }

  const observacion: ObservacionNucleo = {
    id: obsId,
    raw_document_id: docId,
    source_id: fuenteManual.id,
    event_id: evento?.id ?? null,
    tipo: carga.tipo,
    ruta,
    jurisdiccion: ruta ? 'nacional' : null,
    km_desde,
    km_hasta,
    sentido,
    localidad,
    provincia,
    causa: carga.causa,
    descripcion_original: carga.descripcion,
    severidad: carga.severidad,
    extraido_por: 'regla',
    modelo_llm: null,
    confianza_extraccion: null,
    geom,
    id_externo: null,
    creado_en: en,
    ocurrido_desde: carga.ocurrido_desde,
    ocurrido_hasta: carga.ocurrido_hasta,
    publicado_en: en,
    naturaleza_ventana: carga.clase === 'prediccion' ? 'anunciada' : 'observada',
    probabilidad_ocurrencia: null,
    restriccion_tonelaje_max_kg: null,
    restriccion_cadenas: null,
    restriccion_clase_vehiculo: null,
    fuente_clave: 'manual',
    linaje_raiz: 'manual',
    categoria: carga.categoria,
    subcategoria: carga.subcategoria,
  };

  const instantanea: Instantanea = {
    ...inst,
    eventos,
    observaciones: [...inst.observaciones, observacion],
    documentos: [...inst.documentos, documento],
    revisiones,
  };

  return { instantanea, resultado: { observacion, evento, documento } };
}

/** Toda mutación pasa por acá: `salud` es agregación (haría el endpoint `/salud`), no un campo que se edite a mano. */
function conSaludRecalculada(inst: Instantanea): Instantanea {
  return { ...inst, salud: calcularSalud(inst) };
}

function reaplicarBitacora(inst: Instantanea): Instantanea {
  const mutaciones = bitacora.leer(inst.escenario);
  let actual = inst;
  for (const m of mutaciones) {
    switch (m.tipo) {
      case 'confirmar':
        actual = aplicarConfirmar(actual, m.eventoId, m.nota, m.en);
        break;
      case 'editar':
        actual = aplicarEditar(actual, m.eventoId, m.cambios, m.en);
        break;
      case 'descartar':
        actual = aplicarDescartar(actual, m.eventoId, m.veredicto, m.nota, m.en);
        break;
      case 'combinar':
        actual = aplicarCombinar(actual, m.idOrigen, m.idDestino, m.en);
        break;
      case 'carga':
        actual = aplicarCarga(actual, m.carga, m.en).instantanea;
        break;
    }
  }
  return actual;
}

// ---------------------------------------------------------------------------
// Repositorio
// ---------------------------------------------------------------------------

export const repositorio: Repositorio = {
  async cargarEscenario(nombre: NombreEscenario): Promise<void> {
    // ÚNICA lectura de reloj de todo `web/data`, snapeada a la hora en punto.
    const ahora = new Date();
    ahora.setMinutes(0, 0, 0);

    const datos = crearEscenario(nombre, ahora);
    const sinReaplicar: Instantanea = { ...datos, cargando: false, version: 0 };
    const instantanea = conSaludRecalculada(reaplicarBitacora(sinReaplicar));

    almacen.mutar(() => instantanea);
    await Promise.resolve();
  },

  async listarEventos(filtros?: FiltrosEventos): Promise<EventoNucleo[]> {
    await Promise.resolve();
    return filtrarYOrdenar(almacen.leer(), filtros);
  },

  async obtenerEvento(id: number): Promise<DetalleEvento | null> {
    await Promise.resolve();
    return armarDetalleEvento(almacen.leer(), id);
  },

  async listarObservaciones(f?: { eventId?: number; sourceId?: number; desde?: string }): Promise<ObservacionNucleo[]> {
    await Promise.resolve();
    const inst = almacen.leer();
    return inst.observaciones.filter((o) => {
      if (f?.eventId !== undefined && o.event_id !== f.eventId) return false;
      if (f?.sourceId !== undefined && o.source_id !== f.sourceId) return false;
      if (f?.desde !== undefined && o.creado_en < f.desde) return false;
      return true;
    });
  },

  async listarAmenazas(f?: { ventana?: VentanaHoras; estados?: EstadoAmenaza[] }): Promise<AmenazaNucleo[]> {
    await Promise.resolve();
    const inst = almacen.leer();
    return inst.amenazas.filter((a) => {
      if (f?.ventana !== undefined && a.ventana_horas !== f.ventana) return false;
      if (f?.estados && f.estados.length > 0 && !f.estados.includes(a.estado)) return false;
      return true;
    });
  },

  async listarFuentes(): Promise<FuenteNucleo[]> {
    await Promise.resolve();
    return almacen.leer().fuentes;
  },

  async obtenerFuente(id: number): Promise<DetalleFuente | null> {
    await Promise.resolve();
    return armarDetalleFuente(almacen.leer(), id);
  },

  async listarDocumentosCrudos(f?: { sourceId?: number; limite?: number }): Promise<DocumentoCrudo[]> {
    await Promise.resolve();
    const inst = almacen.leer();
    let resultado = inst.documentos;
    if (f?.sourceId !== undefined) resultado = resultado.filter((d) => d.source_id === f.sourceId);
    resultado = [...resultado].sort((a, b) => b.capturado_en.localeCompare(a.capturado_en));
    if (f?.limite !== undefined) resultado = resultado.slice(0, f.limite);
    return resultado;
  },

  async obtenerDocumentoCrudo(id: number): Promise<DetalleDocumento | null> {
    await Promise.resolve();
    return armarDetalleDocumento(almacen.leer(), id);
  },

  async saludSistema(): Promise<SaludSistema> {
    await Promise.resolve();
    return almacen.leer().salud;
  },

  validacion: {
    async confirmar(id: number, nota?: string): Promise<EventoNucleo> {
      const inst = almacen.leer();
      const en = inst.ahora;
      const siguiente = aplicarConfirmar(inst, id, nota ?? null, en);
      almacen.mutar(() => conSaludRecalculada(siguiente));
      bitacora.registrar(inst.escenario, { tipo: 'confirmar', eventoId: id, nota: nota ?? null, en });
      await Promise.resolve();
      return siguiente.eventos.find((e) => e.id === id)!;
    },

    async editar(id: number, cambios: CambiosEdicion): Promise<EventoNucleo> {
      const inst = almacen.leer();
      const en = inst.ahora;
      const siguiente = aplicarEditar(inst, id, cambios, en);
      almacen.mutar(() => conSaludRecalculada(siguiente));
      bitacora.registrar(inst.escenario, { tipo: 'editar', eventoId: id, cambios, en });
      await Promise.resolve();
      return siguiente.eventos.find((e) => e.id === id)!;
    },

    async descartar(id: number, veredicto: 'incorrecto' | 'no_es_vial', nota?: string): Promise<EventoNucleo> {
      const inst = almacen.leer();
      const en = inst.ahora;
      const siguiente = aplicarDescartar(inst, id, veredicto, nota ?? null, en);
      almacen.mutar(() => conSaludRecalculada(siguiente));
      bitacora.registrar(inst.escenario, { tipo: 'descartar', eventoId: id, veredicto, nota: nota ?? null, en });
      await Promise.resolve();
      return siguiente.eventos.find((e) => e.id === id)!;
    },

    async combinar(idOrigen: number, idDestino: number): Promise<EventoNucleo> {
      const inst = almacen.leer();
      const en = inst.ahora;
      const siguiente = aplicarCombinar(inst, idOrigen, idDestino, en);
      almacen.mutar(() => conSaludRecalculada(siguiente));
      bitacora.registrar(inst.escenario, { tipo: 'combinar', idOrigen, idDestino, en });
      await Promise.resolve();
      return siguiente.eventos.find((e) => e.id === idDestino)!;
    },
  },

  async crearCargaManual(carga: CargaManual): Promise<ResultadoCarga> {
    const inst = almacen.leer();
    const en = inst.ahora;
    const { instantanea, resultado } = aplicarCarga(inst, carga, en);
    almacen.mutar(() => conSaludRecalculada(instantanea));
    bitacora.registrar(inst.escenario, { tipo: 'carga', carga, en });
    await Promise.resolve();
    return resultado;
  },

  suscribir(cb: () => void): () => void {
    return almacen.suscribir(cb);
  },

  instantanea(): Instantanea {
    return almacen.leer();
  },
};
