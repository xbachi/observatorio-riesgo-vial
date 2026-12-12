/**
 * Espejo de `fenomeno_por_tipo_evento` del backend (`ingest/config/reglas_probabilidad.yaml`);
 * es un stand-in del fixture. La API real trae categoría/subcategoría/fenómeno ya resueltos
 * por evento — el front NO reimplementa esta regla en producción, sólo la usa acá para
 * generar datos de prueba coherentes.
 */
import type { CategoriaAmenaza, Certeza, EstadoSalud, Fenomeno, Situacion, Subcategoria, Urgencia } from './tipos-front';
import type { Severidad, TipoEvento } from './tipos';

export const TAXONOMIA_POR_TIPO: Record<TipoEvento, { categoria: CategoriaAmenaza; subcategoria: Subcategoria; fenomeno: Fenomeno | null }> = {
  lluvia: { categoria: 'meteorologia', subcategoria: 'lluvia', fenomeno: 'lluvia' },
  tormenta: { categoria: 'meteorologia', subcategoria: 'tormenta', fenomeno: 'lluvia' },
  crecida: { categoria: 'hidrologia', subcategoria: 'crecida', fenomeno: 'crecida' },
  agua_sobre_calzada: { categoria: 'hidrologia', subcategoria: 'agua_sobre_calzada', fenomeno: 'lluvia' },
  nieve_hielo: { categoria: 'meteorologia', subcategoria: 'nieve_hielo', fenomeno: 'nieve' },
  viento_fuerte: { categoria: 'meteorologia', subcategoria: 'viento', fenomeno: 'viento' },
  visibilidad_reducida: { categoria: 'meteorologia', subcategoria: 'visibilidad', fenomeno: 'visibilidad' },
  corte_total: { categoria: 'transporte', subcategoria: 'corte', fenomeno: 'bloqueo' },
  corte_parcial: { categoria: 'transporte', subcategoria: 'corte', fenomeno: 'bloqueo' },
  restriccion_vehicular: { categoria: 'transporte', subcategoria: 'restriccion', fenomeno: 'bloqueo' },
  obra: { categoria: 'transporte', subcategoria: 'obra', fenomeno: 'bloqueo' },
  accidente: { categoria: 'transporte', subcategoria: 'accidente', fenomeno: 'bloqueo' },
  frontera_cerrada: { categoria: 'transporte', subcategoria: 'frontera', fenomeno: 'bloqueo' },
  frontera_demora: { categoria: 'transporte', subcategoria: 'frontera', fenomeno: 'bloqueo' },
  manifestacion_en_curso: { categoria: 'seguridad', subcategoria: 'manifestacion', fenomeno: 'conflicto' },
  conflicto_anunciado: { categoria: 'seguridad', subcategoria: 'conflicto', fenomeno: 'conflicto' },
  otro: { categoria: 'sin_clasificar', subcategoria: 'sin_clasificar', fenomeno: null },
};

export const ETIQUETA_CATEGORIA: Record<CategoriaAmenaza, string> = {
  meteorologia: 'Meteorología',
  hidrologia: 'Hidrología',
  incendios: 'Incendios',
  transporte: 'Transporte',
  infraestructura: 'Infraestructura',
  seguridad: 'Seguridad',
  geologia: 'Geología',
  ambiental: 'Ambiental',
  sin_clasificar: 'Sin clasificar',
};

export const ETIQUETA_SUBCATEGORIA: Record<Subcategoria, string> = {
  lluvia: 'Lluvia',
  viento: 'Viento',
  nieve_hielo: 'Nieve y hielo',
  visibilidad: 'Visibilidad',
  tormenta: 'Tormenta',
  crecida: 'Crecida',
  agua_sobre_calzada: 'Agua sobre calzada',
  incendio: 'Incendio',
  humo: 'Humo',
  corte: 'Corte',
  obra: 'Obra',
  accidente: 'Accidente',
  frontera: 'Frontera',
  puerto: 'Puerto',
  restriccion: 'Restricción',
  puente: 'Puente',
  servicio: 'Servicio',
  manifestacion: 'Manifestación',
  conflicto: 'Conflicto',
  sismo: 'Sismo',
  volcan: 'Volcán',
  remocion_masa: 'Remoción en masa',
  cenizas: 'Cenizas',
  contaminacion: 'Contaminación',
  sin_clasificar: 'Sin clasificar',
};

export const ETIQUETA_SITUACION: Record<Situacion, string> = {
  ACTIVO: 'Activo',
  PRONOSTICADO: 'Pronosticado',
  SIN_CONFIRMAR: 'Sin confirmar',
  EN_CONFLICTO: 'En conflicto',
  VENCIDO: 'Vencido',
  REVOCADO: 'Revocado',
};

export const ETIQUETA_SEVERIDAD: Record<Severidad, string> = {
  baja: 'Baja',
  media: 'Media',
  alta: 'Alta',
  critica: 'Crítica',
};

export const ETIQUETA_ESTADO_SALUD: Record<EstadoSalud, string> = {
  sana: 'Sana',
  ok_sin_dato_nuevo: 'OK sin dato nuevo',
  atrasada: 'Atrasada',
  caida: 'Caída',
  sin_cerrar: 'Corrida sin cerrar',
  pausada: 'Pausada',
  apagada: 'Apagada',
};

export const ETIQUETA_URGENCIA: Record<Urgencia, string> = {
  inmediata: 'Inmediata',
  esperada: 'Esperada',
  futura: 'Futura',
  pasada: 'Pasada',
  desconocida: 'Desconocida',
};

export const ETIQUETA_CERTEZA: Record<Certeza, string> = {
  observada: 'Observada',
  probable: 'Probable',
  posible: 'Posible',
  improbable: 'Improbable',
  desconocida: 'Desconocida',
};

export const ETIQUETA_FENOMENO: Record<Fenomeno, string> = {
  lluvia: 'Lluvia',
  viento: 'Viento',
  nieve: 'Nieve',
  visibilidad: 'Visibilidad',
  crecida: 'Crecida',
  fuego: 'Fuego',
  bloqueo: 'Bloqueo',
  conflicto: 'Conflicto',
};
