/**
 * Fuente única de las FORMAS del sistema: la lista (badges en el DOM) y los
 * sprites de MapLibre dibujan exactamente lo mismo, generado acá.
 *
 * Sin React ni DOM en la parte pura (`svg*`, `nombre*`, `TAMANO_POR_SEVERIDAD`):
 * son funciones que devuelven texto. Sólo `registrarSimbolos` toca el DOM
 * (crea `Image` y llama a la API de MapLibre), y sólo importa el TIPO del
 * mapa para no arrastrar el bundle de `maplibre-gl` a quien use la parte pura.
 */
import type { Map as MapaLibre } from 'maplibre-gl';

import type { CategoriaAmenaza, Fenomeno, Severidad, Situacion } from '@/data';
import { CATEGORIAS_AMENAZA, FENOMENOS, SEVERIDADES, SITUACIONES } from '@/data';

// ---------------------------------------------------------------------------
// Tokens que consume esta capa (hex para el sprite, `var(--sev-…)` para el DOM)
// ---------------------------------------------------------------------------

export type ClaveSeveridad = Severidad | 'desconocida';

export interface TokensSimbolo {
  sev: Record<ClaveSeveridad, string>;
  sevTexto: Record<ClaveSeveridad, string>;
  conflicto: string;
  vencido: string;
  revocado: string;
  halo: string;
}

/** Tokens en variables CSS, para render en el DOM (RSC-compatible: no requiere `getComputedStyle`). */
export const TOKENS_SIMBOLO_CSS: TokensSimbolo = {
  sev: {
    baja: 'var(--sev-baja)',
    media: 'var(--sev-media)',
    alta: 'var(--sev-alta)',
    critica: 'var(--sev-critica)',
    desconocida: 'var(--sev-desconocida)',
  },
  sevTexto: {
    baja: 'var(--sev-baja-texto)',
    media: 'var(--sev-media-texto)',
    alta: 'var(--sev-alta-texto)',
    critica: 'var(--sev-critica-texto)',
    desconocida: 'var(--sev-desconocida-texto)',
  },
  conflicto: 'var(--conflicto)',
  vencido: 'var(--situacion-vencido)',
  revocado: 'var(--situacion-revocado)',
  halo: 'var(--mapa-halo)',
};

/**
 * La severidad también se codifica por tamaño (además de forma + ícono + texto).
 * Rango 25–34 px lógicos: a zoom bajo (factor ~0,72, ver `capas.ts`) ningún
 * disco baja de ~18 px reales en pantalla.
 */
export const TAMANO_POR_SEVERIDAD: Record<ClaveSeveridad, number> = {
  critica: 34,
  alta: 30,
  media: 27,
  baja: 25,
  desconocida: 25,
};

function claveSeveridad(severidad: Severidad | null): ClaveSeveridad {
  return severidad ?? 'desconocida';
}

