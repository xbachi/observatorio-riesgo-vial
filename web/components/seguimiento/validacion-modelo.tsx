import Link from "next/link";
import { sql } from "@/lib/db";
import { formatearFechaHora, formatearNumero, formatearPorcentaje } from "@/lib/formato";

interface Informe {
  id: number;
  corrido_en: Date;
  desde: Date;
  hasta: Date;
  alcance: string;
  prediccion: { total: number; anticipados: number; recall: number | null };
  acierto: { total: number; aciertos: number; precision: number | null };
  medible: { prediccion: boolean; acierto: boolean };
  motivos: string[] | null;
}

const LIMITES: Record<string,string> = {
  historia_insuficiente: "faltan días de historia del motor",
  verdad_de_campo_insuficiente: "faltan impactos verificados",
  sin_verdad_firmada_por_humano: "falta verificación humana",
  completitud_del_corpus_no_afirmada: "queda por confirmar la cobertura del catálogo",
  completitud_del_corpus_negada: "el catálogo está incompleto",
  sin_denominador: "faltan casos evaluables",
  muestra_insuficiente: "la muestra es pequeña",
  sin_ventana_declarada_por_la_fuente: "falta el inicio observado",
  horizonte_censurado_por_historia: "el histórico es más corto que el horizonte",
};

function tasa(medible: boolean, valor: number | null, base: number) {
  return medible && base > 0 && valor != null && Number.isFinite(valor) ?
    formatearPorcentaje(valor * 100,1) : "Sin estimar";
}

export async function ValidacionModelo({ dias }: { dias: number }) {
  // Leer el último informe de la serie pública, con su propio alcance.
  // El rango del panel aplica sólo al registro de avisos y testimonios.
  const [avisos, informes] = await Promise.all([
    sql<{ emitidos: number; decisiones: number; testimonios: number; situados: number; inicios: number }[]>`
      SELECT count(*)::int AS emitidos, count(r.id)::int AS decisiones, count(i.id)::int AS testimonios,
             count(*) FILTER(WHERE i.tramo_confirmado AND i.observado_desde IS NOT NULL)::int AS situados,
             count(*) FILTER(WHERE i.tramo_confirmado AND i.observado_desde IS NOT NULL
                            AND i.inicio_confirmado AND i.consecuencia<>'sin_impacto')::int AS inicios
        FROM alertas a
        LEFT JOIN alerta_respuestas r ON r.alerta_id=a.id AND r.respondida_en<statement_timestamp()
        LEFT JOIN impactos i ON i.id=r.impacto_id AND i.alerta_id=a.id AND i.verificado_en<statement_timestamp()
       WHERE a.emitida_en>=statement_timestamp()-make_interval(days=>${dias}) AND a.emitida_en<statement_timestamp()
    `,
    sql<Informe[]>`
      SELECT id::int,corrido_en,desde,hasta,parametros->>'alcance' AS alcance,
             resultados->'prediccion' AS prediccion, resultados->'acierto' AS acierto,
             resultados->'calculable_por_metrica' AS medible,resultados->'motivos' AS motivos
        FROM backtest_corridas
       WHERE resultados->>'version_metricas'='2' AND parametros->>'incluir_backfill'='false'
         AND hasta<=corrido_en AND corrido_en<=statement_timestamp()
         AND jsonb_typeof(resultados->'prediccion')='object' AND jsonb_typeof(resultados->'acierto')='object'
         AND jsonb_typeof(resultados->'calculable_por_metrica')='object'
       ORDER BY corrido_en DESC,id DESC LIMIT 1
    `,
  ]);
  const [a] = avisos, [i] = informes;
  return (
    <section className="op-alcance op-validacion">
      <h2>Evaluación del motor</h2>
      {i ? <>
        <p className="op-referencia">Última evaluación histórica guardada · #{i.id} · {i.alcance} ·
          {" "}{formatearFechaHora(i.desde)} a {formatearFechaHora(i.hasta)} ART.
          Calculada el {formatearFechaHora(i.corrido_en)} ART.</p>
        <dl>
          <div>
            <dt>Impactos anticipados</dt>
            <dd>{tasa(i.medible.prediccion,i.prediccion.recall,i.prediccion.total)}</dd>
            <p className="op-referencia">{i.medible.prediccion && `${i.prediccion.anticipados} de `}{i.prediccion.total} {i.prediccion.total === 1 ? "episodio verificado" : "episodios verificados"}</p>
          </div>
          <div>
            <dt>Precisión de las estimaciones</dt>
            <dd>{tasa(i.medible.acierto,i.acierto.precision,i.acierto.total)}</dd>
            <p className="op-referencia">{i.medible.acierto && `${i.acierto.aciertos} de `}{i.acierto.total} {i.acierto.total === 1 ? "estimación evaluable" : "estimaciones evaluables"}</p>
          </div>
        </dl>
        {Array.isArray(i.motivos) && i.motivos.length > 0 && <p className="vt-aviso">
          Límites del informe · {i.motivos.map((m) => LIMITES[m] ?? m.replaceAll("_"," ")).join(" · ")}.
        </p>}
      </> : <p className="vt-aviso">Todavía no hay una evaluación histórica guardada con la metodología actual.
        La precisión y la anticipación del motor están sin estimar.</p>}
      <p className="op-referencia">El análisis histórico compara estimaciones anteriores e independientes con impactos verificados.
        Los cierres tomados directamente de partes oficiales se cuentan aparte.</p>
      <h2>Seguimiento de avisos emitidos en los últimos {dias} días</h2>
      <dl>
        {([
          ["Avisos", a.emitidos], ["Decisiones",a.decisiones], ["Observaciones",a.testimonios],
          ["Con tramo y hora",a.situados], ["Con inicio verificado",a.inicios],
        ] as const).map(([nombre,valor]) => <div key={nombre}><dt>{nombre}</dt>
          <dd>{formatearNumero(valor,0)}</dd></div>)}
      </dl>
      <div className="op-linea">
        <Link prefetch={false} href="/amenazas?alertas=pendientes" className="op-link">Responder avisos</Link>
        <Link prefetch={false} href="/revision" className="op-link">Revisar observaciones de campo</Link>
      </div>
    </section>
  );
}
