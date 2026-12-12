import "server-only";
import type postgres from "postgres";
import { createHash } from "node:crypto";
import { sql } from "@/lib/db";
import { EntradaInvalida, validarEdicion } from "@/lib/nucleo/validar-carga";
import { rutaCanonica } from "@/lib/nucleo/normalizar";
import { TOPE_EVENTOS } from "@/data/tipos-front";
import { eventoEstaPasando } from "@/lib/vigencia";
import type {
  AmenazaNucleo,
  CambiosEdicion,
  FirmaEdicion,
  CargaManual,
  DetalleDocumento,
  DetalleEvento,
  DetalleFuente,
  EventoNucleo,
  FiltrosEventos,
  FuenteNucleo,
  Instantanea,
  ObservacionNucleo,
  PaginaDeCalculos,
  ResultadoCarga,
  SaludSistema,
} from "@/data/tipos-front";
import type {
  CorridaIngesta,
  DocumentoCrudo,
  EventoRevision,
  VentanaHoras,
  VerificacionDeHecho,
} from "@/data/tipos";

/**
 * Lectura y escritura del dashboard del núcleo contra Postgres.
 *
 * TODO lo derivado (`situacion`, `urgencia`, `certeza`, `categoria`,
 * `estado_salud`, `caja`, …) viene YA CALCULADO de las vistas de la migración
 * 112 — `docs/REQUERIMIENTOS-BACKEND.md` es explícito en que el front no
 * deriva regla de negocio. Este módulo traduce filas a los tipos de
 * `web/data`, y nada más.
 *
 * `server-only`: importa `@/lib/db`, que abre el pool de Postgres. Si esto
 * entrara a un bundle de cliente, la cadena de conexión viajaría al navegador.
 */

// ---------------------------------------------------------------------------
// Normalización de filas
// ---------------------------------------------------------------------------

/**
 * postgres.js devuelve `Date` para `timestamptz` y `string` para `numeric`.
 * Los tipos de `web/data` declaran `string` ISO para las fechas, y el front
 * compara y ordena esas fechas COMO TEXTO (`o.creado_en < f.desde`,
 * `b.capturado_en.localeCompare(...)`). Con dos formatos distintos conviviendo
 * esas comparaciones dan cualquier cosa en silencio, así que todo instante
 * sale de acá en ISO-8601 UTC, igual que el `toISOString()` del mock.
 *
 * Los `numeric` se castean a `float8` en las vistas (112) y en las consultas
 * de este archivo; no se arreglan acá.
 */
function aIso(valor: unknown): unknown {
  if (valor instanceof Date) return valor.toISOString();
  if (Array.isArray(valor)) return valor.map(aIso);
  if (valor !== null && typeof valor === "object") {
    const salida: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(valor as Record<string, unknown>)) {
      salida[k] = aIso(v);
    }
    return salida;
  }
  return valor;
}

function fila<T>(f: unknown): T {
  return aIso(f) as T;
}

function filas<T>(fs: readonly unknown[]): T[] {
  return fs.map((f) => aIso(f)) as T[];
}

// ---------------------------------------------------------------------------
// Constantes
// ---------------------------------------------------------------------------

/**
 * Mismo tope que el mapa viejo (`TOPE_RASGOS_MAPA`), por la misma razón: el
 * navegador no dibuja 20.000 rasgos, y el recorte es por cantidad con orden
 * por gravedad, no por viewport (el deslizador temporal filtra en el cliente
 * y un recorte espacial lo dejaría inconsistente con lo cargado).
 */
export { TOPE_EVENTOS };

/** Orden de presentación acordado (espejo exacto de `web/data/orden.ts`). */
const ORDEN_EVENTOS = sql`
  CASE severidad WHEN 'critica' THEN 4 WHEN 'alta' THEN 3
                 WHEN 'media' THEN 2 WHEN 'baja' THEN 1 ELSE 0 END DESC,
  CASE urgencia  WHEN 'inmediata' THEN 4 WHEN 'esperada' THEN 3
                 WHEN 'futura' THEN 2 WHEN 'desconocida' THEN 1 ELSE 0 END DESC,
  CASE certeza   WHEN 'observada' THEN 4 WHEN 'probable' THEN 3
                 WHEN 'posible' THEN 2 WHEN 'desconocida' THEN 1 ELSE 0 END DESC,
  confianza DESC,
  id ASC
`;

/**
 * Qué eventos entran a la instantánea del tablero: lo que está pasando.
 *
 * La regla no vive acá sino en `lib/vigencia.ts`, porque el feed contesta la
 * misma pregunta y antes contestaba distinto. Los alias coinciden: las
 * consultas de este módulo también llaman `e` a `events`.
 */
const EVENTOS_VIGENTES = eventoEstaPasando();

const EVENTOS_CON_CONTROL = sql`
  SELECT e.*, c.motivo AS motivo_revision, c.version AS version_revision,
         c.raw_document_id AS documento_revision, c.motivo IS NOT NULL AS en_revision
  FROM eventos_nucleo e JOIN control_partes c ON c.id=e.id
`;

// ---------------------------------------------------------------------------
// Eventos
// ---------------------------------------------------------------------------

