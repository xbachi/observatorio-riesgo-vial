import { ESTADO_VIGENTE, eventoEstaPasando } from "@/lib/vigencia";
import { sql } from "@/lib/db";

/**
 * Todas las consultas SQL del dashboard, en un solo lugar y a mano
 * (sin ORM). Los enums de Postgres se devuelven casteados a `text` y los
 * `numeric` a `float8` para que lleguen a JS como string/number nativos.
 */

const MES_ART = sql`(date_trunc('month', now() AT TIME ZONE 'America/Argentina/Buenos_Aires') AT TIME ZONE 'America/Argentina/Buenos_Aires')`;

// ---------------------------------------------------------- Corredores

export type Corredor = {
  id: string;
  nombre: string;
  rutas: string[];
  activo: boolean;
};

export async function listarCorredores(): Promise<Corredor[]> {
  return sql<Corredor[]>`
    SELECT id, nombre, rutas, activo
    FROM corredores
    ORDER BY id
  `;
}

// ---------------------------------------------------------------- Feed

export type FiltrosFeed = {
  corredor: string | null;
  provincia: string | null;
  ruta: string | null;
  tipo: string | null;
  severidad: string | null;
  estado: string | null;
  naturaleza: string | null;
  desde: string | null;
  hasta: string | null;
  confianzaMin: number | null;
  soloFuturos: boolean;
};

export type FilaEvento = {
  id: number;
  tipo: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  provincia: string | null;
  localidad: string | null;
  resumen: string | null;
  severidad: string | null;
  estado: string;
  confianza: number;
  cantidad_fuentes: number;
  corredores: string[];
  vigencia_desde: Date | null;
  vigencia_hasta: Date | null;
  ocurrido_desde: Date | null;
  ocurrido_hasta: Date | null;
  publicado_en: Date | null;
  naturaleza_ventana: string;
  primera_vez_visto: Date;
  ultima_actualizacion: Date;
  es_futuro: boolean;
};

/**
 * Columnas comunes de un evento.
 *
 * `vigencia_desde`/`vigencia_hasta` quedaron deprecadas (significaban cosas
 * distintas según la fuente): el eje temporal real es
 * `ocurrido_desde`/`ocurrido_hasta` + `naturaleza_ventana`, con
 * `publicado_en` como fecha del parte. Se siguen leyendo las viejas solo como
 * respaldo para los eventos anteriores a la migración.
 *
 * `es_futuro` = el fenómeno todavía no empezó según la ventana declarada.
 */
const CAMPOS_EVENTO = sql`
  e.id::int                   AS id,
  e.tipo::text                AS tipo,
  e.ruta,
  e.km_desde::float8          AS km_desde,
  e.km_hasta::float8          AS km_hasta,
  e.provincia,
  e.localidad,
  e.resumen,
  e.severidad::text           AS severidad,
  e.estado::text              AS estado,
  e.confianza::float8         AS confianza,
  e.cantidad_fuentes,
  e.corredores,
  e.vigencia_desde,
  e.vigencia_hasta,
  e.ocurrido_desde,
  e.ocurrido_hasta,
  e.publicado_en,
  e.naturaleza_ventana::text  AS naturaleza_ventana,
  e.primera_vez_visto,
  e.ultima_actualizacion,
  (COALESCE(e.ocurrido_desde, e.vigencia_desde) > now()) AS es_futuro
`;

export async function listarEventos(f: FiltrosFeed): Promise<FilaEvento[]> {
  const rows = await sql<FilaEvento[]>`
    SELECT ${CAMPOS_EVENTO}
    FROM events e
    WHERE (${f.corredor}::text IS NULL OR ${f.corredor}::text = ANY (e.corredores))
      AND (${f.provincia}::text IS NULL OR e.provincia = ${f.provincia}::text)
      AND (${f.ruta}::text IS NULL OR e.ruta = ${f.ruta}::text)
      AND (${f.tipo}::text IS NULL OR e.tipo::text = ${f.tipo}::text)
      AND (${f.severidad}::text IS NULL OR e.severidad::text = ${f.severidad}::text)
      AND ${
        // `vigente` no es un valor del enum `estado_evento`: es la pregunta
        // "¿esto está pasando?", y la contesta `lib/vigencia.ts` para todo el
        // sitio. Cualquier otro valor sigue filtrando por el estado literal,
        // que es lo que permite pedir el histórico de `vencido`.
        f.estado === ESTADO_VIGENTE
          ? eventoEstaPasando('e')
          : sql`(${f.estado}::text IS NULL OR e.estado::text = ${f.estado}::text)`
      }
      AND (${f.naturaleza}::text IS NULL
           OR e.naturaleza_ventana::text = ${f.naturaleza}::text)
      AND (${f.desde}::text IS NULL OR e.ultima_actualizacion >=
           (${f.desde}::text || ' 00:00:00 America/Argentina/Buenos_Aires')::timestamptz)
      AND (${f.hasta}::text IS NULL OR e.ultima_actualizacion <=
           (${f.hasta}::text || ' 23:59:59 America/Argentina/Buenos_Aires')::timestamptz)
      AND (${f.confianzaMin}::numeric IS NULL OR e.confianza >= ${f.confianzaMin}::numeric)
      AND (${f.soloFuturos}::boolean IS NOT TRUE
           OR COALESCE(e.ocurrido_desde, e.vigencia_desde) > now())
    ORDER BY e.ultima_actualizacion DESC
    LIMIT 200
  `;
  return rows;
}

// --------------------------------------- Resumen "qué está pasando ahora"

export type ResumenCorredor = {
  corredor: string | null;
  vigentes: number;
  baja: number;
  media: number;
  alta: number;
  critica: number;
  sin_severidad: number;
};

/**
 * Eventos vigentes (estado activo) por corredor, con desglose por severidad.
 * El corredor `null` agrupa los eventos sin corredor asignado.
 */
export async function resumenPorCorredor(): Promise<ResumenCorredor[]> {
  return sql<ResumenCorredor[]>`
    WITH vigentes AS (
      SELECT e.id, e.severidad,
             CASE WHEN e.corredores IS NULL OR cardinality(e.corredores) = 0
                  THEN ARRAY[NULL]::text[]
                  ELSE e.corredores END AS corredores
      FROM events e
      WHERE ${eventoEstaPasando('e')}
    )
    SELECT
      c AS corredor,
      COUNT(*)::int AS vigentes,
      COUNT(*) FILTER (WHERE v.severidad = 'baja')::int    AS baja,
      COUNT(*) FILTER (WHERE v.severidad = 'media')::int   AS media,
      COUNT(*) FILTER (WHERE v.severidad = 'alta')::int    AS alta,
      COUNT(*) FILTER (WHERE v.severidad = 'critica')::int AS critica,
      COUNT(*) FILTER (WHERE v.severidad IS NULL)::int     AS sin_severidad
    FROM vigentes v, unnest(v.corredores) AS c
    GROUP BY c
    ORDER BY c NULLS LAST
  `;
}

export type EventoGrave = {
  id: number;
  tipo: string;
  severidad: string | null;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  provincia: string | null;
  localidad: string | null;
  naturaleza_ventana: string;
  ocurrido_desde: Date | null;
  ultima_actualizacion: Date;
};

/** Los eventos vigentes más graves (crítica > alta > media > baja). */
export async function eventosMasGraves(limite = 3): Promise<EventoGrave[]> {
  return sql<EventoGrave[]>`
    SELECT
      e.id::int          AS id,
      e.tipo::text       AS tipo,
      e.severidad::text  AS severidad,
      e.ruta,
      e.km_desde::float8 AS km_desde,
      e.km_hasta::float8 AS km_hasta,
      e.provincia,
      e.localidad,
      e.naturaleza_ventana::text AS naturaleza_ventana,
      e.ocurrido_desde,
      e.ultima_actualizacion
    FROM events e
    WHERE ${eventoEstaPasando('e')}
    ORDER BY
      CASE e.severidad
        WHEN 'critica' THEN 4
        WHEN 'alta'    THEN 3
        WHEN 'media'   THEN 2
        WHEN 'baja'    THEN 1
        ELSE 0
      END DESC,
      e.ultima_actualizacion DESC
    LIMIT ${limite}
  `;
}

export type ResumenProximos = {
  cantidad: number;
  anunciados: number;
  pronosticados: number;
  proximo_desde: Date | null;
  proximo_tipo: string | null;
  proximo_ruta: string | null;
  proximo_localidad: string | null;
  proximo_naturaleza: string | null;
  vencidos_con_inicio_futuro: number;
};

/**
 * Lo que todavía no pasó: eventos cuya ventana declarada empieza en el futuro.
 * Se usa `ocurrido_desde` (con `vigencia_desde` como respaldo histórico).
 */
export async function resumenProximos(): Promise<ResumenProximos> {
  const rows = await sql<ResumenProximos[]>`
    WITH futuros AS (
      SELECT e.*, COALESCE(e.ocurrido_desde, e.vigencia_desde) AS inicio
      FROM events e
      WHERE COALESCE(e.ocurrido_desde, e.vigencia_desde) > now()
        AND e.estado NOT IN ('desmentido', 'vencido')
      ORDER BY COALESCE(e.ocurrido_desde, e.vigencia_desde)
    )
    SELECT
      (SELECT COUNT(*)::int FROM futuros)          AS cantidad,
      (SELECT COUNT(*)::int FROM futuros
        WHERE naturaleza_ventana = 'anunciada')    AS anunciados,
      (SELECT COUNT(*)::int FROM futuros
        WHERE naturaleza_ventana = 'pronosticada') AS pronosticados,
      (SELECT inicio FROM futuros LIMIT 1)         AS proximo_desde,
      (SELECT tipo::text FROM futuros LIMIT 1)     AS proximo_tipo,
      (SELECT ruta FROM futuros LIMIT 1)           AS proximo_ruta,
      (SELECT localidad FROM futuros LIMIT 1)      AS proximo_localidad,
      (SELECT naturaleza_ventana::text FROM futuros LIMIT 1) AS proximo_naturaleza,
      (SELECT COUNT(*)::int FROM events e
        WHERE COALESCE(e.ocurrido_desde, e.vigencia_desde) > now()
          AND e.estado = 'vencido')                AS vencidos_con_inicio_futuro
  `;
  return (
    rows[0] ?? {
      cantidad: 0,
      anunciados: 0,
      pronosticados: 0,
      proximo_desde: null,
      proximo_tipo: null,
      proximo_ruta: null,
      proximo_localidad: null,
      proximo_naturaleza: null,
      vencidos_con_inicio_futuro: 0,
    }
  );
}

// ------------------------------------------ Naturaleza y frescura del dato

export type ResumenNaturaleza = {
  observada: number;
  anunciada: number;
  pronosticada: number;
  desconocida: number;
  frescos_6h: number;
  viejos_24h: number;
  sin_ruta: number;
  sin_provincia: number;
  mas_reciente: Date | null;
};

/**
 * Cuántos eventos vigentes son hechos, anuncios o pronósticos, y cuán fresco
 * es el dato. Sin esto la UI trata igual lo que está pasando y lo que se
 * anunció para dentro de tres días.
 */
export async function resumenNaturaleza(): Promise<ResumenNaturaleza> {
  const rows = await sql<ResumenNaturaleza[]>`
    SELECT
      COUNT(*) FILTER (WHERE naturaleza_ventana = 'observada')::int     AS observada,
      COUNT(*) FILTER (WHERE naturaleza_ventana = 'anunciada')::int     AS anunciada,
      COUNT(*) FILTER (WHERE naturaleza_ventana = 'pronosticada')::int  AS pronosticada,
      COUNT(*) FILTER (WHERE naturaleza_ventana = 'desconocida')::int   AS desconocida,
      COUNT(*) FILTER (
        WHERE ultima_actualizacion >= now() - interval '6 hours')::int  AS frescos_6h,
      COUNT(*) FILTER (
        WHERE ultima_actualizacion <  now() - interval '24 hours')::int AS viejos_24h,
      COUNT(*) FILTER (WHERE ruta IS NULL)::int      AS sin_ruta,
      COUNT(*) FILTER (WHERE provincia IS NULL)::int AS sin_provincia,
      MAX(ultima_actualizacion) AS mas_reciente
    FROM events
    WHERE ${eventoEstaPasando()}
  `;
  return (
    rows[0] ?? {
      observada: 0,
      anunciada: 0,
      pronosticada: 0,
      desconocida: 0,
      frescos_6h: 0,
      viejos_24h: 0,
      sin_ruta: 0,
      sin_provincia: 0,
      mas_reciente: null,
    }
  );
}

// ------------------------------------------------ Territorio: provincia/ruta

export type FilaTerritorio = {
  clave: string | null;
  vigentes: number;
  graves: number;
  futuros: number;
  ultima_actualizacion: Date | null;
};

/**
 * Eventos vigentes agrupados por provincia. A escala nacional el corredor
 * dejó de ser el eje: los tres corredores cubren una fracción del país.
 */
export async function resumenPorProvincia(
  limite = 12,
): Promise<FilaTerritorio[]> {
  return sql<FilaTerritorio[]>`
    SELECT
      e.provincia AS clave,
      COUNT(*)::int AS vigentes,
      COUNT(*) FILTER (WHERE e.severidad IN ('alta', 'critica'))::int AS graves,
      COUNT(*) FILTER (
        WHERE COALESCE(e.ocurrido_desde, e.vigencia_desde) > now())::int AS futuros,
      MAX(e.ultima_actualizacion) AS ultima_actualizacion
    FROM events e
    WHERE ${eventoEstaPasando('e')}
    GROUP BY e.provincia
    ORDER BY COUNT(*) DESC, e.provincia NULLS LAST
    LIMIT ${limite}
  `;
}

/** Eventos vigentes agrupados por ruta (los pasos fronterizos no tienen). */
export async function resumenPorRuta(limite = 12): Promise<FilaTerritorio[]> {
  return sql<FilaTerritorio[]>`
    SELECT
      e.ruta AS clave,
      COUNT(*)::int AS vigentes,
      COUNT(*) FILTER (WHERE e.severidad IN ('alta', 'critica'))::int AS graves,
      COUNT(*) FILTER (
        WHERE COALESCE(e.ocurrido_desde, e.vigencia_desde) > now())::int AS futuros,
      MAX(e.ultima_actualizacion) AS ultima_actualizacion
    FROM events e
    WHERE ${eventoEstaPasando('e')} AND e.ruta IS NOT NULL
    GROUP BY e.ruta
    ORDER BY COUNT(*) DESC, e.ruta
    LIMIT ${limite}
  `;
}

/** Cuántos eventos vigentes son pasos fronterizos (no tienen ruta ni km). */
export type ResumenFronteras = {
  cerrados: number;
  con_demora: number;
  provincias: number;
};

export async function resumenFronteras(): Promise<ResumenFronteras> {
  const rows = await sql<ResumenFronteras[]>`
    SELECT
      COUNT(*) FILTER (WHERE tipo = 'frontera_cerrada')::int AS cerrados,
      COUNT(*) FILTER (WHERE tipo = 'frontera_demora')::int  AS con_demora,
      COUNT(DISTINCT provincia)::int                         AS provincias
    FROM events
    WHERE ${eventoEstaPasando()}
      AND tipo IN ('frontera_cerrada', 'frontera_demora')
  `;
  return rows[0] ?? { cerrados: 0, con_demora: 0, provincias: 0 };
}

// ------------------------------------------------------------ Aparcaderos

export type FilaAparcadero = {
  id: number;
  capa: string;
  nombre: string;
  ubicacion_texto: string | null;
  ruta: string | null;
  km: number | null;
  provincia: string | null;
  capacidad: number | null;
  aparcados: number | null;
  libre: number | null;
  ocupacion_pct: number | null;
  actualizado: Date | null;
};

/**
 * Playas de camiones con su última lectura conocida.
 *
 * La tabla guarda una fila por (capa, id_externo, actualizado): se toma la más
 * reciente de cada playa con `DISTINCT ON`. La ocupación se muestra SIEMPRE
 * junto a `actualizado`, porque los datos más nuevos tienen más de un año.
 */
export async function listarAparcaderos(): Promise<FilaAparcadero[]> {
  return sql<FilaAparcadero[]>`
    SELECT * FROM (
      SELECT DISTINCT ON (a.capa, a.id_externo)
        a.id::int AS id,
        a.capa,
        a.nombre,
        a.ubicacion_texto,
        a.ruta,
        a.km::float8 AS km,
        a.provincia,
        a.capacidad,
        a.aparcados,
        a.libre,
        a.ocupacion_pct::float8 AS ocupacion_pct,
        a.actualizado
      FROM aparcaderos a
      ORDER BY a.capa, a.id_externo, a.actualizado DESC NULLS LAST
    ) t
    ORDER BY t.actualizado DESC NULLS LAST, t.nombre
  `;
}

// ------------------------------------------------- Detalle de un evento

export type ObservacionDetalle = {
  id: number;
  raw_document_id: number | null;
  fuente_nombre: string | null;
  fuente_clave: string | null;
  tipo: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  provincia: string | null;
  localidad: string | null;
  severidad: string | null;
  descripcion_original: string;
  extraido_por: string;
  modelo_llm: string | null;
  confianza_extraccion: number | null;
  vigencia_desde: Date | null;
  vigencia_hasta: Date | null;
  ocurrido_desde: Date | null;
  ocurrido_hasta: Date | null;
  publicado_en: Date | null;
  naturaleza_ventana: string;
  creado_en: Date;
};

export async function obtenerEvento(id: number): Promise<FilaEvento | null> {
  const rows = await sql<FilaEvento[]>`
    SELECT ${CAMPOS_EVENTO}
    FROM events e
    WHERE e.id = ${id}
  `;
  return rows[0] ?? null;
}

export async function listarObservacionesDeEvento(
  eventoId: number,
): Promise<ObservacionDetalle[]> {
  return sql<ObservacionDetalle[]>`
    SELECT
      o.id::int             AS id,
      o.raw_document_id::int AS raw_document_id,
      s.nombre                      AS fuente_nombre,
      s.clave                       AS fuente_clave,
      o.tipo::text                  AS tipo,
      o.ruta,
      o.km_desde::float8            AS km_desde,
      o.km_hasta::float8            AS km_hasta,
      o.provincia,
      o.localidad,
      o.severidad::text             AS severidad,
      o.descripcion_original,
      o.extraido_por::text          AS extraido_por,
      o.modelo_llm,
      o.confianza_extraccion::float8 AS confianza_extraccion,
      o.vigencia_desde,
      o.vigencia_hasta,
      o.ocurrido_desde,
      o.ocurrido_hasta,
      o.publicado_en,
      o.naturaleza_ventana::text    AS naturaleza_ventana,
      o.creado_en
    FROM observations o
    LEFT JOIN sources s ON s.id = o.source_id
    WHERE o.event_id = ${eventoId}
    ORDER BY o.creado_en DESC
  `;
}

