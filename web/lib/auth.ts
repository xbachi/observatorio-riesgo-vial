/**
 * Protección simple por contraseña.
 *
 * Si `process.env.DASHBOARD_PASSWORD` está definida, el middleware exige la
 * cookie `obs_auth` con el hash SHA-256 de la contraseña.
 *
 * Si NO está definida, el arranque FALLA (`exigirPassword` tira
 * `ErrorConfiguracion`) salvo que se declare `OBSERVATORIO_SIN_AUTH=1`
 * explícitamente. Antes quedaba desactivada con un `console.warn` una sola
 * vez por proceso y el dashboard seguía sirviendo sin autenticar —incluidas
 * las rutas `/api/*`— y eso se verificó en runtime.
 *
 * DECISIÓN DE DISEÑO: ¿en desarrollo local sin password, falla o pasa?
 * Acá FALLA salvo `OBSERVATORIO_SIN_AUTH=1` explícita. Un aviso por consola
 * hace que "me olvidé de definir la variable" y "decidí correr sin auth a
 * propósito" se vean exactamente igual: las dos terminan con el dashboard
 * abierto y nadie se entera de cuál de las dos pasó. Con la variable
 * explícita, la segunda deja un rastro escrito a propósito (y sigue avisando
 * fuerte en cada arranque) y la primera deja de tener una salida silenciosa:
 * el proceso no sirve nada hasta que se resuelva.
 *
 * Se usa Web Crypto (`crypto.subtle`) para que la misma función sirva en el
 * runtime edge del middleware y en el runtime Node de las Server Actions.
 */
export const COOKIE_AUTH = "obs_auth";

const SAL = "observatorio-vial";

/** El proceso no puede arrancar: la configuración de autenticación es insegura. */
export class ErrorConfiguracion extends Error {}

export function obtenerPassword(): string | null {
  const password = process.env.DASHBOARD_PASSWORD;
  return password && password.length > 0 ? password : null;
}

function sinAuthExplicito(): boolean {
  return process.env.OBSERVATORIO_SIN_AUTH === "1";
}

/**
 * La password que el middleware tiene que exigir, o `null` si se optó
 * explícita y deliberadamente por correr sin autenticación.
 *
 * Tira `ErrorConfiguracion` en cualquier otro caso de ausencia: sin eso, un
 * `.env` incompleto sirve el dashboard abierto y nadie se entera hasta que
 * alguien lo note mirando el tráfico, que es exactamente el agujero que este
 * módulo existe para cerrar.
 */
export function exigirPassword(): string | null {
  const password = obtenerPassword();
  if (password) return password;
  if (sinAuthExplicito()) {
    console.warn(
      "[observatorio] DASHBOARD_PASSWORD no está definida y OBSERVATORIO_SIN_AUTH=1: " +
        "el dashboard corre A PROPÓSITO sin autenticación.",
    );
    return null;
  }
  throw new ErrorConfiguracion(
    "Falta DASHBOARD_PASSWORD. Si de verdad se quiere correr sin autenticación, " +
      "declarar OBSERVATORIO_SIN_AUTH=1 explícitamente.",
  );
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