export async function listarEventosNucleo(
  filtros: FiltrosEventos = {},
): Promise<EventoNucleo[]> {
  const situaciones = filtros.situaciones?.length ? filtros.situaciones : null;
  const severidades = filtros.severidades?.length ? filtros.severidades : null;
  const categorias = filtros.categorias?.length ? filtros.categorias : null;
  const subcategorias = filtros.subcategorias?.length ? filtros.subcategorias : null;
  const texto = filtros.texto?.trim() ? `%${filtros.texto.trim()}%` : null;

  const rows = await sql`
    SELECT * FROM (${EVENTOS_CON_CONTROL}) casos
    WHERE ${EVENTOS_VIGENTES}
      AND (${situaciones}::text[] IS NULL OR situacion = ANY (${situaciones}::text[]))
      AND (${severidades}::text[] IS NULL OR severidad::text = ANY (${severidades}::text[]))
      AND (${categorias}::text[] IS NULL OR categoria = ANY (${categorias}::text[]))
      AND (${subcategorias}::text[] IS NULL OR subcategoria = ANY (${subcategorias}::text[]))
      AND (${filtros.soloPendientes ?? false}::boolean = false OR en_revision)
      -- sin_acentos (migración 112) y no unaccent: la extensión no está
      -- instalada. Baja a minúsculas los dos lados, así que va LIKE y no ILIKE.
      AND (${texto}::text IS NULL OR (
            sin_acentos(ruta) LIKE sin_acentos(${texto})
         OR sin_acentos(localidad) LIKE sin_acentos(${texto})
         OR sin_acentos(provincia) LIKE sin_acentos(${texto})
         OR sin_acentos(resumen) LIKE sin_acentos(${texto})
         OR id::text LIKE ${texto}))
    ORDER BY ${ORDEN_EVENTOS}
    LIMIT ${TOPE_EVENTOS}
  `;
  return filas<EventoNucleo>(rows.map(({ en_revision, ...e }) => ({ ...e, pendiente_validacion: en_revision })));
}

// Una ventana puede terminar antes de que la ingesta actualice estado.
// Conservar el estado original para la auditoría y distinguir la situación actual.
function situacionAlConsultar(f: unknown) {
  const evento = fila<EventoNucleo>(f);
  if (evento.vigente === false && evento.situacion !== "REVOCADO" && evento.urgencia === "pasada") {
    evento.situacion = "VENCIDO";
  }
  return evento;
}

/**
 * Recorrer todos los cálculos que usaron el parte, incluidos los informativos.
 * Elegir primero los identificadores evita armar geometrías y evidencia de
 * cientos de tramos para una sola pantalla. Una señal repetida no suma otra fila.
 */
export async function calculosDeParte(
  evento: number, pagina = 1, ruta: string | null = null, ventana: number | null = null, vigentes = false,
) {
  const tamano = 8;
  const resultado = await sql`
    WITH vinculos AS MATERIALIZED (
        SELECT DISTINCT ae.amenaza_id FROM amenaza_evidencia ae WHERE ae.event_id=${evento}
    ), calculos AS MATERIALIZED (
        SELECT a.id, a.estado, a.calculado_en, a.ventana_horas, r.ruta, r.km_oficial,
               v.evaluado_en, v.vigente_hasta, coalesce(v.vigencia,'reemplazada') AS vigencia
          FROM vinculos x JOIN amenazas a ON a.id=x.amenaza_id
          JOIN red_vial r ON r.id=a.tramo_id
          LEFT JOIN estado_actual_tramo v ON v.tramo_id=a.tramo_id
           AND v.ventana_horas=a.ventana_horas AND v.amenaza_id=a.id
    ), ordenados AS MATERIALIZED (
        SELECT c.*, row_number() OVER (ORDER BY (c.vigencia='vigente') DESC, c.estado DESC,
               c.calculado_en DESC, c.id DESC) AS posicion FROM calculos c
         WHERE (${ruta}::text IS NULL OR c.ruta=${ruta})
           AND (${ventana}::int IS NULL OR c.ventana_horas=${ventana})
           AND (NOT ${vigentes}::boolean OR c.vigencia='vigente')
    ), pagina AS MATERIALIZED (
        SELECT * FROM ordenados ORDER BY posicion LIMIT ${tamano} OFFSET ${(pagina - 1) * tamano}
    ), totales AS (
        SELECT count(*)::int AS total,
               count(*) FILTER(WHERE vigencia='vigente')::int AS vigentes,
               md5(coalesce(string_agg(id || '-' || vigencia,',' ORDER BY posicion),'')) AS version,
               ARRAY(SELECT DISTINCT ruta FROM calculos WHERE ruta IS NOT NULL ORDER BY ruta) AS rutas
          FROM ordenados
    )
    SELECT to_jsonb(t) AS datos, p.evaluado_en, p.vigente_hasta, p.vigencia, p.km_oficial, a.*
      FROM totales t LEFT JOIN pagina p ON true
      LEFT JOIN amenazas_nucleo a ON a.id=p.id
     ORDER BY p.posicion
  `;
  const { datos } = resultado[0];
  const calculos = { ...datos, pagina, tamano } as PaginaDeCalculos;
  const amenazas = filas<AmenazaNucleo>(resultado.filter((r) => r.id != null).map((fila) => {
    const { datos, ...resto } = fila;
    void datos;
    return resto;
  }));
  return { calculos, amenazas };
}