export type ObservacionConEvento = ObservacionDetalle & { event_id: number };

export async function listarObservacionesDeEventos(
  eventoIds: number[],
): Promise<ObservacionConEvento[]> {
  if (eventoIds.length === 0) return [];
  return sql<ObservacionConEvento[]>`
    SELECT
      o.id::int             AS id,
      o.event_id::int       AS event_id,
      o.raw_document_id::int AS raw_document_id,
      s.nombre                      AS fuente_nombre,
      s.clave                       AS fuente_clave,
      o.tipo::text                  AS tipo,
      o.ruta,
      o.km_desde::float8            AS km_desde,
      o.km_hasta::float8            AS km_hasta,
      o.provincia,
      o.localidad,
      o.severidad::text             AS severidad,
      o.descripcion_original,
      o.extraido_por::text          AS extraido_por,
      o.modelo_llm,
      o.confianza_extraccion::float8 AS confianza_extraccion,
      o.vigencia_desde,
      o.vigencia_hasta,
      o.ocurrido_desde,
      o.ocurrido_hasta,
      o.publicado_en,
      o.naturaleza_ventana::text    AS naturaleza_ventana,
      o.creado_en
    FROM observations o
    LEFT JOIN sources s ON s.id = o.source_id
    WHERE o.event_id = ANY (${eventoIds}::bigint[])
    ORDER BY o.creado_en DESC
  `;
}

// --------------------------------------------- Revisiones de un evento

/**
 * Historial de un evento (`event_revisiones`, migración 053): qué afirmaba el
 * sistema sobre él en cada momento.
 *
 * `events` se actualiza en su lugar, así que la ficha del evento sólo muestra
 * el AHORA. Esto muestra el antes: si entró como corte parcial y tres horas
 * después pasó a total, acá se ve el salto y a qué hora. La pantalla de
 * amenazas ya mostraba su historial; los eventos no tenían el equivalente.
 *
 * `motivo` importa leerlo: `backfill` es una reconstrucción de la migración
 * (los valores de hoy proyectados hacia atrás, no un estado observado) y
 * `reproceso` es un cambio nuestro de lectura sobre el mismo documento, no un
 * cambio del mundo.
 */
export type FilaRevision = {
  id: number;
  conocido_desde: Date;
  conocido_hasta: Date | null;
  motivo: string;
  campos_cambiados: string[];
  ingestion_run_id: number | null;
  tipo: string;
  severidad: string | null;
  estado: string;
  naturaleza_ventana: string;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  confianza: number;
  probabilidad_ocurrencia: number | null;
  cantidad_fuentes: number;
  contradicho: boolean;
  vigencia_desde: Date | null;
  vigencia_hasta: Date | null;
  ocurrido_desde: Date | null;
  ocurrido_hasta: Date | null;
  publicado_en: Date | null;
  ultima_actualizacion: Date;
};

export async function listarRevisionesDeEvento(
  eventoId: number,
  limite = 50,
): Promise<FilaRevision[]> {
  return sql<FilaRevision[]>`
    SELECT
      r.id::int                        AS id,
      r.conocido_desde,
      r.conocido_hasta,
      r.motivo::text                   AS motivo,
      r.campos_cambiados,
      r.ingestion_run_id::int          AS ingestion_run_id,
      r.tipo::text                     AS tipo,
      r.severidad::text                AS severidad,
      r.estado::text                   AS estado,
      r.naturaleza_ventana::text       AS naturaleza_ventana,
      r.ruta,
      r.km_desde::float8               AS km_desde,
      r.km_hasta::float8               AS km_hasta,
      r.confianza::float8              AS confianza,
      r.probabilidad_ocurrencia::float8 AS probabilidad_ocurrencia,
      r.cantidad_fuentes,
      r.contradicho,
      r.vigencia_desde,
      r.vigencia_hasta,
      r.ocurrido_desde,
      r.ocurrido_hasta,
      r.publicado_en,
      r.ultima_actualizacion
    FROM event_revisiones r
    WHERE r.event_id = ${eventoId}
    ORDER BY r.conocido_desde DESC
    LIMIT ${limite}
  `;
}

// ------------------------------------------------------ Documento crudo

export type DocumentoCrudo = {
  id: number;
  fuente_nombre: string | null;
  fuente_clave: string | null;
  url: string | null;
  contenido_hash: string;
  contenido_texto: string | null;
  contenido_binario_path: string | null;
  capturado_en: Date;
  content_type: string | null;
  metadatos: unknown;
  ingestion_run_id: number | null;
};

export async function obtenerDocumentoCrudo(
  id: number,
): Promise<DocumentoCrudo | null> {
  const rows = await sql<DocumentoCrudo[]>`
    SELECT
      d.id::int AS id,
      s.nombre AS fuente_nombre,
      s.clave  AS fuente_clave,
      d.url,
      d.contenido_hash,
      d.contenido_texto,
      d.contenido_binario_path,
      d.capturado_en,
      d.content_type,
      d.metadatos,
      d.ingestion_run_id::int AS ingestion_run_id
    FROM raw_documents d
    LEFT JOIN sources s ON s.id = d.source_id
    WHERE d.id = ${id}
  `;
  return rows[0] ?? null;
}

// ------------------------------------------------------------- Mapa





export type ServicioCerca = {
  id: number;
  categoria: string;
  nombre: string;
  telefono: string | null;
  localidad: string | null;
  direccion: string | null;
  atencion_24h: boolean | null;
  camas: number | null;
  actualizado_en: Date | null;
  distancia_m: number;
};

/**
 * Tope de distancia del panel "Servicios cerca", en metros.
 *
 * El mismo criterio que `RADIO_TRAMO_SERVICIO_M` en el cargador: a más de
 * 25 km el servicio ya no es el que llega primero, y listarlo daría una
 * sensación de cobertura que no existe.
 */
export const TOPE_SERVICIOS_CERCA_M = 25_000;

/**
 * Los servicios de emergencia más cercanos a un evento, por categoría.
 *
 * Es CONTEXTO: no afecta la severidad, ni la confianza, ni la amenaza del
 * tramo. Sólo dice qué hay cerca.
 *
 * La ausencia se publica: si no hay ninguno a menos de `TOPE_SERVICIOS_CERCA_M`
 * la UI dice "ninguno a menos de X km" en vez de dejar el panel vacío, que se
 * leería como "no se buscó".
 *
 * `ST_DWithin` sobre `geography` **sin cast** (el cast anula el índice GiST) y
 * un `LATERAL` por categoría: son tres barridas de índice, no un producto
 * cartesiano contra las 4.893 filas.
 */
export async function serviciosCercaDeEvento(
  eventoId: number,
  porCategoria = 3,
  topeM: number = TOPE_SERVICIOS_CERCA_M,
): Promise<{ tiene_geometria: boolean; servicios: ServicioCerca[] }> {
  // "Sin geometría" y "no hay ninguno cerca" son dos respuestas distintas y la
  // UI las dice distinto: la primera es que no se pudo buscar, la segunda es un
  // hallazgo. Colapsarlas en una lista vacía convertiría un no-medido en un
  // cero, que es exactamente lo que el proyecto no hace en ninguna métrica.
  const conGeom = await sql<{ tiene: boolean }[]>`
    SELECT (geom IS NOT NULL) AS tiene FROM events WHERE id = ${eventoId}
  `;
  if (!conGeom[0]?.tiene) return { tiene_geometria: false, servicios: [] };

  const rows = await sql<ServicioCerca[]>`
    WITH e AS (
      SELECT geom FROM events WHERE id = ${eventoId} AND geom IS NOT NULL
    ),
    categorias AS (
      SELECT unnest(enum_range(NULL::categoria_servicio)) AS categoria
    )
    SELECT s.id, s.categoria::text AS categoria, s.nombre, s.telefono,
           s.localidad, s.direccion, s.atencion_24h, s.camas, s.actualizado_en,
           s.distancia_m
    FROM e
    CROSS JOIN categorias c
    CROSS JOIN LATERAL (
      SELECT x.id, x.categoria, x.nombre, x.telefono, x.localidad, x.direccion,
             x.atencion_24h, x.camas, x.actualizado_en,
             ST_Distance(x.geom, e.geom)::float8 AS distancia_m
      FROM servicios_emergencia x
      WHERE x.visto_hasta IS NULL
        AND x.categoria = c.categoria
        AND ST_DWithin(x.geom, e.geom, ${topeM})
      ORDER BY x.geom <-> e.geom
      LIMIT ${porCategoria}
    ) s
    ORDER BY s.categoria, s.distancia_m
  `;
  return { tiene_geometria: true, servicios: rows };
}

export type FilaMedicionAhora = {
  fenomeno: string;
  senal: string;
  rol: string | null;
  tramos: number;
  magnitud_max: number | null;
  peor_nivel: string | null;
  umbral: string | null;
  calculado: Date | null;
};

/**
 * Qué están MIDIENDO las fuentes ahora mismo, por fenómeno y señal.
 *
 * **El hueco que llena.** El dashboard mostraba `events` y `amenazas` y nada
 * más: ninguna de las 13 capas de medición aparecía en ninguna pantalla. Y la
 * medición es un cuarto de lo que sostiene cada número del motor —258.058 filas
 * de `amenaza_evidencia` contra 285.032 de hechos reportados—, así que quien
 * miraba un 0,42 no tenía forma de ver de qué estaba hecho.
 *
 * El dato ya existía en `amenaza_evidencia.detalle`: `magnitud` (cuánto midió),
 * `umbral_aplicado` (contra qué se compara) y `nivel_intensidad` (en qué escala
 * del SMN cayó). Faltaba la pantalla, no el dato.
 *
 * **Qué NO es esto.** No es "lo que está pasando en la ruta": es lo que las
 * fuentes midieron y con qué lo comparó el motor. Una medición sobre umbral no
 * es un corte — es la razón por la que el motor sospecha que puede haberlo. La
 * UI tiene que decirlo con esas palabras.
 *
 * Se filtra por `aporte > 0` a propósito: una señal que se leyó y no aportó
 * nada (magnitud por debajo del umbral) no es lo que hay que mirar ahora.
 * `evento_*` queda afuera porque eso ya lo muestra el feed, y también lo que
 * no es una medición: `prior_crecida` (climatología, sin rol a propósito según
 * `reglas_probabilidad.yaml`), `alerta_smn` (un aviso publicado es un hecho
 * reportado) y cualquier lectura a la que el motor no le reconoce rol. Hasta
 * el 2026-08-19 la climatología figuraba como «crecida · prior_crecida · ina ·
 * 632 tramos» bajo el título "lo que las fuentes midieron".
 *
 * `calculado` es `max(evaluado_en)`: cuándo el MOTOR miró la
 * medición, no cuándo se midió. La pantalla lo rotula así.
 */
export async function medicionAhora(
  ventanaHoras = 24,
): Promise<FilaMedicionAhora[]> {
  return sql<FilaMedicionAhora[]>`
    WITH av AS (${vigentesDeVentana(ventanaHoras)})
    SELECT ae.fenomeno,
           ae.senal,
           ae.rol,
           count(DISTINCT av.tramo_id)::int                        AS tramos,
           round(max((ae.detalle->>'magnitud')::numeric), 1)::float8 AS magnitud_max,
           max(ae.detalle->>'nivel_intensidad')                    AS peor_nivel,
           max(ae.detalle->>'umbral_aplicado')                     AS umbral,
           max(av.evaluado_en)                                     AS calculado
      FROM av
      JOIN amenaza_evidencia ae ON ae.amenaza_id = av.id
     WHERE ae.aporte > 0
       AND ae.senal NOT LIKE 'evento_%'
       AND ae.fenomeno IS NOT NULL
       -- Sólo mediciones con una mirada declarada sobre el hecho de hoy:
       -- rol NULL es como el motor dice "esto no es una mirada independiente"
       -- (climatología, foco que se sospecha antorcha), y alerta_smn es un
       -- aviso publicado, no algo medido. Ver la nota de la función.
       AND ae.rol IS NOT NULL
       AND ae.senal NOT IN ('prior_crecida', 'alerta_smn')
     GROUP BY 1, 2, 3
     ORDER BY 4 DESC
  `;
}

// -------------------------------------------------------- Salud fuentes

export type FilaFuente = {
  id: number;
  clave: string;
  nombre: string;
  tipo: string;
  categoria_confianza: string;
  activa: boolean;
  motivo_desactivacion: string | null;
  corredores: string[];
  frecuencia_minutos: number;
  run_iniciada_en: Date | null;
  run_terminada_en: Date | null;
  run_estado: string | null;
  run_items_encontrados: number | null;
  run_items_nuevos: number | null;
  run_items_repetidos: number | null;
  run_duracion_ms: number | null;
  run_error: string | null;
  /** Pausa AUTOMÁTICA y TEMPORAL del cortacircuito (migración 082), distinta
   * de `activa` (apagado humano/permanente): `true` sólo si `pausada_hasta`
   * está seteada y todavía no venció. */
  pausada: boolean;
  pausada_hasta: Date | null;
  pausada_motivo: string | null;
  /** ¿Se puede usar este dato para vender un producto? (migración 085).
   * `"desconocido"` es el DEFAULT y NO significa "permitido": significa "no
   * relevado" — ver `docs/licencias_fuentes.md`. */
  reuso_comercial: "permitido" | "prohibido" | "requiere_autorizacion" | "desconocido";
  /** `max(raw_documents.capturado_en)` de esta fuente; `null` si nunca trajo nada. */
  ultimo_crudo_en: Date | null;
  /** Corridas con `estado = 'ok'` en las últimas 24 h. */
  runs_ok_24h: number;
  /** Corre, no falla, y hace más de `max(3 ciclos, 12 h)` que no trae nada
   * nuevo — no es error, es la señal que escondió el bug de hash de `rutas_ra`
   * (68 h). El piso de 12 h existe porque con 3 ciclos a secas la regla marcaba
   * 7 de 36 fuentes (medido 2026-08-18): `inpres` cada 15 min no tiene un sismo
   * cada 45 min, ni `smn_cap` un aviso nuevo. Una marca que grita seguido se
   * deja de mirar. La MISMA regla vive en `cli.py sources list`. */
  estancada: boolean;
};

/** Una fila por fuente + su última corrida (LATERAL). */
export async function listarFuentes(): Promise<FilaFuente[]> {
  return sql<FilaFuente[]>`
    SELECT
      s.id::int AS id,
      s.clave,
      s.nombre,
      s.tipo::text                AS tipo,
      s.categoria_confianza::text AS categoria_confianza,
      s.activa,
      s.motivo_desactivacion,
      s.corredores,
      s.frecuencia_minutos,
      u.iniciada_en       AS run_iniciada_en,
      u.terminada_en      AS run_terminada_en,
      u.estado::text      AS run_estado,
      u.items_encontrados AS run_items_encontrados,
      u.items_nuevos      AS run_items_nuevos,
      u.items_repetidos   AS run_items_repetidos,
      u.duracion_ms       AS run_duracion_ms,
      u.error_mensaje     AS run_error,
      (s.pausada_hasta IS NOT NULL AND s.pausada_hasta > now()) AS pausada,
      s.pausada_hasta,
      s.pausada_motivo,
      s.reuso_comercial,
      c.ultimo_crudo_en,
      c.runs_ok_24h,
      (
        s.activa
        AND s.frecuencia_minutos < 1440
        AND c.runs_ok_24h > 0
        AND (
          c.ultimo_crudo_en IS NULL
          OR c.ultimo_crudo_en < now() - make_interval(mins => GREATEST(3 * s.frecuencia_minutos, 720))
        )
      ) AS estancada
    FROM sources s
    LEFT JOIN LATERAL (
      SELECT r.iniciada_en, r.terminada_en, r.estado, r.items_encontrados,
             r.items_nuevos, r.items_repetidos, r.duracion_ms, r.error_mensaje
      FROM ingestion_runs r
      WHERE r.source_id = s.id
      ORDER BY r.iniciada_en DESC
      LIMIT 1
    ) u ON true
    LEFT JOIN LATERAL (
      SELECT
        (SELECT max(capturado_en) FROM raw_documents WHERE source_id = s.id) AS ultimo_crudo_en,
        (
          SELECT count(*)::int FROM ingestion_runs r
          WHERE r.source_id = s.id
            AND r.estado = 'ok'
            AND r.iniciada_en > now() - interval '24 hours'
        ) AS runs_ok_24h
    ) c ON true
    ORDER BY s.activa DESC, s.nombre
  `;
}

export type MetricasFuente = {
  source_id: number;
  runs_24h: number;
  fallidas_24h: number;
  runs_mes: number;
  costo_mes: number;
};

/**
 * Agregados por fuente: fallas de 24 h, corridas y costo LLM del mes ART.
 *
 * Una corrida cuenta como FALLA si `estado IN ('parcial','error')` o si dejó
 * `error_mensaje`. Antes solo contaba `estado = 'error'` y las `parcial`
 * figuraban como sanas en todas las métricas, que es exactamente al revés de
 * lo que conviene: una corrida parcial **perdió documentos** y se disfraza de
 * ok, mientras que el error franco al menos se ve. El caso que esto tiene que
 * evitar es que una fuente como `tiepre` del SMN pierda días enteros de datos
 * sin que el tablero diga nada.
 */
export async function metricasPorFuente(): Promise<MetricasFuente[]> {
  return sql<MetricasFuente[]>`
    SELECT
      s.id::int AS source_id,
      COUNT(r.id) FILTER (
        WHERE r.iniciada_en >= now() - interval '24 hours')::int AS runs_24h,
      COUNT(r.id) FILTER (
        WHERE r.iniciada_en >= now() - interval '24 hours'
          AND (r.estado IN ('parcial', 'error')
               OR r.error_mensaje IS NOT NULL))::int AS fallidas_24h,
      COUNT(r.id) FILTER (WHERE r.iniciada_en >= ${MES_ART})::int AS runs_mes,
      COALESCE(SUM(r.costo_llm_usd) FILTER (
        WHERE r.iniciada_en >= ${MES_ART}), 0)::float8 AS costo_mes
    FROM sources s
    LEFT JOIN ingestion_runs r ON r.source_id = s.id
    GROUP BY s.id
  `;
}

