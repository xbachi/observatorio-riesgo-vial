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
      AND (${f.estado}::text IS NULL OR e.estado::text = ${f.estado}::text)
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
      WHERE e.estado = 'activo'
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
    WHERE e.estado = 'activo'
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
    WHERE estado = 'activo'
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
    WHERE e.estado = 'activo'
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
    WHERE e.estado = 'activo' AND e.ruta IS NOT NULL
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
    WHERE estado = 'activo'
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

type ColeccionGeoJson = { fc: unknown };

/**
 * Tope de rasgos que devuelve el mapa en una sola respuesta.
 *
 * Por qué un tope y no todo: la consulta no tenía ni `LIMIT` ni filtro
 * espacial. Con 3 corredores eso eran decenas de rasgos; a escala nacional
 * (13 fuentes, todo el país) crece sin techo y el navegador termina
 * dibujando miles de geometrías.
 *
 * Decisión: **tope por cantidad, no por viewport**, con orden por relevancia
 * (severidad y luego actualización). Razones:
 *   1. El mapa tiene un deslizador temporal que filtra en el cliente: si se
 *      recortara por viewport habría que recargar en cada `moveend` y el
 *      deslizador quedaría inconsistente con lo cargado.
 *   2. El encuadre inicial es un `fitBounds` sobre los datos, así que no hay
 *      viewport conocido antes de la primera carga.
 * El filtro espacial existe igual (`bbox`) para quien quiera pedir una zona,
 * y la respuesta informa `total` y `truncado` para que la UI lo diga.
 */
export const TOPE_RASGOS_MAPA = 1500;

export type OpcionesGeojson = {
  /** `[oeste, sur, este, norte]` en grados. Opcional. */
  bbox?: [number, number, number, number] | null;
  limite?: number;
};

/** Eventos con geometría: no vencidos + los vencidos de las últimas 24 h. */
export async function geojsonEventos(
  opciones: OpcionesGeojson = {},
): Promise<unknown> {
  const limite = Math.max(
    1,
    Math.min(opciones.limite ?? TOPE_RASGOS_MAPA, 5000),
  );
  const bbox = opciones.bbox ?? null;
  const filtroEspacial = bbox
    ? sql`AND ST_Intersects(e.geom, ST_MakeEnvelope(
        ${bbox[0]}, ${bbox[1]}, ${bbox[2]}, ${bbox[3]}, 4326)::geography)`
    : sql``;

  const rows = await sql<ColeccionGeoJson[]>`
    WITH vigentes AS (
      SELECT e.*
      FROM events e
      WHERE e.geom IS NOT NULL
        AND (e.estado <> 'vencido'
             OR e.ultima_actualizacion >= now() - interval '24 hours')
        ${filtroEspacial}
    ),
    recortados AS (
      SELECT * FROM vigentes e
      ORDER BY
        CASE e.severidad
          WHEN 'critica' THEN 4 WHEN 'alta' THEN 3
          WHEN 'media' THEN 2 WHEN 'baja' THEN 1 ELSE 0
        END DESC,
        e.ultima_actualizacion DESC
      LIMIT ${limite}
    )
    SELECT json_build_object(
      'type', 'FeatureCollection',
      'total', (SELECT COUNT(*)::int FROM vigentes),
      'limite', ${limite}::int,
      'truncado', (SELECT COUNT(*) FROM vigentes) > ${limite}::int,
      'features', COALESCE((
        SELECT json_agg(json_build_object(
          'type', 'Feature',
          'id', e.id,
          'geometry', ST_AsGeoJSON(e.geom)::json,
          'properties', json_build_object(
            'id', e.id,
            'tipo', e.tipo::text,
            'severidad', e.severidad::text,
            'ruta', e.ruta,
            'localidad', e.localidad,
            'provincia', e.provincia,
            'resumen', e.resumen,
            'naturaleza_ventana', e.naturaleza_ventana::text,
            'ocurrido_desde', e.ocurrido_desde,
            'ocurrido_hasta', e.ocurrido_hasta,
            'publicado_en', e.publicado_en,
            'vigencia_desde', e.vigencia_desde,
            'vigencia_hasta', e.vigencia_hasta,
            'primera_vez_visto', e.primera_vez_visto,
            'ultima_actualizacion', e.ultima_actualizacion,
            'estado', e.estado::text,
            'confianza', e.confianza::float8
          )
        )) FROM recortados e
      ), '[]'::json)
    ) AS fc
  `;
  return (
    rows[0]?.fc ?? {
      type: "FeatureCollection",
      total: 0,
      limite,
      truncado: false,
      features: [],
    }
  );
}

