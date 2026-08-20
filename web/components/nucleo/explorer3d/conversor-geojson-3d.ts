/**
 * Adaptadores GeoJSON -> Cesium.
 *
 * `GeoJsonDataSource.load()` deja cada rasgo como una `Entity` con el estilo
 * por defecto de Cesium (un pin celeste). Estas funciones lo reemplazan por el
 * símbolo que corresponde a cada capa, leyendo las mismas `properties` que
 * devuelven los endpoints.
 *
 * Los cortes son los del plan; la advertencia sobre qué significan está en
 * `tokens-3d.ts`.
 */
import {
  Color,
  ColorMaterialProperty,
  ConstantProperty,
  NearFarScalar,
  PointGraphics,
  type DataSource,
  type Entity,
} from 'cesium';

import {
  COLORES_ARCHIVO,
  COLOR_CAUDAL,
  COLOR_NIVEL_RIO,
  COLOR_SERVICIO,
  COLOR_SIN_DATO,
  TAMANO_PUNTO,
  type CategoriaServicio,
  type NivelCaudal,
  type NivelRio,
} from './tokens-3d';

/** Un nivel que la estación no informa NO es "normal": se pinta como sin dato. */
export function clasificarNivel(nivel_cm: number | null | undefined): NivelRio | null {
  if (nivel_cm === null || nivel_cm === undefined || !Number.isFinite(nivel_cm)) return null;
  if (nivel_cm < 300) return 'normal';
  if (nivel_cm < 500) return 'atencion';
  if (nivel_cm < 700) return 'alerta';
  return 'evacuacion';
}

export function clasificarCaudal(caudal_m3s: number | null | undefined): NivelCaudal | null {
  if (caudal_m3s === null || caudal_m3s === undefined || !Number.isFinite(caudal_m3s)) return null;
  if (caudal_m3s < 500) return 'bajo';
  if (caudal_m3s < 2000) return 'normal';
  if (caudal_m3s < 5000) return 'alto';
  return 'critico';
}

export function colorPorNivel(nivel_cm: number | null | undefined): Color {
  const clase = clasificarNivel(nivel_cm);
  return Color.fromCssColorString(clase ? COLOR_NIVEL_RIO[clase] : COLOR_SIN_DATO);
}

export function colorPorCaudal(caudal_m3s: number | null | undefined): Color {
  const clase = clasificarCaudal(caudal_m3s);
  return Color.fromCssColorString(clase ? COLOR_CAUDAL[clase] : COLOR_SIN_DATO);
}

export function colorPorServicio(categoria: string | null | undefined): Color {
  const color = COLOR_SERVICIO[categoria as CategoriaServicio];
  return Color.fromCssColorString(color ?? COLOR_SIN_DATO);
}

/** Color estable por archivo importado, para distinguir dos KML a la vez. */
export function colorDeArchivo(indice: number): Color {
  return Color.fromCssColorString(COLORES_ARCHIVO[indice % COLORES_ARCHIVO.length]);
}

/** Lee una propiedad del rasgo tal como la dejó `GeoJsonDataSource`. */
export function propiedad(entidad: Entity, nombre: string): unknown {
  const bolsa = entidad.properties;
  if (!bolsa) return undefined;
  const valor = bolsa[nombre as keyof typeof bolsa];
  if (valor && typeof valor === 'object' && 'getValue' in valor) {
    return (valor as { getValue: () => unknown }).getValue();
  }
  return valor;
}

/** Todas las propiedades del rasgo, para el popup. */
export function propiedades(entidad: Entity): Record<string, unknown> {
  const bolsa = entidad.properties;
  if (!bolsa) return {};
  const salida: Record<string, unknown> = {};
  for (const nombre of bolsa.propertyNames) {
    salida[nombre] = propiedad(entidad, nombre);
  }
  return salida;
}

type OpcionesSimbolo = {
  color: (entidad: Entity) => Color;
  tamano: number;
};

/**
 * Reemplaza el símbolo por defecto de Cesium en cada entidad de un DataSource.
 *
 * Los `billboard` y `label` que arma `GeoJsonDataSource` a partir de los
 * estilos del KML se apagan a propósito: un punto vectorial se lee mejor a
 * escala nacional que 4.893 íconos superpuestos, y además el estilo del KML
 * del CIPET no distingue las tres categorías.
 */
export function aplicarSimboloPunto(fuente: DataSource, opciones: OpcionesSimbolo): void {
  for (const entidad of fuente.entities.values) {
    entidad.billboard = undefined;
    entidad.label = undefined;
    if (!entidad.position) continue;

    const color = opciones.color(entidad);
    entidad.point = new PointGraphics({
      color,
      pixelSize: opciones.tamano,
      outlineColor: Color.BLACK.withAlpha(0.6),
      outlineWidth: 1,
      // Sin esto los puntos se ven del mismo tamaño desde 200 m y desde la
      // órbita, y a escala nacional 4.893 servicios tapan el país entero.
      scaleByDistance: new NearFarScalar(1.0e4, 1.4, 3.0e6, 0.45),
      // El terreno es liso (sin token de Ion), pero igual conviene que el punto
      // no se hunda cuando la cámara se inclina cerca del horizonte.
      disableDepthTestDistance: Number.POSITIVE_INFINITY,
    });
  }
}

/** Estilo de línea/polígono para los archivos importados. */
export function aplicarSimboloArchivo(fuente: DataSource, color: Color): void {
  for (const entidad of fuente.entities.values) {
    if (entidad.polygon) {
      entidad.polygon.material = new ColorMaterialProperty(color.withAlpha(0.35));
      entidad.polygon.outlineColor = new ConstantProperty(color);
    }
    if (entidad.polyline) {
      entidad.polyline.material = new ColorMaterialProperty(color);
      entidad.polyline.width = new ConstantProperty(3);
    }
  }
}

/** `TAMANO_PUNTO` re-exportado para que las capas no importen dos módulos. */
export { TAMANO_PUNTO };