export type CorridaSparkline = {
  source_id: number;
  iniciada_en: Date;
  estado: string | null;
  duracion_ms: number | null;
};

/** Últimas 20 corridas por fuente, en orden cronológico (para el sparkline). */
export async function ultimasCorridas(): Promise<CorridaSparkline[]> {
  return sql<CorridaSparkline[]>`
    SELECT source_id::int AS source_id, iniciada_en, estado, duracion_ms
    FROM (
      SELECT r.source_id, r.iniciada_en, r.estado::text AS estado, r.duracion_ms,
             row_number() OVER (PARTITION BY r.source_id
                                ORDER BY r.iniciada_en DESC) AS orden
      FROM ingestion_runs r
    ) t
    WHERE t.orden <= 20
    ORDER BY source_id, iniciada_en
  `;
}

export type ContadorApi = {
  source_clave: string;
  periodo: string;
  llamadas: number;
  tope: number | null;
};

export async function contadoresApiDelPeriodo(): Promise<ContadorApi[]> {
  return sql<ContadorApi[]>`
    SELECT source_clave, periodo, llamadas, tope
    FROM api_call_counters
    WHERE periodo = to_char(now() AT TIME ZONE 'America/Argentina/Buenos_Aires', 'YYYY-MM')
  `;
}

export type FalloParseo = {
  fuente: string;
  fingerprint_forma: string;
  version_parser: string;
  documentos: number;
  intentos: number;
  desde: Date;
  hasta: Date;
};

/**
 * Fallos de parseo pendientes (DLQ, migración 079), agrupados por forma de
 * payload igual que `incidentes_drift` (migración 084) — un cambio de forma
 * que rompe el parser en 96 corridas por día tiene que verse como UNA fila
 * acá, no como 96. `resuelto` no se trae: la vista ya filtra por eso.
 */
export async function listarFallosParseo(): Promise<FalloParseo[]> {
  return sql<FalloParseo[]>`
    SELECT fuente, fingerprint_forma, version_parser, documentos, intentos, desde, hasta
    FROM incidentes_drift
    WHERE NOT resuelto
    ORDER BY hasta DESC
    LIMIT 50
  `;
}

// ------------------------------------------------------ Cola de revisión

/**
 * Tope de la cola de revisión. Se exporta porque la pantalla tiene que poder
 * decir «100 de N» en vez de «100 pendientes», que es el tope disfrazado de
 * total (el badge de la navegación contaba sin tope y decía 982).
 */
export const TOPE_PENDIENTES_REVISION = 100;

/**
 * La cola de revisión humana, con lo ABIERTO primero.
 *
 * El criterio de entrada (confianza entre 0,30 y 0,70 o estado dudoso, sin
 * revisar) no mira el estado, así que la cola se llena de `vencido`: el
 * 2026-08-19 eran 680 de 978. Un veredicto sobre un hecho ya cerrado sigue
 * sirviendo —mide si la fuente acertó, que es de lo que se trata— pero no es
 * lo que hay que mirar primero, y ordenados por `ultima_actualizacion` los
 * cerrados recientes empujaban a los activos fuera de las 100 filas.
 */
export async function listarPendientesRevision(): Promise<FilaEvento[]> {
  return sql<FilaEvento[]>`
    SELECT ${CAMPOS_EVENTO}
    FROM events e
    WHERE ((e.confianza BETWEEN 0.3 AND 0.7) OR e.estado = 'dudoso')
      AND e.revisado_por_humano = false
    ORDER BY (e.estado IN ('activo', 'dudoso')) DESC,
             e.ultima_actualizacion DESC
    LIMIT ${TOPE_PENDIENTES_REVISION}
  `;
}

export async function guardarVeredictoEnDb(
  eventoId: number,
  veredicto: "correcto" | "incorrecto" | "no_es_vial",
  notas: string | null,
) {
  await sql`
    UPDATE events
    SET veredicto_humano    = ${veredicto}::veredicto_humano,
        notas_revision      = ${notas},
        revisado_por_humano = true,
        revisado_en         = now(),
        estado = CASE WHEN ${veredicto}::text IN ('incorrecto', 'no_es_vial')
                      THEN 'desmentido'::estado_evento
                      ELSE estado END
    WHERE id = ${eventoId}
  `;
}

// ------------------------------------------------------------ Métricas

export type EventosPorDiaTipo = { dia: string; tipo: string; cantidad: number };

export async function eventosPorDiaYTipo(
  dias: number,
): Promise<EventosPorDiaTipo[]> {
  return sql<EventosPorDiaTipo[]>`
    SELECT
      to_char(e.primera_vez_visto AT TIME ZONE 'America/Argentina/Buenos_Aires',
              'YYYY-MM-DD') AS dia,
      e.tipo::text          AS tipo,
      COUNT(*)::int         AS cantidad
    FROM events e
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    GROUP BY 1, 2
    ORDER BY 1, 2
  `;
}

export type EventosPorCorredor = {
  corredor: string;
  cantidad: number;
  activos: number;
  criticos: number;
};

export async function eventosPorCorredor(
  dias: number,
): Promise<EventosPorCorredor[]> {
  return sql<EventosPorCorredor[]>`
    SELECT
      c            AS corredor,
      COUNT(*)::int AS cantidad,
      COUNT(*) FILTER (WHERE e.estado = 'activo')::int AS activos,
      COUNT(*) FILTER (WHERE e.severidad IN ('alta', 'critica'))::int AS criticos
    FROM events e, unnest(e.corredores) AS c
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    GROUP BY c
    ORDER BY c
  `;
}

export type EventosPorEje = {
  clave: string | null;
  cantidad: number;
  activos: number;
  criticos: number;
};

export type EventosPorProvincia = {
  /** El ranking. `clave` nunca es `null`: lo desconocido no compite acá. */
  filas: (EventosPorEje & { clave: string })[];
  /** Eventos del rango que no se pudieron ubicar en ninguna provincia. */
  sin_provincia: number;
  /** Eventos que suman en MÁS DE UNA provincia (por eso el ranking no totaliza). */
  en_varias: number;
  /** Eventos del rango, para poder leer los dos números de arriba contra algo. */
  total: number;
};

/**
 * Eventos del rango por provincia (eje territorial a escala nacional).
 *
 * TRES DECISIONES, y las tres cambian el número que sale:
 *
 * 1. **La provincia sale de la GEOMETRÍA, no del texto de la fuente.** Se
 *    resuelve por `evento_tramo` → `red_vial.provincia`, que la migración 095
 *    calculó contra los polígonos del IGN (20.282 de 20.345 tramos). El
 *    `events.provincia` que escribe cada fuente queda de reserva, sólo para los
 *    eventos sin tramo matcheado. Motivo medido el 2026-08-20: leyendo el texto
 *    a secas, **615 de 1.171 eventos de 30 días quedaban en `NULL`** —y los 615
 *    TENÍAN geometría—, así que "sin dato" no era un hueco de datos sino un
 *    join que nadie hacía. Con la geometría bajan a **39**. Además el texto
 *    trae 30 vocabularios distintos para 24 provincias (`Neuquen`/`Neuquén`,
 *    `Rio Negro`, `CABA`, tres grafías de Tierra del Fuego), y normalizarlos a
 *    mano es una lista que se desactualiza; el polígono no.
 *
 * 2. **Un evento suma en CADA provincia que toca.** Los avisos del SMN son
 *    polígonos sobre las 168 zonas del organismo y esas zonas cruzan límites
 *    provinciales a propósito (el SMN distingue cordillera de llanura DENTRO de
 *    una provincia). Clavarles una sola sería inventar un recorte que la fuente
 *    no hizo. Consecuencia que hay que decir en pantalla: **la suma del ranking
 *    es mayor que el total de eventos** — 346 de 1.172 tocan más de una, hasta 4.
 *
 * 3. **Lo desconocido no entra al ranking**, viaja aparte en `sin_provincia`.
 *    Un `NULL` graficado como una barra más competía en un Top 6 contra
 *    provincias reales y ganaba: 615 contra un máximo de 65, o sea el gráfico
 *    no decía nada del territorio. Un desconocido es una nota al pie sobre la
 *    cobertura, no una categoría.
 */
export async function eventosPorProvincia(
  dias: number,
  limite = 12,
): Promise<EventosPorProvincia> {
  const [fila] = await sql<
    {
      filas: (EventosPorEje & { clave: string })[];
      sin_provincia: number;
      en_varias: number;
      total: number;
    }[]
  >`
    WITH ev AS (
      SELECT id, provincia, estado, severidad
        FROM events
       WHERE primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    ),
    -- Una fila por (evento, provincia) distinta que tocan sus tramos.
    geo AS (
      SELECT et.event_id, r.provincia
        FROM evento_tramo et
        JOIN red_vial r ON r.id = et.tramo_id
       WHERE et.event_id IN (SELECT id FROM ev)
         AND r.provincia IS NOT NULL
       GROUP BY 1, 2
    ),
    res AS (
      SELECT ev.id, ev.estado, ev.severidad,
             COALESCE(g.provincia, ev.provincia) AS provincia
        FROM ev
        LEFT JOIN geo g ON g.event_id = ev.id
    ),
    por_evento AS (
      SELECT id, count(*) FILTER (WHERE provincia IS NOT NULL) AS provincias
        FROM res GROUP BY id
    )
    SELECT
      (SELECT COALESCE(jsonb_agg(to_jsonb(t)), '[]'::jsonb) FROM (
         SELECT provincia                                                AS clave,
                COUNT(DISTINCT id)::int                                  AS cantidad,
                COUNT(DISTINCT id) FILTER (WHERE estado = 'activo')::int AS activos,
                COUNT(DISTINCT id) FILTER (WHERE severidad IN ('alta', 'critica'))::int AS criticos
           FROM res
          WHERE provincia IS NOT NULL
          GROUP BY provincia
          ORDER BY COUNT(DISTINCT id) DESC, provincia
          LIMIT ${limite}
       ) t)                                                              AS filas,
      (SELECT count(*)::int FROM por_evento WHERE provincias = 0)        AS sin_provincia,
      (SELECT count(*)::int FROM por_evento WHERE provincias > 1)        AS en_varias,
      (SELECT count(*)::int FROM ev)                                     AS total
  `;
  return fila ?? { filas: [], sin_provincia: 0, en_varias: 0, total: 0 };
}

/** Eventos del rango por ruta. */
export async function eventosPorRuta(
  dias: number,
  limite = 12,
): Promise<EventosPorEje[]> {
  return sql<EventosPorEje[]>`
    SELECT
      e.ruta AS clave,
      COUNT(*)::int AS cantidad,
      COUNT(*) FILTER (WHERE e.estado = 'activo')::int AS activos,
      COUNT(*) FILTER (WHERE e.severidad IN ('alta', 'critica'))::int AS criticos
    FROM events e
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
      AND e.ruta IS NOT NULL
    GROUP BY e.ruta
    ORDER BY COUNT(*) DESC, e.ruta
    LIMIT ${limite}
  `;
}

export type MetricaAnticipacion = {
  evaluados: number;
  anticipados: number;
  horas_promedio: number | null;
  horas_mediana: number | null;
  horas_max: number | null;
};

/**
 * Anticipación: cuántas horas ANTES de que empiece el fenómeno nos enteramos.
 * Fórmula: `ocurrido_desde − primera_vez_visto`.
 *
 * Universo: solo observaciones con `naturaleza_ventana` `anunciada` o
 * `pronosticada`, las únicas donde la fuente dice cuándo VA A pasar algo que
 * todavía no pasó. Se excluyen a propósito:
 *   - `observada`: el fenómeno ya está pasando cuando lo vemos.
 *   - `desconocida`: solo hay fecha del parte (`publicado_en`); restarla mide
 *     el lag de publicación, no anticipación. Mezclar ambas cosas era lo que
 *     hacía la versión vieja de esta métrica (con `vigencia_desde`) y por eso
 *     daba 0,4 %.
 *
 * El filtro va a nivel OBSERVACIÓN, no `events.naturaleza_ventana`: un evento
 * sostenido por varias fuentes consolida la naturaleza más fuerte, y si una
 * fuente en tiempo real se suma a una alerta pronosticada, el evento queda
 * `observada` y se perdería la anticipación que sí aportó el pronóstico.
 * Es el mismo cálculo que `cli.py stats`.
 */
export async function metricaAnticipacion(
  dias: number,
): Promise<MetricaAnticipacion> {
  const rows = await sql<MetricaAnticipacion[]>`
    WITH candidatos AS (
      SELECT e.id,
             e.primera_vez_visto,
             MIN(o.ocurrido_desde) AS ocurrido_desde
      FROM events e
      JOIN observations o ON o.event_id = e.id
      WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
        AND o.ocurrido_desde IS NOT NULL
        AND o.naturaleza_ventana IN ('anunciada', 'pronosticada')
      GROUP BY e.id, e.primera_vez_visto
    ),
    horas AS (
      SELECT *,
             EXTRACT(epoch FROM ocurrido_desde - primera_vez_visto) / 3600.0 AS h
      FROM candidatos
    )
    SELECT
      COUNT(*)::int                                  AS evaluados,
      COUNT(*) FILTER (WHERE h > 0)::int             AS anticipados,
      AVG(h) FILTER (WHERE h > 0)::float8            AS horas_promedio,
      (percentile_cont(0.5) WITHIN GROUP (ORDER BY h)
        FILTER (WHERE h > 0))::float8                AS horas_mediana,
      MAX(h) FILTER (WHERE h > 0)::float8            AS horas_max
    FROM horas
  `;
  return (
    rows[0] ?? {
      evaluados: 0,
      anticipados: 0,
      horas_promedio: null,
      horas_mediana: null,
      horas_max: null,
    }
  );
}

export type EventosPorNaturaleza = {
  naturaleza: string;
  cantidad: number;
  con_ventana: number;
};

/** Cuántos eventos del rango declara cada naturaleza (para leer la métrica). */
export async function eventosPorNaturaleza(
  dias: number,
): Promise<EventosPorNaturaleza[]> {
  return sql<EventosPorNaturaleza[]>`
    SELECT
      e.naturaleza_ventana::text AS naturaleza,
      COUNT(*)::int AS cantidad,
      COUNT(*) FILTER (WHERE e.ocurrido_desde IS NOT NULL)::int AS con_ventana
    FROM events e
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    GROUP BY 1
    ORDER BY 2 DESC
  `;
}

export type BinConfianza = { bin: number; cantidad: number };

export async function histogramaConfianza(dias: number): Promise<BinConfianza[]> {
  return sql<BinConfianza[]>`
    SELECT
      LEAST(width_bucket(e.confianza::float8, 0, 1, 10), 10)::int AS bin,
      COUNT(*)::int AS cantidad
    FROM events e
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    GROUP BY 1
    ORDER BY 1
  `;
}

export type TasaAcierto = {
  revisados: number;
  correctos: number;
  incorrectos: number;
  no_viales: number;
};

export async function tasaDeAcierto(dias: number): Promise<TasaAcierto> {
  const rows = await sql<TasaAcierto[]>`
    SELECT
      COUNT(*)::int AS revisados,
      COUNT(*) FILTER (WHERE e.veredicto_humano = 'correcto')::int AS correctos,
      COUNT(*) FILTER (WHERE e.veredicto_humano = 'incorrecto')::int AS incorrectos,
      COUNT(*) FILTER (WHERE e.veredicto_humano = 'no_es_vial')::int AS no_viales
    FROM events e
    WHERE e.revisado_por_humano = true
      AND e.revisado_en >= now() - (${dias}::int * interval '1 day')
  `;
  return rows[0] ?? { revisados: 0, correctos: 0, incorrectos: 0, no_viales: 0 };
}

export type CostoDelMes = { costo_llm_usd: number; corridas: number };

export async function costoDelMes(): Promise<CostoDelMes> {
  const rows = await sql<CostoDelMes[]>`
    SELECT
      COALESCE(SUM(r.costo_llm_usd), 0)::float8 AS costo_llm_usd,
      COUNT(*)::int AS corridas
    FROM ingestion_runs r
    WHERE r.iniciada_en >= ${MES_ART}
  `;
  return rows[0] ?? { costo_llm_usd: 0, corridas: 0 };
}

export type ResumenGeneral = {
  total: number;
  activos: number;
  futuros: number;
  pendientes_revision: number;
};

export async function resumenGeneral(dias: number): Promise<ResumenGeneral> {
  const rows = await sql<ResumenGeneral[]>`
    SELECT
      COUNT(*) FILTER (
        WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day'))::int AS total,
      COUNT(*) FILTER (WHERE e.estado = 'activo')::int AS activos,
      COUNT(*) FILTER (
        WHERE COALESCE(e.ocurrido_desde, e.vigencia_desde) > now())::int AS futuros,
      COUNT(*) FILTER (
        WHERE ((e.confianza BETWEEN 0.3 AND 0.7) OR e.estado = 'dudoso')
          AND e.revisado_por_humano = false)::int AS pendientes_revision
    FROM events e
  `;
  return (
    rows[0] ?? { total: 0, activos: 0, futuros: 0, pendientes_revision: 0 }
  );
}

export type PendientesRevision = {
  /** Todo lo que cumple el criterio de entrada, cerrados incluidos. */
  total: number;
  /** Los que todavía están abiertos (`activo`/`dudoso`): lo que el badge cuenta. */
  abiertos: number;
};

/**
 * Cuánta cola de revisión hay, separando lo abierto de lo ya cerrado.
 *
 * El badge de la navegación mostraba el total (982) y `/revision` mostraba el
 * largo de la página (100): dos números distintos para lo mismo, y ninguno de
 * los dos era la cantidad de casos que piden atención hoy. El badge pasa a
 * contar `abiertos` (298 el 2026-08-19) porque es lo que se puede ir a hacer;
 * el total sigue disponible y la pantalla lo dice.
 */
export async function contarPendientesRevision(): Promise<PendientesRevision> {
  const [fila] = await sql<PendientesRevision[]>`
    SELECT
      COUNT(*)::int AS total,
      COUNT(*) FILTER (WHERE e.estado IN ('activo', 'dudoso'))::int AS abiertos
    FROM events e
    WHERE ((e.confianza BETWEEN 0.3 AND 0.7) OR e.estado = 'dudoso')
      AND e.revisado_por_humano = false
  `;
  return fila ?? { total: 0, abiertos: 0 };
}