function encabezadoSvg(tamano: number): string {
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="${tamano}" height="${tamano}">`;
}

function idPatron(situacion: Situacion, sevKey: ClaveSeveridad): string {
  return `patron-${situacion.toLowerCase()}-${sevKey}`;
}

/** Sombra sutil bajo el disco: da la sensación de "chapa" apoyada sobre el mapa. */
function sombraDisco(cx: number, cy: number, r: number): string {
  return `<ellipse cx="${(cx + 0.6).toFixed(2)}" cy="${(cy + 1.3).toFixed(2)}" rx="${(r * 0.98).toFixed(2)}" ry="${(r * 0.86).toFixed(2)}" fill="rgba(15,23,42,0.24)" />`;
}

// ---------------------------------------------------------------------------
// A) Símbolo por SITUACIÓN — mismo dibujo en badge y mapa
// ---------------------------------------------------------------------------

/**
 * Forma canónica por situación. La severidad decide el color (o gris fijo en
 * VENCIDO/REVOCADO, que ya no tienen severidad vigente que mostrar).
 */
export function svgSimboloSituacion(
  situacion: Situacion,
  severidad: Severidad | null,
  tokens: TokensSimbolo,
  tamano: number,
): string {
  const sevKey = claveSeveridad(severidad);
  const color = tokens.sev[sevKey];
  const halo = tokens.halo;
  const cx = 16;
  const cy = 16;
  const r = 11;
  const enc = encabezadoSvg(tamano);
  const sombra = sombraDisco(cx, cy, r);

  switch (situacion) {
    case 'ACTIVO': {
      // "Chapa": halo/contorno claro de 2 px + sombra sutil debajo.
      return `${enc}${sombra}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" stroke="${halo}" stroke-width="2" /></svg>`;
    }
    case 'PRONOSTICADO': {
      // Reloj (círculo + dos manecillas) en el cuadrante superior derecho.
      return `${enc}${sombra}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" fill-opacity="0.22" stroke="${color}" stroke-width="2.6" stroke-dasharray="3 2.5" /><circle cx="23" cy="9" r="4.4" fill="${halo}" stroke="${color}" stroke-width="1.4" /><line x1="23" y1="9" x2="23" y2="6.4" stroke="${color}" stroke-width="1.2" stroke-linecap="round" /><line x1="23" y1="9" x2="25.2" y2="9" stroke="${color}" stroke-width="1.2" stroke-linecap="round" /></svg>`;
    }
    case 'SIN_CONFIRMAR': {
      // "?" dibujado con paths (arco + punto), nunca <text>.
      return `${enc}${sombra}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${halo}" stroke="${color}" stroke-width="2" /><path d="M12.8 12.8a3.4 3.4 0 1 1 5.6 2.6c-1.3 1-2 1.8-2 3.4" fill="none" stroke="${color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" /><circle cx="16.2" cy="22.6" r="1.3" fill="${color}" /></svg>`;
    }
    case 'EN_CONFLICTO': {
      const idPat = idPatron(situacion, sevKey);
      return `${enc}${sombra}<defs><pattern id="${idPat}" width="4.5" height="4.5" patternTransform="rotate(45)" patternUnits="userSpaceOnUse"><line x1="0" y1="0" x2="0" y2="4.5" stroke="${tokens.conflicto}" stroke-width="1.6" /></pattern></defs><circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" stroke="${halo}" stroke-width="2" /><circle cx="${cx}" cy="${cy}" r="${r}" fill="url(#${idPat})" /><g transform="translate(9.5,8.5) scale(0.58)"><polygon points="13,2 3,14 12,14 11,22 21,8 12,8" fill="${halo}" /></g></svg>`;
    }
    case 'VENCIDO': {
      // Círculo gris desaturado con halo y barra diagonal (tachado).
      return `${enc}${sombra}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${tokens.vencido}" stroke="${halo}" stroke-width="2" /><line x1="9" y1="9" x2="23" y2="23" stroke="${halo}" stroke-width="2.6" stroke-linecap="round" /></svg>`;
    }
    case 'REVOCADO': {
      // Círculo gris, contorno punteado, cruz en halo.
      return `${enc}${sombra}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${tokens.revocado}" stroke="${halo}" stroke-width="1.8" stroke-dasharray="2.4 2.2" /><line x1="11.5" y1="11.5" x2="20.5" y2="20.5" stroke="${halo}" stroke-width="2.2" stroke-linecap="round" /><line x1="20.5" y1="11.5" x2="11.5" y2="20.5" stroke="${halo}" stroke-width="2.2" stroke-linecap="round" /></svg>`;
    }
    default: {
      const _exhaustivo: never = situacion;
      return _exhaustivo;
    }
  }
}

// ---------------------------------------------------------------------------
// B) Glifos — siluetas MACIZAS (relleno, sin trazo fino ni detalle interior),
// pensadas para leerse a ~12–14 px. Formas compartidas entre fenómeno,
// categoría y las claves finas de evento (`ClaveGlifo`, más abajo) para que
// el mismo concepto visual (llama, ola, barras de viento…) se repita en
// todos lados en vez de inventar un dibujo nuevo por cada tabla.
// ---------------------------------------------------------------------------