/** Trazas de los corredores. */
export async function geojsonCorredores(): Promise<unknown> {
  const rows = await sql<ColeccionGeoJson[]>`
    SELECT json_build_object(
      'type', 'FeatureCollection',
      'features', COALESCE(json_agg(f.feature), '[]'::json)
    ) AS fc
    FROM (
      SELECT json_build_object(
        'type', 'Feature',
        'geometry', ST_AsGeoJSON(c.traza)::json,
        'properties', json_build_object(
          'id', c.id,
          'nombre', c.nombre,
          'rutas', c.rutas
        )
      ) AS feature
      FROM corredores c
      WHERE c.traza IS NOT NULL AND c.activo
    ) f
  `;
  return rows[0]?.fc ?? { type: "FeatureCollection", features: [] };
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
      u.error_mensaje     AS run_error
    FROM sources s
    LEFT JOIN LATERAL (
      SELECT r.iniciada_en, r.terminada_en, r.estado, r.items_encontrados,
             r.items_nuevos, r.items_repetidos, r.duracion_ms, r.error_mensaje
      FROM ingestion_runs r
      WHERE r.source_id = s.id
      ORDER BY r.iniciada_en DESC
      LIMIT 1
    ) u ON true
    ORDER BY s.activa DESC, s.nombre
  `;
}

export type MetricasFuente = {
  source_id: number;
  runs_24h: number;
  errores_24h: number;
  runs_mes: number;
  costo_mes: number;
};

/** Agregados por fuente: error de 24 h, corridas y costo LLM del mes ART. */
export async function metricasPorFuente(): Promise<MetricasFuente[]> {
  return sql<MetricasFuente[]>`
    SELECT
      s.id::int AS source_id,
      COUNT(r.id) FILTER (
        WHERE r.iniciada_en >= now() - interval '24 hours')::int AS runs_24h,
      COUNT(r.id) FILTER (
        WHERE r.iniciada_en >= now() - interval '24 hours'
          AND r.estado = 'error')::int AS errores_24h,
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

// ------------------------------------------------------ Cola de revisión

export async function listarPendientesRevision(): Promise<FilaEvento[]> {
  return sql<FilaEvento[]>`
    SELECT ${CAMPOS_EVENTO}
    FROM events e
    WHERE ((e.confianza BETWEEN 0.3 AND 0.7) OR e.estado = 'dudoso')
      AND e.revisado_por_humano = false
    ORDER BY e.ultima_actualizacion DESC
    LIMIT 100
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

/** Eventos del rango por provincia (eje territorial a escala nacional). */
export async function eventosPorProvincia(
  dias: number,
  limite = 12,
): Promise<EventosPorEje[]> {
  return sql<EventosPorEje[]>`
    SELECT
      e.provincia AS clave,
      COUNT(*)::int AS cantidad,
      COUNT(*) FILTER (WHERE e.estado = 'activo')::int AS activos,
      COUNT(*) FILTER (WHERE e.severidad IN ('alta', 'critica'))::int AS criticos
    FROM events e
    WHERE e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
    GROUP BY e.provincia
    ORDER BY COUNT(*) DESC, e.provincia NULLS LAST
    LIMIT ${limite}
  `;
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

export async function contarPendientesRevision(): Promise<number> {
  const rows = await sql<{ pendientes: number }[]>`
    SELECT COUNT(*)::int AS pendientes
    FROM events e
    WHERE ((e.confianza BETWEEN 0.3 AND 0.7) OR e.estado = 'dudoso')
      AND e.revisado_por_humano = false
  `;
  return rows[0]?.pendientes ?? 0;
}

// ==========================================================================
// AMENAZAS — la inferencia nuestra (tabla `amenazas`, migración 030)
// ==========================================================================
//
// Sección aparte de la de eventos y a propósito: una `amenaza` NO es un hecho
// reportado. Ninguna consulta de acá abajo toca `events` como si fuera lo
// mismo; los eventos aparecen solo como EVIDENCIA de una amenaza, colgados de
// `amenaza_evidencia`.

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
  /** Solo los nombres de las señales; el desglose completo va en el detalle. */
  senales: string[];
  desde: Date;
  hasta: Date;
  calculado_en: Date;
  /** Inicio de la racha actual en este estado (ver nota en la consulta). */
  estado_desde: Date;
  version_reglas: string;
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

/** Nombres de las señales que aportaron, sin traerse el jsonb entero. */
const NOMBRES_SENALES = sql`
  COALESCE(
    (SELECT array_agg(k ORDER BY k) FROM jsonb_object_keys(v.senales) AS k),
    '{}'::text[]
  )
`;

/**
 * Estado actual de todos los tramos con al menos una señal, para una ventana.
 *
 * Se trae la ventana entera (≈3.500 filas) y se agrupa en el servidor: son
 * filas chicas (sin el jsonb de señales) y agrupar por ruta y por tramos
 * contiguos en SQL sería mucho menos legible que hacerlo en TypeScript.
 */
export async function listarAmenazas(ventana: number): Promise<FilaAmenaza[]> {
  return sql<FilaAmenaza[]>`
    WITH vig AS (
      SELECT * FROM amenazas_vigentes WHERE ventana_horas = ${ventana}
    )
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
      ${NOMBRES_SENALES}        AS senales,
      v.desde,
      v.hasta,
      v.calculado_en,
      ${ESTADO_DESDE}           AS estado_desde,
      v.version_reglas
    FROM vig v
    JOIN red_vial r ON r.id = v.tramo_id
    ORDER BY r.ruta, r.km_desde
  `;
}

export type MetaAmenazas = {
  corridas: number;
  primera: Date | null;
  ultima: Date | null;
  version_reglas: string | null;
  dias_historia: number;
};

/**
 * Cuánta historia hay detrás de la pantalla. Es lo que permite decir en la UI
 * "esto se calculó una sola vez" en vez de fingir una serie temporal.
 */
export async function metaAmenazas(ventana: number): Promise<MetaAmenazas> {
  const filas = await sql<
    {
      corridas: number;
      primera: Date | null;
      ultima: Date | null;
      version_reglas: string | null;
    }[]
  >`
    SELECT
      count(DISTINCT calculado_en)::int AS corridas,
      min(calculado_en)                 AS primera,
      max(calculado_en)                 AS ultima,
      (SELECT version_reglas FROM amenazas
        WHERE ventana_horas = ${ventana}
        ORDER BY calculado_en DESC LIMIT 1) AS version_reglas
    FROM amenazas
    WHERE ventana_horas = ${ventana}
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
  };
}