// ==========================================================================
// AMENAZAS — la inferencia nuestra (tabla `amenazas`, migración 030)
// ==========================================================================
//
// Sección aparte de la de eventos y a propósito: una `amenaza` NO es un hecho
// reportado. Ninguna consulta de acá abajo toca `events` como si fuera lo
// mismo; los eventos aparecen solo como EVIDENCIA de una amenaza, colgados de
// `amenaza_evidencia`.

/** La vista 148 comparte con el motor la vigencia de cada par tramo y ventana. */
function vigentesDeVentana(ventana: number) {
  return sql`
    SELECT id, tramo_id, ventana_horas, calculado_en, desde, hasta,
           evaluado_en, vigente_hasta,
           probabilidad, estado, forzada_por_cierre, cobertura_degradada,
           senales_nombres, version_reglas, exposicion, vulnerabilidad, riesgo
      FROM amenazas_vigentes
     WHERE ventana_horas = ${ventana}
  `;
}

export type FilaAmenaza = {
  id: number;
  tramo_id: number;
  ruta: string;
  km_desde: number;
  km_hasta: number;
  provincia: string | null;
  jurisdiccion: string | null;
  ventana_horas: number;
  probabilidad: number;
  estado: string;
  forzada_por_cierre: boolean;
  /**
   * Alguna fuente que alimenta esta amenaza estaba ciega al calcularla
   * (migración 072). **`null` no es `false`**: significa que nadie evaluó la
   * cobertura, y "no miramos si estábamos mirando" no es "estábamos mirando".
   *
   * Está en el LISTADO y no sólo en el detalle desde la migración 083: la vista
   * `amenazas_vigentes` no exponía la columna, así que un operador que escaneaba
   * la lista no tenía forma de ver cuáles filas se calcularon a ciegas — tenía
   * que abrir cada una. Hoy hay 113 vigentes marcadas.
   */
  cobertura_degradada: boolean | null;
  /** Solo los nombres de las señales; el desglose completo va en el detalle. */
  senales: string[];
  desde: Date;
  hasta: Date;
  calculado_en: Date;
  evaluado_en: Date;
  vigente_hasta: Date | null;
  vigencia: "vigente" | "desactualizada" | "retirada" | "reemplazada" |
    "sin_senal" | "evidencia_superada" | "futura";
  /**
   * Inicio de la racha actual en este estado (ver nota en la consulta). En el
   * LISTADO (`listarAmenazas`) sólo se calcula para las filas que lo muestran
   * —no-INFO o forzadas por cierre—; para las INFO vale `calculado_en`.
   */
  estado_desde: Date;
  version_reglas: string;
  // ---------------------------------------------------------------------
  // RIESGO = probabilidad × exposición × vulnerabilidad (doctrina OMM).
  // ---------------------------------------------------------------------
  // Tres campos SEPARADOS de `probabilidad` y de `estado`, y así tienen que
  // seguir. `probabilidad` significa P(tramo no transitable) y es lo único
  // verificable contra la realidad; el riesgo es un índice de PRIORIDAD.
  // `null` en `exposicion` significa "no sabemos cuánto transita por acá", que
  // NO es cero: el tramo se ordena por probabilidad y la pantalla lo dice.
  exposicion: number | null;
  vulnerabilidad: number | null;
  riesgo: number | null;
  /** TMDA (veh/día) de la sección que contiene al tramo, si hay estación. */
  tmda: number | null;
  tmda_anio: number | null;
};

/**
 * Desde cuándo el tramo está en su estado actual.
 *
 * `amenazas` es un registro de cambios: solo se inserta cuando el estado o la
 * probabilidad se movieron, más un latido cada 12 h. Entonces "desde cuándo"
 * no es `calculado_en` de la última fila (eso sería "cuándo lo miramos por
 * última vez") sino el principio de la RACHA: la primera corrida en la que el
 * tramo entró a este estado y no volvió a salir. Se calcula buscando la última
 * corrida en que estuvo en otro estado y tomando la primera posterior.
 *
 * Con una sola corrida en la tabla devuelve `calculado_en`, y está bien: no hay
 * historia con la cual decir otra cosa. La pantalla avisa cuántas corridas hay.
 */
const ESTADO_DESDE = sql`
  COALESCE((
    SELECT min(h.calculado_en)
      FROM amenazas h
     WHERE h.tramo_id = v.tramo_id
       AND h.ventana_horas = v.ventana_horas
       AND h.estado = v.estado
       AND h.calculado_en <= v.calculado_en
       AND h.calculado_en > COALESCE((
             SELECT max(h2.calculado_en)
               FROM amenazas h2
              WHERE h2.tramo_id = v.tramo_id
                AND h2.ventana_horas = v.ventana_horas
                AND h2.calculado_en < v.calculado_en
                AND h2.estado <> v.estado
           ), '-infinity'::timestamptz)
  ), v.calculado_en)
`;

/**
 * `ESTADO_DESDE` sólo donde la pantalla lo muestra.
 *
 * La subconsulta correlacionada de arriba cuesta dos búsquedas por fila, y el
 * listado de una ventana son ~14.000 filas de las cuales ~13.800 son INFO: la
 * `TablaInformativas` no muestra "en este estado desde", así que se estaba
 * pagando el 98 % del cálculo por nada. Medido el 2026-08-19: 7,3 s con la
 * expresión para todas las filas, 1,3 s sin ella. `CASE` en Postgres evalúa
 * la rama perezosamente, así que las INFO no ejecutan la subconsulta; para
 * ellas vale `calculado_en` (el mismo valor de reserva que ya usaba el
 * `COALESCE`).
 */
const ESTADO_DESDE_SI_SE_MUESTRA = sql`
  CASE WHEN v.estado <> 'INFO' OR v.forzada_por_cierre
       THEN ${ESTADO_DESDE}
       ELSE v.calculado_en END
`;

/**
 * Nombres de las señales que aportaron, sin traerse el jsonb entero.
 *
 * Es una COLUMNA (`amenazas.senales_nombres`, migración 116) y no
 * `jsonb_object_keys(v.senales)`: expandir las claves al leer costaba 2 de los
 * 3,2 s de `listarAmenazas` —un SubPlan por fila, 15.024 veces, cada una
 * rematerializando un jsonb de 1,5 kB para sacarle una clave—. Ver la nota
 * larga de la migración.
 *
 * ⚠️ Desde la migración 141 ya NO es una columna generada: la mantiene el
 * trigger `tr_amenazas_derivadas`. El cambio no es cosmético —es lo que
 * permite vaciar `senales` de los INFO viejos sin perder los nombres—, y tiene
 * una consecuencia visible acá: una fila puede tener nombres de señal y el
 * jsonb `senales` VACÍO. Eso NO significa "no hubo señales", significa "la
 * explicación se purgó". `/amenazas/[id]` lo dice con esas palabras.
 */
const NOMBRES_SENALES = sql`COALESCE(v.senales_nombres, ARRAY[]::text[])`;

/**
 * Las tres columnas de la doctrina OMM, siempre juntas y siempre después de la
 * probabilidad.
 *
 * No es una preferencia de orden: `probabilidad` significa P(tramo no
 * transitable) y es lo único verificable contra la realidad; `riesgo` es un
 * índice de PRIORIDAD que además mezcla cuánto transita por ahí. Van separadas
 * en el tipo, separadas en la consulta y separadas en la pantalla, para que
 * nadie las lea como la misma cosa.
 *
 * `riesgo` es `null` exactamente cuando `exposicion` es `null` (lo garantiza un
 * CHECK en la migración 056): sin dato de tránsito no hay prioridad que
 * calcular, y eso NO es prioridad cero.
 */
const RIESGO = sql`
  v.exposicion::float8     AS exposicion,
  v.vulnerabilidad::float8 AS vulnerabilidad,
  v.riesgo::float8         AS riesgo,
  r.tmda::int              AS tmda,
  r.tmda_anio::int         AS tmda_anio
`;

/**
 * Estado actual de todos los tramos con al menos una señal, para una ventana.
 *
 * Se trae la ventana entera (≈14.000 filas) y se agrupa en el servidor: son
 * filas chicas (sin el jsonb de señales) y agrupar por ruta y por tramos
 * contiguos en SQL sería mucho menos legible que hacerlo en TypeScript.
 *
 * Se computa la duración del estado sólo para las filas que la muestran.
 */
export async function listarAmenazas(ventana: number): Promise<FilaAmenaza[]> {
  return sql<FilaAmenaza[]>`
    WITH vig AS (${vigentesDeVentana(ventana)})
    SELECT
      v.id::int                 AS id,
      v.tramo_id::int           AS tramo_id,
      r.ruta,
      r.km_desde::float8        AS km_desde,
      r.km_hasta::float8        AS km_hasta,
      r.provincia,
      r.jurisdiccion,
      v.ventana_horas,
      v.probabilidad::float8    AS probabilidad,
      v.estado::text            AS estado,
      v.forzada_por_cierre,
      v.cobertura_degradada,
      ${NOMBRES_SENALES}        AS senales,
      v.desde,
      v.hasta,
      v.calculado_en, v.evaluado_en, v.vigente_hasta, 'vigente' AS vigencia,
      ${ESTADO_DESDE_SI_SE_MUESTRA} AS estado_desde,
      v.version_reglas,
      ${RIESGO}
    FROM vig v
    JOIN red_vial r ON r.id = v.tramo_id
    ORDER BY r.ruta, r.km_desde
  `;
}

export type CoberturaExposicion = {
  tramos: number;
  con_tmda: number;
  km_oficial: number;
  anio: number | null;
};

/**
 * Cuánto de la red tiene dato de tránsito. Se consulta y no se escribe a mano
 * en el texto de la pantalla a propósito: un cartel que dice «cubre el 16,7 %»
 * mientras la base cubre otra cosa es peor que no decir nada, porque el lector
 * no tiene forma de saber cuál de los dos está viejo.
 *
 * `km_oficial` viaja porque es el TECHO estructural: el aforo se mapea por
 * progresiva y la red provincial no tiene progresiva oficial (migración 024).
 */
export async function coberturaExposicion(): Promise<CoberturaExposicion> {
  const filas = await sql<CoberturaExposicion[]>`
    SELECT count(*)::int                            AS tramos,
           count(tmda)::int                         AS con_tmda,
           count(*) FILTER (WHERE km_oficial)::int  AS km_oficial,
           max(tmda_anio)::int                      AS anio
      FROM red_vial
  `;
  return filas[0] ?? { tramos: 0, con_tmda: 0, km_oficial: 0, anio: null };
}

export type MetaAmenazas = {
  corridas: number;
  primera: Date | null;
  ultima: Date | null;
  version_reglas: string | null;
  dias_historia: number;
  vigente_hasta: Date | null;
  evaluados: number | null;
  sin_resultado: number | null;
};

/**
 * Cuánta historia hay detrás de la pantalla. Es lo que permite decir en la UI
 * "esto se calculó una sola vez" en vez de fingir una serie temporal.
 *
 * Se llama en `/amenazas` y en CADA `/amenazas/[id]`, así que tiene que ser
 * barata. La versión anterior —`count(DISTINCT calculado_en) … WHERE
 * ventana_horas = N` sobre la tabla entera— recorría `ix_amenazas_calculado_en`
 * al revés descartando 570.000 filas por filtro: 7–9 s por llamada el
 * 2026-08-19, y creciendo linealmente con la tabla (110–215 k filas/día),
 * rumbo al `statement_timeout` de 30 s en ~2 semanas.
 *
 * Ahora recorre las CORRIDAS, no las filas: un "loose index scan" recursivo
 * sobre `ix_amenazas_ventana_calculado_en (ventana_horas, calculado_en)`
 * (migración 104) que salta de un `calculado_en` distinto al siguiente —una
 * búsqueda por corrida, ~150 hoy— y `min`/`max` por los extremos del mismo
 * índice. El costo es función del número de corridas, que crece de a ~40 por
 * día, no del número de filas. Postgres 17 no hace este salto solo (el skip
 * scan nativo llega en 18); de ahí la recursión explícita.
 */
export async function metaAmenazas(ventana: number): Promise<MetaAmenazas> {
  const filas = await sql<
    {
      corridas: number;
      primera: Date | null;
      ultima: Date | null;
      version_reglas: string | null;
      vigente_hasta: Date | null;
      evaluados: number | null;
      sin_resultado: number | null;
    }[]
  >`
    WITH RECURSIVE corridas AS (
      (SELECT a.calculado_en
         FROM amenazas a
        WHERE a.ventana_horas = ${ventana}
        ORDER BY a.calculado_en
        LIMIT 1)
      UNION ALL
      SELECT (SELECT a.calculado_en
                FROM amenazas a
               WHERE a.ventana_horas = ${ventana}
                 AND a.calculado_en > c.calculado_en
               ORDER BY a.calculado_en
               LIMIT 1)
        FROM corridas c
       WHERE c.calculado_en IS NOT NULL
    ), completas AS (
      SELECT calculado_en AS instante FROM corridas WHERE calculado_en <= statement_timestamp()
      UNION
      SELECT evaluado_en FROM motor_ventanas
       WHERE ventana_horas = ${ventana} AND evaluado_en <= statement_timestamp()
    ), resumen AS (
      SELECT count(*)::int AS corridas, min(instante) AS primera, max(instante) AS ultima
        FROM completas
    )
    SELECT r.*, m.vigente_hasta, m.tramos_evaluados AS evaluados,
           m.tramos_evaluados - m.con_resultado AS sin_resultado,
           coalesce(m.version_reglas, (
             SELECT a.version_reglas FROM amenazas a WHERE a.ventana_horas = ${ventana}
               AND a.calculado_en = r.ultima LIMIT 1
           )) AS version_reglas
      FROM resumen r LEFT JOIN ultima_evaluacion_ventana m
        ON m.ventana_horas = ${ventana} AND m.evaluado_en = r.ultima
  `;
  const f = filas[0];
  const dias =
    f?.primera && f?.ultima
      ? (new Date(f.ultima).getTime() - new Date(f.primera).getTime()) / 86_400_000
      : 0;
  return {
    corridas: f?.corridas ?? 0,
    primera: f?.primera ?? null,
    ultima: f?.ultima ?? null,
    version_reglas: f?.version_reglas ?? null,
    dias_historia: dias,
    vigente_hasta: f?.vigente_hasta ?? null,
    evaluados: f?.evaluados ?? null,
    sin_resultado: f?.sin_resultado ?? null,
  };
}

export type AmenazaDetalle = FilaAmenaza & {
  /** El jsonb completo: `{senal: {aporte, veces, detalles: [...]}}`. */
  senales_detalle: Record<string, unknown>;
  /** `{base, factor, tope, motivos: [...], exposicion, exposicion_desconocida}`. */
  riesgo_detalle: Record<string, unknown>;
  /**
   * De qué está hecha la amenaza (migración 061) y con qué ojos se la miró
   * (migración 072, clave `cobertura`).
   */
  procedencia: Record<string, unknown>;
  /**
   * `true` = alguna fuente de estas señales llevaba demasiados ciclos sin
   * correr. **No cambia el estado ni la probabilidad.** `null` = no evaluado
   * (fila anterior a la migración 072), que NO es "cobertura sana".
   */
  cobertura_degradada: boolean | null;
};

export async function obtenerAmenaza(
  id: number,
): Promise<AmenazaDetalle | null> {
  const filas = await sql<AmenazaDetalle[]>`
    WITH vig AS (SELECT * FROM amenazas WHERE id = ${id})
    SELECT
      v.id::int              AS id,
      v.tramo_id::int        AS tramo_id,
      r.ruta,
      r.km_desde::float8     AS km_desde,
      r.km_hasta::float8     AS km_hasta,
      r.provincia,
      r.jurisdiccion,
      v.ventana_horas,
      v.probabilidad::float8 AS probabilidad,
      v.estado::text         AS estado,
      v.forzada_por_cierre,
      v.cobertura_degradada,
      ${NOMBRES_SENALES}     AS senales,
      v.senales              AS senales_detalle,
      v.riesgo_detalle,
      v.procedencia,
      coalesce(actual.evaluado_en, v.desde) AS desde,
      coalesce(actual.horizonte_hasta, v.hasta) AS hasta,
      v.calculado_en, coalesce(actual.evaluado_en, v.calculado_en) AS evaluado_en,
      actual.vigente_hasta, coalesce(actual.vigencia, 'reemplazada') AS vigencia,
      ${ESTADO_DESDE}        AS estado_desde,
      v.version_reglas,
      ${RIESGO}
    FROM vig v
    JOIN red_vial r ON r.id = v.tramo_id
    LEFT JOIN estado_actual_tramo actual ON actual.tramo_id = v.tramo_id
      AND actual.ventana_horas = v.ventana_horas AND actual.amenaza_id = v.id
  `;
  return filas[0] ?? null;
}

/** El mismo tramo en las otras ventanas: la misma evidencia leída a otro plazo. */
export async function amenazasDelTramo(
  tramoId: number,
): Promise<FilaAmenaza[]> {
  return sql<FilaAmenaza[]>`
    WITH vig AS (
      SELECT * FROM amenazas_vigentes WHERE tramo_id = ${tramoId}
    )
    SELECT
      v.id::int              AS id,
      v.tramo_id::int        AS tramo_id,
      r.ruta,
      r.km_desde::float8     AS km_desde,
      r.km_hasta::float8     AS km_hasta,
      r.provincia,
      r.jurisdiccion,
      v.ventana_horas,
      v.probabilidad::float8 AS probabilidad,
      v.estado::text         AS estado,
      v.forzada_por_cierre,
      v.cobertura_degradada,
      ${NOMBRES_SENALES}     AS senales,
      v.desde,
      v.hasta,
      v.calculado_en, v.evaluado_en, v.vigente_hasta, 'vigente' AS vigencia,
      ${ESTADO_DESDE}        AS estado_desde,
      v.version_reglas,
      ${RIESGO}
    FROM vig v
    JOIN red_vial r ON r.id = v.tramo_id
    ORDER BY v.ventana_horas
  `;
}

