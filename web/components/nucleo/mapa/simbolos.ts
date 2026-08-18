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

/** La severidad también se codifica por tamaño (además de forma + ícono + texto). */
export const TAMANO_POR_SEVERIDAD: Record<ClaveSeveridad, number> = {
  critica: 28,
  alta: 24,
  media: 20,
  baja: 16,
  desconocida: 16,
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

  switch (situacion) {
    case 'ACTIVO': {
      return `${enc}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" stroke="${halo}" stroke-width="1.5" /></svg>`;
    }
    case 'PRONOSTICADO': {
      // Reloj (círculo + dos manecillas) en el cuadrante superior derecho.
      return `${enc}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" fill-opacity="0.2" stroke="${color}" stroke-width="2.5" stroke-dasharray="3 2.5" /><circle cx="23" cy="9" r="4" fill="${halo}" stroke="${color}" stroke-width="1.2" /><line x1="23" y1="9" x2="23" y2="6.6" stroke="${color}" stroke-width="1" stroke-linecap="round" /><line x1="23" y1="9" x2="25" y2="9" stroke="${color}" stroke-width="1" stroke-linecap="round" /></svg>`;
    }
    case 'SIN_CONFIRMAR': {
      // "?" dibujado con paths (arco + punto), nunca <text>.
      return `${enc}<circle cx="${cx}" cy="${cy}" r="${r}" fill="none" stroke="${color}" stroke-width="1.5" /><path d="M12.8 12.8a3.4 3.4 0 1 1 5.6 2.6c-1.3 1-2 1.8-2 3.4" fill="none" stroke="${color}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" /><circle cx="16.2" cy="22.6" r="1.1" fill="${color}" /></svg>`;
    }
    case 'EN_CONFLICTO': {
      const idPat = idPatron(situacion, sevKey);
      return `${enc}<defs><pattern id="${idPat}" width="4" height="4" patternTransform="rotate(45)" patternUnits="userSpaceOnUse"><line x1="0" y1="0" x2="0" y2="4" stroke="${tokens.conflicto}" stroke-width="1.6" /></pattern></defs><circle cx="${cx}" cy="${cy}" r="${r}" fill="${color}" /><circle cx="${cx}" cy="${cy}" r="${r}" fill="url(#${idPat})" stroke="${tokens.conflicto}" stroke-width="1" /><g transform="translate(10,9) scale(0.55)"><polygon points="13,2 3,14 12,14 11,22 21,8 12,8" fill="${halo}" /></g></svg>`;
    }
    case 'VENCIDO': {
      // Círculo gris desaturado con barra diagonal (tachado).
      return `${enc}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${tokens.vencido}" /><line x1="8" y1="8" x2="24" y2="24" stroke="${halo}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'REVOCADO': {
      // Círculo gris, contorno punteado fino, cruz en halo.
      return `${enc}<circle cx="${cx}" cy="${cy}" r="${r}" fill="${tokens.revocado}" stroke="${halo}" stroke-width="1" stroke-dasharray="2 2" /><line x1="11" y1="11" x2="21" y2="21" stroke="${halo}" stroke-width="2" stroke-linecap="round" /><line x1="21" y1="11" x2="11" y2="21" stroke="${halo}" stroke-width="2" stroke-linecap="round" /></svg>`;
    }
    default: {
      const _exhaustivo: never = situacion;
      return _exhaustivo;
    }
  }
}

// ---------------------------------------------------------------------------
// B) Glifos de fenómeno y de categoría — trazo 2.5, legibles a 14 px
// ---------------------------------------------------------------------------

export function svgGlifoFenomeno(fenomeno: Fenomeno, color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  const trazo = 'stroke-linecap="round" stroke-linejoin="round"';
  switch (fenomeno) {
    case 'lluvia': {
      // Nube + 3 gotas.
      return `${enc}<path d="M9 14a4 4 0 0 1 .5-7.9 5 5 0 0 1 9.5 1.4 4 4 0 0 1-.3 6.5" fill="none" stroke="${color}" stroke-width="2.2" ${trazo} /><line x1="11" y1="19" x2="9.5" y2="23" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="16" y1="19" x2="14.5" y2="23" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="21" y1="19" x2="19.5" y2="23" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'viento': {
      // 3 líneas horizontales, dos con rulo.
      return `${enc}<path d="M4 11h16a3 3 0 1 0-3-3" fill="none" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="4" y1="16" x2="24" y2="16" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><path d="M4 21h14a3 3 0 1 1-3 3" fill="none" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'nieve': {
      // Asterisco de 6 brazos (3 líneas a 60°).
      return `${enc}<line x1="6" y1="16" x2="26" y2="16" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="11" y1="7.3" x2="21" y2="24.7" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="11" y1="24.7" x2="21" y2="7.3" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'visibilidad': {
      // 3 líneas horizontales cortas = niebla.
      return `${enc}<line x1="6" y1="11" x2="26" y2="11" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="9" y1="16" x2="23" y2="16" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><line x1="6" y1="21" x2="26" y2="21" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'crecida': {
      // 2 ondas.
      return `${enc}<path d="M4 13c2.5-3 5.5-3 8 0s5.5 3 8 0 5.5-3 8 0" fill="none" stroke="${color}" stroke-width="2.5" ${trazo} /><path d="M4 20c2.5-3 5.5-3 8 0s5.5 3 8 0 5.5-3 8 0" fill="none" stroke="${color}" stroke-width="2.5" ${trazo} /></svg>`;
    }
    case 'fuego': {
      // Llama.
      return `${enc}<path d="M16 4c2 4-2 6-2 9a3 3 0 0 0 6 0c0-1-.4-2-.4-2 2 1 3.4 4 3.4 7a7 7 0 0 1-14 0c0-6 4-8 4-12 0-1-.3-1.6-1-2z" fill="${color}" /></svg>`;
    }
    case 'bloqueo': {
      // Octógono con barra.
      return `${enc}<polygon points="11,7 21,7 26,12 26,20 21,25 11,25 6,20 6,12" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" /><line x1="8" y1="16" x2="24" y2="16" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /></svg>`;
    }
    case 'conflicto': {
      // Triángulo con "!".
      return `${enc}<path d="M16 5 27 24H5z" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" /><line x1="16" y1="12" x2="16" y2="18" stroke="${color}" stroke-width="2.5" stroke-linecap="round" /><circle cx="16" cy="22" r="1.3" fill="${color}" /></svg>`;
    }
    default: {
      const _exhaustivo: never = fenomeno;
      return _exhaustivo;
    }
  }
}

export function svgGlifoCategoria(categoria: CategoriaAmenaza, color: string, tamano: number): string {
  const enc = encabezadoSvg(tamano);
  switch (categoria) {
    case 'meteorologia': {
      // Nube.
      return `${enc}<path d="M9 20a4.5 4.5 0 0 1 .7-8.9 5.5 5.5 0 0 1 10.6-2A4.7 4.7 0 0 1 24 13.5 4.5 4.5 0 0 1 23.4 20z" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" /></svg>`;
    }
    case 'hidrologia': {
      // Gota.
      return `${enc}<path d="M16 5c4 6 7 10 7 14a7 7 0 0 1-14 0c0-4 3-8 7-14z" fill="${color}" /></svg>`;
    }
    case 'incendios': {
      // Llama.
      return `${enc}<path d="M16 4c2 4-2 6-2 9a3 3 0 0 0 6 0c0-1-.4-2-.4-2 2 1 3.4 4 3.4 7a7 7 0 0 1-14 0c0-6 4-8 4-12 0-1-.3-1.6-1-2z" fill="${color}" /></svg>`;
    }
    case 'transporte': {
      // Señal de ruta: calzada con línea de eje discontinua.
      return `${enc}<rect x="6" y="9" width="20" height="14" rx="2" fill="none" stroke="${color}" stroke-width="2.2" /><line x1="16" y1="9" x2="16" y2="13" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="16" y1="16" x2="16" y2="19" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="16" y1="22" x2="16" y2="23" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /></svg>`;
    }
    case 'infraestructura': {
      // Engranaje.
      return `${enc}<circle cx="16" cy="16" r="6" fill="none" stroke="${color}" stroke-width="2.2" /><circle cx="16" cy="16" r="2" fill="${color}" /><line x1="16" y1="6" x2="16" y2="9" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="16" y1="23" x2="16" y2="26" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="6" y1="16" x2="9" y2="16" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="23" y1="16" x2="26" y2="16" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="9.5" y1="9.5" x2="11.3" y2="11.3" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="20.7" y1="20.7" x2="22.5" y2="22.5" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="22.5" y1="9.5" x2="20.7" y2="11.3" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /><line x1="11.3" y1="20.7" x2="9.5" y2="22.5" stroke="${color}" stroke-width="2.2" stroke-linecap="round" /></svg>`;
    }
    case 'seguridad': {
      // Escudo.
      return `${enc}<path d="M16 5 25 9v7c0 6-4 9.5-9 11-5-1.5-9-5-9-11V9z" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" /></svg>`;
    }
    case 'geologia': {
      // Montaña.
      return `${enc}<path d="M4 24 12 10l5 8 3-4 8 10z" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" /></svg>`;
    }
    case 'ambiental': {
      // Hoja.
      return `${enc}<path d="M8 24C8 12 18 6 26 6c0 10-6 18-18 18z" fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" /><line x1="9" y1="23" x2="22" y2="10" stroke="${color}" stroke-width="1.6" stroke-linecap="round" /></svg>`;
    }
    default: {
      const _exhaustivo: never = categoria;
      return _exhaustivo;
    }
  }
}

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

function agregarImagen(mapa: MapaLibre, nombre: string, svg: string): Promise<void> {
  return new Promise((resolve, reject) => {
    const url = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    const imagen = new Image();
    imagen.onload = () => {
      if (mapa.hasImage(nombre)) mapa.removeImage(nombre);
      mapa.addImage(nombre, imagen, { pixelRatio: 2 });
      resolve();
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
): Promise<void> {
  const tareas: Promise<void>[] = [];

  for (const situacion of SITUACIONES) {
    for (const severidad of [...SEVERIDADES, null] as const) {
      const sevKey = claveSeveridad(severidad);
      const nombre = nombreSprite(situacion, severidad);
      const svg = svgSimboloSituacion(situacion, severidad, tokens, TAMANO_POR_SEVERIDAD[sevKey] * 2);
      tareas.push(agregarImagen(mapa, nombre, svg));
    }
  }

  for (const fenomeno of FENOMENOS) {
    const nombre = nombreSpriteGlifo(fenomeno);
    const svg = svgGlifoFenomeno(fenomeno, colorGlifo, 64);
    tareas.push(agregarImagen(mapa, nombre, svg));
  }

  for (const categoria of CATEGORIAS_AMENAZA) {
    const nombre = nombreSpriteCategoria(categoria);
    const svg = svgGlifoCategoria(categoria, colorGlifo, 64);
    tareas.push(agregarImagen(mapa, nombre, svg));
  }

  await Promise.all(tareas);
}
