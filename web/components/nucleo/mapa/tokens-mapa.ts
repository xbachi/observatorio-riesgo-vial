/**
 * Lectura de los tokens CSS del tema para MapLibre, que NO entiende `oklch()`
 * (los custom properties de `nucleo.css` sí pueden estar en ese espacio):
 * necesita hex u `rgb()` literal. `leerTokensMapa` valida cada valor y cae a
 * `TOKENS_MAPA_RESPALDO` cuando no matchea, avisando por consola en dev.
 */
import type { CategoriaAmenaza, EstadoAmenaza } from '@/data';
import { CATEGORIAS_AMENAZA, ESTADOS_AMENAZA } from '@/data';

import type { ClaveSeveridad, TokensSimbolo } from './simbolos';
import { TAMANO_POR_SEVERIDAD } from './simbolos';

export type CapaConceptualMapa = 'evento' | 'observacion' | 'prediccion' | 'crudo';

const CAPAS_CONCEPTUALES_MAPA: readonly CapaConceptualMapa[] = ['evento', 'observacion', 'prediccion', 'crudo'];

export type TokensMapa = TokensSimbolo & {
  amenaza: Record<EstadoAmenaza, string>;
  capa: Record<CapaConceptualMapa, string>;
  categoria: Record<CategoriaAmenaza, string>;
  seleccion: string;
  hover: string;
  fondo: string;
  foreground: string;
};

const CLAVES_SEVERIDAD: readonly ClaveSeveridad[] = Object.keys(TAMANO_POR_SEVERIDAD) as ClaveSeveridad[];

/**
 * Los mismos hex claros del contrato: fallback cuando un token todavía no
 * está definido o viene en un formato que MapLibre no puede parsear.
 */
export const TOKENS_MAPA_RESPALDO: TokensMapa = {
  sev: {
    baja: '#2E7D32',
    media: '#E6B800',
    alta: '#C43E00',
    critica: '#B71C1C',
    desconocida: '#6B7280',
  },
  sevTexto: {
    baja: '#FFFFFF',
    media: '#3F2D00',
    alta: '#FFFFFF',
    critica: '#FFFFFF',
    desconocida: '#FFFFFF',
  },
  conflicto: '#7C3AED',
  vencido: '#9CA3AF',
  revocado: '#6B7280',
  halo: '#FFFFFF',
  amenaza: {
    INFO: '#D4D4D4',
    WATCH: '#D97706',
    WARNING: '#7E22CE',
    CRITICAL: '#A21CAF',
  },
  capa: {
    evento: '#0EA5E9',
    observacion: '#10B981',
    prediccion: '#8B5CF6',
    crudo: '#94A3B8',
  },
  categoria: {
    meteorologia: '#0284C7',
    hidrologia: '#0EA5E9',
    incendios: '#EA580C',
    transporte: '#2563EB',
    infraestructura: '#64748B',
    seguridad: '#DC2626',
    geologia: '#92400E',
    ambiental: '#16A34A',
    sin_clasificar: '#9CA3AF',
  },
  seleccion: '#2563EB',
  hover: '#1D4ED8',
  fondo: '#E5E7EB',
  foreground: '#111827',
};

const PATRON_COLOR_PARSEABLE = /^#([0-9a-f]{3,8})$|^rgb\(/i;

function leerToken(raiz: HTMLElement, nombreVar: string, respaldo: string): string {
  const valor = getComputedStyle(raiz).getPropertyValue(nombreVar).trim();
  if (!valor || !PATRON_COLOR_PARSEABLE.test(valor)) {
    if (process.env.NODE_ENV !== 'production') {
      console.warn(
        `[tokens-mapa] "${nombreVar}" = "${valor || '(vacío)'}" — MapLibre no parsea oklch. Usando color de respaldo.`,
      );
    }
    return respaldo;
  }
  return valor;
}

function leerGrupo<C extends string>(
  raiz: HTMLElement,
  claves: readonly C[],
  nombreVar: (clave: C) => string,
  respaldo: Record<C, string>,
): Record<C, string> {
  const resultado = {} as Record<C, string>;
  for (const clave of claves) {
    resultado[clave] = leerToken(raiz, nombreVar(clave), respaldo[clave]);
  }
  return resultado;
}

/** Lee los tokens del tema activo. En SSR no hay `document`: llamar sólo en cliente. */
export function leerTokensMapa(raiz: HTMLElement = document.documentElement): TokensMapa {
  return {
    sev: leerGrupo(raiz, CLAVES_SEVERIDAD, (c) => `--sev-${c}`, TOKENS_MAPA_RESPALDO.sev),
    sevTexto: leerGrupo(raiz, CLAVES_SEVERIDAD, (c) => `--sev-${c}-texto`, TOKENS_MAPA_RESPALDO.sevTexto),
    conflicto: leerToken(raiz, '--conflicto', TOKENS_MAPA_RESPALDO.conflicto),
    vencido: leerToken(raiz, '--situacion-vencido', TOKENS_MAPA_RESPALDO.vencido),
    revocado: leerToken(raiz, '--situacion-revocado', TOKENS_MAPA_RESPALDO.revocado),
    halo: leerToken(raiz, '--mapa-halo', TOKENS_MAPA_RESPALDO.halo),
    amenaza: leerGrupo(raiz, ESTADOS_AMENAZA, (c) => `--amenaza-${c.toLowerCase()}`, TOKENS_MAPA_RESPALDO.amenaza),
    capa: leerGrupo(raiz, CAPAS_CONCEPTUALES_MAPA, (c) => `--capa-${c}`, TOKENS_MAPA_RESPALDO.capa),
    categoria: leerGrupo(raiz, CATEGORIAS_AMENAZA, (c) => `--cat-${c}`, TOKENS_MAPA_RESPALDO.categoria),
    seleccion: leerToken(raiz, '--mapa-seleccion', TOKENS_MAPA_RESPALDO.seleccion),
    hover: leerToken(raiz, '--mapa-hover', TOKENS_MAPA_RESPALDO.hover),
    fondo: leerToken(raiz, '--mapa-fondo', TOKENS_MAPA_RESPALDO.fondo),
    foreground: leerToken(raiz, '--mapa-texto', TOKENS_MAPA_RESPALDO.foreground),
  };
}
