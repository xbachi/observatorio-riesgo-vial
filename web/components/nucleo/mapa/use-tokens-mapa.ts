'use client';

import { useEffect, useState } from 'react';

import { leerTokensMapa, TOKENS_MAPA_RESPALDO, type TokensMapa } from './tokens-mapa';

/**
 * Tokens de MapLibre para el tema activo. El snapshot de servidor (y el
 * primer render en cliente, antes del efecto) es `TOKENS_MAPA_RESPALDO`: no
 * hay `document` en SSR, y releer tras montar evita el desajuste de hidratación.
 */
export function useTokensMapa(tema: 'claro' | 'oscuro'): TokensMapa {
  const [tokens, setTokens] = useState<TokensMapa>(TOKENS_MAPA_RESPALDO);

  useEffect(() => {
    setTokens(leerTokensMapa());
  }, [tema]);

  return tokens;
}
