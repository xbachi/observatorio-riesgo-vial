import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EstadoVacio } from "@/components/estado-vacio";
import { SparklineCorridas } from "@/components/sparkline-corridas";
import {
  contadoresApiDelPeriodo,
  listarFuentes,
  metricasPorFuente,
  ultimasCorridas,
} from "@/lib/consultas";
import {
  clasesEstadoRun,
  etiqueta,
  formatearFechaHora,
  formatearNumero,
  formatearPorcentaje,
  formatearUsd,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

export default async function PaginaFuentes() {
  const [fuentes, metricas, corridas, contadores] = await Promise.all([
    listarFuentes(),
    metricasPorFuente(),
    ultimasCorridas(),
    contadoresApiDelPeriodo(),
  ]);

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
          {fuentes.length} fuente(s) · costo y corridas del mes calendario
          (ART) · falla = parcial, error o con mensaje de error
        </p>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {fuentes.map((f) => {
          const m = metricaPorId.get(f.id);
          const runs24 = m?.runs_24h ?? 0;
          // Falla = `parcial` o `error` o con `error_mensaje`. La corrida
          // parcial perdió documentos y antes figuraba como sana: es peor que
          // un error franco, porque el error se ve y la parcial se disfraza.
          const fallidas24 = m?.fallidas_24h ?? 0;
          const tasaFalla = runs24 > 0 ? (fallidas24 / runs24) * 100 : null;
          const contador = contadorPorClave.get(f.clave);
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
                      className={
                        f.activa
                          ? "border-emerald-300 bg-emerald-100 text-emerald-800"
                          : "border-neutral-300 bg-neutral-100 text-neutral-600"
                      }
                    >
                      {f.activa ? "Activa" : "Inactiva"}
                    </Badge>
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
