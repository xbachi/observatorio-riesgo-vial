/**
 * Extensiones que la DB NO tiene (cada una marcada con `@requerimiento-backend`) + tipos de UI.
 * No espeja tablas: para eso está `./tipos.ts`.
 */
import type {
  Amenaza,
  AmenazaEvidencia,
  Caja,
  ClaseFallo,
  CorridaIngesta,
  DocumentoCrudo,
  Evento,
  EventoRevision,
  Fuente,
  GeometriaGeoJSON,
  Observacion,
  Posicion,
  SaludFuente,
  Sentido,
  Severidad,
  TipoEvento,
  VerificacionDeHecho,
} from './tipos';
import { TIPOS_FUENTE } from './tipos';

// ---------------------------------------------------------------------------
// Enums de front (sin columna equivalente en la DB)
// ---------------------------------------------------------------------------

/** @requerimiento-backend Situación de presentación (hoy: combinar estado+naturaleza_ventana+contradicciones+confianza es regla de negocio; el front NO la deriva). */
export const SITUACIONES = ['ACTIVO', 'PRONOSTICADO', 'SIN_CONFIRMAR', 'EN_CONFLICTO', 'VENCIDO', 'REVOCADO'] as const;
export type Situacion = (typeof SITUACIONES)[number];

/** @requerimiento-backend Urgencia CAP. */
export const URGENCIAS = ['inmediata', 'esperada', 'futura', 'pasada', 'desconocida'] as const;
export type Urgencia = (typeof URGENCIAS)[number];

/** @requerimiento-backend Certeza CAP. */
export const CERTEZAS = ['observada', 'probable', 'posible', 'improbable', 'desconocida'] as const;
export type Certeza = (typeof CERTEZAS)[number];

/** @requerimiento-backend */
export const CATEGORIAS_AMENAZA = ['meteorologia', 'hidrologia', 'incendios', 'transporte', 'infraestructura', 'seguridad', 'geologia', 'ambiental', 'sin_clasificar'] as const;
export type CategoriaAmenaza = (typeof CATEGORIAS_AMENAZA)[number];

/** @requerimiento-backend */
export const SUBCATEGORIAS = ['lluvia', 'viento', 'nieve_hielo', 'visibilidad', 'tormenta', 'crecida', 'agua_sobre_calzada', 'incendio', 'humo', 'corte', 'obra', 'accidente', 'frontera', 'puerto', 'restriccion', 'puente', 'servicio', 'manifestacion', 'conflicto', 'sismo', 'volcan', 'remocion_masa', 'cenizas', 'contaminacion', 'sin_clasificar'] as const;
export type Subcategoria = (typeof SUBCATEGORIAS)[number];

/** Existe en el backend (reglas_probabilidad.yaml → fenomeno_por_tipo_evento), no como columna. */
export const FENOMENOS = ['lluvia', 'viento', 'nieve', 'visibilidad', 'crecida', 'fuego', 'bloqueo', 'conflicto'] as const;
export type Fenomeno = (typeof FENOMENOS)[number];

/** @requerimiento-backend Estado de salud de fuente (hoy se infiere de cobertura_fuentes + pausada_hasta + activa). `ok_sin_dato_nuevo` = corrió OK pero hace mucho que no entra un dato nuevo: NO es sana. */
export const ESTADOS_SALUD = ['sana', 'ok_sin_dato_nuevo', 'atrasada', 'caida', 'sin_cerrar', 'pausada', 'apagada'] as const;
export type EstadoSalud = (typeof ESTADOS_SALUD)[number];

/** @requerimiento-backend El enum tipo_fuente sólo tiene api|scraper|rss|pdf. */
export const METODOS_INGESTA = [...TIPOS_FUENTE, 'manual', 'sensor', 'social'] as const;
export type MetodoIngesta = (typeof METODOS_INGESTA)[number];

// ---------------------------------------------------------------------------
// Mapa categoría → subcategorías
// ---------------------------------------------------------------------------

