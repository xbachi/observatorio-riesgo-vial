import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EstadoVacio } from "@/components/estado-vacio";
import { SparklineCorridas } from "@/components/sparkline-corridas";
import {
  contadoresApiDelPeriodo,
  listarFallosParseo,
  listarFuentes,
  metricasPorFuente,
  ultimasCorridas,
} from "@/lib/consultas";
import {
  clasesEstadoRun,
  clasesReusoComercial,
  etiqueta,
  formatearFechaHora,
  formatearHace,
  formatearHora,
  formatearNumero,
  formatearPorcentaje,
  formatearUsd,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

/**
 * Fuentes cuya cuota NO se cuenta bajo su propia clave.
 *
 * `api_call_counters` es genérico por `source_clave`, pero el tope es del
 * PROVEEDOR, no de la fuente: `clima` e `inundacion` pegan las dos contra
 * Open-Meteo y comparten el contador `open_meteo`
 * (`ingest/sources/{clima,inundacion}/fuente.py`, `CLAVE_CUOTA`). Buscando por
 * `f.clave` la tarjeta no encontraba nada y mostraba las dos fuentes como si
 * no tuvieran cuota, cuando en realidad comparten una.
 */
const CLAVE_CUOTA: Record<string, string> = {
  clima: "open_meteo",
  inundacion: "open_meteo",
};

/** Con quién se comparte el contador, para decirlo en la tarjeta. */
const COMPARTEN_CUOTA: Record<string, string[]> = {
  open_meteo: ["clima", "inundacion"],
};

export default async function PaginaFuentes() {
  const [fuentes, metricas, corridas, contadores, fallos] = await Promise.all([
    listarFuentes(),
    metricasPorFuente(),
    ultimasCorridas(),
    contadoresApiDelPeriodo(),
    listarFallosParseo(),
  ]);

  const pausadas = fuentes.filter((f) => f.pausada).length;
  const estancadas = fuentes.filter((f) => f.estancada).length;
  const metricaPorId = new Map(metricas.map((m) => [m.source_id, m]));
  const corridasPorId = new Map<number, typeof corridas>();
  for (const c of corridas) {
    const lista = corridasPorId.get(c.source_id) ?? [];
    lista.push(c);
    corridasPorId.set(c.source_id, lista);
  }
  const contadorPorClave = new Map(contadores.map((c) => [c.source_clave, c]));

  if (fuentes.length === 0) {
    return (
      <div className="space-y-3">
        <h1 className="text-lg font-semibold tracking-tight">
          Salud de fuentes
        </h1>
        <EstadoVacio detalle="No hay fuentes cargadas en la tabla `sources`." />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 className="text-lg font-semibold tracking-tight">
          Salud de fuentes
        </h1>
        <p className="text-xs text-neutral-500">
          {fuentes.length} fuente(s)
          {pausadas > 0 ? ` · ${pausadas} pausada(s) por el cortacircuito` : ""}
          {estancadas > 0 ? ` · ${estancadas} estancada(s)` : ""} ·
          costo y corridas del mes calendario (ART) · falla = parcial, error o
          con mensaje de error
        </p>
      </div>

      {fallos.length > 0 ? (
        <Card className="gap-2 border-amber-300 bg-amber-50 py-3">
          <CardHeader className="px-4">
            <CardTitle className="text-sm text-amber-900">
              Fallos de parseo pendientes ({fallos.length})
            </CardTitle>
            <p className="text-[11px] text-amber-700">
              Agrupados por forma de payload (DLQ, `parse_failures` /
              `incidentes_drift`): un cambio de forma que rompe el parser
              cuenta una vez, no una por documento.
            </p>
          </CardHeader>
          <CardContent className="px-4 text-xs">
            <ul className="space-y-1">
              {fallos.map((f, i) => (
                <li
                  key={`${f.fuente}-${f.fingerprint_forma}-${f.version_parser}-${i}`}
                  className="flex flex-wrap items-center justify-between gap-x-3 gap-y-0.5 border-t border-amber-200 pt-1 first:border-t-0 first:pt-0"
                >
                  <span>
                    <code className="font-mono">{f.fuente}</code> · parser{" "}
                    {f.version_parser} · {f.documentos} documento(s) ·{" "}
                    {f.intentos} intento(s)
                  </span>
                  <span className="text-amber-700">
                    último visto {formatearFechaHora(f.hasta)}
                  </span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {fuentes.map((f) => {
          const m = metricaPorId.get(f.id);
          const runs24 = m?.runs_24h ?? 0;
          // Falla = `parcial` o `error` o con `error_mensaje`. La corrida
          // parcial perdió documentos y antes figuraba como sana: es peor que
          // un error franco, porque el error se ve y la parcial se disfraza.
          const fallidas24 = m?.fallidas_24h ?? 0;
          const tasaFalla = runs24 > 0 ? (fallidas24 / runs24) * 100 : null;
          const claveCuota = CLAVE_CUOTA[f.clave] ?? f.clave;
          const contador = contadorPorClave.get(claveCuota);
          const compartenCuota = (COMPARTEN_CUOTA[claveCuota] ?? []).filter(
            (c) => c !== f.clave,
          );
          const propias = corridasPorId.get(f.id) ?? [];

          return (
            <Card key={f.id} className="gap-3 py-4">
              <CardHeader className="px-4">
                <CardTitle className="flex items-center justify-between gap-2 text-sm">
                  <span>{f.nombre}</span>
                  <span className="flex gap-1">
                    <Badge variant="outline">{etiqueta(f.tipo)}</Badge>
                    <Badge
                      variant="outline"
                      className={clasesReusoComercial(f.reuso_comercial)}
                      title="Reuso comercial: ¿se puede usar este dato para vender un producto? (docs/licencias_fuentes.md)"
                    >
                      {etiqueta(f.reuso_comercial)}
                    </Badge>
                    <Badge
                      variant="outline"
                      className={
                        f.activa
                          ? "border-emerald-300 bg-emerald-100 text-emerald-800"
                          : "border-neutral-300 bg-neutral-100 text-neutral-600"
                      }
                    >
                      {f.activa ? "Activa" : "Inactiva"}
                    </Badge>
                    {f.pausada ? (
                      <Badge
                        variant="outline"
                        className="border-amber-300 bg-amber-100 text-amber-800"
                      >
                        Pausada
                      </Badge>
                    ) : null}
                    {f.estancada ? (
                      <Badge
                        variant="outline"
                        className="border-orange-300 bg-orange-100 text-orange-800"
                        title="Corre sin fallar pero hace más de 3 ciclos que no trae ningún documento nuevo"
                      >
                        Estancada
                      </Badge>
                    ) : null}
                  </span>
                </CardTitle>
                <p className="text-[11px] text-neutral-500">
                  <code className="font-mono">{f.clave}</code> ·{" "}
                  {etiqueta(f.categoria_confianza)} · cada {f.frecuencia_minutos}{" "}
                  min ·{" "}
                  {f.corredores.length ? f.corredores.join(", ") : "sin corredor"}
                </p>
                {!f.activa && f.motivo_desactivacion ? (
                  <p className="text-[11px] text-amber-700">
                    Motivo: {f.motivo_desactivacion}
                  </p>
                ) : null}
                {f.pausada ? (
                  <p className="text-[11px] text-amber-700">
                    Pausada por el cortacircuito hasta{" "}
                    {f.pausada_hasta ? formatearHora(f.pausada_hasta) : "—"}
                    {f.pausada_motivo ? ` · ${f.pausada_motivo}` : ""}
                  </p>
                ) : null}
                {f.estancada ? (
                  <p className="text-[11px] text-orange-700">
                    Corre ok pero no trae nada nuevo desde{" "}
                    {formatearHace(f.ultimo_crudo_en)} (más de 3 ×{" "}
                    {f.frecuencia_minutos} min). Puede ser que la fuente no
                    cambió — o que dedupeamos mal.
                  </p>
                ) : null}
              </CardHeader>

              <CardContent className="space-y-3 px-4 text-xs">
                <div>
                  <div className="mb-1 flex items-center gap-2">
                    <span className="text-[11px] font-medium text-neutral-500">
                      Última corrida
                    </span>
                    {f.run_estado ? (
                      <Badge
                        variant="outline"
                        className={clasesEstadoRun(f.run_estado)}
                      >
                        {etiqueta(f.run_estado)}
                      </Badge>
                    ) : (
                      <span className="text-neutral-400">nunca corrió</span>
                    )}
                  </div>
                  {f.run_iniciada_en ? (
                    <dl className="grid grid-cols-2 gap-x-3 gap-y-0.5">
                      <Par titulo="Inicio">
                        {formatearFechaHora(f.run_iniciada_en)}
                      </Par>
                      <Par titulo="Duración">
                        {f.run_duracion_ms !== null
                          ? `${formatearNumero(f.run_duracion_ms)} ms`
                          : "—"}
                      </Par>
                      <Par titulo="Encontrados / nuevos / repetidos">
                        {f.run_items_encontrados ?? 0} / {f.run_items_nuevos ?? 0}{" "}
                        / {f.run_items_repetidos ?? 0}
                      </Par>
                      <Par titulo="Último crudo nuevo">
                        {f.ultimo_crudo_en ? formatearHace(f.ultimo_crudo_en) : "nunca"}
                      </Par>
                      <Par titulo="Error">
                        {f.run_error ? (
                          <span className="text-red-700">{f.run_error}</span>
                        ) : (
                          "—"
                        )}
                      </Par>
                    </dl>
                  ) : null}
                </div>

                <dl className="grid grid-cols-3 gap-x-3 gap-y-0.5 border-t border-neutral-200 pt-2">
                  <Par titulo="Tasa de falla 24 h">
                    {tasaFalla === null ? (
                      "sin corridas"
                    ) : (
                      <span
                        className={
                          tasaFalla > 0 ? "text-red-700" : "text-emerald-700"
                        }
                      >
                        {formatearPorcentaje(tasaFalla)} ({fallidas24}/{runs24})
                      </span>
                    )}
                  </Par>
                  <Par titulo="Corridas del mes">{m?.runs_mes ?? 0}</Par>
                  <Par titulo="Costo LLM del mes">
                    {formatearUsd(m?.costo_mes ?? 0)}
                  </Par>
                </dl>

                {contador ? (
                  <div className="border-t border-neutral-200 pt-2">
                    <div className="flex items-center justify-between text-[11px] text-neutral-600">
                      <span>
                        Llamadas API {contador.periodo}:{" "}
                        <strong className="tabular-nums">
                          {formatearNumero(contador.llamadas)}
                        </strong>
                        {contador.tope
                          ? ` / ${formatearNumero(contador.tope)}`
                          : " (sin tope)"}
                        {claveCuota !== f.clave ? (
                          <span
                            className="text-neutral-500"
                            title={`El tope es del proveedor, no de la fuente: se cuenta bajo la clave \`${claveCuota}\` y se comparte con ${compartenCuota.join(", ")}.`}
                          >
                            {" "}
                            · contador `{claveCuota}`, compartido con{" "}
                            {compartenCuota.join(", ")}
                          </span>
                        ) : null}
                      </span>
                      {contador.tope ? (
                        <span className="tabular-nums">
                          {formatearPorcentaje(
                            (contador.llamadas / contador.tope) * 100,
                          )}
                        </span>
                      ) : null}
                    </div>
                    {contador.tope ? (
                      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-neutral-200">
                        <div
                          className="h-full rounded-full bg-neutral-800"
                          style={{
                            width: `${Math.min(100, (contador.llamadas / contador.tope) * 100)}%`,
                          }}
                        />
                      </div>
                    ) : null}
                  </div>
                ) : null}

                <div className="border-t border-neutral-200 pt-2">
                  <p className="mb-1 text-[11px] font-medium text-neutral-500">
                    Últimas {Math.min(20, propias.length) || 20} corridas
                    (duración)
                  </p>
                  <SparklineCorridas corridas={propias} />
                </div>
              </CardContent>
            </Card>
          );
        })}
      </div>
    </div>
  );
}

function Par({
  titulo,
  children,
}: {
  titulo: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-[11px] text-neutral-500">{titulo}</dt>
      <dd className="text-neutral-900">{children}</dd>
    </div>
  );
}
