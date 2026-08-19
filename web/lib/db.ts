import postgres from "postgres";

/**
 * Cliente único de PostgreSQL (postgres.js).
 *
 * Configuración de la conexión:
 *   - Se lee `process.env.DATABASE_URL`.
 *   - Si no está definida se usa el default local `postgresql://localhost:5433/observatorio`.
 *
 * Cómo definirla (el `.env` de la raíz del repo NO lo lee Next.js):
 *   1) `export DATABASE_URL=postgresql://localhost:5433/observatorio` antes de `pnpm dev`, o
 *   2) crear un archivo `web/.env.local` con la línea `DATABASE_URL=...`
 *      (Next.js carga automáticamente `.env.local` desde el directorio del proyecto web).
 *
 * Lo mismo aplica a `DASHBOARD_PASSWORD`: si no está definida, `lib/auth.ts`
 * hace fallar el arranque salvo `OBSERVATORIO_SIN_AUTH=1` explícita.
 *
 * VALIDACIÓN AL IMPORTAR (espejo de `ingest/core/config_guard.py`)
 * ------------------------------------------------------------------
 * Con `ENTORNO` (la MISMA variable y el mismo default que usa
 * `ingest/core/config_guard.py`) en cualquier valor distinto de
 * `development`, un `DATABASE_URL` inseguro —sin usuario/contraseña, con una
 * contraseña de ejemplo, sin `sslmode` que exija TLS, o apuntando a
 * localhost— hace que este módulo tire al importarse, no en la primera
 * consulta que falle.
 *
 * A propósito NO se usa `NODE_ENV`: `next build` lo fija en `"production"`
 * SIEMPRE, incluso en un build local de rutina contra el Postgres de
 * desarrollo (se comprobó: con `NODE_ENV` como corte, `pnpm build` fallaba
 * también en este mismo equipo). Este proyecto además no tiene, hoy, ningún
 * despliegue de `web` distinto de `pnpm dev` en esta máquina (ver
 * CLAUDE.md) — por eso el default de `ENTORNO` es `development` y el
 * chequeo se saltea entero salvo que alguien lo declare explícitamente.
 * Los mensajes nombran variables y requisitos, nunca el valor de la URL.
 */
const URL_POR_DEFECTO = "postgresql://localhost:5433/observatorio";

const SECRETOS_DE_EJEMPLO = new Set([
  "",
  "change-me",
  "changeme",
  "local-only-change-me",
  "minio-local",
  "minioadmin",
  "password",
  "risk",
  "secret",
]);

const SSLMODES_VALIDOS = new Set(["require", "verify-ca", "verify-full"]);
const HOSTS_LOCALES = new Set(["localhost", "127.0.0.1", "::1"]);

/** El proceso no puede arrancar: `DATABASE_URL` es insegura o está incompleta. */
export class ErrorConfiguracion extends Error {}

function esPlaceholder(valor: string | null): boolean {
  return valor === null || SECRETOS_DE_EJEMPLO.has(valor.trim().toLowerCase());
}

function validarDatabaseUrl(urlConexion: string): void {
  const entorno = (process.env.ENTORNO || "development").trim().toLowerCase();
  if (entorno === "development") return;

  const errores: string[] = [];
  let url: URL;
  try {
    url = new URL(urlConexion);
  } catch {
    throw new ErrorConfiguracion("DATABASE_URL no es una URL válida");
  }
  if (url.protocol !== "postgresql:" && url.protocol !== "postgres:") {
    errores.push("DATABASE_URL debe usar el esquema postgresql");
  }
  if (!url.username || !url.password) {
    errores.push("DATABASE_URL debe incluir usuario y contraseña");
  } else if (esPlaceholder(decodeURIComponent(url.password))) {
    errores.push("DATABASE_URL no puede usar una contraseña de ejemplo");
  }
  const sslmode = (url.searchParams.get("sslmode") ?? "").toLowerCase();
  if (!SSLMODES_VALIDOS.has(sslmode)) {
    errores.push("DATABASE_URL debe declarar sslmode=require, verify-ca o verify-full");
  }
  if (HOSTS_LOCALES.has(url.hostname)) {
    errores.push("DATABASE_URL no puede apuntar a localhost fuera de development");
  }
  if (errores.length > 0) {
    throw new ErrorConfiguracion(
      "Configuración insegura para el arranque: " + Array.from(new Set(errores)).join("; "),
    );
  }
}

const urlConexion = process.env.DATABASE_URL || URL_POR_DEFECTO;
validarDatabaseUrl(urlConexion);

/**
 * `bigint` (int8) como `number` y no como el string que postgres.js devuelve
 * por defecto.
 *
 * El default es defendible en abstracto —int8 no entra en un double— y es un
 * desastre acá: TODOS los id del modelo son `bigint`, `web/data/tipos.ts` los
 * declara `id: number`, y el front compara con `===` por todos lados
 * (`fuentes.find((f) => f.id === id)`). Un id string no rompe: SILENCIA. La
 * ficha queda vacía, la lista no encuentra nada y no hay ningún error que
 * mirar.
 *
 * La alternativa era castear `::int` en cada vista, y se probó: el cast anula
 * el índice de la clave primaria (`WHERE id::int = 674010` no lo usa) y una
 * lectura de 3 filas de `amenazas_nucleo` pasó de milisegundos a 1,5 s. Es el
 * mismo error de forma que el cast `geography`→`geometry` que CLAUDE.md
 * prohíbe en los cruces contra `red_vial`.
 *
 * La pérdida de precisión empieza en 2^53; la tabla más grande del proyecto
 * ronda las decenas de millones de filas.
 */
const INT8_COMO_NUMERO = {
  to: 20,
  from: [20],
  serialize: (x: number | string) => x.toString(),
  parse: (x: string) => Number(x),
};

// En desarrollo Next.js recarga los módulos: guardamos el cliente en globalThis
// para no abrir un pool nuevo en cada recarga.
const almacenGlobal = globalThis as unknown as {
  __sqlObservatorio?: postgres.Sql;
};

export const sql: postgres.Sql =
  almacenGlobal.__sqlObservatorio ??
  postgres(urlConexion, {
    max: 5,
    idle_timeout: 20,
    connect_timeout: 10,
    types: { int8: INT8_COMO_NUMERO },
  });

if (process.env.NODE_ENV !== "production") {
  almacenGlobal.__sqlObservatorio = sql;
}