export const SUBCATEGORIAS_POR_CATEGORIA: Record<CategoriaAmenaza, readonly Subcategoria[]> = {
  transporte: ['corte', 'obra', 'accidente', 'frontera', 'puerto', 'restriccion'],
  meteorologia: ['lluvia', 'viento', 'nieve_hielo', 'visibilidad', 'tormenta'],
  hidrologia: ['crecida', 'agua_sobre_calzada'],
  incendios: ['incendio', 'humo'],
  infraestructura: ['puente', 'servicio'],
  seguridad: ['manifestacion', 'conflicto'],
  geologia: ['sismo', 'volcan', 'remocion_masa'],
  ambiental: ['cenizas', 'contaminacion'],
  sin_clasificar: ['sin_clasificar'],
};

// ---------------------------------------------------------------------------
// Interfaces de dominio (front)
// ---------------------------------------------------------------------------

export interface EventoNucleo extends Evento {
  /** Ubicación de contexto que no se incorpora al editar el parte. */
  referencia_en_red?: { geom: GeometriaGeoJSON; caja: Caja; tramos: number } | null;
  control_area?: string | null;
  zona_smn?: { id: number; nombre: string } | null;
  /** Vigencia operativa de la ficha y las respuestas de escritura. */
  vigente?: boolean;
  motivo_revision?: string | null;
  version_revision?: string;
  documento_revision?: number | null;
  intervenciones?: { id: number; actor: string; accion: string; nota: string | null; registrada_en: string }[];
  /** @requerimiento-backend */
  situacion: Situacion;
  /** @requerimiento-backend */
  urgencia: Urgencia;
  /** @requerimiento-backend */
  certeza: Certeza;
  /** @requerimiento-backend */
  categoria: CategoriaAmenaza;
  /** @requerimiento-backend */
  subcategoria: Subcategoria;
  /** @requerimiento-backend */
  fenomeno: Fenomeno | null;
  /** @requerimiento-backend */
  pendiente_validacion: boolean;
  /** @requerimiento-backend bbox de geom, presentación */
  caja: Caja | null;
}

export interface ObservacionNucleo extends Observacion {
  /** @requerimiento-backend JOIN sources.clave */
  fuente_clave: string;
  /** @requerimiento-backend JOIN sources.linaje_raiz */
  linaje_raiz: string;
  /** @requerimiento-backend */
  categoria: CategoriaAmenaza;
  /** @requerimiento-backend */
  subcategoria: Subcategoria;
}

/** @requerimiento-backend */
export interface PrecisionHistorica {
  correctas: number;
  incorrectas: number;
  no_es_vial: number;
  desde: string;
}

/**
 * Cuota del PROVEEDOR, no de la fuente: `clima` e `inundacion` comparten el
 * contador `open_meteo` porque el tope lo pone Open-Meteo. `null` = esta fuente
 * no tiene contador este mes, que NO es lo mismo que "no tiene tope".
 */
export interface CuotaApi {
  clave: string;
  periodo: string;
  llamadas: number;
  /** `null` = contador sin tope declarado (se cuenta, no se corta) */
  tope: number | null;
  /** otras fuentes que gastan del mismo contador; `null` si no lo comparte */
  comparte_con: string[] | null;
}

