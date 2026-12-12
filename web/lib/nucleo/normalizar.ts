export function esEnlaceWeb(valor: string) {
  try {
    const url = new URL(valor);
    return /^https?:\/\//i.test(valor.trim()) && !!url.hostname;
  } catch {
    return false;
  }
}

// Mismo identificador al escribir RN 9, RN-9 o RN9. No reinterpretar
// códigos de ramales ni rutas cuyo nombre no sigue ese formato.
export function rutaCanonica(ruta: string) {
  const partes = /^(R[NP])[\s-]*0*(\d+)([a-z]?)$/i.exec(ruta.trim());
  return partes ? (partes[1] + partes[2] + partes[3]).toUpperCase() : ruta.trim();
}

/** Los parámetros de ruta son identificadores decimales, no expresiones numéricas. */
export function idPositivo(valor: string): number | null {
  if (!/^[0-9]+$/.test(valor)) return null;
  const n = Number(valor);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
}

export function normalizarTexto(s: string): string {
  return s
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()
    .trim();
}