export async function obtenerDetalleEvento(
  id: number,
): Promise<DetalleEvento | null> {
  const [evento] = await sql`
    SELECT e.*, (${eventoEstaPasando("e")}) AS vigente,
           (SELECT a.control_area FROM avisos_cap_territorio a WHERE a.evento_id=e.id) AS control_area,
           CASE WHEN e.ruta IS NULL AND ST_Dimension(original.geom::geometry)=2
                THEN rotulo_zona_smn(original.geom::geometry) END AS zona_smn,
           c.motivo AS motivo_revision, c.version AS version_revision,
           c.raw_document_id AS documento_revision, c.motivo IS NOT NULL AS pendiente_validacion,
           coalesce((SELECT jsonb_agg(x ORDER BY x.id DESC) FROM (
             SELECT id,actor,accion,nota,creada_en AS registrada_en FROM intervenciones_evento
             WHERE event_id=e.id ORDER BY id DESC LIMIT 20
           ) x),'[]') AS intervenciones
      FROM eventos_nucleo e JOIN events original ON original.id=e.id
      JOIN control_partes c ON c.id=e.id WHERE e.id=${id}
  `;
  if (!evento) return null;

  // Tres viajes en paralelo: el detalle es un round-trip para el front
  // (REQUERIMIENTOS §2) pero no tiene por qué serlo contra la base.
  const [observaciones, revisiones, vinculados, hitos, verificaciones] = await Promise.all([
    sql`SELECT * FROM observaciones_nucleo WHERE event_id = ${id}
        ORDER BY creado_en, id`,
    sql`SELECT id, event_id, conocido_desde, conocido_hasta, motivo,
               campos_cambiados, ingestion_run_id, tipo, severidad, estado,
               naturaleza_ventana, ruta, km_desde::float8 AS km_desde,
               km_hasta::float8 AS km_hasta, confianza::float8 AS confianza,
               probabilidad_ocurrencia::float8 AS probabilidad_ocurrencia,
               cantidad_fuentes, contradicho, ocurrido_desde, ocurrido_hasta,
               publicado_en, primera_vez_visto, ultima_actualizacion
          FROM event_revisiones WHERE event_id = ${id}
         ORDER BY conocido_desde, id`,
    calculosDeParte(id),
    sql`SELECT hitos_evento(${id}) AS hitos`,
    // Quién firmó qué pasó. `impactos` no entra al motor ni a la confianza:
    // esto es el registro de que un humano MIRÓ, y hasta ahora se escribía
    // desde el dashboard sin que lo leyera nadie. Lista vacía = sin
    // verificación humana, y la UI lo dice con esas palabras.
    //
    // AGREGADO por firma y no una fila por `impacto`: `firmarConsecuenciaEnDb`
    // toca todas las filas del hecho en un solo UPDATE, así que un evento de 27
    // tramos × 5 fenómenos deja 135 filas con el mismo firmante, el mismo
    // instante y la misma consecuencia. Medido en la ficha del evento 131279:
    // 135 renglones idénticos que entierran el dato en vez de mostrarlo.
    sql`SELECT i.verificado_por, i.verificado_en,
               i.consecuencia::text AS consecuencia, i.origen::text AS origen,
               COUNT(DISTINCT i.tramo_id)::int AS tramos,
               ARRAY(SELECT DISTINCT x FROM unnest(array_agg(i.fenomeno)) x
                      ORDER BY x) AS fenomenos,
               ARRAY(SELECT DISTINCT x FROM unnest(array_agg(r.ruta)) x
                      WHERE x IS NOT NULL ORDER BY x) AS rutas,
               -- Las notas distintas se muestran TODAS: si dos firmas del mismo
               -- instante dijeran cosas diferentes, esconder una sería inventar
               -- un consenso que no hubo.
               string_agg(DISTINCT i.nota, ' · ') AS nota
          FROM impactos i
          LEFT JOIN red_vial r ON r.id = i.tramo_id
         WHERE i.hecho_id = ${id} AND i.verificado_en IS NOT NULL
         GROUP BY i.verificado_por, i.verificado_en, i.consecuencia, i.origen
         ORDER BY i.verificado_en DESC`,
  ]);

  const idsDocumento = [
    ...new Set(
      observaciones
        .map((o) => o.raw_document_id as number | null)
        .filter((v): v is number => v !== null),
    ),
  ];
  const idsFuente = [...new Set(observaciones.map((o) => o.source_id as number))];

  const [documentos, fuentes] = await Promise.all([
    idsDocumento.length
      ? sql`SELECT * FROM raw_documents WHERE id = ANY (${idsDocumento}::bigint[])
             ORDER BY capturado_en DESC`
      : Promise.resolve([]),
    idsFuente.length
      ? sql`SELECT * FROM fuentes_nucleo WHERE id = ANY (${idsFuente}::bigint[])
             ORDER BY clave`
      : Promise.resolve([]),
  ]);

  return {
    evento: situacionAlConsultar(evento),
    observaciones: filas<ObservacionNucleo>(observaciones),
    documentos: filas<DocumentoCrudo>(documentos),
    revisiones: filas<EventoRevision>(revisiones),
    ...vinculados,
    hitos: fila<DetalleEvento["hitos"]>(hitos[0]?.hitos ?? []),
    fuentes: filas<FuenteNucleo>(fuentes),
    verificaciones: filas<VerificacionDeHecho>(verificaciones),
  };
}

// ---------------------------------------------------------------------------
// Amenazas
// ---------------------------------------------------------------------------

/**
 * Amenazas vigentes de una ventana, desde WATCH. `amenaza_vigente` conserva
 * la última fila de cada par (tramo, ventana), incluidas las vueltas a INFO.
 */
