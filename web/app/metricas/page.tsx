import Link from "next/link";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  BarrasEventosPorDia,
  HistogramaConfianza,
} from "@/components/graficos-metricas";
import { EstadoVacio } from "@/components/estado-vacio";
import {
  contadoresApiDelPeriodo,
  costoDelMes,
  eventosPorCorredor,
  eventosPorDiaYTipo,
  histogramaConfianza,
  metricaAnticipacion,
  resumenGeneral,
  tasaDeAcierto,
} from "@/lib/consultas";
import {
  formatearNumero,
  formatearPorcentaje,
  formatearUsd,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

const OPCIONES_DIAS = [7, 30, 90];

export default async function PaginaMetricas({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const params = await searchParams;
  const diasCrudo = Array.isArray(params.dias) ? params.dias[0] : params.dias;
  const parseado = Number(diasCrudo);
  const dias =
    Number.isFinite(parseado) && parseado > 0 && parseado <= 365
      ? Math.floor(parseado)
      : 30;

  const [
    porDia,
    porCorredor,
    anticipacion,
    bins,
    acierto,
    costo,
    contadores,
    resumen,
  ] = await Promise.all([
    eventosPorDiaYTipo(dias),
    eventosPorCorredor(dias),
    metricaAnticipacion(dias),
    histogramaConfianza(dias),
    tasaDeAcierto(dias),
    costoDelMes(),
    contadoresApiDelPeriodo(),
    resumenGeneral(dias),
  ]);

  const porcentajeAnticipados =
    anticipacion.con_vigencia > 0
      ? (anticipacion.anticipados / anticipacion.con_vigencia) * 100
      : null;

  const porcentajeAcierto =
    acierto.revisados > 0 ? (acierto.correctos / acierto.revisados) * 100 : null;

  const tomtom = contadores.find((c) => c.source_clave === "tomtom");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">Métricas</h1>
        <div className="flex items-center gap-1.5 text-xs">
          <span className="text-neutral-500">Rango:</span>
          {OPCIONES_DIAS.map((d) => (
            <Link
              key={d}
              href={`/metricas?dias=${d}`}
              className={
                d === dias
                  ? "rounded bg-neutral-900 px-2 py-0.5 text-white"
                  : "rounded px-2 py-0.5 text-neutral-600 hover:bg-neutral-200"
              }
            >
              {d} días
            </Link>
          ))}
        </div>
      </div>

      {/* (b) Anticipación: métrica principal */}
      <Card className="gap-3 border-neutral-300 bg-white py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            Eventos anticipados (últimos {dias} días)
          </CardTitle>
          <p className="text-[11px] text-neutral-500">
            Detectados antes de que empezara su vigencia (
            <code className="font-mono">primera_vez_visto &lt; vigencia_desde</code>
            )
          </p>
        </CardHeader>
        <CardContent className="px-4">
          {anticipacion.con_vigencia === 0 ? (
            <EstadoVacio
              titulo="Sin datos suficientes todavía"
              detalle="Ningún evento del rango tiene fecha de inicio de vigencia, así que no se puede calcular el porcentaje. No es 0 %: es que todavía no hay con qué medir."
            />
          ) : (
            <div className="grid gap-4 sm:grid-cols-4">
              <div>
                <p className="text-4xl font-semibold tabular-nums">
                  {formatearPorcentaje(porcentajeAnticipados, 1)}
                </p>
                <p className="text-[11px] text-neutral-500">
                  {anticipacion.anticipados} de {anticipacion.con_vigencia}{" "}
                  eventos con vigencia
                </p>
              </div>
              <Metrica
                titulo="Ventaja promedio"
                valor={
                  anticipacion.horas_promedio !== null
                    ? `${formatearNumero(anticipacion.horas_promedio, 1)} h`
                    : "—"
                }
              />
              <Metrica
                titulo="Ventaja mediana"
                valor={
                  anticipacion.horas_mediana !== null
                    ? `${formatearNumero(anticipacion.horas_mediana, 1)} h`
                    : "—"
                }
              />
              <Metrica
                titulo="Eventos futuros ahora"
                valor={formatearNumero(resumen.futuros)}
              />
            </div>
          )}

          <p className="mt-3 text-[11px] leading-relaxed text-neutral-500">
            Qué mide: un evento cuenta como anticipado cuando lo detectamos
            <strong className="font-medium"> antes </strong>
            de que empezara a regir, es decir cuando la primera vez que lo vimos
            es anterior a su inicio de vigencia. Es la métrica que define el
            negocio: avisar antes, no describir después.
            {porcentajeAnticipados !== null && porcentajeAnticipados < 5 ? (
              <>
                {" "}
                Hoy el valor es casi nulo porque los casos anticipados los
                aportan los medios
                (cortes y paros anunciados con horas de anticipación) y esa
                fuente todavía no tiene la extracción con LLM corriendo: lo que
                entra hoy son estados en tiempo real, que por definición no se
                anticipan.
              </>
            ) : null}
          </p>
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* (a) Eventos por día + por corredor */}
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-sm">
              Eventos por día (apilados por tipo)
            </CardTitle>
            <p className="text-[11px] text-neutral-500">
              Según <code className="font-mono">primera_vez_visto</code> ·{" "}
              {formatearNumero(resumen.total)} evento(s) en el rango
            </p>
          </CardHeader>
          <CardContent className="px-4">
            <BarrasEventosPorDia datos={porDia} dias={dias} />

            <div className="mt-4">
              <p className="mb-1 text-[11px] font-medium text-neutral-500">
                Por corredor
              </p>
              {porCorredor.length === 0 ? (
                <p className="text-xs text-neutral-500">Sin datos todavía</p>
              ) : (
                <Table className="text-xs">
                  <TableHeader>
                    <TableRow className="bg-neutral-100">
                      <TableHead className="h-7">Corredor</TableHead>
                      <TableHead className="h-7 text-right">Eventos</TableHead>
                      <TableHead className="h-7 text-right">Activos</TableHead>
                      <TableHead className="h-7 text-right">
                        Alta / crítica
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {porCorredor.map((c) => (
                      <TableRow key={c.corredor}>
                        <TableCell className="py-1 font-medium">
                          {c.corredor}
                        </TableCell>
                        <TableCell className="py-1 text-right tabular-nums">
                          {c.cantidad}
                        </TableCell>
                        <TableCell className="py-1 text-right tabular-nums">
                          {c.activos}
                        </TableCell>
                        <TableCell className="py-1 text-right tabular-nums">
                          {c.criticos}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </div>
          </CardContent>
        </Card>

        <div className="space-y-4">
          {/* (c) Distribución de confianza */}
          <Card className="gap-3 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm">
                Distribución de confianza
              </CardTitle>
              <p className="text-[11px] text-neutral-500">
                10 bins de 0,1 sobre los eventos del rango
              </p>
            </CardHeader>
            <CardContent className="px-4">
              <HistogramaConfianza bins={bins} />
            </CardContent>
          </Card>

          {/* (d) Tasa de acierto */}
          <Card className="gap-3 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm">Tasa de acierto</CardTitle>
              <p className="text-[11px] text-neutral-500">
                Veredictos humanos registrados en el rango
              </p>
            </CardHeader>
            <CardContent className="grid grid-cols-4 gap-3 px-4">
              <Metrica
                titulo="Acierto"
                valor={formatearPorcentaje(porcentajeAcierto, 1)}
                grande
              />
              <Metrica titulo="Revisados" valor={String(acierto.revisados)} />
              <Metrica titulo="Correctos" valor={String(acierto.correctos)} />
              <Metrica
                titulo="Incorrectos / no viales"
                valor={`${acierto.incorrectos} / ${acierto.no_viales}`}
              />
            </CardContent>
          </Card>

          {/* (e) Costo del mes */}
          <Card className="gap-3 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm">
                Costo del mes calendario (ART)
              </CardTitle>
            </CardHeader>
            <CardContent className="grid grid-cols-3 gap-3 px-4">
              <Metrica
                titulo="Costo LLM"
                valor={formatearUsd(costo.costo_llm_usd)}
                grande
              />
              <Metrica
                titulo="Corridas del mes"
                valor={formatearNumero(costo.corridas)}
              />
              <Metrica
                titulo="Llamadas TomTom"
                valor={
                  tomtom
                    ? `${formatearNumero(tomtom.llamadas)}${
                        tomtom.tope ? ` / ${formatearNumero(tomtom.tope)}` : ""
                      }`
                    : "0"
                }
              />
              <p className="col-span-3 text-[11px] text-neutral-500">
                El costo de la API de TomTom es US$ 0 dentro del free tier: solo
                se controla el tope de llamadas mensuales.
              </p>
            </CardContent>
          </Card>
        </div>
      </div>
    </div>
  );
}

function Metrica({
  titulo,
  valor,
  grande = false,
}: {
  titulo: string;
  valor: string;
  grande?: boolean;
}) {
  return (
    <div>
      <p className="text-[11px] text-neutral-500">{titulo}</p>
      <p
        className={
          grande
            ? "text-2xl font-semibold tabular-nums"
            : "text-lg font-medium tabular-nums"
        }
      >
        {valor}
      </p>
    </div>
  );
}
