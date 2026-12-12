import Link from "next/link";
import { AlertTriangle, Activity, CalendarClock, Flag } from "lucide-react";

import {
  BarrasAnimadas,
  LineaAnimada,
  TortaAnimada,
  type Barra,
  type Porcion,
  type PuntoSerie,
} from "@/components/resumen/graficos-animados";
import { TarjetaKpi } from "@/components/resumen/tarjeta-kpi";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  eventosPorDiaYTipo,
  eventosPorNaturaleza,
  eventosPorProvincia,
  resumenFronteras,
  resumenGeneral,
} from "@/lib/consultas";
import { etiqueta, formatearDiaMes, formatearNumero, glosaNaturaleza } from "@/lib/formato";

export const dynamic = "force-dynamic";

const DIAS_LINEA = 14;
const DIAS_EJES = 30;

/**
 * Color por naturaleza, con los tokens del núcleo y no con hex sueltos: así el
 * mismo gráfico funciona en claro y en oscuro sin una segunda lista.
 *
 * El eje que separan estos cuatro valores es el mismo que separan las capas
 * conceptuales del mapa —lo que pasó vs. lo que se anunció vs. lo que se
 * pronosticó— así que reutilizan sus tokens en vez de estrenar una paleta.
 * Cada porción va además rotulada: acá el color tampoco va solo.
 */
const COLOR_NATURALEZA: Record<string, string> = {
  observada: "var(--capa-evento)",
  anunciada: "var(--capa-prediccion)",
  pronosticada: "var(--capa-observacion)",
  desconocida: "var(--sev-desconocida)",
};

/**
 * `eventosPorDiaYTipo` viene desagregado por tipo: acá sólo interesa el pulso
 * diario, así que se suma por día y la segunda serie es la media móvil de 3 d
 * (la consulta no informa activos por día y no se inventa una nueva).
 */
function serieDiaria(
  { filas, fechas }: Awaited<ReturnType<typeof eventosPorDiaYTipo>>,
): PuntoSerie[] {
  const porDia = new Map<string, number>();
  for (const f of filas) {
    porDia.set(f.dia, (porDia.get(f.dia) ?? 0) + f.cantidad);
  }
  const dias = fechas;
  const valores = dias.map((d) => porDia.get(d) ?? 0);
  return dias.map((d, i) => {
    const ventana = valores.slice(Math.max(0, i - 2), i + 1);
    const media = ventana.reduce((a, b) => a + b, 0) / ventana.length;
    return {
      etiqueta: formatearDiaMes(`${d}T12:00:00Z`),
      valor: valores[i],
      media: Math.round(media * 10) / 10,
    };
  });
}

export default async function ResumenPage() {
  const [general, fronteras, porDia, porProvincia, porNaturaleza] =
    await Promise.all([
      resumenGeneral(7),
      resumenFronteras(),
      eventosPorDiaYTipo(DIAS_LINEA),
      eventosPorProvincia(DIAS_EJES, 6),
      eventosPorNaturaleza(DIAS_EJES),
    ]);

  const serie = serieDiaria(porDia);

  const barras: Barra[] = porProvincia.filas.map((p) => ({
    etiqueta: p.clave,
    valor: p.cantidad,
  }));

  const porciones: Porcion[] = porNaturaleza.map((n) => ({
    etiqueta: etiqueta(n.naturaleza),
    valor: n.cantidad,
    color: COLOR_NATURALEZA[n.naturaleza ?? "desconocida"] ?? "var(--sev-desconocida)",
  }));

  return (
    <div>
      <div className="mx-auto flex max-w-[1600px] flex-col gap-5 p-5">
        <div className="animar-aparecer flex flex-col gap-1">
          <h1 className="text-[22px] font-semibold text-foreground">Resumen</h1>
          <p className="text-[13px] text-muted-foreground">
            Los últimos 7 días de ingesta y el pulso de {DIAS_EJES} días. El
            detalle está en el mapa.
          </p>
        </div>

        <div className="animar-escalonado grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <TarjetaKpi
          titulo="Eventos (7 d)"
          descripcion="Vistos por primera vez en la última semana"
          valor={general.total}
          icono={<Activity size={20} />}
          href="/metricas?dias=7"
        />
        <TarjetaKpi
          titulo="Partes vigentes"
          descripcion="En curso o sin inicio declarado"
          valor={general.activos}
          icono={<AlertTriangle size={20} />}
          href="/feed?futuros=0#partes"
        />
        <TarjetaKpi
          titulo="Con inicio futuro"
          descripcion="Partes vigentes que aún no comenzaron"
          valor={general.futuros}
          icono={<CalendarClock size={20} />}
          href="/feed?futuros=1#partes"
        />
        <TarjetaKpi
          titulo="Partes de cierre fronterizo"
          descripcion={`${fronteras.con_demora} con demora · ${fronteras.provincias} provincias`}
          valor={fronteras.cerrados}
          icono={<Flag size={20} />}
          href="/feed?tipo=frontera_cerrada#partes"
        />
      </div>

        <div className="animar-escalonado grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="card-app border-0 xl:col-span-2">
          <CardHeader>
            <CardTitle>Pulso diario</CardTitle>
            <CardDescription>
              Eventos vistos por día ({DIAS_LINEA} d). En rojo punteado, la
              media móvil de hasta 3 días. Los extremos del período son parciales. Un cero indica que no se registraron altas.
            </CardDescription>
          </CardHeader>
          <div className="px-(--card-spacing)">
            <LineaAnimada datos={serie} />
          </div>
        </Card>

        <Card className="card-app border-0">
          <CardHeader>
            <CardTitle>Naturaleza de la ventana</CardTitle>
            <CardDescription>
              {glosaNaturaleza("anunciada")} Lo que separa un hecho de un aviso.
            </CardDescription>
          </CardHeader>
          <div className="px-(--card-spacing)">
            <TortaAnimada datos={porciones} />
          </div>
        </Card>

        <Card className="card-app border-0 xl:col-span-3">
          <CardHeader>
            <CardTitle>Provincias con más eventos</CardTitle>
            <CardDescription>
              Top 6 de los últimos {DIAS_EJES} días.{" "}
              <Link href="/cobertura" className="underline underline-offset-2">
                Qué falta
              </Link>
            </CardDescription>
            {/* Las dos advertencias van juntas y arriba del gráfico, no al pie:
                sin ellas las barras se leen como una partición de los eventos
                del rango, y no lo son ni por arriba (un aviso del SMN suma en
                cada provincia que toca) ni por abajo (hay eventos que no se
                ubican en ninguna). */}
            <p className="text-[11px] text-muted-foreground">
              {porProvincia.en_varias > 0 && (
                <>
                  {formatearNumero(porProvincia.en_varias)} de{" "}
                  {formatearNumero(porProvincia.total)} eventos tocan más de una
                  provincia y suman en cada una, así que las barras no totalizan
                  el rango.
                </>
              )}
              {porProvincia.sin_provincia > 0 && (
                <>
                  {" "}
                  {formatearNumero(porProvincia.sin_provincia)} no se ubican en
                  ninguna y quedan fuera del ranking.
                </>
              )}
            </p>
          </CardHeader>
          <div className="px-(--card-spacing)">
            <BarrasAnimadas datos={barras} />
          </div>
        </Card>
        </div>
      </div>
    </div>
  );
}