export async function listarAmenazasNucleo(
  ventana: VentanaHoras = 24,
): Promise<AmenazaNucleo[]> {
  const rows = await sql`
    SELECT n.*, v.evaluado_en, v.vigente_hasta, v.vigencia, v.horizonte_hasta,
           CASE WHEN n.forzada_por_cierre THEN 'parte_oficial' ELSE 'estimacion' END AS origen
      FROM estado_actual_tramo v
      JOIN amenazas_nucleo n ON n.id = v.amenaza_id
     WHERE v.ventana_horas = ${ventana} AND v.vigencia = 'vigente'
       AND v.estado IN ('WATCH', 'WARNING', 'CRITICAL')
     ORDER BY CASE n.estado WHEN 'CRITICAL' THEN 3 WHEN 'WARNING' THEN 2 ELSE 1 END DESC,
              n.probabilidad DESC, n.id
     LIMIT ${TOPE_EVENTOS}
  `;
  return filas<AmenazaNucleo>(rows);
}

// ---------------------------------------------------------------------------
// Fuentes
// ---------------------------------------------------------------------------

export async function listarFuentesNucleo(): Promise<FuenteNucleo[]> {
  const rows = await sql`SELECT * FROM fuentes_nucleo ORDER BY clave`;
  return filas<FuenteNucleo>(rows);
}

const COLUMNAS_CORRIDA = sql`
  id, source_id, iniciada_en, terminada_en, estado, items_encontrados,
  items_nuevos, items_repetidos, error_mensaje, duracion_ms,
  costo_llm_usd::float8 AS costo_llm_usd, clase_fallo, dry_run
`;

export async function obtenerDetalleFuente(
  id: number,
): Promise<DetalleFuente | null> {
  const [fuente] = await sql`SELECT * FROM fuentes_nucleo WHERE id = ${id}`;
  if (!fuente) return null;

  const clave = fuente.clave as string;
  const linaje = fuente.linaje_raiz as string;

  const [corridas, ultimoDocumento, observacionesHoy, repetidoras, originadora, fallosParseo] =
    await Promise.all([
      sql`SELECT ${COLUMNAS_CORRIDA} FROM ingestion_runs
           WHERE source_id = ${id} ORDER BY iniciada_en DESC LIMIT 50`,
      sql`SELECT * FROM raw_documents WHERE source_id = ${id}
           ORDER BY capturado_en DESC, id DESC LIMIT 1`,
      sql`SELECT * FROM observaciones_nucleo
           WHERE source_id = ${id}
             AND creado_en >= date_trunc('day', now() AT TIME ZONE 'America/Argentina/Buenos_Aires')
                              AT TIME ZONE 'America/Argentina/Buenos_Aires'
           ORDER BY creado_en DESC LIMIT 500`,
      // Repetidoras: las que declaran a ésta como raíz. Una fuente que se
      // apunta a sí misma es la originadora, no su propia repetidora.
      sql`SELECT * FROM fuentes_nucleo
           WHERE linaje_raiz = ${clave} AND clave <> ${clave} ORDER BY clave`,
      clave === linaje
        ? Promise.resolve([])
        : sql`SELECT * FROM fuentes_nucleo WHERE clave = ${linaje} LIMIT 1`,
      // Agrupado por FORMA del payload, no por documento: es la diferencia
      // entre "un parser roto" y "96 fallas".
      sql`SELECT fingerprint_forma, version_parser, documentos::int AS documentos,
                 intentos::int AS intentos, desde, hasta
            FROM incidentes_drift
           WHERE source_id = ${id} AND NOT resuelto
           ORDER BY hasta DESC`,
    ]);

  return {
    fuente: fila<FuenteNucleo>(fuente),
    fallos_parseo: filas<DetalleFuente["fallos_parseo"][number]>(fallosParseo),
    corridas: filas<CorridaIngesta>(corridas),
    ultimo_documento: ultimoDocumento[0]
      ? fila<DocumentoCrudo>(ultimoDocumento[0])
      : null,
    observaciones_hoy: filas<ObservacionNucleo>(observacionesHoy),
    repetidoras: filas<FuenteNucleo>(repetidoras),
    originadora: originadora[0] ? fila<FuenteNucleo>(originadora[0]) : null,
  };
}

// ---------------------------------------------------------------------------
// Documentos crudos
// ---------------------------------------------------------------------------

export async function obtenerDetalleDocumento(
  id: number,
): Promise<DetalleDocumento | null> {
  const [documento] = await sql`SELECT * FROM raw_documents WHERE id = ${id}`;
  if (!documento) return null;

  const [fuente] = await sql`
    SELECT * FROM fuentes_nucleo WHERE id = ${documento.source_id}
  `;
  const observaciones = await sql`
    SELECT * FROM observaciones_nucleo WHERE raw_document_id = ${id}
     ORDER BY creado_en, id
  `;
  const idsEvento = [
    ...new Set(
      observaciones
        .map((o) => o.event_id as number | null)
        .filter((v): v is number => v !== null),
    ),
  ];
  const eventos = idsEvento.length
    ? await sql`SELECT * FROM eventos_nucleo WHERE id = ANY (${idsEvento}::bigint[])
                 ORDER BY ${ORDEN_EVENTOS}`
    : [];

  return {
    documento: fila<DocumentoCrudo>(documento),
    fuente: fila<FuenteNucleo>(fuente),
    observaciones: filas<ObservacionNucleo>(observaciones),
    eventos: filas<EventoNucleo>(eventos),
  };
}

// ---------------------------------------------------------------------------
// Salud
// ---------------------------------------------------------------------------