export type FilaEvidencia = {
  id: number;
  senal: string;
  aporte: number | null;
  detalle: Record<string, unknown>;
  /** FK viva. En NULL si la observación/evento se borró en un reproceso. */
  event_id: number | null;
  observation_id: number | null;
  /** Id que la corrida dejó anotado en `detalle`, exista o no todavía. */
  event_id_declarado: number | null;
  observation_id_declarado: number | null;
  /** Datos del evento HOY, si todavía existe; si no, todo en null. */
  evento_id: number | null;
  evento_tipo: string | null;
  evento_estado: string | null;
  evento_ruta: string | null;
  evento_km_desde: number | null;
  evento_km_hasta: number | null;
  evento_resumen: string | null;
  evento_confianza: number | null;
  evento_visto: Date | null;
  /**
   * La VERSIÓN del evento que el motor usó (`amenaza_evidencia.event_revision_id`,
   * migración 054). `null` = la fila es anterior a la 054, o la señal no nace
   * de un reporte. `revision_motivo = 'backfill'` NO es un estado observado:
   * lo reconstruyó la migración 053 con los valores de entonces.
   */
  revision_id: number | null;
  revision_motivo: string | null;
  revision_desde: Date | null;
  revision_tipo: string | null;
  revision_estado: string | null;
  revision_severidad: string | null;
  revision_ruta: string | null;
  revision_km_desde: number | null;
  revision_km_hasta: number | null;
  revision_confianza: number | null;
  obs_id: number | null;
  raw_document_id: number | null;
  descripcion_original: string | null;
  fuente_nombre: string | null;
  fuente_clave: string | null;
};

/**
 * La cadena de trazabilidad de una amenaza: señal → aporte → evento →
 * observación → documento crudo.
 *
 * Las FK pueden estar en NULL (migración 035: `reprocess` borra observaciones y
 * eventos huérfanos, y las FK son `ON DELETE SET NULL` para que la fila de
 * evidencia sobreviva con su aporte). Por eso se busca el evento por
 * `COALESCE(FK, el id anotado en detalle)`: si el evento sigue vivo se lo
 * muestra, y si ya no existe la pantalla lo dice en lugar de ocultar el hueco.
 *
 * DOS EVENTOS, NO UNO. `events` se actualiza EN SU LUGAR: un corte que entró
 * como `corte_parcial` media y hoy es `corte_total` alta sigue teniendo el
 * mismo `id`. Mostrar sólo el JOIN por `event_id` es contestar «¿sobre qué se
 * calculó esto?» con el evento de HOY —la fuga de información futura que la
 * migración 054 existe para cerrar—. Por eso viajan las dos versiones,
 * rotuladas: la de `event_revisiones` apuntada por `event_revision_id` es la
 * que el motor tuvo enfrente («al calcular»), y la de `events` es el estado de
 * hoy, que sirve para ver si el hecho cambió después. La revisión sobrevive
 * incluso a que `event_id` quede en NULL, así que hay filas con versión usada
 * y sin evento vivo.
 */
export async function listarEvidenciaDeAmenaza(
  amenazaId: number,
): Promise<FilaEvidencia[]> {
  return sql<FilaEvidencia[]>`
    WITH ev AS (
      SELECT
        ae.*,
        CASE WHEN jsonb_typeof(ae.detalle -> 'event_id') = 'number'
             THEN (ae.detalle ->> 'event_id')::bigint END AS ev_declarado,
        CASE WHEN jsonb_typeof(ae.detalle -> 'observation_ids' -> 0) = 'number'
             THEN (ae.detalle -> 'observation_ids' ->> 0)::bigint END AS obs_declarada
      FROM amenaza_evidencia ae
      WHERE ae.amenaza_id = ${amenazaId}
    )
    SELECT
      ev.id::int                    AS id,
      ev.senal,
      ev.aporte::float8             AS aporte,
      ev.detalle,
      ev.event_id::int              AS event_id,
      ev.observation_id::int        AS observation_id,
      ev.ev_declarado::int          AS event_id_declarado,
      ev.obs_declarada::int         AS observation_id_declarado,
      e.id::int                     AS evento_id,
      e.tipo::text                  AS evento_tipo,
      e.estado::text                AS evento_estado,
      e.ruta                        AS evento_ruta,
      e.km_desde::float8            AS evento_km_desde,
      e.km_hasta::float8            AS evento_km_hasta,
      e.resumen                     AS evento_resumen,
      e.confianza::float8           AS evento_confianza,
      e.primera_vez_visto           AS evento_visto,
      r.id::int                     AS revision_id,
      r.motivo::text                AS revision_motivo,
      r.conocido_desde              AS revision_desde,
      r.tipo::text                  AS revision_tipo,
      r.estado::text                AS revision_estado,
      r.severidad::text             AS revision_severidad,
      r.ruta                        AS revision_ruta,
      r.km_desde::float8            AS revision_km_desde,
      r.km_hasta::float8            AS revision_km_hasta,
      r.confianza::float8           AS revision_confianza,
      o.id::int                     AS obs_id,
      o.raw_document_id::int        AS raw_document_id,
      o.descripcion_original,
      s.nombre                      AS fuente_nombre,
      s.clave                       AS fuente_clave
    FROM ev
    LEFT JOIN events e
      ON e.id = COALESCE(ev.event_id, ev.ev_declarado)
    -- La versión que el motor usó. Es un dato guardado, no un cruce por
    -- timestamp: sobrevive a que event_id se pierda (migración 054).
    LEFT JOIN event_revisiones r
      ON r.id = ev.event_revision_id
    LEFT JOIN observations o
      ON o.id = COALESCE(ev.observation_id, ev.obs_declarada)
    LEFT JOIN sources s ON s.id = o.source_id
    ORDER BY ev.aporte DESC NULLS LAST, ev.id
  `;
}

/** Historial de la inferencia sobre este tramo y ventana (para el backtest). */
export async function historialAmenaza(
  tramoId: number,
  ventana: number,
  limite = 20,
): Promise<
  {
    id: number;
    calculado_en: Date;
    probabilidad: number;
    estado: string;
    forzada_por_cierre: boolean;
  }[]
> {
  return sql`
    SELECT
      id::int                AS id,
      calculado_en,
      probabilidad::float8   AS probabilidad,
      estado::text           AS estado,
      forzada_por_cierre
    FROM amenazas
    WHERE tramo_id = ${tramoId} AND ventana_horas = ${ventana}
    ORDER BY calculado_en DESC
    LIMIT ${limite}
  ` as unknown as Promise<
    {
      id: number;
      calculado_en: Date;
      probabilidad: number;
      estado: string;
      forzada_por_cierre: boolean;
    }[]
  >;
}

// ---------------------------------------------------------- Cobertura

/**
 * Tablero de cobertura (vistas `cobertura_red` y `cobertura_fuentes`, migración
 * 039). No mide eventos: mide **con qué datos contamos** sobre la red vial y
 * qué tan al día está cada fuente. Es el tablero de progreso del plan: cada
 * capa faltante es una celda que se va a llenar cuando entre la fuente que le
 * corresponde.
 *
 * `cobertura_red` tiene ~20.000 filas (una por tramo), así que nunca se lee
 * completa: siempre agregada acá, en SQL.
 */

export type ResumenCoberturaRed = {
  tramos: number;
  km_totales: number;
  con_geom: number;
  con_mojones: number;
  con_clima: number;
  con_tmda: number;
  con_senal: number;
  km_oficial: number;
  con_eventos_cerca: number;
  con_amenazas: number;
  capas_promedio: number;
  tramos_sin_ninguna_capa: number;
  rutas: number;
};

export type CoberturaPorRuta = {
  ruta: string;
  tramos: number;
  km: number;
  con_geom: number;
  con_mojones: number;
  con_clima: number;
  con_senal: number;
  capas_promedio: number;
};

export type CoberturaPorProvincia = {
  provincia: string | null;
  tramos: number;
  con_geom: number;
  con_mojones: number;
  con_clima: number;
  con_senal: number;
  capas_promedio: number;
};

export type CoberturaDeLaRed = {
  resumen: ResumenCoberturaRed;
  peoresRutas: CoberturaPorRuta[];
  porProvincia: CoberturaPorProvincia[];
};

/**
 * Los tres cortes de `cobertura_red` —total, peores rutas y por provincia— en
 * UNA sola consulta.
 *
 * POR QUÉ UNA Y NO TRES
 * ---------------------
 * Eran tres funciones y tres round trips, y las tres leían la misma vista. Como
 * `cobertura_red` no es una tabla sino cinco agregaciones sobre `red_vial`,
 * `mojones_km`, `puntos_clima` y `amenazas`, pedirla tres veces la CALCULA tres
 * veces; y como la página las lanzaba con `Promise.all`, las tres copias
 * competían entre sí por la misma CPU y los mismos 128 MB de `shared_buffers`.
 * Medido: ~2,5 s + 1,8 s + 1,8 s de trabajo para tres lecturas del mismo
 * conjunto de 20.345 filas. El `MATERIALIZED` del CTE es lo que garantiza que se
 * calcule una vez: sin él Postgres inlinea la vista en cada subconsulta y
 * volvemos a las tres pasadas, dentro de una sola consulta.
 *
 * Se devuelven los conteos crudos (no los porcentajes) para que la página pueda
 * mostrar "14.849 de 20.345" junto al porcentaje: un porcentaje solo esconde el
 * tamaño del denominador.
 *
 * `km_totales` sale de `km_hasta - km_desde` y es kilometraje declarado del
 * tramo, no longitud de la geometría: hay tramos sin `geom` que igual aportan
 * km, y usar `ST_Length` los borraría del denominador justo cuando lo que se
 * quiere medir es cuánto falta.
 *
 * `peoresRutas`: el `HAVING COUNT(*) >= minimoTramos` no es cosmético. Hay
 * ~1.070 rutas y la cola larga son ramales de 2 o 3 tramos que siempre dan
 * cobertura 1,00 y coparían el ranking sin decir nada; con el piso quedan ~180 y
 * arriba aparecen corredores reales (RP75, RP72, RN22) donde el hueco sí
 * importa. El empate se resuelve por cantidad de tramos DESC: entre dos rutas
 * igual de mal cubiertas, primero la más grande.
 *
 * `porProvincia`: `provincia` queda nullable a propósito. Hoy 13.886 de 20.345
 * tramos no la tienen cargada, y ese "sin provincia" es en sí mismo un hueco de
 * datos que la página tiene que mostrar, no filtrar.
 *
 * El resultado viaja como jsonb y no como tres result sets porque postgres.js
 * devuelve un solo cursor por consulta. Ninguna de las tres agregaciones lleva
 * fechas, así que no hay tipo que se pierda en el viaje por JSON.
 *
 * PLANIFICADOR: por qué esta consulta fuerza `enable_nestloop = off`
 * ---------------------------------------------------------------------
 * El párrafo de arriba ("2,5 s + 1,8 s + 1,8 s") medía el costo de repetir la
 * vista tres veces, no el costo de la vista en sí — y la vista sola se volvió
 * el problema real. `EXPLAIN (ANALYZE, BUFFERS)` contra la base real
 * (2026-08-19) mostró **38,6-38,9 s** para esta consulta ya con el
 * `MATERIALIZED` puesto, muy por encima del `statement_timeout` de 30 s
 * (`db/migrations/102_statement_timeout.sql`). La causa no son los tres
 * agregados de arriba (esos tardan milisegundos): es el CTE `con_clima` DENTRO
 * de la vista `cobertura_red` (`ST_DWithin(rv.geom, p.geom, 30000)` contra
 * `puntos_clima`). El planificador estima 7 filas para ese semi-join —el
 * estimador de selectividad de PostGIS para `ST_DWithin` en un `EXISTS` es
 * conocidamente malo, y ni `ANALYZE red_vial`/`puntos_clima` (probado, las dos
 * tablas nunca se habían analizado) lo corrige— cuando en la práctica matchea
 * 20.282 de 20.345 tramos. Con esa subestimación de ~2.900× arma un NESTED
 * LOOP LEFT JOIN entre esas 20.282 filas y las 20.345 de `red_vial`: ~412
 * millones de comparaciones descartadas, y ahí se va casi todo el tiempo. Con
 * `enable_nestloop = off` el semi-join interno de `con_clima` sigue usando el
 * índice `ix_puntos_clima_geom` (ahí un nested loop indexado es correcto y
 * Postgres lo conserva), pero el JOIN externo contra `red_vial` pasa a hash y
 * la consulta completa baja a **7,2-8,0 s** reproducibles, mismos números de
 * salida. Igual que en `coberturaFenomenoRol`: `SET LOCAL` scoped a esta
 * transacción, nunca a la conexión, y el `statement_timeout` local es
 * colchón, no arreglo — si esto vuelve a acercarse al límite hay que revisar
 * la vista, no subir el número.
 */
export async function coberturaDeLaRed(
  limiteRutas = 12,
  minimoTramos = 20,
): Promise<CoberturaDeLaRed> {
  const [fila] = await sql.begin(async (sql) => {
    await sql`SET LOCAL enable_nestloop = off`;
    await sql`SET LOCAL statement_timeout = '45s'`;
    return sql<
      {
        resumen: ResumenCoberturaRed;
        peores: CoberturaPorRuta[];
        provincias: CoberturaPorProvincia[];
      }[]
    >`
    WITH c AS MATERIALIZED (
      SELECT ruta, provincia, km_desde, km_hasta, tiene_geom, tiene_mojones,
             tiene_clima, tiene_tmda, tuvo_senal, km_oficial, eventos_cerca,
             amenazas_calculadas, capas_presentes
        FROM cobertura_red
    )
    SELECT
      (SELECT to_jsonb(r) FROM (
         SELECT
           COUNT(*)::int                                        AS tramos,
           COALESCE(SUM(km_hasta - km_desde), 0)::float8        AS km_totales,
           COUNT(*) FILTER (WHERE tiene_geom)::int              AS con_geom,
           COUNT(*) FILTER (WHERE tiene_mojones)::int           AS con_mojones,
           COUNT(*) FILTER (WHERE tiene_clima)::int             AS con_clima,
           COUNT(*) FILTER (WHERE tiene_tmda)::int              AS con_tmda,
           COUNT(*) FILTER (WHERE tuvo_senal)::int              AS con_senal,
           COUNT(*) FILTER (WHERE km_oficial)::int              AS km_oficial,
           COUNT(*) FILTER (WHERE eventos_cerca > 0)::int       AS con_eventos_cerca,
           COUNT(*) FILTER (WHERE amenazas_calculadas > 0)::int AS con_amenazas,
           COALESCE(AVG(capas_presentes), 0)::float8            AS capas_promedio,
           COUNT(*) FILTER (WHERE capas_presentes = 0)::int     AS tramos_sin_ninguna_capa,
           COUNT(DISTINCT ruta)::int                            AS rutas
           FROM c
       ) r)                                                     AS resumen,
      (SELECT COALESCE(jsonb_agg(to_jsonb(p)), '[]'::jsonb) FROM (
         SELECT
           ruta,
           COUNT(*)::int                                 AS tramos,
           COALESCE(SUM(km_hasta - km_desde), 0)::float8 AS km,
           COUNT(*) FILTER (WHERE tiene_geom)::int       AS con_geom,
           COUNT(*) FILTER (WHERE tiene_mojones)::int    AS con_mojones,
           COUNT(*) FILTER (WHERE tiene_clima)::int      AS con_clima,
           COUNT(*) FILTER (WHERE tuvo_senal)::int       AS con_senal,
           AVG(capas_presentes)::float8                  AS capas_promedio
           FROM c
          GROUP BY ruta
         HAVING COUNT(*) >= ${minimoTramos}
          ORDER BY AVG(capas_presentes) ASC, COUNT(*) DESC
          LIMIT ${limiteRutas}
       ) p)                                                     AS peores,
      (SELECT COALESCE(jsonb_agg(to_jsonb(v)), '[]'::jsonb) FROM (
         SELECT
           provincia,
           COUNT(*)::int                                 AS tramos,
           COUNT(*) FILTER (WHERE tiene_geom)::int       AS con_geom,
           COUNT(*) FILTER (WHERE tiene_mojones)::int    AS con_mojones,
           COUNT(*) FILTER (WHERE tiene_clima)::int      AS con_clima,
           COUNT(*) FILTER (WHERE tuvo_senal)::int       AS con_senal,
           AVG(capas_presentes)::float8                  AS capas_promedio
           FROM c
          GROUP BY provincia
          ORDER BY COUNT(*) DESC
       ) v)                                                     AS provincias
    `;
  });
  return {
    resumen: fila.resumen,
    peoresRutas: fila.peores,
    porProvincia: fila.provincias,
  };
}

export type CoberturaFuente = {
  source_id: number;
  clave: string;
  nombre: string;
  activa: boolean;
  categoria_confianza: string;
  frecuencia_minutos: number | null;
  ultima_corrida: Date | null;
  corridas: number;
  corridas_fallidas: number;
  corridas_24h: number;
  fallidas_24h: number;
  atraso_min: number | null;
  atraso_ciclos: number | null;
  /** Última corrida que TRAJO DATOS (migración 078). */
  ultima_corrida_ok: Date | null;
  /** El atraso que decide la marca del motor: datos, no proceso. */
  atraso_ciclos_ok: number | null;
  corridas_ok: number;
  /** Corridas que arrancaron y nunca cerraron (`estado IS NULL`). */
  corridas_sin_cerrar: number;
  observaciones: number;
  observaciones_con_geom: number;
  observaciones_en_tramo: number;
};

/**
 * Estado de cada fuente contra su propia frecuencia declarada.
 *
 * `atraso_ciclos` = atraso / frecuencia: 1,0 es "justo a tiempo", 14 son
 * catorce ciclos perdidos. Normalizar por frecuencia es lo único que permite
 * comparar una fuente cada 30 min con una cada 12 h en la misma tabla.
 *
 * DOS ATRASOS Y NO UNO (migración 078). `atraso_ciclos` mide que el PROCESO se
 * ejecutó; `atraso_ciclos_ok` que entró un DATO. Hasta esa migración había sólo
 * el primero, y una corrida que terminaba en error lo refrescaba igual que una
 * que traía datos: `tomtom` con 12 errores `401` seguidos se veía en 2,02 ciclos
 * —sana— cuando llevaba 9,45 sin un dato, y `clima` (Open-Meteo) en 0,88 cuando
 * llevaba 4,39. **La alarma de esta tabla usa el de DATOS**, que es el mismo que
 * usa `probabilidad.fuentes_degradadas`: si la pantalla alarmara sobre el otro,
 * diría "sana" sobre una fuente que el motor está marcando como ciega.
 *
 * Orden: primero las activas (una fuente apagada a mano no es una falla), y
 * dentro de ellas por el atraso de datos. `NULLS FIRST` deja arriba a las activas
 * que **nunca trajeron nada**: son el peor caso, no el mejor, y ordenarlas al
 * final las escondería.
 */