function formaNube(color: string): string {
  return `<path d="M7 21a5 5 0 0 1 .8-9.9A6 6 0 0 1 19.5 8.6 5 5 0 0 1 25 13.5 5 5 0 0 1 24.2 21z" fill="${color}" />`;
}

function formaGota(color: string): string {
  return `<path d="M16 5c4.4 6.2 7.5 10.4 7.5 14.3A7.5 7.5 0 0 1 8.5 19.3C8.5 15.4 11.6 11.2 16 5z" fill="${color}" />`;
}

function formaLlama(color: string): string {
  return `<path d="M16 4c2 4-2 6-2 9a3 3 0 0 0 6 0c0-1-.4-2-.4-2 2 1 3.4 4 3.4 7a7 7 0 0 1-14 0c0-6 4-8 4-12 0-1-.3-1.6-1-2z" fill="${color}" />`;
}

function formaOla(color: string): string {
  return `<path d="M4 13c2.6-2.8 5.6-2.8 8 0s5.4 2.8 8 0 5.4-2.8 8 0v14H4z" fill="${color}" />`;
}

function formaBarrasConicas(color: string): string {
  // Viento: 3 barras horizontales de largo decreciente, dos con "gancho".
  return `<rect x="4" y="8" width="19" height="3.2" rx="1.6" fill="${color}" /><circle cx="24.4" cy="9.6" r="2.6" fill="${color}" /><rect x="4" y="14.4" width="24" height="3.2" rx="1.6" fill="${color}" /><rect x="4" y="20.8" width="15" height="3.2" rx="1.6" fill="${color}" /><circle cx="20.4" cy="22.4" r="2.6" fill="${color}" />`;
}

function formaBarrasIguales(color: string): string {
  // Visibilidad/niebla: 3 barras parejas de ancho completo.
  return `<rect x="4" y="8" width="24" height="3.2" rx="1.6" fill="${color}" /><rect x="4" y="14.4" width="24" height="3.2" rx="1.6" fill="${color}" /><rect x="4" y="20.8" width="24" height="3.2" rx="1.6" fill="${color}" />`;
}

function formaAsterisco(color: string): string {
  // Nieve/hielo: asterisco de 3 barras cruzadas a 60°.
  return `<rect x="14.4" y="4" width="3.2" height="24" rx="1.6" fill="${color}" /><rect x="14.4" y="4" width="3.2" height="24" rx="1.6" fill="${color}" transform="rotate(60 16 16)" /><rect x="14.4" y="4" width="3.2" height="24" rx="1.6" fill="${color}" transform="rotate(120 16 16)" />`;
}

function formaOctagono(color: string): string {
  return `<path d="M11 5 21 5 27 11 27 21 21 27 11 27 5 21 5 11Z" fill="${color}" />`;
}

function formaOctagonoBloqueado(color: string): string {
  // Octógono con una barra "calada" (hueco) al medio: lectura clásica de "cerrado".
  return `<path fill-rule="evenodd" clip-rule="evenodd" d="M11 5 21 5 27 11 27 21 21 27 11 27 5 21 5 11Z M8 14.2H24V17.8H8Z" fill="${color}" />`;
}

function formaTrianguloAlerta(color: string): string {
  // Triángulo con "!" calado (hueco) adentro.
  return `<path fill-rule="evenodd" clip-rule="evenodd" d="M16 4 29 27H3Z M14.6 11H17.4L16.8 19.5H15.2Z M14.6 21.4H17.4V24.2H14.6Z" fill="${color}" />`;
}

function formaBarraTotal(color: string): string {
  // Corte total: barra maciza de punta a punta (barrera abajo).
  return `<rect x="5" y="13" width="22" height="6" rx="3" fill="${color}" />`;
}

function formaBarraParcial(color: string): string {
  // Corte parcial: mitad maciza (carril cortado) + mitad hueca (carril libre).
  return `<rect x="5" y="13" width="13" height="6" rx="3" fill="${color}" /><rect x="19.6" y="13.6" width="7.4" height="4.8" rx="2.4" fill="none" stroke="${color}" stroke-width="2" />`;
}

