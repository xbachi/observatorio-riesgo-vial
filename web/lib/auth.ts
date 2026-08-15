/**
 * Protección simple por contraseña.
 *
 * Si `process.env.DASHBOARD_PASSWORD` está definida, el middleware exige la
 * cookie `obs_auth` con el hash SHA-256 de la contraseña. Si no está definida,
 * la protección queda desactivada (se avisa por consola).
 *
 * Se usa Web Crypto (`crypto.subtle`) para que la misma función sirva en el
 * runtime edge del middleware y en el runtime Node de las Server Actions.
 */
export const COOKIE_AUTH = "obs_auth";

const SAL = "observatorio-vial";

export function obtenerPassword(): string | null {
  const password = process.env.DASHBOARD_PASSWORD;
  return password && password.length > 0 ? password : null;
}

export async function hashear(password: string): Promise<string> {
  const datos = new TextEncoder().encode(`${SAL}:${password}`);
  const digest = await crypto.subtle.digest("SHA-256", datos);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

/** Token esperado en la cookie, o null si no hay contraseña configurada. */
export async function tokenEsperado(): Promise<string | null> {
  const password = obtenerPassword();
  return password ? hashear(password) : null;
}
