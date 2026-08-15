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
  tipo: string | null;
  severidad: string | null;
  estado: string | null;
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
  primera_vez_visto: Date;
  ultima_actualizacion: Date;
  es_futuro: boolean;
};

export async function listarEventos(f: FiltrosFeed): Promise<FilaEvento[]> {
  const rows = await sql<FilaEvento[]>`
    SELECT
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
      e.primera_vez_visto,
      e.ultima_actualizacion,
      (e.vigencia_desde IS NOT NULL AND e.vigencia_desde > now()) AS es_futuro
    FROM events e
    WHERE (${f.corredor}::text IS NULL OR ${f.corredor}::text = ANY (e.corredores))
      AND (${f.tipo}::text IS NULL OR e.tipo::text = ${f.tipo}::text)
      AND (${f.severidad}::text IS NULL OR e.severidad::text = ${f.severidad}::text)
      AND (${f.estado}::text IS NULL OR e.estado::text = ${f.estado}::text)
      AND (${f.desde}::text IS NULL OR e.ultima_actualizacion >=
           (${f.desde}::text || ' 00:00:00 America/Argentina/Buenos_Aires')::timestamptz)
      AND (${f.hasta}::text IS NULL OR e.ultima_actualizacion <=
           (${f.hasta}::text || ' 23:59:59 America/Argentina/Buenos_Aires')::timestamptz)
      AND (${f.confianzaMin}::numeric IS NULL OR e.confianza >= ${f.confianzaMin}::numeric)
      AND (${f.soloFuturos}::boolean IS NOT TRUE
           OR (e.vigencia_desde IS NOT NULL AND e.vigencia_desde > now()))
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
  proximo_desde: Date | null;
  proximo_tipo: string | null;
  proximo_ruta: string | null;
  vencidos_con_inicio_futuro: number;
};

/** Eventos anunciados que todavía no empezaron (`vigencia_desde > now()`). */
export async function resumenProximos(): Promise<ResumenProximos> {
  const rows = await sql<ResumenProximos[]>`
    WITH futuros AS (
      SELECT e.*
      FROM events e
      WHERE e.vigencia_desde > now()
        AND e.estado NOT IN ('desmentido', 'vencido')
      ORDER BY e.vigencia_desde
    )
    SELECT
      (SELECT COUNT(*)::int FROM futuros)                 AS cantidad,
      (SELECT vigencia_desde FROM futuros LIMIT 1)        AS proximo_desde,
      (SELECT tipo::text FROM futuros LIMIT 1)            AS proximo_tipo,
      (SELECT ruta FROM futuros LIMIT 1)                  AS proximo_ruta,
      (SELECT COUNT(*)::int FROM events e
        WHERE e.vigencia_desde > now()
          AND e.estado = 'vencido')                       AS vencidos_con_inicio_futuro
  `;
  return (
    rows[0] ?? {
      cantidad: 0,
      proximo_desde: null,
      proximo_tipo: null,
      proximo_ruta: null,
      vencidos_con_inicio_futuro: 0,
    }
  );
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
  creado_en: Date;
};

export async function obtenerEvento(id: number): Promise<FilaEvento | null> {
  const rows = await sql<FilaEvento[]>`
    SELECT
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
      e.primera_vez_visto,
      e.ultima_actualizacion,
      (e.vigencia_desde IS NOT NULL AND e.vigencia_desde > now()) AS es_futuro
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

/** Eventos con geometría: no vencidos + los vencidos de las últimas 24 h. */
export async function geojsonEventos(): Promise<unknown> {
  const rows = await sql<ColeccionGeoJson[]>`
    SELECT json_build_object(
      'type', 'FeatureCollection',
      'features', COALESCE(json_agg(f.feature), '[]'::json)
    ) AS fc
    FROM (
      SELECT json_build_object(
        'type', 'Feature',
        'id', e.id,
        'geometry', ST_AsGeoJSON(e.geom)::json,
        'properties', json_build_object(
          'id', e.id,
          'tipo', e.tipo::text,
          'severidad', e.severidad::text,
          'ruta', e.ruta,
          'resumen', e.resumen,
          'vigencia_desde', e.vigencia_desde,
          'vigencia_hasta', e.vigencia_hasta,
          'primera_vez_visto', e.primera_vez_visto,
          'estado', e.estado::text,
          'confianza', e.confianza::float8
        )
      ) AS feature
      FROM events e
      WHERE e.geom IS NOT NULL
        AND (e.estado <> 'vencido'
             OR e.ultima_actualizacion >= now() - interval '24 hours')
    ) f
  `;
  return rows[0]?.fc ?? { type: "FeatureCollection", features: [] };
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
    SELECT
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
      e.primera_vez_visto,
      e.ultima_actualizacion,
      (e.vigencia_desde IS NOT NULL AND e.vigencia_desde > now()) AS es_futuro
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

export type MetricaAnticipacion = {
  con_vigencia: number;
  anticipados: number;
  horas_promedio: number | null;
  horas_mediana: number | null;
};

export async function metricaAnticipacion(
  dias: number,
): Promise<MetricaAnticipacion> {
  const rows = await sql<MetricaAnticipacion[]>`
    SELECT
      COUNT(*)::int AS con_vigencia,
      COUNT(*) FILTER (WHERE e.primera_vez_visto < e.vigencia_desde)::int AS anticipados,
      AVG(EXTRACT(epoch FROM e.vigencia_desde - e.primera_vez_visto) / 3600.0)
        FILTER (WHERE e.primera_vez_visto < e.vigencia_desde)::float8 AS horas_promedio,
      percentile_cont(0.5) WITHIN GROUP (
        ORDER BY EXTRACT(epoch FROM e.vigencia_desde - e.primera_vez_visto) / 3600.0)
        FILTER (WHERE e.primera_vez_visto < e.vigencia_desde)::float8 AS horas_mediana
    FROM events e
    WHERE e.vigencia_desde IS NOT NULL
      AND e.primera_vez_visto >= now() - (${dias}::int * interval '1 day')
  `;
  return (
    rows[0] ?? {
      con_vigencia: 0,
      anticipados: 0,
      horas_promedio: null,
      horas_mediana: null,
    }
  );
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
        WHERE e.vigencia_desde IS NOT NULL AND e.vigencia_desde > now())::int AS futuros,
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