export async function coberturaFuentes(): Promise<CoberturaFuente[]> {
  return sql<CoberturaFuente[]>`
    SELECT
      source_id::int              AS source_id,
      clave,
      nombre,
      activa,
      categoria_confianza,
      frecuencia_minutos,
      ultima_corrida,
      corridas::int               AS corridas,
      corridas_fallidas::int      AS corridas_fallidas,
      corridas_24h::int           AS corridas_24h,
      fallidas_24h::int           AS fallidas_24h,
      atraso_min,
      atraso_ciclos::float8       AS atraso_ciclos,
      ultima_corrida_ok,
      atraso_ciclos_ok::float8    AS atraso_ciclos_ok,
      corridas_ok::int            AS corridas_ok,
      corridas_sin_cerrar::int    AS corridas_sin_cerrar,
      observaciones::int          AS observaciones,
      observaciones_con_geom::int AS observaciones_con_geom,
      observaciones_en_tramo::int AS observaciones_en_tramo
    FROM cobertura_fuentes
    ORDER BY activa DESC, atraso_ciclos_ok DESC NULLS FIRST, nombre
  `;
}

// ------------------------- Estaciones conocidas de las que no leemos nada

export type EstacionSinIngesta = {
  operador: string;
  /** Estaciones que sabemos leer y no leemos: el hueco. */
  sin_ingesta: number;
  /** Estaciones que decidimos NO leer, con motivo. No son hueco. */
  abstenidas: number;
  donde_publica: string | null;
  /** Un ejemplo, para que el operador no sea sólo una sigla. */
  ejemplo: string | null;
};

/**
 * El hueco DECLARADO del catálogo de estaciones (vista `estaciones_sin_ingesta`,
 * migración 119).
 *
 * Son estaciones de las que sabemos **dónde están** y **dónde publican**, y de
 * las que no leemos nada. Se publica porque un hueco que no se muestra se lee
 * como cobertura completa: la pantalla mostraría 100 % de lo que ingerimos sin
 * decir que hay 78 reglas más midiendo el mismo río.
 *
 * `abstenidas` va SEPARADO y no sumado: una estación con `activa = false` es una
 * decisión con motivo escrito (hoy Ladário, que es la misma regla física que
 * `ana:66825000` y contarla dos veces le regalaría al motor una corroboración
 * entre fuentes que no existe). Sumar una decisión bien tomada al saldo de
 * faltantes empeora el semáforo por haber decidido bien — el mismo criterio con
 * el que `sin_continuidad_vial` viaja aparte del hueco de red.
 */
export async function estacionesSinIngesta(): Promise<EstacionSinIngesta[]> {
  return sql<EstacionSinIngesta[]>`
    SELECT operador,
           count(*) FILTER (WHERE activa)::int     AS sin_ingesta,
           count(*) FILTER (WHERE NOT activa)::int AS abstenidas,
           min(url_publicacion)                    AS donde_publica,
           min(nombre)                             AS ejemplo
      FROM estaciones_sin_ingesta
     GROUP BY 1
     ORDER BY 2 DESC, 1
  `;
}

// ------------------------- Eventos que no caen en ningún tramo (abstención)

export type EventoSinUbicacion = {
  id: number;
  tipo: string;
  ruta: string | null;
  resumen: string | null;
  /** `activo` o `dudoso`: los dos alimentan el motor, y no es lo mismo cuál. */
  estado: string;
  fuentes: string[];
  ultima_actualizacion: Date;
};

export type CoberturaEventosSinUbicacion = {
  /** Denominador: los eventos que alimentan el motor (`activo` + `dudoso`). */
  activos: number;
  /** Conteo exacto, sin el `LIMIT` del detalle. */
  total: number;
  /**
   * De los anteriores, los que tampoco declaran ruta. Se separan porque el
   * arreglo es distinto: con ruta alcanza con que la fuente publique el km;
   * sin ruta no hay ni dónde colgar ese km cuando llegue.
   */
  sin_ruta: number;
  /** El detalle, recortado a `limite`: sirve para ir a mirarlos, no para contar. */
  eventos: EventoSinUbicacion[];
};

/**
 * El hueco simétrico al de la red: eventos que **sí tenemos** y que no llegan
 * a ningún tramo.
 *
 * `matchear_eventos_tramos` ubica un evento por geometría (camino principal) o
 * por progresiva (refuerzo). Sin `geom` y sin `km_desde` no entra a ninguno de
 * los dos índices: el evento existe, está sostenido por una fuente real y no
 * aporta a ninguna amenaza. Hasta que existió este contador se caía en
 * silencio — la única forma de verlo era restar a mano los eventos matcheados
 * de los activos.
 *
 * Falta UNA sola de las dos cosas y el evento sigue matcheando: la condición
 * es que falten **las dos**.
 *
 * No se le imputa ubicación (ni la ruta entera, ni el centroide de la
 * provincia): se lo nombra y se lo cuenta, igual que la pantalla hace con las
 * capas vacías. Es el mismo SQL que `cli.py cobertura`
 * (`probabilidad.SQL_EVENTOS_SIN_UBICACION`) — no tocar uno sin el otro,
 * porque los números tienen que coincidir.
 *
 * El universo es el del motor (`probabilidad.ESTADOS_QUE_ALIMENTAN`: `activo`
 * **y `dudoso`**), no el de "eventos vigentes" que cuentan los tableros. Un
 * `dudoso` alimenta la inferencia con la confianza ya penalizada, así que un
 * `dudoso` sin ubicación es exactamente el mismo hueco que uno activo.
 */
export async function coberturaEventosSinUbicacion(
  limite = 40,
): Promise<CoberturaEventosSinUbicacion> {
  const [totales, eventos] = await Promise.all([
    sql<{ activos: number; total: number; sin_ruta: number }[]>`
      SELECT COUNT(*)::int AS activos,
             COUNT(*) FILTER (WHERE geom IS NULL AND km_desde IS NULL)::int AS total,
             COUNT(*) FILTER (WHERE geom IS NULL AND km_desde IS NULL
                                AND ruta IS NULL)::int                      AS sin_ruta
        FROM events
       WHERE estado IN ('activo', 'dudoso')
    `,
    sql<EventoSinUbicacion[]>`
      SELECT e.id::int          AS id,
             e.tipo::text       AS tipo,
             e.ruta,
             e.resumen,
             e.estado::text     AS estado,
             e.ultima_actualizacion,
             COALESCE(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                      '{}') AS fuentes
        FROM events e
        LEFT JOIN observations o ON o.event_id = e.id
        LEFT JOIN sources s      ON s.id = o.source_id
       WHERE e.estado IN ('activo', 'dudoso')
         AND e.geom IS NULL
         AND e.km_desde IS NULL
       GROUP BY e.id
       ORDER BY e.ultima_actualizacion DESC, e.id
       LIMIT ${limite}
    `,
  ]);
  return {
    activos: totales[0]?.activos ?? 0,
    total: totales[0]?.total ?? 0,
    sin_ruta: totales[0]?.sin_ruta ?? 0,
    eventos,
  };
}

// ------------- Eventos CON ubicación que tampoco llegan a un tramo (por causa)

/**
 * Espejo de `matching.radio_geom_m` y `matching.tolerancia_km_refuerzo` de
 * `ingest/config/reglas_probabilidad.yaml`, que es la fuente de verdad. Se
 * duplican acá porque esta pantalla habla con Postgres directo y no lee el
 * YAML — el mismo compromiso que `lib/formato.ts` ya toma con `ventanas_horas`
 * y los umbrales.
 *
 * Si el YAML cambia y esto no, los números de `/cobertura` dejan de coincidir
 * con los del motor. `test_cobertura_eventos.py` lo verifica leyendo este
 * archivo, así que el desfasaje rompe la suite en vez de mentir en pantalla.
 *
 * Desde la migración 074 `RADIO_GEOM_M` ya no se interpola en el `ST_DWithin`
 * (el match sale de `evento_tramo`, mantenido por trigger): se usa para
 * CONFRONTARLO contra el radio con el que ese match fue construido
 * (`match_geo_meta.radio_m`). Si no coinciden, la pantalla lo dice en vez de
 * mostrar un conteo plausible calculado con otro radio.
 */
export const RADIO_GEOM_M = 2000;
const TOLERANCIA_KM_REFUERZO = 0;

/**
 * Tope de la medición de distancia, espejo de
 * `probabilidad.TOPE_DISTANCIA_DIAGNOSTICO_M`. Es un límite de COSTO, no un
 * umbral: `distancia_m` en `null` con geometría presente significa "más lejos
 * que el tope", no "sin dato".
 */
export const TOPE_DISTANCIA_M = 25000;

/**
 * Las seis causas, en el orden fijo de `probabilidad.CAUSAS_SIN_TRAMO`.
 * `sin_continuidad_vial` va primera a propósito: es la única de la lista que
 * NO es una falla del matcheo sino una abstención declarada (migración 077,
 * catálogo `paso_continuidad_vial`), y leerla al lado de las cinco que sí lo
 * son invita a "arreglarla".
 */
export const CAUSAS_SIN_TRAMO = [
  "sin_continuidad_vial",
  "geom_lejos",
  "ruta_sin_km_oficial",
  "ruta_desconocida",
  "km_fuera_de_rango",
  "km_sin_ruta",
] as const;

export type CausaSinTramo = (typeof CAUSAS_SIN_TRAMO)[number];

export type EventoConUbicacionSinTramo = {
  id: number;
  tipo: string;
  ruta: string | null;
  provincia: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  resumen: string | null;
  estado: string;
  causa: CausaSinTramo;
  /** Metros al tramo más cercano; `null` = sin geometría o más lejos que el tope. */
  distancia_m: number | null;
  tiene_geom: boolean;
  fuentes: string[];
  ultima_actualizacion: Date;
};

/**
 * De dónde sale el match geométrico que sostiene estos números.
 *
 * `evento_tramo` (migración 074) lo mantiene un trigger sobre `events.geom`, así
 * que no puede quedar viejo por el paso del tiempo: se escribe en la misma
 * transacción que cambia la geometría. Lo que SÍ puede pasar es que se haya
 * construido con otro radio (cambió el YAML) o antes de una recarga de
 * `red_vial`. Las dos cosas se detectan y se muestran; un match desactualizado
 * exhibido como si fuera de ahora es peor que la espera que este cambio evita.
 */
export type ProcedenciaMatch = {
  /** Radio con el que se construyó lo persistido. `null` = sin construir. */
  radio_m: number | null;
  tope_m: number | null;
  /**
   * Radio de RECUPERO (migración 077): sólo para un paso clasificado
   * `terrestre` que no matcheó nada con `radio_m`. Espejo de
   * `matching.radio_frontera_m` del YAML, igual que `radio_m` lo es de
   * `matching.radio_geom_m`.
   */
  radio_frontera_m: number | null;
  /** Última reconstrucción COMPLETA. Desde ahí lo mantiene el trigger. */
  reconstruido_en: Date | null;
  /** Alguien tocó la traza de la red después de esa reconstrucción. */
  red_vial_tocada_en: Date | null;
  /** `config_cambiada` | `red_vial_cambiada` | `sin_meta` | `null` si está al día. */
  motivo: string | null;
  desactualizado: boolean;
};

export type CoberturaEventosSinTramo = {
  /** Denominador: los eventos que alimentan el motor (`activo` + `dudoso`). */
  activos: number;
  /** Cuántos SÍ llegan a algún tramo. Sirve para que la resta cierre en pantalla. */
  matcheados: number;
  /** Conteo exacto, sin el `LIMIT` del detalle. */
  total: number;
  /** Las seis causas siempre presentes, las que están en cero incluidas. */
  por_causa: Record<CausaSinTramo, number>;
  eventos: EventoConUbicacionSinTramo[];
  /** Con qué radio y desde cuándo está construido el match que se leyó. */
  procedencia: ProcedenciaMatch;
};

/**
 * El OTRO hueco, el que `coberturaEventosSinUbicacion` no explicaba.
 *
 * La resta no cerraba: de los eventos que alimentan el motor, los que no llegan
 * a ningún tramo son bastantes más que los que no tienen ubicación. La
 * diferencia son eventos que **sí traen el dato** —geometría, o ruta más
 * kilómetro— y para los que el puente hacia `red_vial` igual falla. Es un hueco
 * de otra naturaleza y por eso se cuenta aparte y **desagregado por causa**:
 * el número agregado no dice dónde mirar, porque cada causa se arregla en un
 * lugar distinto (el scraper que publica el nombre de ruta, la carga de la red,
 * el radio de matcheo).
 *
 * NO SE ARREGLA ACÁ, se mide. No se agranda el radio, no se normalizan nombres
 * de ruta y no se inventa geometría: cualquiera de esas cosas cambia qué
 * eventos entran a la inferencia, y eso es una decisión, no un efecto
 * secundario de querer que un número baje.
 *
 * Es la misma lógica que `probabilidad.eventos_con_ubicacion_sin_tramo` y que
 * `cli.py cobertura`: las dos condiciones de match son las de
 * `matchear_eventos_tramos` y la clasificación usa la misma precedencia (la vía
 * del km gana sobre la de la geometría cuando el evento trae las dos). Los
 * números tienen que coincidir; no tocar uno sin el otro.
 *
 * DE DÓNDE SALE LA PARTE CARA (migración 074)
 * -------------------------------------------
 * La vía geométrica y la distancia al tramo más cercano ya NO se calculan acá:
 * se leen de `evento_tramo` / `evento_match`, que un trigger sobre `events.geom`
 * mantiene al día. Antes esta consulta hacía 236 `ST_DWithin` y 18 `ST_Distance`
 * sobre `geography` con geometrías de hasta 11.060 vértices — 7,1 s medidos por
 * carga de pantalla, para un resultado que sólo cambia cuando cambia la
 * geometría de un evento. `procedencia` dice con qué radio está construido lo
 * que se leyó, porque un match calculado con otro radio no es este match.
 */