export interface FuenteNucleo extends Fuente, Omit<SaludFuente, 'source_id'> {
  /** @requerimiento-backend */
  cuota: CuotaApi | null;
  /** @requerimiento-backend */
  estado_salud: EstadoSalud;
  estado_datos?: 'sin_corridas' | 'sin_finalizar' | 'error' | 'incompleta' | 'sin_detalle' |
    'atrasada' | 'sin_novedades' | 'al_dia';
  documentos_recibidos?: number | null;
  lotes_esperados?: number | null;
  registros_utiles?: number | null;
  detalle_cobertura?: {
    serie: boolean;
    lotes_recibidos: number | null;
    documentos_incompletos: number;
    mediciones_repetidas: number;
    horas_celda_incompletas: number;
    fallos_pendientes: number;
    clase_fallo?: ClaseFallo | null;
    interrumpida?: boolean;
    pausa_hasta?: string | null;
    descarga?: {
      indices_esperados: number | null;
      indices_leidos: number;
      previstos: number | null;
      ya_vistos: number;
      duplicados: number;
      fallidos: number;
      sin_datos: number;
      pendientes: number | null;
      ilegibles: number;
      cuota_agotada: boolean;
    } | null;
  } | null;
  /** @requerimiento-backend */
  metodo_ingesta: MetodoIngesta;
  /** @requerimiento-backend */
  ultimo_dato_nuevo_en: string | null;
  /** @requerimiento-backend */
  ultimo_documento_id: number | null;
  /** @requerimiento-backend */
  observaciones_hoy: number;
  /** @requerimiento-backend */
  ultima_clase_fallo: ClaseFallo | null;
  /** @requerimiento-backend */
  errores_parser_24h: number;
  /** @requerimiento-backend */
  precision_historica: PrecisionHistorica | null;
}

export interface AmenazaNucleo extends Amenaza {
  evaluado_en?: string | null;
  vigente_hasta?: string | null;
  horizonte_hasta?: string;
  km_oficial?: boolean | null;
  vigencia?: string;
  origen?: "parte_oficial" | "estimacion";
  /** @requerimiento-backend LineString del tramo (JOIN red_vial) */
  geom: GeometriaGeoJSON | null;
  /** @requerimiento-backend */
  fenomeno: Fenomeno | null;
  /** @requerimiento-backend */
  categoria: CategoriaAmenaza;
  /** @requerimiento-backend JOIN red_vial.ruta */
  ruta: string | null;
  /** @requerimiento-backend JOIN red_vial.km_desde */
  km_desde: number | null;
  /** @requerimiento-backend JOIN red_vial.km_hasta */
  km_hasta: number | null;
  /** @requerimiento-backend JOIN red_vial.provincia */
  provincia: string | null;
  /** @requerimiento-backend */
  evidencia: AmenazaEvidencia[];
}

export type ClaseHito = 'primera_observacion' | 'segunda_fuente' | 'creacion' | 'confirmacion' | 'cambio_severidad' | 'cambio_estado' | 'extension_geografica' | 'revision';

/** @requerimiento-backend Hitos precomputados del timeline (o derivables de event_revisiones + observations por el backend). */
export interface HitoEvento {
  id: string;
  en: string;
  clase: ClaseHito;
  titulo: string;
  detalle: string | null;
  fuente_clave: string | null;
  antes: string | null;
  despues: string | null;
}

export interface PaginaDeCalculos {
  pagina: number;
  tamano: number;
  total: number;
  vigentes: number;
  version: string;
  rutas: string[];
}

export interface DetalleEvento {
  calculos?: PaginaDeCalculos;
  evento: EventoNucleo;
  observaciones: ObservacionNucleo[];
  documentos: DocumentoCrudo[];
  revisiones: EventoRevision[];
  amenazas: AmenazaNucleo[];
  hitos: HitoEvento[];
  fuentes: FuenteNucleo[];
  /** Firmas humanas sobre este hecho. Vacío = sin verificación, y se dice. */
  verificaciones: VerificacionDeHecho[];
}

export interface SaludSistema {
  calculado_en: string;
  eventos_activos: number;
  fuentes_online: number;
  fuentes_con_error: number;
  fuentes_total: number;
  observaciones_24h: number;
  pendientes_revision: number;
  fuentes_con_problema: FuenteNucleo[];
}

export interface FiltrosEventos {
  situaciones?: Situacion[];
  severidades?: Severidad[];
  categorias?: CategoriaAmenaza[];
  subcategorias?: Subcategoria[];
  soloPendientes?: boolean;
  texto?: string;
  idsVisibles?: ReadonlySet<number> | null;
}

export const CAPAS_CONCEPTUALES = ['eventos', 'observaciones', 'predicciones', 'crudos'] as const;
export type CapaConceptual = (typeof CAPAS_CONCEPTUALES)[number];

