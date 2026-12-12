/**
 * Tipos que espejan 1:1 las tablas y los enums Postgres definidos en `db/migrations`.
 * Nombre exacto de cada columna, `T | null` explícito donde la DB permite NULL, nunca defaults.
 * No se agregan campos derivados acá: eso vive en `./tipos-front.ts`.
 */

// ---------------------------------------------------------------------------
// Enums Postgres
// ---------------------------------------------------------------------------

export const TIPOS_EVENTO = ['corte_total', 'corte_parcial', 'restriccion_vehicular', 'obra', 'agua_sobre_calzada', 'nieve_hielo', 'viento_fuerte', 'visibilidad_reducida', 'accidente', 'frontera_cerrada', 'frontera_demora', 'conflicto_anunciado', 'manifestacion_en_curso', 'otro', 'lluvia', 'tormenta', 'crecida'] as const;
export type TipoEvento = (typeof TIPOS_EVENTO)[number];

export const SEVERIDADES = ['baja', 'media', 'alta', 'critica'] as const;
export type Severidad = (typeof SEVERIDADES)[number];

export const ESTADOS_EVENTO = ['activo', 'vencido', 'desmentido', 'dudoso'] as const;
export type EstadoEvento = (typeof ESTADOS_EVENTO)[number];

export const NATURALEZAS_VENTANA = ['observada', 'anunciada', 'pronosticada', 'desconocida'] as const;
export type NaturalezaVentana = (typeof NATURALEZAS_VENTANA)[number];

export const SENTIDOS = ['ambos', 'ascendente', 'descendente', 'desconocido'] as const;
export type Sentido = (typeof SENTIDOS)[number];

export const TIPOS_FUENTE = ['api', 'scraper', 'rss', 'pdf'] as const;
export type TipoFuente = (typeof TIPOS_FUENTE)[number];

export const CATEGORIAS_CONFIANZA = ['oficial', 'tomtom', 'medio', 'gremial'] as const;
export type CategoriaConfianza = (typeof CATEGORIAS_CONFIANZA)[number];

export type ExtraidoPor = 'regla' | 'llm';
export type VeredictoHumano = 'correcto' | 'incorrecto' | 'no_es_vial';
export type EstadoRun = 'ok' | 'error' | 'parcial';

// MAYÚSCULAS a propósito (migración 030): la UI traduce.
export const ESTADOS_AMENAZA = ['INFO', 'WATCH', 'WARNING', 'CRITICAL'] as const;
export type EstadoAmenaza = (typeof ESTADOS_AMENAZA)[number];

export const CLASES_FALLO = ['AUTH', 'RATE_LIMIT', 'TIMEOUT', 'SCHEMA', 'NETWORK', 'CIRCUIT_OPEN', 'PROVIDER', 'UNKNOWN'] as const;
export type ClaseFallo = (typeof CLASES_FALLO)[number];

export type MotivoRevision = 'alta' | 'cambio' | 'reproceso' | 'latido' | 'backfill';

export const VENTANAS_HORAS = [6, 12, 24, 72, 168] as const;
export type VentanaHoras = (typeof VENTANAS_HORAS)[number];

export type Licencia = 'permitido' | 'prohibido' | 'requiere_autorizacion' | 'desconocido';
export type ClaseVehiculo = 'liviano' | 'pesado' | 'ambos';

// ---------------------------------------------------------------------------
// GeoJSON mínimo propio (no hay @types/geojson en el repo)
// ---------------------------------------------------------------------------

export type Posicion = [number, number]; // [lng, lat]
export type GeometriaGeoJSON =
  | { type: 'Point'; coordinates: Posicion }
  | { type: 'LineString'; coordinates: Posicion[] }
  | { type: 'MultiLineString'; coordinates: Posicion[][] }
  | { type: 'Polygon'; coordinates: Posicion[][] }
  | { type: 'MultiPolygon'; coordinates: Posicion[][][] };
