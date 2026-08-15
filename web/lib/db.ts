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
 * Lo mismo aplica a `DASHBOARD_PASSWORD`: si no está definida, la protección
 * por contraseña del dashboard queda desactivada (ver `lib/auth.ts`).
 */
const URL_POR_DEFECTO = "postgresql://localhost:5433/observatorio";

const urlConexion = process.env.DATABASE_URL || URL_POR_DEFECTO;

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
  });

if (process.env.NODE_ENV !== "production") {
  almacenGlobal.__sqlObservatorio = sql;
}