export interface CapasVisibles {
  conceptuales: Record<CapaConceptual, boolean>;
  subcategorias: ReadonlySet<Subcategoria>;
}

export const NOMBRES_ESCENARIO = ['base', 'quinientos', 'vacio', 'apagon', 'sano'] as const;
export type NombreEscenario = (typeof NOMBRES_ESCENARIO)[number];

export const TOPE_EVENTOS = 1500;

export interface Instantanea {
  errorCarga?: string;
  escenario: NombreEscenario;
  cargando: boolean;
  version: number;
  ahora: string;
  eventos: EventoNucleo[];
  observaciones: ObservacionNucleo[];
  documentos: DocumentoCrudo[];
  revisiones: EventoRevision[];
  amenazas: AmenazaNucleo[];
  fuentes: FuenteNucleo[];
  corridas: CorridaIngesta[];
  salud: SaludSistema;
}

export const CLASES_CARGA = ['observacion', 'evento_confirmado', 'prediccion', 'reporte_sin_verificar'] as const;
export type ClaseCarga = (typeof CLASES_CARGA)[number];

export type UbicacionCarga =
  | { modo: 'pin' | 'punto'; coordenadas: Posicion }
  | { modo: 'linea'; coordenadas: Posicion[] }
  | { modo: 'poligono'; anillo: Posicion[] }
  | { modo: 'ruta_km'; ruta: string; km_desde: number; km_hasta: number | null; sentido: Sentido }
  | { modo: 'localidad'; localidad: string; provincia: string };

export type TipoEvidenciaAdjunta = 'pdf' | 'imagen' | 'url' | 'video' | 'texto';

export interface EvidenciaAdjunta {
  tipo: TipoEvidenciaAdjunta;
  nombre: string;
  url: string | null;
  texto: string | null;
  tamano_bytes: number | null;
}

export type TipoOrigenCarga = 'organismo' | 'medio' | 'operador_interno' | 'conductor' | 'sensor';

export interface CargaManual {
  clase: ClaseCarga;
  tipo: TipoEvento;
  categoria: CategoriaAmenaza;
  subcategoria: Subcategoria;
  ubicacion: UbicacionCarga;
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  severidad: Severidad | null;
  descripcion: string;
  causa: string | null;
  evidencia: EvidenciaAdjunta[];
  origen: { tipo: TipoOrigenCarga; nombre: string; url: string | null };
  cargado_por: string;
}

export interface ResultadoCarga {
  observacion: ObservacionNucleo;
  evento: EventoNucleo | null;
  documento: DocumentoCrudo;
}

export interface FirmaEdicion {
  actor: string;
  version: string;
  versionDestino?: string;
}

export type CambiosEdicion = Partial<Pick<Evento, 'tipo' | 'severidad' | 'ruta' | 'km_desde' | 'km_hasta' | 'localidad' | 'provincia' | 'resumen' | 'ocurrido_desde' | 'ocurrido_hasta' | 'sentido'>>;

/**
 * Un incidente de drift: TODOS los documentos que rompieron el parser con la
 * MISMA forma de payload, colapsados en una fila (vista `incidentes_drift`,
 * migración 084). Un cambio de forma que revienta 96 corridas por día es UN
 * problema, no 96, y verlo 96 veces es la forma más rápida de dejar de mirarlo.
 */
export interface IncidenteDrift {
  fingerprint_forma: string;
  version_parser: string;
  documentos: number;
  intentos: number;
  desde: string;
  hasta: string;
}

export interface DetalleFuente {
  /** incidentes de drift SIN resolver de esta fuente */
  fallos_parseo: IncidenteDrift[];
  fuente: FuenteNucleo;
  corridas: CorridaIngesta[];
  ultimo_documento: DocumentoCrudo | null;
  observaciones_hoy: ObservacionNucleo[];
  repetidoras: FuenteNucleo[];
  originadora: FuenteNucleo | null;
}

export interface DetalleDocumento {
  documento: DocumentoCrudo;
  fuente: FuenteNucleo;
  observaciones: ObservacionNucleo[];
  eventos: EventoNucleo[];
}
