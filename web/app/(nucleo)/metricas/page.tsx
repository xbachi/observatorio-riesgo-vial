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
  eventosPorDiaYTipo,
  eventosPorNaturaleza,
  eventosPorProvincia,
  eventosPorRuta,
  histogramaConfianza,
  metricaAnticipacion,
  resumenGeneral,
  tasaDeAcierto,
  type EventosPorEje,
  type EventosPorProvincia,
} from "@/lib/consultas";
import {
  clasesNaturaleza,
  etiqueta,
  formatearNumero,
  formatearPorcentaje,
  formatearUsd,
  glosaNaturaleza,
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
    porProvincia,
    porRuta,
    porNaturaleza,
    anticipacion,
    bins,
    acierto,
    costo,
    contadores,
    resumen,
  ] = await Promise.all([
    eventosPorDiaYTipo(dias),
    eventosPorProvincia(dias, 10),
    eventosPorRuta(dias, 10),
    eventosPorNaturaleza(dias),
    metricaAnticipacion(dias),
    histogramaConfianza(dias),
    tasaDeAcierto(dias),
    costoDelMes(),
    contadoresApiDelPeriodo(),
    resumenGeneral(dias),
  ]);

  const porcentajeAnticipados =
    anticipacion.evaluados > 0
      ? (anticipacion.anticipados / anticipacion.evaluados) * 100
      : null;

  /**
   * Mínimo de veredictos para publicar un PORCENTAJE.
   *
   * Con un solo veredicto la tarjeta decía "100,0 %", que es cierto y no
   * significa nada: una muestra de 1 no mide una tasa. En un proyecto que
   * redondea las probabilidades del motor a múltiplos de 5 para no fingir
   * precisión, un porcentaje con un decimal sobre n=1 es la misma mentira al
   * revés. Debajo del mínimo se muestra la fracción cruda, que dice lo mismo
   * sin pretender ser una medición.
   *
   * 10 no es un umbral estadístico, es un piso de sentido común: elegido, no
   * calculado.
   */
  const MINIMO_PARA_TASA = 10;

  const porcentajeAcierto =
    acierto.revisados >= MINIMO_PARA_TASA
      ? (acierto.correctos / acierto.revisados) * 100
      : null;

  const tomtom = contadores.find((c) => c.source_clave === "tomtom");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">Métricas</h1>
        <div className="flex items-center gap-1.5 text-xs">
          <span className="text-muted-foreground">Rango:</span>
          {OPCIONES_DIAS.map((d) => (
            <Link
              key={d}
              href={`/metricas?dias=${d}`}
              className={
                d === dias
                  ? "transicion-rapida rounded-(--radio-control) bg-accent px-2 py-0.5 text-(--mapa-seleccion)"
                  : "transicion-rapida rounded-(--radio-control) px-2 py-0.5 text-muted-foreground hover:bg-muted hover:text-foreground"
              }
            >
              {d} días
            </Link>
          ))}
        </div>
      </div>

      {/* (b) Anticipación: métrica principal */}
      <Card className="gap-3 border-border bg-card py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            Anticipación (últimos {dias} días)
          </CardTitle>
          <p className="text-[11px] text-muted-foreground">
            Cuántas horas antes de que empiece el fenómeno nos enteramos:{" "}
            <code className="font-mono">
              ocurrido_desde − primera_vez_visto
            </code>
            , solo sobre ventanas <strong>anunciadas</strong> o{" "}
            <strong>pronosticadas</strong>
          </p>
        </CardHeader>
        <CardContent className="px-4">
          {anticipacion.evaluados === 0 ? (
            <EstadoVacio
              titulo="Sin datos suficientes todavía"
              detalle="Ninguna observación del rango declara una ventana anunciada o pronosticada, así que no hay nada que medir. No es 0 %: es que todavía no hay con qué."
            />
          ) : (
            <div className="grid gap-4 sm:grid-cols-5">
              <div>
                <p className="text-4xl font-semibold tabular-nums">
                  {formatearPorcentaje(porcentajeAnticipados, 1)}
                </p>
                <p className="text-[11px] text-muted-foreground">
                  {anticipacion.anticipados} anticipados de{" "}
                  {anticipacion.evaluados} evaluados
                </p>
              </div>
              <Metrica
                titulo="Ventaja promedio"
                valor={
                  anticipacion.horas_promedio !== null
                    ? `${formatearNumero(anticipacion.horas_promedio, 2)} h`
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
                titulo="Ventaja máxima"
                valor={
                  anticipacion.horas_max !== null
                    ? `${formatearNumero(anticipacion.horas_max, 1)} h`
                    : "—"
                }
              />
              <Metrica
                titulo="No empezaron todavía"
                valor={formatearNumero(resumen.futuros)}
              />
            </div>
          )}

          <p className="mt-3 text-[11px] leading-relaxed text-muted-foreground">
            <strong className="font-medium">Qué mide:</strong> las horas de
            ventaja entre el momento en que vimos el dato por primera vez y el
            momento en que el fenómeno empieza, contando solo los casos donde
            la fuente dice cuándo <em>va a</em> pasar algo que todavía no pasó.
          </p>
          <p className="mt-1.5 text-[11px] leading-relaxed text-muted-foreground">
            Quedan afuera a propósito las ventanas{" "}
            <strong>observadas</strong> (el fenómeno ya está ocurriendo cuando
            lo vemos, medir anticipación ahí da negativo por definición) y las{" "}
            <strong>sin declarar</strong> (solo tienen la fecha del parte en{" "}
            <code className="font-mono">publicado_en</code>; restarla mide el
            retraso de publicación, no la anticipación). Mezclar ambas cosas era
            lo que hacía la versión anterior de esta métrica —calculada sobre
            el campo deprecado <code className="font-mono">vigencia_desde</code>
            — y por eso daba 0,4 %. Es el mismo cálculo que{" "}
            <code className="font-mono">cli.py stats</code>.
          </p>

          {porNaturaleza.length > 0 ? (
            <div className="mt-3 flex flex-wrap gap-3 text-[11px]">
              {porNaturaleza.map((n) => (
                <span
                  key={n.naturaleza}
                  className="flex items-center gap-1.5"
                  title={glosaNaturaleza(n.naturaleza)}
                >
                  <span
                    className={`rounded border px-1 text-[10px] ${clasesNaturaleza(n.naturaleza)}`}
                  >
                    {etiqueta(n.naturaleza)}
                  </span>
                  <span className="tabular-nums text-muted-foreground">
                    {n.cantidad} evento(s), {n.con_ventana} con ventana
                  </span>
                </span>
              ))}
            </div>
          ) : null}
        </CardContent>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* (a) Eventos por día + por corredor */}
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-sm">
              Eventos por día (apilados por tipo)
            </CardTitle>
            <p className="text-[11px] text-muted-foreground">
              Según <code className="font-mono">primera_vez_visto</code> ·{" "}
              {formatearNumero(resumen.total)} evento(s) en el rango
            </p>
          </CardHeader>
          <CardContent className="px-4">
            <BarrasEventosPorDia datos={porDia} dias={dias} />

            <div className="mt-4 grid gap-4 sm:grid-cols-2">
              <TablaEje
                titulo="Por provincia"
                encabezado="Provincia"
                filas={porProvincia.filas}
                nota={notaProvincias(porProvincia)}
              />
              <TablaEje titulo="Por ruta" encabezado="Ruta" filas={porRuta} />
            </div>
            <p className="mt-2 text-[11px] text-muted-foreground">
              El eje territorial es provincia y ruta, no corredor: los
              corredores definidos cubren una fracción del país y la mayoría de
              los eventos cae fuera de sus trazas.
            </p>
          </CardContent>
        </Card>

        <div className="space-y-4">
          {/* (c) Distribución de confianza */}
          <Card className="gap-3 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm">
                Distribución de confianza
              </CardTitle>
              <p className="text-[11px] text-muted-foreground">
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
              <p className="text-[11px] text-muted-foreground">
                Veredictos humanos registrados en el rango.{" "}
                {acierto.revisados === 0
                  ? "Todavía no hay ninguno: sin revisión humana no hay con qué calibrar."
                  : acierto.revisados < MINIMO_PARA_TASA
                    ? `Con ${acierto.revisados} veredicto${acierto.revisados === 1 ? "" : "s"} no se publica una tasa: se muestra la fracción.`
                    : null}
              </p>
            </CardHeader>
            <CardContent className="grid grid-cols-4 gap-3 px-4">
              <Metrica
                titulo="Acierto"
                valor={
                  porcentajeAcierto !== null
                    ? formatearPorcentaje(porcentajeAcierto, 1)
                    : acierto.revisados > 0
                      ? `${acierto.correctos}/${acierto.revisados}`
                      : "—"
                }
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
              <p className="col-span-3 text-[11px] text-muted-foreground">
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

