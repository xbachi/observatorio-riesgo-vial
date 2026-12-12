import type { GeometriaGeoJSON as Geometry } from "./tipos";

export const HORIZONTES = [0, 6, 12, 24, 72, 168] as const;
export type Horizonte = (typeof HORIZONTES)[number];
export const NIVELES = ["critico", "alto", "atencion", "revisar", "informativo"] as const;
export type NivelCaso = (typeof NIVELES)[number];
export const CLASES = ["oficial", "parte", "estimacion", "revision"] as const;
export type ClaseCaso = (typeof CLASES)[number];
export const FENOMENOS = [
  "lluvia", "crecida", "viento", "nieve", "visibilidad", "fuego", "bloqueo",
  "conflicto", "sin_clasificar",
] as const;

export type Area = [oeste: number, sur: number, este: number, norte: number];

export interface FiltrosTerritoriales {
  ventana: Horizonte;
  provincia?: string;
  zona?: number;
  area?: Area;
  buscar?: string;
  clase?: ClaseCaso | "pendientes" | "partes";
  nivel?: NivelCaso;
  fenomeno?: (typeof FENOMENOS)[number];
  orden: "prioridad" | "reciente";
  pagina: number;
  caso?: string;
}

export const FILTROS_INICIALES: FiltrosTerritoriales = {
  ventana: 24, orden: "prioridad", pagina: 1,
};

export interface PuntoCaso {
  id: string;
  posicion: number;
  lon: number;
  lat: number;
  clase: ClaseCaso;
  nivel: NivelCaso;
  pendiente: boolean;
  fuente_cap?: number | null;
  motivo_pendiente?: string | null;
  naturaleza?: string | null;
  conflicto?: boolean;
  tipo?: string;
  zona_nombre?: string | null;
  provincia?: string | null;
  ruta?: string | null;
  localidad?: string | null;
}

export interface Caso extends Omit<PuntoCaso, "lat" | "lon"> {
  lon: number | null;
  lat: number | null;
  tipo: string;
  fenomeno: string;
  conflicto: boolean;
  revision: string | null;
  ruta: string | null;
  localidad: string | null;
  provincia: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  km_oficial: boolean | null;
  resumen: string | null;
  evento_id: number | null;
  amenaza_id: number | null;
  tramos: number[] | null;
  probabilidad: number | null;
  riesgo: number | null;
  degradada: boolean | null;
  evaluado_en: string | null;
  vigente_hasta: string | null;
  actualizado: string;
  publicado_en: string | null;
  recibido_en: string | null;
  area_aviso: Geometry | null;
  rutas_zona: string[] | null;
  zona_id: number | null;
  fuente_cap: number | null;
  entrega_parcial: boolean | null;
  control_area: string | null;
  motivo_pendiente: string | null;
  coincidentes: { evento: number; documento: number | null; publicado: string | null; recibido: string }[] | null;
  desde: string | null;
  hasta: string | null;
  naturaleza: string | null;
  por_tramo: boolean;
}

export interface VinculoTramo {
  tramo: number;
  amenaza: number;
  ruta: string;
  km_desde: number;
  km_hasta: number;
  km_oficial: boolean;
  clave: string;
}

export interface Situacion {
  vinculos: Record<number, VinculoTramo>;
  seguimiento: { abiertos: number; vencidos: number; visibles: string[] };
  simulacion: boolean;
  corte: string;
  ventana: Horizonte;
  pagina: number;
  paginas: number;
  antes_de_pagina: string | null;
  despues_de_pagina: string | null;
  tamano: number;
  total: number;
  coincidencias: number;
  sin_ubicacion: number;
  oficiales: number;
  estimaciones: number;
  pendientes: number;
  encontrado: boolean;
  casos: Caso[];
  puntos: PuntoCaso[];
  cobertura: {
    tramos: number;
    evaluados: number;
    con_senal: number;
    informativos: number;
    degradados: number;
    sin_geometria: number;
    clima_completo: number;
    evaluado_en: string | null;
    vigente_hasta: string | null;
    horas: number;
  };
}

export interface CatalogoTerritorial {
  provincias: { nombre: string; limites: Area | null }[];
  zonas: { id: number; nombre: string; region: string | null; limites: Area | null }[];
}

export const CAPAS = [
  "pna", "rios", "embalses", "estaciones", "pronostico", "focos", "fwi",
  "sismos", "volcanes", "pasos", "smn", "rutas",
] as const;
export type Capa = (typeof CAPAS)[number];

export interface AlertaDeZona {
  canal: string;
  parciales: boolean;
  partes: number;
  naturaleza: string;
  dia: string;
  titulo: string;
  nivel: string;
  evento: number;
  desde: string;
  hasta: string | null;
}

export interface DatoDeCapa {
  id: string;
  nombre: string;
  fuente: string;
  fecha: string | null;
  captura: string | null;
  valor: number | null;
  unidad: string | null;
  estado: string | null;
  tipo: "medicion" | "pronostico" | "catalogo" | "parte";
  detalle: Record<string, string | number | boolean | null>;
  avisos?: AlertaDeZona[];
  geom: Geometry | null;
}

export interface DatosDeCapa {
  capa: Capa;
  corte: string;
  total: number;
  sin_ubicacion: number;
  limite: number;
  datos: DatoDeCapa[];
  filtro_sin_cartografia: boolean;
}