/** Espejo exacto de `calcularSalud` (`web/data/escenarios.ts`). */
export async function saludSistema(
  fuentes: Promise<FuenteNucleo[]> = listarFuentesNucleo(),
): Promise<SaludSistema> {
  const [todas, [agregados]] = await Promise.all([
    fuentes,
    sql`SELECT
          (SELECT count(*)::int FROM partes_en_seguimiento WHERE vigente) AS eventos_activos,
          (SELECT count(*)::int FROM observations
            WHERE creado_en >= now() - interval '24 hours')          AS observaciones_24h,
          (SELECT count(*)::int FROM control_partes c JOIN partes_en_seguimiento v USING(id)
            WHERE c.motivo IS NOT NULL AND v.vigente)                              AS pendientes_revision`,
  ]);

  const conProblema = todas.filter(
    (f) => f.estado_salud !== "sana" && f.estado_salud !== "apagada",
  );

  return {
    calculado_en: new Date().toISOString(),
    eventos_activos: agregados.eventos_activos as number,
    fuentes_online: todas.filter((f) => f.estado_salud === "sana").length,
    fuentes_con_error: todas.filter((f) =>
      ["caida", "atrasada", "ok_sin_dato_nuevo", "sin_cerrar"].includes(
        f.estado_salud,
      ),
    ).length,
    fuentes_total: todas.length,
    observaciones_24h: agregados.observaciones_24h as number,
    pendientes_revision: agregados.pendientes_revision as number,
    fuentes_con_problema: conProblema,
  };
}

// ---------------------------------------------------------------------------
// Instantánea inicial
// ---------------------------------------------------------------------------

/**
 * Lo que el tablero necesita para pintar sin pedir nada más.
 *
 * NO trae observaciones, documentos ni revisiones completos: son 11.768,
 * 14.488 y >100.000 filas. Esos tres arreglos quedan vacíos y se llenan por
 * detalle (`obtenerDetalleEvento`), que es exactamente el caso en que se
 * necesitan.
 */
export async function instantaneaInicial(): Promise<Instantanea> {
  const fuentesEnCurso = listarFuentesNucleo();
  const [eventos, amenazas, fuentes, corridas, salud] = await Promise.all([
    listarEventosNucleo(),
    listarAmenazasNucleo(24),
    fuentesEnCurso,
    sql`SELECT ${COLUMNAS_CORRIDA} FROM ingestion_runs
         WHERE iniciada_en >= now() - interval '24 hours'
         ORDER BY iniciada_en DESC LIMIT 1000`,
    saludSistema(fuentesEnCurso),
  ]);

  return {
    // Con datos reales no hay escenarios; el selector sólo se muestra con el
    // mock (`NUCLEO_DATOS=mock`).
    escenario: "base",
    cargando: false,
    version: 0,
    ahora: new Date().toISOString(),
    eventos,
    observaciones: [],
    documentos: [],
    revisiones: [],
    amenazas,
    fuentes,
    corridas: filas<CorridaIngesta>(corridas),
    salud,
  };
}

// ---------------------------------------------------------------------------
// Mutaciones
// ---------------------------------------------------------------------------

/**
 * Ninguna de estas funciones escribe `event_revisiones`: eso lo hace el
 * trigger `tr_events_revision`, en la misma transacción, como cualquier otro
 * cambio sobre `events` (CLAUDE.md). Escribirla desde acá produciría filas
 * duplicadas o inconsistentes con las que deja la ingesta.
 */

async function eventoNucleo(id: number): Promise<EventoNucleo> {
  const [e] = await sql`SELECT q.*, (${eventoEstaPasando("q")}) AS vigente
    FROM (${EVENTOS_CON_CONTROL}) q WHERE q.id=${id}`;
  if (!e) throw new Error(`no existe el evento ${id}`);
  const { en_revision, ...evento } = e;
  return situacionAlConsultar({ ...evento, pendiente_validacion: en_revision });
}

type RevisionDeTurno = FirmaEdicion;
type AccionEvento = "editar" | "confirmar" | "descartar" | "reabrir" | "combinar";