function formaConoObra(color: string): string {
  return `<path d="M16 5 24 24H8Z" fill="${color}" /><rect x="7" y="23" width="18" height="3.6" rx="1.6" fill="${color}" />`;
}

function formaChispa(color: string): string {
  // Accidente: estrella de impacto de 4 puntas.
  return `<path d="M16 3 20 13 29 16 20 19 16 29 12 19 3 16 12 13Z" fill="${color}" />`;
}

function formaBandera(color: string): string {
  return `<rect x="14" y="4" width="3" height="24" rx="1.4" fill="${color}" /><path d="M17 6 27 10.5 17 15Z" fill="${color}" />`;
}

function formaPuno(color: string): string {
  return `<circle cx="16" cy="11.5" r="7.2" fill="${color}" /><rect x="12.4" y="16.5" width="7.2" height="11.4" rx="3.4" fill="${color}" />`;
}

function formaZigzag(color: string): string {
  // Sismo: trazo grueso en zigzag (sismógrafo).
  return `<path d="M3 17 9 8 13.5 22 18 8 22.5 22 29 15" fill="none" stroke="${color}" stroke-width="4.4" stroke-linecap="round" stroke-linejoin="round" />`;
}

function formaVolcan(color: string): string {
  return `<path d="M4 27 12 10 16 16 20 7 28 27Z" fill="${color}" /><circle cx="20.6" cy="4.6" r="2.4" fill="${color}" /><circle cx="24.6" cy="3.5" r="1.3" fill="${color}" />`;
}

function formaMontana(color: string): string {
  return `<path d="M3 27 11 11 16 18 20 9 29 27Z" fill="${color}" />`;
}

function formaHoja(color: string): string {
  return `<path d="M7 25C6 12 17 5 26 5c1 11-6 20-19 20-1.3 0-2.6-.1-3.8-.3z" fill="${color}" />`;
}

function formaEscudo(color: string): string {
  return `<path d="M16 4 26 8v7c0 7-4.4 10.8-10 12-5.6-1.2-10-5-10-12V8z" fill="${color}" />`;
}

function formaEngranaje(color: string): string {
  // Hexágono con "tuerca" calada (hueco) al centro.
  return `<path fill-rule="evenodd" clip-rule="evenodd" d="M16 4 24.5 9V19L16 24 7.5 19V9Z M16 12.8A3.2 3.2 0 1 0 16 19.2 3.2 3.2 0 0 0 16 12.8Z" fill="${color}" />`;
}

function formaRuta(color: string): string {
  // Calzada con línea de eje discontinua calada (hueca).
  return `<path fill-rule="evenodd" clip-rule="evenodd" d="M7 6H25A2 2 0 0 1 27 8V24A2 2 0 0 1 25 26H7A2 2 0 0 1 5 24V8A2 2 0 0 1 7 6Z M14.6 8.4H17.4V12.2H14.6Z M14.6 14.9H17.4V18.7H14.6Z M14.6 21.4H17.4V25.2H14.6Z" fill="${color}" />`;
}

export function svgGlifoFenomeno(fenomeno: Fenomeno, color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  switch (fenomeno) {
    case 'lluvia':
      return `${enc}${formaNube(color)}</svg>`;
    case 'viento':
      return `${enc}${formaBarrasConicas(color)}</svg>`;
    case 'nieve':
      return `${enc}${formaAsterisco(color)}</svg>`;
    case 'visibilidad':
      return `${enc}${formaBarrasIguales(color)}</svg>`;
    case 'crecida':
      return `${enc}${formaOla(color)}</svg>`;
    case 'fuego':
      return `${enc}${formaLlama(color)}</svg>`;
    case 'bloqueo':
      return `${enc}${formaOctagonoBloqueado(color)}</svg>`;
    case 'conflicto':
      return `${enc}${formaTrianguloAlerta(color)}</svg>`;
    default: {
      const _exhaustivo: never = fenomeno;
      return _exhaustivo;
    }
  }
}