export type AmenazaDetalle = FilaAmenaza & {
  /** El jsonb completo: `{senal: {aporte, veces, detalles: [...]}}`. */
  senales_detalle: Record<string, unknown>;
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
      ${NOMBRES_SENALES}     AS senales,
      v.senales              AS senales_detalle,
      v.desde,
      v.hasta,
      v.calculado_en,
      ${ESTADO_DESDE}        AS estado_desde,
      v.version_reglas
    FROM vig v
    JOIN red_vial r ON r.id = v.tramo_id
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
      ${NOMBRES_SENALES}     AS senales,
      v.desde,
      v.hasta,
      v.calculado_en,
      ${ESTADO_DESDE}        AS estado_desde,
      v.version_reglas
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
  /** Datos del evento SI TODAVÍA EXISTE; si no, todo en null. */
  evento_id: number | null;
  evento_tipo: string | null;
  evento_estado: string | null;
  evento_ruta: string | null;
  evento_km_desde: number | null;
  evento_km_hasta: number | null;
  evento_resumen: string | null;
  evento_confianza: number | null;
  evento_visto: Date | null;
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
      o.id::int                     AS obs_id,
      o.raw_document_id::int        AS raw_document_id,
      o.descripcion_original,
      s.nombre                      AS fuente_nombre,
      s.clave                       AS fuente_clave
    FROM ev
    LEFT JOIN events e
      ON e.id = COALESCE(ev.event_id, ev.ev_declarado)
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