export type Rasgo<P> = { type: 'Feature'; id: number | string; geometry: GeometriaGeoJSON | null; properties: P };
export type Coleccion<P> = { type: 'FeatureCollection'; features: Rasgo<P>[] };
export type Caja = [number, number, number, number]; // [oeste, sur, este, norte]

// ---------------------------------------------------------------------------
// Tablas
// ---------------------------------------------------------------------------

export interface Fuente {
  id: number;
  clave: string;
  nombre: string;
  tipo: TipoFuente;
  categoria_confianza: CategoriaConfianza;
  url_base: string | null;
  corredores: string[];
  frecuencia_minutos: number;
  activa: boolean;
  motivo_desactivacion: string | null;
  /** clave de la fuente ORIGINAL; === clave ⇒ originadora, distinto ⇒ repetidora de esa clave (migración 067) */
  linaje_raiz: string;
  licencia: string | null;
  requiere_atribucion: boolean;
  ventana_desde: string | null;
  ventana_hasta: string | null;
  pausada_hasta: string | null;
  pausada_motivo: string | null;
  reuso_comercial: Licencia;
  redistribucion: Licencia;
  creado_en: string;
}

/** vista cobertura_fuentes (migraciones 078/082): distingue "el proceso corrió" (ultima_corrida) de "entró un dato" (ultima_corrida_ok) */
export interface SaludFuente {
  source_id: number;
  ultima_corrida: string | null;
  atraso_min: number | null;
  atraso_ciclos: number | null;
  ultima_corrida_ok: string | null;
  atraso_ciclos_ok: number | null;
  corridas_24h: number;
  fallidas_24h: number;
  corridas_sin_cerrar: number;
  observaciones: number;
  pausada: boolean;
}

export interface CorridaIngesta {
  id: number;
  source_id: number;
  iniciada_en: string;
  terminada_en: string | null;
  /** null = corrida sin cerrar */
  estado: EstadoRun | null;
  items_encontrados: number | null;
  items_nuevos: number | null;
  items_repetidos: number | null;
  error_mensaje: string | null;
  duracion_ms: number | null;
  costo_llm_usd: number | null;
  clase_fallo: ClaseFallo | null;
  dry_run: boolean;
}

export interface DocumentoCrudo {
  id: number;
  source_id: number;
  ingestion_run_id: number | null;
  url: string | null;
  contenido_hash: string;
  contenido_texto: string | null;
  contenido_binario_path: string | null;
  capturado_en: string;
  content_type: string | null;
  metadatos: Record<string, unknown>;
}

export interface Observacion {
  id: number;
  raw_document_id: number | null;
  source_id: number;
  event_id: number | null;
  tipo: TipoEvento;
  ruta: string | null;
  jurisdiccion: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  sentido: Sentido;
  localidad: string | null;
  provincia: string | null;
  causa: string | null;
  descripcion_original: string;
  severidad: Severidad | null;
  extraido_por: ExtraidoPor;
  modelo_llm: string | null;
  confianza_extraccion: number | null;
  geom: GeometriaGeoJSON | null;
  id_externo: string | null;
  creado_en: string;
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  publicado_en: string | null;
  naturaleza_ventana: NaturalezaVentana;
  /** NULL ≠ 0: nadie la informa */
  probabilidad_ocurrencia: number | null;
  restriccion_tonelaje_max_kg: number | null;
  restriccion_cadenas: boolean | null;
  restriccion_clase_vehiculo: ClaseVehiculo | null;
}

export interface Contradiccion {
  motivo?: string;
  fuente: string;
  tipo: TipoEvento;
  categoria: CategoriaConfianza;
  fuente_contraria: string;
  tipo_contrario: TipoEvento;
  categoria_contraria: CategoriaConfianza;
  evento_contrario: number;
}