export function svgGlifoCategoria(categoria: CategoriaAmenaza, color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  switch (categoria) {
    case 'meteorologia':
      return `${enc}${formaNube(color)}</svg>`;
    case 'hidrologia':
      return `${enc}${formaGota(color)}</svg>`;
    case 'incendios':
      return `${enc}${formaLlama(color)}</svg>`;
    case 'transporte':
      return `${enc}${formaRuta(color)}</svg>`;
    case 'infraestructura':
      return `${enc}${formaEngranaje(color)}</svg>`;
    case 'seguridad':
      return `${enc}${formaEscudo(color)}</svg>`;
    case 'geologia':
      return `${enc}${formaMontana(color)}</svg>`;
    case 'ambiental':
      return `${enc}${formaHoja(color)}</svg>`;
    case 'sin_clasificar':
      return `${enc}<circle cx="16" cy="16" r="10" fill="none" stroke="${color}" stroke-width="2.4" /></svg>`;
    default: {
      const _exhaustivo: never = categoria;
      return _exhaustivo;
    }
  }
}

// ---------------------------------------------------------------------------
// B.2) Claves finas de glifo por EVENTO — más granulares que `Fenomeno`
// (que junta corte/obra/accidente/restricción/frontera en un solo 'bloqueo').
// `capas.ts` arma la expresión MapLibre que elige la clave a partir de
// `tipo`/`subcategoria`, ya presentes en `PropsRasgoEvento` (no se deriva
// ningún campo nuevo, sólo se elige qué dibujo usar para un dato que ya
// viene resuelto del backend).
// ---------------------------------------------------------------------------

export const CLAVES_GLIFO = [
  'corte-total',
  'corte-parcial',
  'obra',
  'accidente',
  'restriccion',
  'frontera',
  'manifestacion',
  'conflicto',
  'incendio',
  'agua',
  'precipitacion',
  'nieve',
  'viento',
  'visibilidad',
  'sismo',
  'volcan',
] as const;
export type ClaveGlifo = (typeof CLAVES_GLIFO)[number];

export const ETIQUETA_CLAVE_GLIFO: Record<ClaveGlifo, string> = {
  'corte-total': 'Corte total',
  'corte-parcial': 'Corte parcial',
  obra: 'Obra',
  accidente: 'Accidente',
  restriccion: 'Restricción vehicular',
  frontera: 'Frontera',
  manifestacion: 'Manifestación',
  conflicto: 'Conflicto',
  incendio: 'Incendio / humo',
  agua: 'Agua sobre calzada / crecida',
  precipitacion: 'Lluvia o tormenta',
  nieve: 'Nieve o hielo',
  viento: 'Viento',
  visibilidad: 'Visibilidad reducida',
  sismo: 'Sismo',
  volcan: 'Volcán',
};

export function svgGlifo(clave: ClaveGlifo, color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  switch (clave) {
    case 'corte-total':
      return `${enc}${formaBarraTotal(color)}</svg>`;
    case 'corte-parcial':
      return `${enc}${formaBarraParcial(color)}</svg>`;
    case 'obra':
      return `${enc}${formaConoObra(color)}</svg>`;
    case 'accidente':
      return `${enc}${formaChispa(color)}</svg>`;
    case 'restriccion':
      return `${enc}${formaOctagono(color)}</svg>`;
    case 'frontera':
      return `${enc}${formaBandera(color)}</svg>`;
    case 'manifestacion':
      return `${enc}${formaPuno(color)}</svg>`;
    case 'conflicto':
      return `${enc}${formaTrianguloAlerta(color)}</svg>`;
    case 'incendio':
      return `${enc}${formaLlama(color)}</svg>`;
    case 'precipitacion':
      return `${enc}${formaNube(color)}</svg>`;
    case 'agua':
      return `${enc}${formaOla(color)}</svg>`;
    case 'nieve':
      return `${enc}${formaAsterisco(color)}</svg>`;
    case 'viento':
      return `${enc}${formaBarrasConicas(color)}</svg>`;
    case 'visibilidad':
      return `${enc}${formaBarrasIguales(color)}</svg>`;
    case 'sismo':
      return `${enc}${formaZigzag(color)}</svg>`;
    case 'volcan':
      return `${enc}${formaVolcan(color)}</svg>`;
    default: {
      const _exhaustivo: never = clave;
      return _exhaustivo;
    }
  }
}