// La revisión de events ya registra el cambio. Este rastro adicional conserva
// quién lo provocó, también cuando el único cambio fue una nota o un veredicto.
async function intervenir(
  id: number, accion: AccionEvento, nota: string | null,
  cambiar: (tx: postgres.TransactionSql, anterior: string) => Promise<void>,
  destino?: number,
  turno?: RevisionDeTurno,
) {
  await sql.begin(async (tx) => {
    const ids = destino === undefined ? [id] : [id, destino];
    const originales = await tx`
      SELECT id, estado, (to_jsonb(e) - 'geom')::text AS anterior
        FROM events e WHERE id = ANY(${ids}::bigint[]) ORDER BY id FOR UPDATE
    `;
    if (originales.length !== ids.length) throw new EntradaInvalida("No se encontró el evento");
    const original = originales.find((e) => e.id === id)!;
    if (turno) {
      const [vigente] = await tx`SELECT version FROM control_partes WHERE id=${id} AND motivo IS NOT NULL`;
      const [objetivo] = destino === undefined ? [] :
        await tx`SELECT version FROM control_partes WHERE id=${destino} AND activo`;
      if (!vigente || vigente.version !== turno.version ||
          (destino !== undefined && (!objetivo || objetivo.version !== turno.versionDestino))) {
        throw Object.assign(new Error("La versión cambió"), { code: "P0152" });
      }
    }
    if (original.estado === "desmentido" && !["descartar", "reabrir"].includes(accion)) {
      throw new EntradaInvalida("El caso fue descartado. Revisá el nuevo parte antes de reabrirlo.");
    }
    if (accion === "reabrir") {
      const [pendiente] = await tx`SELECT id FROM revision_partes
        WHERE event_id=${id} AND motivo='nuevo_tras_desmentido' AND resuelta_en IS NULL FOR UPDATE`;
      if (original.estado !== "desmentido" || !pendiente || !nota?.trim()) {
        throw new EntradaInvalida("Se requiere un parte posterior al descarte y una nota para reabrir el caso.");
      }
    }
    await cambiar(tx, original.anterior);
    await tx`
      INSERT INTO intervenciones_evento(event_id,actor,accion,anterior,posterior,nota)
      SELECT id,${turno?.actor ?? "dashboard"},${accion},${original.anterior}::text::jsonb,to_jsonb(e)-'geom',${nota}
        FROM events e WHERE id=${id}
    `;
    if (accion === "editar") {
      await tx`INSERT INTO revision_partes(event_id,motivo) VALUES (${id},'edicion')
        ON CONFLICT (event_id,motivo) WHERE resuelta_en IS NULL DO NOTHING`;
    } else {
      await tx`UPDATE revision_partes SET resuelta_en=now(), resolucion=${accion}
                WHERE event_id=${id} AND resuelta_en IS NULL`;
    }
  });
  return eventoNucleo(destino ?? id);
}

export async function confirmarEvento(id: number, nota: string | null = null, reabrir = false, turno?: RevisionDeTurno) {
  return intervenir(id, reabrir ? "reabrir" : "confirmar", nota, async (tx) => {
    await tx`
      UPDATE events
         SET revisado_por_humano = true, veredicto_humano = 'correcto',
             estado = CASE WHEN ${reabrir} THEN 'activo'::estado_evento ELSE estado END,
             revisado_en = now(), notas_revision = COALESCE(${nota}::text, notas_revision)
       WHERE id = ${id}
    `;
  }, undefined, turno);
}

export async function descartarEvento(
  id: number,
  veredicto: "incorrecto" | "no_es_vial",
  nota: string | null = null,
  turno?: RevisionDeTurno,
) {
  return intervenir(id, "descartar", nota, async (tx) => {
    await tx`
      UPDATE events
         SET estado = 'desmentido', revisado_por_humano = true,
             veredicto_humano = ${veredicto}, revisado_en = now(),
             notas_revision = COALESCE(${nota}::text, notas_revision)
       WHERE id = ${id}
    `;
  }, undefined, turno);
}

/** Los únicos campos editables a mano (`CambiosEdicion`). */
const CAMPOS_EDITABLES = [
  "tipo",
  "severidad",
  "ruta",
  "km_desde",
  "km_hasta",
  "localidad",
  "provincia",
  "resumen",
  "ocurrido_desde",
  "ocurrido_hasta",
  "sentido",
] as const;

export async function editarEvento(
  id: number,
  cambios: CambiosEdicion,
  turno?: RevisionDeTurno,
): Promise<EventoNucleo> {
  const entradas = Object.entries(cambios).filter(
    ([k, v]) =>
      (CAMPOS_EDITABLES as readonly string[]).includes(k) && v !== undefined,
  );
  if (!entradas.length || entradas.length !== Object.keys(cambios).length) {
    throw new EntradaInvalida("Enviá sólo los campos editables que cambiaste.");
  }

  const parche = Object.fromEntries(entradas);
  if (typeof parche.ruta === "string") parche.ruta = rutaCanonica(parche.ruta);

  // Una edición humana no renueva el reloj de la fuente. Actualizar posición y
  // atributos juntos para guardar una única revisión, sin posición intermedia.
  return intervenir(id, "editar", null, async (tx, anterior) => {
    const previo: CambiosEdicion = JSON.parse(anterior);
    validarEdicion(previo, parche);
    const reubicar = (["ruta", "km_desde", "km_hasta"] as const)
      .some((k) => k in parche && parche[k] !== previo[k]);
    const nuevo = { ...previo, ...parche };
    if (reubicar) {
      // Un punto proporcionado por la fuente tiene prioridad. Una posición
      // interpolada deja de ser válida si ya no hay mojones para el nuevo km.
      await tx`
        WITH nueva AS (
          SELECT geom_por_ruta_km_nucleo(${nuevo.ruta ?? null}, ${nuevo.km_desde ?? null},
                                         ${nuevo.km_hasta ?? null}) AS g
        )
        UPDATE events SET ${tx(parche, ...Object.keys(parche))},
          geom = CASE WHEN geom_derivada OR geom IS NULL THEN nueva.g ELSE geom END,
          geom_derivada = (geom_derivada OR geom IS NULL) AND nueva.g IS NOT NULL
        FROM nueva WHERE id = ${id}
      `;
    } else {
      await tx`UPDATE events SET ${tx(parche, ...Object.keys(parche))} WHERE id = ${id}`;
    }
  }, undefined, turno);
}

/**
 * Combinar: las observaciones del origen pasan al destino, el destino recalcula
 * `cantidad_fuentes` por LINAJES distintos (no por `source_id`: cuatro
 * republicaciones de la misma fuente no son cuatro fuentes) y el origen queda
 * `desmentido`.
 */
