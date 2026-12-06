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

/**
 * El entorno declarado. MISMA variable y mismo default que `lib/db.ts` y que
 * `ingest/core/config_guard.py`, a propósito: si el equipo tiene que acordarse
 * de dos interruptores distintos, un día va a mover uno solo.
 *
 * A propósito NO se usa `NODE_ENV`: `next build` lo fija en `"production"`
 * siempre, incluso para un build local contra el Postgres de desarrollo (ver
 * la nota larga de `lib/db.ts`).
 */
export function entorno(): string {
  return (process.env.ENTORNO || "development").trim().toLowerCase();
}

/** `true` sólo en desarrollo declarado: es lo que habilita las excepciones. */
export function esDesarrollo(): boolean {
  return entorno() === "development";
}

/** El proceso no puede arrancar: la configuración de autenticación es insegura. */
export class ErrorConfiguracion extends Error {}

export function origenDashboard(): string | null {
  const configurado = process.env.DASHBOARD_ORIGIN?.trim();
  if (!configurado) return null;

  const url = URL.canParse(configurado) ? new URL(configurado) : null;
  const httpLocal = url?.protocol === "http:" && esDesarrollo();
  if (
    !url || (url.protocol !== "https:" && !httpLocal) ||
    url.username || url.password || url.pathname !== "/" || url.search || url.hash
  ) {
    throw new ErrorConfiguracion("DASHBOARD_ORIGIN debe ser el origen público HTTPS del dashboard.");
  }
  return url.origin;
}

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
    // `OBSERVATORIO_SIN_AUTH=1` es una excepción de DESARROLLO, no un
    // interruptor general. Sin este corte, la variable que alguien puso una
    // tarde para probar algo local viaja en el entorno del deploy y sirve el
    // dashboard entero —`/api/*` incluidas— sin autenticar, con un
    // `console.warn` que nadie lee. El mismo criterio que `lib/db.ts` usa para
    // rechazar un `DATABASE_URL` inseguro fuera de development, con la misma
    // variable.
    if (!esDesarrollo()) {
      throw new ErrorConfiguracion(
        `OBSERVATORIO_SIN_AUTH=1 sólo vale con ENTORNO=development (hoy: ` +
          `${entorno()}). Definir DASHBOARD_PASSWORD.`,
      );
    }
    console.warn(
      "[observatorio] DASHBOARD_PASSWORD no está definida y OBSERVATORIO_SIN_AUTH=1: " +
        "el dashboard corre A PROPÓSITO sin autenticación (ENTORNO=development).",
    );
    return null;
  }
  throw new ErrorConfiguracion(
    "Falta DASHBOARD_PASSWORD. Si de verdad se quiere correr sin autenticación, " +
      "declarar OBSERVATORIO_SIN_AUTH=1 explícitamente.",
  );
}

/**
 * Opciones de la cookie de sesión. Un solo lugar, para que `secure` no dependa
 * de que quien escriba el próximo `cookies().set()` se acuerde.
 *
 * `secure` fuera de development: la cookie es el equivalente de la contraseña
 * (ver el PENDIENTE de abajo), y sin `secure` viaja en claro en cualquier
 * petición que salga por http. En development queda apagada porque el
 * dashboard corre en `http://localhost` y con `secure` el navegador no la
 * guardaría.
 *
 * PENDIENTE (no se hace acá a propósito): el valor de la cookie es
 * `sha256("observatorio-vial:" + DASHBOARD_PASSWORD)`, un token FIJO y
 * derivable de la contraseña. No tiene `exp` propio, no se puede revocar sin
 * cambiar la contraseña, y quien lo capture tiene sesión hasta entonces. Lo
 * correcto es firmarla (HMAC con un secreto rotable + vencimiento), pero eso
 * invalida todas las cookies vivas —incluida la del gate de `ops/release-check.sh`,
 * que la calcula con esta misma fórmula— así que es un cambio coordinado, no
 * un arreglo de paso.
 */
export function opcionesCookie() {
  return {
    httpOnly: true,
    sameSite: "lax",
    secure: !esDesarrollo(),
    path: "/",
    maxAge: 60 * 60 * 24 * 30,
  } as const;
}

/**
 * El `?volver=` de `/login`, reducido a una ruta interna.
 *
 * `volver.startsWith("/")` no alcanza: `//evil.com` empieza con `/` y el
 * navegador lo lee como `https://evil.com` (URL protocol-relative). Lo mismo
 * `/\evil.com`, porque la barra invertida se normaliza a barra. Y cualquier
 * cosa con `://` adentro tampoco es una ruta de este sitio. Ante la duda, `/`:
 * el peor caso es que el usuario caiga en la home en vez de donde estaba.
 */
export function destinoInterno(volver: string | null | undefined): string {
  const v = (volver ?? "").trim();
  if (!v.startsWith("/")) return "/";
  if (v.length > 1 && (v[1] === "/" || v[1] === "\\")) return "/";
  if (v.includes("://") || v.includes("\\")) return "/";
  return v;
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