export async function coberturaEventosSinTramo(
  limite = 40,
): Promise<CoberturaEventosSinTramo> {
  const [filas, meta] = await Promise.all([
    sql<(EventoConUbicacionSinTramo & { activos: number; matcheados: number })[]>`
    WITH vivos AS (
      SELECT e.id, e.tipo::text AS tipo, e.estado::text AS estado,
             e.ruta, e.provincia, e.km_desde, e.km_hasta, e.resumen,
             -- Sólo para resolver la causa sin_continuidad_vial contra el
             -- catálogo de pasos (join más abajo, por paso_localidad_clave);
             -- no viaja al resultado final.
             e.localidad,
             e.geom IS NOT NULL AS tiene_geom, e.ultima_actualizacion
        FROM events e
       WHERE e.estado IN ('activo', 'dudoso')
    ),
    -- Las dos vías de matchear_eventos_tramos, como pruebas de existencia:
    -- alcanza UN tramo para que el evento no sea un huérfano. La geométrica es
    -- ahora una lectura de evento_tramo; la del km sigue en vivo porque va por
    -- ix_red_vial_ruta_km y cuesta milisegundos.
    matcheados AS (
      SELECT v.id
        FROM vivos v
       WHERE EXISTS (SELECT 1 FROM evento_tramo et WHERE et.event_id = v.id)
      UNION
      SELECT v.id
        FROM vivos v
       WHERE v.ruta IS NOT NULL AND v.km_desde IS NOT NULL
         AND EXISTS (SELECT 1 FROM red_vial r
                      WHERE r.km_oficial AND r.ruta = v.ruta
                        AND COALESCE(v.km_hasta, v.km_desde)
                              >= r.km_desde - ${TOLERANCIA_KM_REFUERZO}
                        AND v.km_desde < r.km_hasta + ${TOLERANCIA_KM_REFUERZO})
    ),
    -- Tienen ubicación y aun así no llegaron. Los que no tienen NINGUNA de las
    -- dos son el otro hueco (coberturaEventosSinUbicacion) y no entran acá.
    huerfanos AS (
      SELECT v.*
        FROM vivos v
       WHERE (v.tiene_geom OR v.km_desde IS NOT NULL)
         AND v.id NOT IN (SELECT id FROM matcheados)
    ),
    -- MATERIALIZED no es decorativo: sin él Postgres inlinea este CTE, el LEFT
    -- JOIN con observations multiplica las filas y los NOT EXISTS de la causa
    -- se evalúan una vez por FILA JOINEADA (519 veces en vez de 28) en lugar de
    -- una vez por evento, que es lo que son.
    clasificados AS MATERIALIZED (
      SELECT h.id::int AS id, h.tipo, h.estado, h.ruta, h.provincia,
             h.km_desde::float8 AS km_desde,
             h.km_hasta::float8 AS km_hasta,
             h.resumen, h.ultima_actualizacion, h.tiene_geom,
             CASE
               -- La vía del km primero: es la causa más específica y la que
               -- dice dónde está el arreglo.
               WHEN h.km_desde IS NOT NULL AND h.ruta IS NULL
                 THEN 'km_sin_ruta'
               WHEN h.km_desde IS NOT NULL AND NOT EXISTS (
                      SELECT 1 FROM red_vial r WHERE r.ruta = h.ruta)
                 THEN 'ruta_desconocida'
               WHEN h.km_desde IS NOT NULL AND NOT EXISTS (
                      SELECT 1 FROM red_vial r WHERE r.ruta = h.ruta AND r.km_oficial)
                 THEN 'ruta_sin_km_oficial'
               WHEN h.km_desde IS NOT NULL
                 THEN 'km_fuera_de_rango'
               -- Abstención declarada (migración 077), no una falla: el evento
               -- es de un paso que el catálogo clasificó como cruce por AGUA.
               -- Va DESPUÉS de la vía del km y no antes: si un evento de paso
               -- trajera ruta y kilómetro, el problema concreto es ese km, y
               -- taparlo con la abstención escondería un bug del scraper.
               -- Mismo orden que probabilidad._causa_sin_tramo.
               WHEN c.continuidad = 'fluvial'
                 THEN 'sin_continuidad_vial'
               ELSE 'geom_lejos'
             END AS causa,
             -- Ya medida por el trigger cuando el evento no llegó a ningún
             -- tramo. NULL con tiene_geom sigue significando "más lejos que el
             -- tope de medición"; sin geometría no hay fila y también da NULL,
             -- que es lo que corresponde.
             em.distancia_m::float8 AS distancia_m
        FROM huerfanos h
        LEFT JOIN evento_match em ON em.event_id = h.id
        -- Mismo catálogo y misma llave que probabilidad.SQL_EVENTOS_CON_UBICACION:
        -- localidad normalizada del evento contra paso_continuidad_vial. Un
        -- paso sin fila (o continuidad distinta de fluvial) no cambia de
        -- causa: cae en geom_lejos igual que antes, que es la falla segura.
        LEFT JOIN paso_continuidad_vial c
               ON c.localidad = paso_localidad_clave(h.localidad)
    ),
    -- Los denominadores en su propio CTE, y no como subconsultas escalares en
    -- el SELECT de abajo: ahí Postgres las re-evaluaba por grupo y la consulta
    -- pasaba de 6 s a 14 s. Un CTE se materializa una sola vez.
    totales AS (
      SELECT (SELECT COUNT(*)::int FROM vivos)                AS activos,
             (SELECT COUNT(DISTINCT id)::int FROM matcheados) AS matcheados
    )
    SELECT c.*, t.activos, t.matcheados,
           COALESCE(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                    '{}') AS fuentes
      FROM clasificados c
      CROSS JOIN totales t
      LEFT JOIN observations o ON o.event_id = c.id
      LEFT JOIN sources s      ON s.id = o.source_id
     GROUP BY c.id, c.tipo, c.estado, c.ruta, c.provincia, c.km_desde, c.km_hasta,
              c.resumen, c.ultima_actualizacion, c.tiene_geom, c.causa, c.distancia_m,
              t.activos, t.matcheados
     ORDER BY c.causa, c.distancia_m NULLS LAST, c.id
  `,
    sql<
      {
        radio_m: number | null;
        tope_m: number | null;
        radio_frontera_m: number | null;
        reconstruido_en: Date | null;
        red_vial_tocada_en: Date | null;
      }[]
    >`
      SELECT radio_m::int AS radio_m, tope_m::int AS tope_m,
             radio_frontera_m::int AS radio_frontera_m,
             reconstruido_en, red_vial_tocada_en
        FROM match_geo_meta WHERE unica
    `,
  ]);

  // Las seis claves siempre presentes: un tablero que sólo muestra las causas
  // con filas no deja ver que una causa APARECIÓ.
  const por_causa = Object.fromEntries(
    CAUSAS_SIN_TRAMO.map((c) => [c, 0]),
  ) as Record<CausaSinTramo, number>;
  for (const f of filas) por_causa[f.causa] = (por_causa[f.causa] ?? 0) + 1;

  // Los totales viajan repetidos en cada fila (subconsultas escalares); sin
  // filas no hay de dónde leerlos. En ese caso este hueco es cero, así que
  // `matcheados` sale de la identidad que la pantalla exhibe —matcheados + sin
  // ubicación + con ubicación y sin tramo = total— sin repetir el join espacial.
  let activos = filas[0]?.activos ?? 0;
  let matcheados = filas[0]?.matcheados ?? 0;
  if (filas.length === 0) {
    const [t] = await sql<{ activos: number; sin_ubicacion: number }[]>`
      SELECT COUNT(*)::int AS activos,
             COUNT(*) FILTER (WHERE geom IS NULL AND km_desde IS NULL)::int
               AS sin_ubicacion
        FROM events
       WHERE estado IN ('activo', 'dudoso')
    `;
    activos = t?.activos ?? 0;
    matcheados = activos - (t?.sin_ubicacion ?? 0);
  }

  // La procedencia se arma acá y no en SQL porque el radio esperado vive en este
  // archivo (`RADIO_GEOM_M`, espejo del YAML) y la comparación es justamente
  // entre lo que el motor declara y lo que quedó persistido.
  const m = meta[0];
  const motivo =
    m === undefined
      ? "sin_meta"
      : m.radio_m !== RADIO_GEOM_M || m.tope_m !== TOPE_DISTANCIA_M
        ? "config_cambiada"
        : m.red_vial_tocada_en !== null &&
            m.reconstruido_en !== null &&
            m.red_vial_tocada_en > m.reconstruido_en
          ? "red_vial_cambiada"
          : null;

  return {
    activos,
    matcheados,
    total: filas.length,
    por_causa,
    eventos: filas.slice(0, limite),
    procedencia: {
      radio_m: m?.radio_m ?? null,
      tope_m: m?.tope_m ?? null,
      radio_frontera_m: m?.radio_frontera_m ?? null,
      reconstruido_en: m?.reconstruido_en ?? null,
      red_vial_tocada_en: m?.red_vial_tocada_en ?? null,
      motivo,
      desactualizado: motivo !== null,
    },
  };
}

/**
 * El contrapeso obligado de `sin_continuidad_vial` (migración 077): los
 * eventos que llegaron a un tramo SÓLO porque se les aplicó el radio de
 * frontera (`evento_match.radio_aplicado_m > match_geo_meta.radio_m`), no el
 * radio estricto. Misma semántica que `probabilidad.eventos_recuperados_por_frontera`.
 *
 * Sin este número, la causa `sin_continuidad_vial` de arriba se leería como
 * una mejora sin costo: la migración 077 tomó UNA decisión partida en dos
 * mitades —a quién se deja afuera y a quién se mete adentro— y publicar sólo
 * la abstención esconde la segunda.
 *
 * Se pregunta al match PERSISTIDO (no se recalcula la condición geométrica):
 * es la única forma de que el número corresponda exactamente a los tramos que
 * el motor está usando ahora, no a una condición evaluada aparte.
 */
export type EventoRecuperadoPorFrontera = {
  id: number;
  tipo: string;
  localidad: string | null;
  tramos: number;
  radio_aplicado_m: number;
  fuentes: string[];
};

export async function eventosRecuperadosPorFrontera(): Promise<
  EventoRecuperadoPorFrontera[]
> {
  return sql<EventoRecuperadoPorFrontera[]>`
    SELECT e.id::int          AS id,
           e.tipo::text       AS tipo,
           e.localidad,
           m.tramos,
           m.radio_aplicado_m,
           COALESCE(array_agg(DISTINCT s.clave) FILTER (WHERE s.clave IS NOT NULL),
                    '{}') AS fuentes
      FROM events e
      JOIN evento_match m   ON m.event_id = e.id
      JOIN match_geo_meta g ON g.unica
      LEFT JOIN observations o ON o.event_id = e.id
      LEFT JOIN sources s      ON s.id = o.source_id
     WHERE e.estado IN ('activo', 'dudoso')
       AND m.radio_aplicado_m > g.radio_m
     GROUP BY e.id, e.tipo, e.localidad, m.tramos, m.radio_aplicado_m
     ORDER BY e.id
  `;
}

// ---------------------------------------- Cobertura fenómeno × rol (motor v4)

/**
 * Qué ROL (pronóstico, observación, reporte) mira cada FENÓMENO, sobre las
 * amenazas vigentes de la ventana. Es el mismo SQL que usa `cli.py cobertura`
 * — no tocar sin actualizar los dos a la vez, porque los números tienen que
 * coincidir entre la CLI y esta pantalla.
 *
 * `vig` toma la última corrida por `(tramo_id, ventana_horas)` dentro de las
 * `horas` pedidas: es la MISMA amenaza vigente que usa el resto del tablero,
 * no un promedio de corridas viejas. `fuentes_evento` sale de
 * `detalle.fuentes` cuando la evidencia es un `evento_*` (no tiene fuente fija
 * por señal); las demás señales se resuelven con `FUENTE_POR_SENAL` en
 * `lib/amenazas.ts`.
 *
 * PLANIFICADOR: por qué esta consulta fuerza `enable_mergejoin = off`
 * ---------------------------------------------------------------------
 * `amenaza_evidencia` pasó de ~640k filas (comentario original en
 * `ops/release-check.sh`, medido 2026-08-17) a 1.618.750 el 2026-08-19: el
 * plan por defecto arma un MERGE JOIN cuyo lado externo es un Parallel Index
 * Scan sobre `ix_amenaza_evidencia_amenaza` recorrido de punta a punta —no
 * sólo las ~53.000 filas de `vig`, sino ~1,46 M heap fetches en un orden que
 * no favorece el read-ahead— porque el merge necesita el índice completo para
 * ir comparando contra el lado ya ordenado. `EXPLAIN (ANALYZE, BUFFERS)`
 * contra la base real: **14-18 s** reproducibles con el plan por defecto (ya
 * cruzando el `statement_timeout` de 30 s de `db/migrations/102_statement_timeout.sql`
 * en más de una corrida — `/cobertura` daba 500). Se probó primero `ANALYZE`
 * con estadística ampliada en `amenaza_id`: no cambió la elección del
 * planificador. Forzar HASH JOIN sí: la misma consulta arma un Parallel Seq
 * Scan (lectura secuencial) contra un hash de `vig` y baja a **4,5-6,2 s**
 * reproducibles, sin cambiar una sola fila del resultado. `enable_mergejoin`
 * viaja en un `SET LOCAL` dentro de esta transacción — igual que
 * `core/probabilidad.py::reconstruir_match` con `statement_timeout` — así que
 * nunca toca la conexión completa ni otra consulta del pool. El
 * `statement_timeout` local es un colchón sobre el 30 s global, no la
 * solución: a este ritmo de crecimiento de `amenaza_evidencia` (2,5× en dos
 * días) el margen puede volver a acortarse, y si esta consulta se acerca a
 * los 45 s hay que volver a mirar el plan, no subir el número.
 */
export type FilaCoberturaFenomenoRol = {
  fenomeno: string;
  rol: string;
  filas: number;
  aportan: number;
  amenazas: number;
  senales: string[];
  fuentes_evento: string[];
  ultima: Date | null;
};

export async function coberturaFenomenoRol(
  horas = 24,
): Promise<FilaCoberturaFenomenoRol[]> {
  return sql.begin(async (sql) => {
    await sql`SET LOCAL enable_mergejoin = off`;
    await sql`SET LOCAL statement_timeout = '45s'`;
    return sql<FilaCoberturaFenomenoRol[]>`
      WITH vig AS (
          SELECT amenaza_id AS id, evaluado_en AS calculado_en
            FROM estado_actual_tramo
           WHERE vigencia = 'vigente' AND evaluado_en >= now() - make_interval(hours => ${horas})
      )
      SELECT ae.fenomeno,
             coalesce(ae.rol, 'sin_rol')                 AS rol,
             count(*)::int                               AS filas,
             (count(*) FILTER (WHERE ae.aporte > 0))::int AS aportan,
             count(DISTINCT vig.id)::int                 AS amenazas,
             array_agg(DISTINCT ae.senal)                AS senales,
             coalesce(array_agg(DISTINCT f.fuente) FILTER (WHERE f.fuente IS NOT NULL), '{}') AS fuentes_evento,
             max(vig.calculado_en)                       AS ultima
        FROM vig
        JOIN amenaza_evidencia ae ON ae.amenaza_id = vig.id
        LEFT JOIN LATERAL jsonb_array_elements_text(
              CASE WHEN jsonb_typeof(ae.detalle -> 'fuentes') = 'array'
                   THEN ae.detalle -> 'fuentes' ELSE '[]'::jsonb END) AS f(fuente) ON true
       WHERE ae.fenomeno IS NOT NULL
       GROUP BY 1, 2
       ORDER BY 1, 2
    `;
  });
}

// ------------------------------------------- Catálogo de impactos (verdad de campo)

/**
 * La cola de "¿qué pasó en la ruta?".
 *
 * QUÉ ES
 * ------
 * Un impacto (tabla `impactos`, migración 043) es el registro de qué
 * consecuencia tuvo una magnitud sobre un tramo. El job lo DERIVA del tipo del
 * evento, así que nace con `origen = 'automatico'`: hereda todos los errores de
 * la fuente y no es verdad de campo. Sólo lo es cuando un humano lo firma.
 *
 * POR QUÉ LA COLA ES CORTA Y POR QUÉ TIENE UNA MUESTRA
 * ----------------------------------------------------
 * El presupuesto real de verificación es media hora por día. Una pantalla que
 * pide 200 veredictos no consigue ninguno, así que la cola se topea y se ordena
 * por valor. El orden tiene dos mitades y las dos son obligatorias:
 *
 *   1. TODO lo que llegó a alerta (una amenaza WARNING o CRITICAL sobre alguno
 *      de los tramos del hecho, con ventana solapada). Mide falsos positivos:
 *      cuántas veces avisamos y no pasó nada.
 *   2. Una MUESTRA ALEATORIA del resto. **No es opcional.** Sin ella sólo se
 *      miden los falsos positivos y nunca los falsos negativos, y el catálogo
 *      queda sesgado exactamente en la dirección que lo vuelve inútil para
 *      calibrar: todo parecería cortar, porque sólo se miran los casos que ya
 *      habíamos marcado. Por eso la muestra tiene un CUPO RESERVADO que los
 *      alertados no pueden invadir aunque sobren.
 *
 * La muestra es determinística por día (`md5(hecho || fecha)`): si se
 * reordenara en cada render, el que está verificando perdería el hilo y la
 * media hora se iría en volver a leer lo mismo.
 */
export type CasoImpacto = {
  hecho_id: number;
  tipo: string;
  ruta: string | null;
  resumen: string | null;
  severidad: string | null;
  provincia: string | null;
  desde: Date;
  hasta: Date;
  consecuencia: string;
  filas: number;
  tramos: number;
  rutas_tramo: string[];
  alertado: boolean;
  prob_alerta: number | null;
  magnitudes: { fenomeno: string; magnitud: number | null; unidad: string | null }[];
};

export async function listarColaImpactos(
  limite = 12,
  reservaMuestra = 4,
): Promise<CasoImpacto[]> {
  return sql<CasoImpacto[]>`
    WITH hechos AS (
      SELECT i.hecho_id,
             MIN(i.desde)                    AS desde,
             MAX(i.hasta)                    AS hasta,
             MAX(i.consecuencia)             AS consecuencia,
             COUNT(*)::int                   AS filas,
             ARRAY_AGG(DISTINCT i.tramo_id)  AS tramos
      FROM impactos i
      WHERE i.hecho_id IS NOT NULL
        AND i.verificado_en IS NULL
        AND i.origen = 'automatico'
      GROUP BY i.hecho_id
    ),
    alerta AS (
      SELECT h.hecho_id, MAX(a.probabilidad)::float8 AS prob_alerta
      FROM hechos h
      JOIN amenazas a
        ON a.tramo_id = ANY(h.tramos)
       AND a.estado IN ('WARNING', 'CRITICAL')
       AND a.desde <= h.hasta
       AND a.hasta >= h.desde
      GROUP BY h.hecho_id
    ),
    ordenados AS (
      SELECT h.*,
             al.prob_alerta,
             (al.prob_alerta IS NOT NULL) AS alertado,
             ROW_NUMBER() OVER (
               PARTITION BY (al.prob_alerta IS NOT NULL)
               ORDER BY al.prob_alerta DESC NULLS LAST,
                        md5(h.hecho_id::text || to_char(
                          now() AT TIME ZONE 'America/Argentina/Buenos_Aires',
                          'YYYY-MM-DD'))
             )::int AS rango
      FROM hechos h
      LEFT JOIN alerta al ON al.hecho_id = h.hecho_id
    ),
    cupos AS (
      SELECT LEAST(
               COUNT(*) FILTER (WHERE alertado),
               GREATEST(${limite}::int - ${reservaMuestra}::int, 0)
             )::int AS cupo_alerta
      FROM ordenados
    )
    SELECT o.hecho_id::int            AS hecho_id,
           e.tipo::text               AS tipo,
           e.ruta,
           e.resumen,
           e.severidad::text          AS severidad,
           e.provincia,
           o.desde,
           o.hasta,
           o.consecuencia::text       AS consecuencia,
           o.filas,
           COALESCE(ARRAY_LENGTH(o.tramos, 1), 0)::int AS tramos,
           COALESCE(rt.rutas, '{}')   AS rutas_tramo,
           o.alertado,
           o.prob_alerta,
           COALESCE(mg.magnitudes, '[]'::jsonb) AS magnitudes
    FROM ordenados o
    CROSS JOIN cupos c
    JOIN events e ON e.id = o.hecho_id
    LEFT JOIN LATERAL (
      SELECT ARRAY_AGG(DISTINCT r.ruta) AS rutas
      FROM red_vial r WHERE r.id = ANY(o.tramos)
    ) rt ON true
    LEFT JOIN LATERAL (
      -- Una magnitud por fenómeno, quedándose con la PEOR del hecho: máxima
      -- para lluvia/ráfaga/nieve, mínima para visibilidad y temperatura. Tomar
      -- siempre el máximo mostraría "visibilidad 64 km" en un hecho que tuvo
      -- 560 m sobre el otro tramo, o sea justo al revés de lo que importa.
      SELECT JSONB_AGG(
               JSONB_BUILD_OBJECT('fenomeno', f.fenomeno,
                                  'magnitud', f.magnitud,
                                  'unidad',   f.unidad)
               ORDER BY f.fenomeno
             ) AS magnitudes
      FROM (
        SELECT i2.fenomeno,
               (CASE WHEN i2.fenomeno IN ('visibilidad', 'temperatura_min')
                     THEN MIN(i2.magnitud) ELSE MAX(i2.magnitud) END)::float8 AS magnitud,
               MIN(i2.magnitud_unidad) AS unidad
        FROM impactos i2
        WHERE i2.hecho_id = o.hecho_id
        GROUP BY i2.fenomeno
      ) f
    ) mg ON true
    WHERE (o.alertado AND o.rango <= c.cupo_alerta)
       OR (NOT o.alertado AND o.rango <= ${limite}::int - c.cupo_alerta)
    ORDER BY o.alertado DESC, o.prob_alerta DESC NULLS LAST, o.hasta DESC
  `;
}

export type VerificacionDeHecho = {
  verificado_por: string;
  verificado_en: string;
  consecuencia: string;
  origen: string;
  tramos: number;
  fenomenos: string[];
  rutas: string[];
  nota: string | null;
};

export type VerificacionHumana = {
  id: number;
  tramo_id: number;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  fenomeno: string;
  consecuencia: string;
  origen: string;
  verificado_por: string;
  verificado_en: string;
  nota: string | null;
};