export async function combinarEventos(
  idOrigen: number,
  idDestino: number,
  turno?: RevisionDeTurno,
): Promise<EventoNucleo> {
  if (idOrigen === idDestino) throw new EntradaInvalida("origen y destino son el mismo evento");
  return intervenir(idOrigen, "combinar", `Destino #${idDestino}`, async (tx) => {
    const [destino] = await tx`SELECT id FROM events
      WHERE id=${idDestino} AND estado IN ('activo','dudoso')`;
    if (!destino) throw new EntradaInvalida("El destino debe estar activo o en revisión.");
    await tx`UPDATE eventos_unificados SET destino_id=${idDestino} WHERE destino_id=${idOrigen}`;
    await tx`INSERT INTO eventos_unificados(origen_id,destino_id) VALUES (${idOrigen},${idDestino})`;
    await tx`UPDATE observations SET event_id = ${idDestino} WHERE event_id = ${idOrigen}`;
    await tx`
      UPDATE events e
         SET cantidad_fuentes = COALESCE((
               SELECT count(DISTINCT COALESCE(s.linaje_raiz,s.clave))::int
                 FROM observations o JOIN sources s ON s.id = o.source_id
                WHERE o.event_id = ${idDestino}), 0)
       WHERE e.id = ${idDestino}
    `;
    await tx`
      UPDATE events
         SET estado = 'desmentido',
             notas_revision = COALESCE(notas_revision || E'\n', '')
                              || ${`Combinado con el evento ${idDestino}`}
       WHERE id = ${idOrigen}
    `;
    await tx`INSERT INTO revision_partes(event_id,motivo) VALUES (${idDestino},'edicion')
      ON CONFLICT (event_id,motivo) WHERE resuelta_en IS NULL DO NOTHING`;
  }, idDestino, turno);
}

// ---------------------------------------------------------------------------
// Carga manual
// ---------------------------------------------------------------------------

/**
 * `contenido_hash` es sha256 de un JSON con las claves ORDENADAS, no de los
 * bytes que mandó el formulario: es el mismo motivo por el que toda fuente que
 * reserializa JSON pasa por `core.geoservicios.serializar_estable` (CLAUDE.md).
 * Sin orden estable, dos cargas idénticas dan hashes distintos y el `UNIQUE`
 * de `raw_documents` deja de significar "el mismo documento".
 *
 * NO lleva la hora adentro, a propósito: si la llevara, el hash sería único
 * siempre y el UNIQUE dejaría de detectar nada. Cargar dos veces exactamente
 * el mismo parte es un doble submit, y el error que devuelve es la respuesta
 * correcta.
 */
function hashEstable(valor: unknown): string {
  const orden = (v: unknown): unknown => {
    if (Array.isArray(v)) return v.map(orden);
    if (v !== null && typeof v === "object") {
      return Object.fromEntries(
        Object.entries(v as Record<string, unknown>)
          .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
          .map(([k, x]) => [k, orden(x)]),
      );
    }
    return v;
  };
  return createHash("sha256").update(JSON.stringify(orden(valor))).digest("hex");
}

/** WKT/GeoJSON de la ubicación declarada en el formulario. */
function geomDeUbicacion(carga: CargaManual): {
  geojson: string | null;
  ruta: string | null;
  km_desde: number | null;
  km_hasta: number | null;
  localidad: string | null;
  provincia: string | null;
} {
  const vacio = {
    ruta: null,
    km_desde: null,
    km_hasta: null,
    localidad: null,
    provincia: null,
  };
  const u = carga.ubicacion;
  switch (u.modo) {
    case "pin":
    case "punto":
      return {
        ...vacio,
        geojson: JSON.stringify({ type: "Point", coordinates: u.coordenadas }),
      };
    case "linea":
      return {
        ...vacio,
        geojson: JSON.stringify({ type: "LineString", coordinates: u.coordenadas }),
      };
    case "poligono": {
      const a = u.anillo;
      const cerrado =
        a.length > 0 && a[0]![0] === a[a.length - 1]![0] && a[0]![1] === a[a.length - 1]![1]
          ? a
          : [...a, a[0]!];
      return {
        ...vacio,
        geojson: JSON.stringify({ type: "Polygon", coordinates: [cerrado] }),
      };
    }
    case "ruta_km":
      // La geometría no se arma acá: la resuelve `geom_por_ruta_km_nucleo`
      // contra `mojones_km`, igual que la ingesta.
      return {
        geojson: null,
        ruta: u.ruta,
        km_desde: u.km_desde,
        km_hasta: u.km_hasta,
        localidad: null,
        provincia: null,
      };
    case "localidad":
      return {
        ...vacio,
        geojson: null,
        localidad: u.localidad,
        provincia: u.provincia,
      };
  }
}

