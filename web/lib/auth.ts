import { duracionSegundos } from "./sesion.mjs";

/**
 * Protección simple por contraseña.
 *
 * Si `process.env.DASHBOARD_PASSWORD` está definida, el middleware exige la
 * cookie `obs_auth` firmada con vencimiento verificado en cada solicitud.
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

/** La firma caduca en el servidor aunque el cliente conserve la cookie. */
export function opcionesCookie() {
  return {
    httpOnly: true,
    sameSite: "lax",
    secure: !esDesarrollo(),
    path: "/",
    maxAge: duracionSegundos,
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
  if (/[\t\r\n]/.test(v)) return "/";
  if (v.includes("://") || v.includes("\\")) return "/";
  return v;
}