export function nombreSpriteClaveGlifo(clave: ClaveGlifo): string {
  return `gl-${clave}`;
}

/** "X" gruesa y repetible a lo largo de una línea: el patrón que se lee como "bloqueado". */
export function svgPatronBloqueoLinea(color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  return `${enc}<path d="M8 8 24 24M24 8 8 24" stroke="${color}" stroke-width="5.5" stroke-linecap="round" /></svg>`;
}

export const NOMBRE_PATRON_BLOQUEO_LINEA = 'patron-bloqueo-linea';

// ---------------------------------------------------------------------------
// C) Nombres de sprite
// ---------------------------------------------------------------------------

export function nombreSprite(situacion: Situacion, severidad: Severidad | null): string {
  return `sit-${situacion}-${severidad ?? 'desconocida'}`;
}

export function nombreSpriteGlifo(fenomeno: Fenomeno): string {
  return `fen-${fenomeno}`;
}

function nombreSpriteCategoria(categoria: CategoriaAmenaza): string {
  return `cat-${categoria}`;
}

// ---------------------------------------------------------------------------
// D) Registro en MapLibre — única parte que toca el DOM/el mapa
// ---------------------------------------------------------------------------

function agregarImagen(mapa: MapaLibre, nombre: string, svg: string, activo: () => boolean): Promise<void> {
  return new Promise((resolve, reject) => {
    const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    const imagen = new Image();
    imagen.onload = () => {
      // La descarga del SVG puede terminar al volver de una ficha al visor.
      // MapLibre ya descartó su estilo en remove(), incluso para hasImage().
      if (!activo()) return resolve();
      try {
        if (mapa.hasImage(nombre)) mapa.removeImage(nombre);
        mapa.addImage(nombre, imagen, { pixelRatio: 2 });
        resolve();
      } catch (error) {
        reject(error);
      }
    };
    imagen.onerror = () => reject(new Error(`No se pudo generar el sprite "${nombre}"`));
    imagen.src = url;
  });
}

/**
 * Registra en el mapa las 6×5 combinaciones de situación×severidad + los 8
 * glifos de fenómeno + los 8 glifos de categoría. `pixelRatio: 2` con el
 * bitmap al doble del tamaño lógico (tamaño base 32 → imagen 64) para que se
 * vea nítido en pantallas retina.
 */
export async function registrarSimbolos(
  mapa: MapaLibre,
  tokens: TokensSimbolo,
  colorGlifo: string,
  activo: () => boolean,
): Promise<void> {
  const tareas: Promise<void>[] = [];

  for (const situacion of SITUACIONES) {
    for (const severidad of [...SEVERIDADES, null] as const) {
      const sevKey = claveSeveridad(severidad);
      const nombre = nombreSprite(situacion, severidad);
      const svg = svgSimboloSituacion(situacion, severidad, tokens, TAMANO_POR_SEVERIDAD[sevKey] * 2);
      tareas.push(agregarImagen(mapa, nombre, svg, activo));
    }
  }

  for (const fenomeno of FENOMENOS) {
    const nombre = nombreSpriteGlifo(fenomeno);
    const svg = svgGlifoFenomeno(fenomeno, colorGlifo, 64);
    tareas.push(agregarImagen(mapa, nombre, svg, activo));
  }

  for (const categoria of CATEGORIAS_AMENAZA) {
    const nombre = nombreSpriteCategoria(categoria);
    const svg = svgGlifoCategoria(categoria, colorGlifo, 64);
    tareas.push(agregarImagen(mapa, nombre, svg, activo));
  }

  for (const clave of CLAVES_GLIFO) {
    const nombre = nombreSpriteClaveGlifo(clave);
    const svg = svgGlifo(clave, colorGlifo, 64);
    tareas.push(agregarImagen(mapa, nombre, svg, activo));
  }

  tareas.push(agregarImagen(mapa, NOMBRE_PATRON_BLOQUEO_LINEA, svgPatronBloqueoLinea(colorGlifo, 48), activo));

  await Promise.all(tareas);
}