export async function crearCargaManual(
  carga: CargaManual,
): Promise<ResultadoCarga> {
  const ubic = geomDeUbicacion(carga);
  const sentido =
    carga.ubicacion.modo === "ruta_km" ? carga.ubicacion.sentido : "desconocido";
  const urls = carga.evidencia
    .map((e) => e.url)
    .filter((u): u is string => u !== null);

  // Un hecho anunciado para mañana todavía no está ocurriendo. La
  // predicción conserva su naturaleza aun cuando ya llegó la hora de inicio.
  const confirmado = carga.clase === "evento_confirmado";
  const prediccion = carga.clase === "prediccion";
  const confianza = confirmado ? 0.9 : prediccion ? 0.6 : 0.3;
  const ahora = Date.now();
  const vencido = carga.ocurrido_hasta && Date.parse(carga.ocurrido_hasta) <= ahora;
  const naturaleza = prediccion ? "pronosticada" :
    !carga.ocurrido_desde ? "desconocida" :
    Date.parse(carga.ocurrido_desde) > ahora ? "anunciada" : "observada";

  const ids = await sql
    .begin(async (tx) => {
      const [fuente] = await tx`SELECT id FROM sources WHERE clave = 'manual'`;
      if (!fuente) throw new Error("falta la fuente 'manual' (migración 112)");

      // `tx.json` tipa su argumento como JSON plano y `EvidenciaAdjunta[]` no
      // encaja en esa firma aunque sea serializable; el cast es sobre el tipo,
      // no sobre el valor.
      const metadatos = {
        cargado_por: carga.cargado_por,
        origen: carga.origen,
        clase: carga.clase,
        evidencia: carga.evidencia,
      };
      const [doc] = await tx`
        INSERT INTO raw_documents (source_id, url, contenido_hash, contenido_texto,
                                   capturado_en, content_type, metadatos)
        VALUES (${fuente.id}, ${urls[0] ?? carga.origen.url ?? null},
                ${hashEstable(carga)},
                ${[carga.descripcion, ...urls].join(" | ")},
                now(), 'text/plain', ${tx.json(metadatos as never)})
        RETURNING id
      `;

      // Los `::text`/`::numeric` NO son decorativos: postgres.js manda los
      // parámetros sin tipo declarado y Postgres no puede resolver la
      // sobrecarga, así que sin ellos falla con "function
      // st_geogfromgeojson(unknown) does not exist" — y recién al enviar el
      // formulario, no al compilar.
      const geom = ubic.geojson
        // `ST_GeogFromGeoJSON` NO EXISTE en PostGIS: la única familia que lee
        // GeoJSON es `ST_GeomFromGeoJSON`, y devuelve `geometry`. El cast a
        // `geography` es el que corresponde porque `events.geom` y
        // `observations.geom` son geography (CLAUDE.md).
        ? tx`ST_GeomFromGeoJSON(${ubic.geojson}::text)::geography`
        : tx`geom_por_ruta_km_nucleo(${ubic.ruta}::text, ${ubic.km_desde}::numeric, ${ubic.km_hasta}::numeric)`;

      if (carga.ubicacion.modo === "poligono") {
        const [forma] = await tx`SELECT ST_IsValid((${geom})::geometry) AS valida`;
        if (!forma.valida) throw new EntradaInvalida("El polígono se cruza o no tiene área. Revisá los vértices.");
      }
      const [obs] = await tx`
        INSERT INTO observations (raw_document_id, source_id, tipo, ruta, km_desde,
                                  km_hasta, sentido, localidad, provincia, causa,
                                  descripcion_original, severidad, extraido_por,
                                  geom, creado_en, ocurrido_desde, ocurrido_hasta,
                                  publicado_en, naturaleza_ventana)
        VALUES (${doc.id}, ${fuente.id}, ${carga.tipo}, ${ubic.ruta}, ${ubic.km_desde},
                ${ubic.km_hasta}, ${sentido}, ${ubic.localidad}, ${ubic.provincia},
                ${carga.causa}, ${carga.descripcion}, ${carga.severidad}, 'regla',
                ${geom}, now(), ${carga.ocurrido_desde}, ${carga.ocurrido_hasta},
                now(), ${naturaleza})
        RETURNING id, geom IS NOT NULL AS tiene_geom
      `;

      // `clase = 'observacion'` NO crea evento: es material crudo que la dedup
      // va a enganchar (o no) a un hecho existente.
      let eventoId: number | null = null;
      if (carga.clase !== "observacion") {
        const [ev] = await tx`
          INSERT INTO events (tipo, ruta, km_desde, km_hasta, sentido, localidad,
                              provincia, causa, resumen, severidad, estado,
                              confianza, cantidad_fuentes, geom, geom_derivada,
                              revisado_por_humano, veredicto_humano, revisado_en,
                              ocurrido_desde, ocurrido_hasta, publicado_en,
                              naturaleza_ventana, clave_estable)
          VALUES (${carga.tipo}, ${ubic.ruta}, ${ubic.km_desde}, ${ubic.km_hasta},
                  ${sentido}, ${ubic.localidad}, ${ubic.provincia}, ${carga.causa},
                  ${carga.descripcion}, ${carga.severidad}, ${vencido ? 'vencido' : 'activo'},
                  ${confianza}, 1, ${geom}, ${ubic.geojson === null && obs.tiene_geom},
                  ${confirmado}, ${confirmado ? "correcto" : null},
                  ${confirmado ? tx`now()` : null},
                  ${carga.ocurrido_desde}, ${carga.ocurrido_hasta}, now(),
                  ${naturaleza}, ${`manual:${doc.id}`})
          RETURNING id
        `;
        eventoId = ev.id as number;
        await tx`UPDATE observations SET event_id = ${eventoId} WHERE id = ${obs.id}`;
      }
      return { docId: doc.id as number, obsId: obs.id as number, eventoId };
    });

  const [documento] = await sql`SELECT * FROM raw_documents WHERE id = ${ids.docId}`;
  const [observacion] = await sql`SELECT * FROM observaciones_nucleo WHERE id = ${ids.obsId}`;

  return {
    documento: fila<DocumentoCrudo>(documento),
    observacion: fila<ObservacionNucleo>(observacion),
    evento: ids.eventoId === null ? null : await eventoNucleo(ids.eventoId),
  };
}