export interface Evento {
  id: number;
  tipo: TipoEvento;
  ruta: string | null;
  jurisdiccion: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  sentido: Sentido;
  localidad: string | null;
  provincia: string | null;
  causa: string | null;
  resumen: string | null;
  severidad: Severidad | null;
  estado: EstadoEvento;
  confianza: number;
  cantidad_fuentes: number;
  corredores: string[];
  geom: GeometriaGeoJSON | null;
  geom_derivada: boolean;
  primera_vez_visto: string;
  ultima_actualizacion: string;
  revisado_por_humano: boolean;
  veredicto_humano: VeredictoHumano | null;
  notas_revision: string | null;
  revisado_en: string | null;
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  publicado_en: string | null;
  naturaleza_ventana: NaturalezaVentana;
  /** [] = sin contradicción */
  contradicciones: Contradiccion[];
  probabilidad_ocurrencia: number | null;
  clave_estable: string | null;
  restriccion_tonelaje_max_kg: number | null;
  restriccion_cadenas: boolean | null;
  restriccion_clase_vehiculo: ClaseVehiculo | null;
}

export interface EventoRevision {
  id: number;
  event_id: number;
  conocido_desde: string;
  conocido_hasta: string | null;
  motivo: MotivoRevision;
  campos_cambiados: string[];
  ingestion_run_id: number | null;
  tipo: TipoEvento;
  severidad: Severidad | null;
  estado: EstadoEvento;
  naturaleza_ventana: NaturalezaVentana;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  confianza: number;
  probabilidad_ocurrencia: number | null;
  cantidad_fuentes: number;
  contradicho: boolean;
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  publicado_en: string | null;
  primera_vez_visto: string;
  ultima_actualizacion: string;
}

export interface Amenaza {
  id: number;
  tramo_id: number;
  ventana_horas: VentanaHoras;
  calculado_en: string;
  desde: string;
  hasta: string;
  probabilidad: number;
  estado: EstadoAmenaza;
  forzada_por_cierre: boolean;
  senales: Record<string, { aporte: number; [k: string]: unknown }>;
  version_reglas: string;
  exposicion: number | null;
  vulnerabilidad: number | null;
  riesgo: number | null;
  composicion: string | null;
  /** NULL = no evaluado, no "sana" */
  cobertura_degradada: boolean | null;
}

export interface AmenazaEvidencia {
  id: number;
  amenaza_id: number;
  senal: string;
  event_id: number | null;
  observation_id: number | null;
  aporte: number | null;
  calibracion: string | null;
  fenomeno: string | null;
  rol: string | null;
}

/**
 * Una firma humana sobre lo que pasó: `impactos.verificado_por/verificado_en`
 * (migración 043).
 *
 * NO es un `event` (nadie de afuera lo reportó) ni una `amenaza` (no la
 * calculamos): es el registro de que alguien MIRÓ y dijo qué consecuencia tuvo.
 * Se muestra al lado del hecho porque una consecuencia firmada y una que salió
 * del pipeline no son la misma afirmación.
 */
export interface VerificacionHumana {
  id: number;
  tramo_id: number;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  fenomeno: string;
  consecuencia: string;
  origen: string;
  verificado_por: string;
  verificado_en: string;
  nota: string | null;
}

/**
 * La misma firma, vista DESDE EL HECHO y no desde el tramo.
 *
 * `firmarConsecuenciaEnDb` escribe todas las filas de `impactos` del hecho en
 * un solo UPDATE —el veredicto es sobre el hecho, no sobre cada fenómeno—, así
 * que un evento de 27 tramos × 5 fenómenos deja 135 filas con el MISMO firmante,
 * el MISMO instante y la MISMA consecuencia. Listarlas una por una no es más
 * información: es la misma afirmación repetida 135 veces, y entierra el dato
 * (quién firmó y qué dijo) bajo el scroll.
 *
 * Por eso el evento agrega y el tramo no: en la pantalla de una amenaza la
 * pregunta es por ESE tramo y las filas son pocas.
 */
export interface VerificacionDeHecho {
  verificado_por: string;
  verificado_en: string;
  consecuencia: string;
  origen: string;
  tramos: number;
  fenomenos: string[];
  rutas: string[];
  nota: string | null;
}