/**
 * Por qué la tabla de provincias lleva una nota y la de rutas no.
 *
 * La provincia se resuelve por geometría (`evento_tramo` → `red_vial`), así que
 * un evento que toca varias suma en cada una y la columna «Eventos» no
 * totaliza el rango. Decirlo es obligatorio: sin la nota, alguien suma la
 * columna, no le da el total de la tarjeta de arriba, y concluye que falta
 * algo. Ver `eventosPorProvincia` en `lib/consultas.ts`.
 */
function notaProvincias(p: EventosPorProvincia): string | null {
  const partes: string[] = [];
  if (p.en_varias > 0) {
    partes.push(
      `${formatearNumero(p.en_varias)} de ${formatearNumero(p.total)} eventos tocan más de una provincia y suman en cada una`,
    );
  }
  if (p.sin_provincia > 0) {
    partes.push(`${formatearNumero(p.sin_provincia)} no se ubican en ninguna y quedan afuera`);
  }
  return partes.length > 0 ? `${partes.join("; ")}.` : null;
}

function TablaEje({
  titulo,
  encabezado,
  filas,
  nota = null,
}: {
  titulo: string;
  encabezado: string;
  filas: EventosPorEje[];
  nota?: string | null;
}) {
  return (
    <div>
      <p className="mb-1 text-[11px] font-medium text-muted-foreground">{titulo}</p>
      {filas.length === 0 ? (
        <p className="text-xs text-muted-foreground">Sin datos todavía</p>
      ) : (
        <Table className="text-xs">
          <TableHeader>
            <TableRow className="bg-muted">
              <TableHead className="h-7">{encabezado}</TableHead>
              <TableHead className="h-7 text-right">Eventos</TableHead>
              <TableHead className="h-7 text-right">Activos</TableHead>
              <TableHead className="h-7 text-right">Alta / crítica</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {filas.map((f) => (
              <TableRow key={f.clave ?? "(sin dato)"}>
                <TableCell className="py-1 font-medium">
                  {f.clave ?? (
                    <span className="font-normal text-muted-foreground">
                      sin dato
                    </span>
                  )}
                </TableCell>
                <TableCell className="py-1 text-right tabular-nums">
                  {f.cantidad}
                </TableCell>
                <TableCell className="py-1 text-right tabular-nums">
                  {f.activos}
                </TableCell>
                <TableCell className="py-1 text-right tabular-nums">
                  {f.criticos}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
      {nota && <p className="mt-1 text-[11px] text-muted-foreground">{nota}</p>}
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
      <p className="text-[11px] text-muted-foreground">{titulo}</p>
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