/**
 * Quién firmó qué pasó, sobre un hecho.
 *
 * `impactos.verificado_por/verificado_en` se escriben desde el dashboard
 * (`firmarConsecuenciaEnDb`) y hasta ahora no los leía nadie: la firma existía
 * en la base y no en la pantalla. Una consecuencia que un humano MIRÓ y una que
 * salió del pipeline no son la misma afirmación, y la única forma de que eso se
 * note es publicarlo al lado del hecho.
 *
 * Una lista vacía significa "sin verificación humana" y la UI lo dice con esas
 * palabras: la ausencia se declara, no se oculta.
 *
 * Devuelve una fila POR FIRMA y no por `impacto`: `firmarConsecuenciaEnDb`
 * escribe todas las filas del hecho en un solo UPDATE, así que 27 tramos × 5
 * fenómenos son 135 filas con el mismo firmante, el mismo instante y la misma
 * consecuencia. Eso no es más información, es la misma afirmación repetida.
 */
export async function verificacionesDeEvento(
  eventoId: number,
): Promise<VerificacionDeHecho[]> {
  return sql<VerificacionDeHecho[]>`
    SELECT i.verificado_por, i.verificado_en,
           i.consecuencia::text AS consecuencia, i.origen::text AS origen,
           COUNT(DISTINCT i.tramo_id)::int AS tramos,
           ARRAY(SELECT DISTINCT x FROM unnest(array_agg(i.fenomeno)) x
                  ORDER BY x) AS fenomenos,
           ARRAY(SELECT DISTINCT x FROM unnest(array_agg(r.ruta)) x
                  WHERE x IS NOT NULL ORDER BY x) AS rutas,
           string_agg(DISTINCT i.nota, ' · ') AS nota
    FROM impactos i
    LEFT JOIN red_vial r ON r.id = i.tramo_id
    WHERE i.hecho_id = ${eventoId} AND i.verificado_en IS NOT NULL
    GROUP BY i.verificado_por, i.verificado_en, i.consecuencia, i.origen
    ORDER BY i.verificado_en DESC
  `;
}

/**
 * Lo mismo para la pantalla de una amenaza: las firmas humanas sobre el tramo
 * en cuestión, desde `desde`.
 *
 * No es la evidencia de la amenaza ni entra a su cálculo (`impactos` no toca el
 * motor). Es la respuesta a "¿alguien ya miró qué pasó acá?", que es distinta
 * de "¿qué dice el modelo?" y no debe leerse como confirmación de la inferencia.
 */
export async function verificacionesDeTramo(
  tramoId: number,
  desde: Date,
): Promise<VerificacionHumana[]> {
  return sql<VerificacionHumana[]>`
    SELECT i.id, i.tramo_id, r.ruta, r.km_desde::float8 AS km_desde,
           r.km_hasta::float8 AS km_hasta, i.fenomeno,
           i.consecuencia::text AS consecuencia, i.origen::text AS origen,
           i.verificado_por, i.verificado_en, i.nota
    FROM impactos i
    LEFT JOIN red_vial r ON r.id = i.tramo_id
    WHERE i.tramo_id = ${tramoId}
      AND i.verificado_en IS NOT NULL
      AND i.hasta >= ${desde}
    ORDER BY i.verificado_en DESC, i.fenomeno
  `;
}

/** Cuántos hechos catalogados esperan la firma de un humano (sin tope). */
export async function contarColaImpactos(): Promise<number> {
  const filas = await sql<{ n: number }[]>`
    SELECT COUNT(DISTINCT hecho_id)::int AS n
    FROM impactos
    WHERE hecho_id IS NOT NULL AND verificado_en IS NULL AND origen = 'automatico'
  `;
  return filas[0]?.n ?? 0;
}

/**
 * Un humano firma qué pasó en la ruta. Toca TODAS las filas del hecho (una por
 * fenómeno y tramo) porque el veredicto es sobre el hecho, no sobre cada
 * fenómeno: pedir una respuesta por fila convertiría media hora en cinco.
 *
 * `origen` pasa a `corroborado` aunque la consecuencia no haya cambiado: lo que
 * hace valiosa a la fila no es que se haya corregido algo, sino que alguien la
 * MIRÓ. Una confirmada vale igual que una corregida para calibrar.
 *
 * `verificado_por` es constante ('dashboard') porque el observatorio es interno
 * y de un solo usuario: la protección es una contraseña compartida, no
 * identidad. El día que haya usuarios, acá va el suyo.
 */
export async function firmarConsecuenciaEnDb(
  hechoId: number,
  consecuencia: string,
  nota: string | null,
) {
  await sql`
    UPDATE impactos
    SET consecuencia   = ${consecuencia}::consecuencia_impacto,
        origen         = 'corroborado'::origen_impacto,
        verificado_por = 'dashboard',
        verificado_en  = now(),
        nota           = COALESCE(${nota}, nota)
    WHERE hecho_id = ${hechoId}
  `;
}

// ---------------------------------------------------------------- Alertas
//
// La pieza que cierra el círculo: el aviso se responde ACÁ MISMO, y esa
// respuesta escribe la fila de `impactos` con `origen = 'manual'` que hoy es el
// único número del sistema que está en cero. Ver `db/migrations/060_alertas.sql`
// e `ingest/core/alertas.py`.
//
// Si esto fuera una cola de revisión aparte no la llenaría nadie; que sea la
// respuesta a un aviso que llegó es toda la apuesta.

export type SenalDeAlerta = {
  senal: string | null;
  fenomeno: string | null;
  rol: string | null;
  aporte: number | null;
  antiguedad_horas: number | null;
  resumen: string | null;
  event_id: number | null;
};

export type FilaAlerta = {
  id: number;
  emitida_en: Date;
  calculado_en: Date;
  ventana_horas: number;
  estado: string;
  estado_previo: string | null;
  motivo: string;
  ruta: string;
  km_desde: number;
  km_hasta: number;
  provincias: string[];
  fenomenos: string[];
  roles: string[];
  corroborada: boolean;
  forzada_por_cierre: boolean;
  tramos: number;
  tramo_id: number;
  probabilidad_max: number;
  riesgo_max: number | null;
  desde: Date;
  hasta: Date;
  /**
   * Cuándo la alerta deja de pedir algo: fin de la ventana de la amenaza más el
   * margen de gracia, calculado en la emisión y congelado (migración 070).
   * `null` = no se pudo calcular, y eso NO es "vigente para siempre".
   */
  expira_en: Date | null;
  vigencia: "vigente" | "expirada" | "parcial" | "sustituida" |
    "retirada" | "sin_vencimiento" | "desactualizada";
  tramos_vigentes: number;
  tramo_ids_vigentes: number[];
  entrega: string;
  /** Lo que se le MOSTRÓ al operador, congelado en el momento de emitir. */
  senales: SenalDeAlerta[];
  respondida: boolean;
  con_verdad_de_campo: boolean;
  decision: string | null;
  que_paso: string | null;
  impacto_id: number | null;
  respondido_por: string | null;
  respondida_en: Date | null;
  respuesta_nota: string | null;
};

/**
 * Últimas alertas con su respuesta. Por defecto, sólo las VIGENTES.
 *
 * `senales` sale del jsonb CONGELADO (`alertas.cuerpo`) y no de recalcular la
 * evidencia viva: la pantalla tiene que mostrar lo mismo que se mostró cuando
 * se emitió, o la respuesta del operador deja de ser interpretable.
 *
 * El filtro por vigencia usa el MISMO criterio que `cli.py alertas listar`
 * (ambos leen `alertas_con_respuesta.vigencia`, migración 070): una alerta
 * cuya ventana terminó hace dos días ya no le pide nada a nadie, y una cola que
 * sólo crece se deja de mirar. `incluirExpiradas` devuelve el histórico entero
 * —nunca se borra ni se esconde para siempre— y las `sin_vencimiento` (el
 * vencimiento no se pudo calcular) no se filtran nunca: no son ni vigentes ni
 * expiradas y se muestran marcadas.
 */
export async function listarAlertas(
  limite = 25,
  soloPendientes = false,
  incluirExpiradas = false,
  ventana: number | null = null,
  desde = 0,
): Promise<FilaAlerta[]> {
  return sql<FilaAlerta[]>`
    SELECT
      a.id::int                   AS id,
      a.emitida_en,
      a.calculado_en,
      a.ventana_horas,
      a.estado::text              AS estado,
      a.estado_previo::text       AS estado_previo,
      a.motivo::text              AS motivo,
      a.ruta,
      a.km_desde::float8          AS km_desde,
      a.km_hasta::float8          AS km_hasta,
      a.provincias,
      a.fenomenos,
      a.roles,
      a.corroborada,
      a.forzada_por_cierre,
      a.tramos,
      a.tramo_id::int             AS tramo_id,
      a.probabilidad_max::float8  AS probabilidad_max,
      a.riesgo_max::float8        AS riesgo_max,
      a.desde,
      a.hasta,
      a.expira_en,
      a.vigencia, a.tramos_vigentes, a.tramo_ids_vigentes::int[] AS tramo_ids_vigentes,
      a.entrega::text             AS entrega,
      COALESCE(a.cuerpo -> 'senales', '[]'::jsonb) AS senales,
      a.respondida,
      a.con_verdad_de_campo,
      a.decision::text            AS decision,
      a.que_paso::text            AS que_paso,
      a.impacto_id::int           AS impacto_id,
      a.respondido_por,
      a.respondida_en,
      a.respuesta_nota
    FROM alertas_con_respuesta a
    WHERE ${soloPendientes ? sql`NOT a.respondida` : sql`true`}
      AND ${incluirExpiradas ? sql`true` : sql`a.vigencia IN ('vigente','parcial','sin_vencimiento')`}
      AND (${ventana}::int IS NULL OR a.ventana_horas = ${ventana})
    ORDER BY a.emitida_en DESC, a.id DESC
    LIMIT ${limite} OFFSET ${desde}
  `;
}

export type ConteoAlertas = { total: number; sin_responder: number };

/**
 * Cuántas alertas hay con el MISMO filtro que `listarAlertas`, sin el `LIMIT`.
 *
 * `listarAlertas(15, …)` devuelve 15 tarjetas y contar los `!respondida` sobre
 * ese array topea el número en 15: el 2026-08-19 la pantalla decía «15 sin
 * responder» cuando en la base había 60 (44 vigentes + 16 sin vencimiento).
 * Un contador que se topea solo no es un contador, es el largo de la página —
 * y acá el número es justamente el tamaño de la deuda de respuestas.
 */
export async function contarAlertas(
  incluirExpiradas = false,
  ventana: number | null = null,
): Promise<ConteoAlertas> {
  const [fila] = await sql<ConteoAlertas[]>`
    SELECT
      count(*)::int                              AS total,
      count(*) FILTER (WHERE NOT a.respondida)::int AS sin_responder
    FROM alertas_con_respuesta a
    WHERE ${incluirExpiradas ? sql`true` : sql`a.vigencia IN ('vigente','parcial','sin_vencimiento')`}
      AND (${ventana}::int IS NULL OR a.ventana_horas = ${ventana})
  `;
  return fila ?? { total: 0, sin_responder: 0 };
}

/**
 * El costo de filtrar por vigencia, contado y no escondido.
 *
 * Una alerta que venció sin que nadie la contestara es verdad de campo que se
 * perdió: exactamente lo que la migración 060 existe para capturar. Si este
 * número crece, el problema no es el vencimiento —es que la cola no se
 * contesta— y el tablero tiene que decirlo en vez de que se descubra dentro de
 * seis meses. Siguen siendo respondibles desde el histórico.
 */
export async function alertasExpiradasSinResponder(): Promise<number> {
  const [fila] = await sql<{ alertas: number }[]>`
    SELECT alertas::int FROM alertas_expiradas_sin_responder
  `;
  return fila?.alertas ?? 0;
}

export type RendimientoAlertas = {
  emitidas: number;
  respondidas: number;
  con_verdad_de_campo: number;
  impactos_manuales: number;
  entregadas: number;
  fallidas: number;
  sin_canal: number;
  primera: Date | null;
  ultima: Date | null;
};

/**
 * Si esta pieza sirve o no. La columna que importa NO es `emitidas`: es
 * `impactos_manuales`, o sea las filas de verdad de campo que existen sólo
 * porque alguien contestó un aviso.
 */
export async function rendimientoAlertas(): Promise<RendimientoAlertas> {
  const [fila] = await sql<RendimientoAlertas[]>`
    SELECT emitidas::int, respondidas::int, con_verdad_de_campo::int,
           impactos_manuales::int, entregadas::int, fallidas::int,
           sin_canal::int, primera, ultima
      FROM alertas_rendimiento
  `;
  return (
    fila ?? {
      emitidas: 0,
      respondidas: 0,
      con_verdad_de_campo: 0,
      impactos_manuales: 0,
      entregadas: 0,
      fallidas: 0,
      sin_canal: 0,
      primera: null,
      ultima: null,
    }
  );
}

/**
 * Guarda la respuesta del operador y, si dice QUÉ PASÓ, escribe la verdad de
 * campo en `impactos` con `origen = 'manual'`.
 *
 * Réplica exacta de `ingest/core/alertas.responder` (misma escritura, mismo
 * `detalle`), igual que `firmarConsecuenciaEnDb` replica `firmar_impactos_de_hecho`:
 * el dashboard no puede llamar a Python y no hay API intermedia (CLAUDE.md).
 * Si una de las dos cambia, la otra tiene que cambiar con ella.
 *
 * Dos cosas que NO se pueden tocar sin romper la calibración:
 *   * `hecho_id` queda en NULL: la verdad de campo NO se materializa como
 *     efecto colateral de la consolidación de eventos. Es un dato independiente
 *     y tiene que quedar distinguible de nuestra derivación automática.
 *   * se escribe UNA fila, sobre el tramo líder, aunque la alerta agrupe 20
 *     tramos: una persona que contesta hizo UNA observación, no veinte.
 */
export async function responderAlertaEnDb(
  alertaId: number,
  decision: string,
  quePaso: string | null,
  nota: string | null,
  respondidoPor = "dashboard",
) {
  const [alerta] = await sql<
    {
      id: number;
      tramo_id: number;
      ruta: string;
      km_desde: number;
      km_hasta: number;
      fenomenos: string[];
      desde: Date;
      hasta: Date;
      estado: string;
      ventana_horas: number;
      tramos: number;
    }[]
  >`
    SELECT id::int, tramo_id::int, ruta, km_desde::float8 AS km_desde,
           km_hasta::float8 AS km_hasta, fenomenos, desde, hasta,
           estado::text AS estado, ventana_horas, tramos
      FROM alertas WHERE id = ${alertaId}
  `;
  if (!alerta) throw new Error(`No existe la alerta ${alertaId}`);

  let impactoId: number | null = null;
  if (quePaso) {
    // `alertas.fenomenos` MEZCLA fenómenos con nombres de señal: las señales
    // que no describen ningún fenómeno (`cierre_confirmado`, `tasa_base`) entran
    // ahí para poder etiquetar el aviso. Eso está bien para el mensaje y mal
    // para `impactos.fenomeno`, que es una dimensión del catálogo de
    // calibración. Se filtra contra los fenómenos reales del motor y lo que no
    // lo sea entra como `reporte_vial`, que es lo que es.
    // Espejo de FENOMENOS_DEL_MOTOR / FENOMENO_A_IMPACTO en ingest/core/alertas.py.
    const DEL_MOTOR = [
      "lluvia",
      "viento",
      "nieve",
      "visibilidad",
      "crecida",
      "fuego",
      "bloqueo",
      "conflicto",
    ];
    const reales = [...(alerta.fenomenos ?? [])]
      .filter((f) => DEL_MOTOR.includes(f))
      .sort();
    const crudo = reales[0] ?? null;
    // El motor llama `viento` a lo que en el catálogo se mide como `rafaga`.
    const fenomeno =
      crudo === null ? "reporte_vial" : crudo === "viento" ? "rafaga" : crudo;
    const detalle = {
      origen_dato: "respuesta_a_alerta",
      alerta_id: alerta.id,
      estado_alertado: alerta.estado,
      ventana_horas: alerta.ventana_horas,
      ruta: alerta.ruta,
      km_desde: alerta.km_desde,
      km_hasta: alerta.km_hasta,
      tramos_del_grupo: alerta.tramos,
      fenomenos: alerta.fenomenos ?? [],
      testimonios: 1,
    };
    // La ventana es [desde, min(now, hasta)]: el operador sólo puede atestiguar
    // sobre lo que YA pasó. Afirmar sobre el resto sería inventar.
    const [impacto] = await sql<{ id: number }[]>`
      INSERT INTO impactos (tramo_id, hecho_id, fenomeno, desde, hasta,
                            consecuencia, origen, verificado_por, verificado_en,
                            nota, detalle)
      VALUES (${alerta.tramo_id}, NULL, ${fenomeno}, ${alerta.desde},
              GREATEST(${alerta.desde}, LEAST(${alerta.hasta}, now())),
              ${quePaso}::consecuencia_impacto, 'manual', ${respondidoPor}, now(),
              ${nota}, ${JSON.stringify(detalle)}::jsonb)
      ON CONFLICT (tramo_id, fenomeno, desde) WHERE hecho_id IS NULL
      DO UPDATE SET consecuencia   = excluded.consecuencia,
                    origen         = 'manual',
                    verificado_por = excluded.verificado_por,
                    verificado_en  = excluded.verificado_en,
                    hasta          = excluded.hasta,
                    nota           = COALESCE(excluded.nota, impactos.nota),
                    detalle        = impactos.detalle || excluded.detalle
      RETURNING id::int
    `;
    impactoId = impacto?.id ?? null;
  }

  await sql`
    INSERT INTO alerta_respuestas (alerta_id, respondida_en, respondido_por,
                                   decision, que_paso, impacto_id, nota)
    VALUES (${alertaId}, now(), ${respondidoPor}, ${decision}::decision_operador,
            ${quePaso}::consecuencia_impacto, ${impactoId}, ${nota})
    ON CONFLICT (alerta_id) DO UPDATE SET
      respondida_en  = excluded.respondida_en,
      respondido_por = excluded.respondido_por,
      decision       = excluded.decision,
      que_paso       = COALESCE(excluded.que_paso, alerta_respuestas.que_paso),
      impacto_id     = COALESCE(excluded.impacto_id, alerta_respuestas.impacto_id),
      nota           = COALESCE(excluded.nota, alerta_respuestas.nota)
  `;
}
