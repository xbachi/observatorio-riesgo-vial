import { EstadoVacio } from "@/components/estado-vacio";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { listarAparcaderos, type FilaAparcadero } from "@/lib/consultas";
import {
  DIAS_DATO_VIEJO,
  clasesDatoViejo,
  diasDesde,
  formatearAntiguedad,
  formatearFechaHora,
  formatearKm,
  formatearNumero,
  formatearPorcentaje,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

/**
 * Playas de camiones (aparcaderos) con capacidad y ocupación.
 *
 * REGLA DURA de esta pantalla: el porcentaje de ocupación NUNCA se muestra
 * solo. Va siempre pegado a la antigüedad de la lectura, y si el dato tiene
 * más de `DIAS_DATO_VIEJO` días el número se degrada (gris y tachado) y se
 * dice "sin actualizar hace X". Hoy la lectura más nueva tiene más de un año:
 * mostrar "100 % ocupado" sin esa aclaración sería mentirle al que decide
 * dónde parar el camión.
 */
export default async function PaginaAparcaderos() {
  const playas = await listarAparcaderos();

  const conOcupacion = playas.filter((p) => p.ocupacion_pct !== null);
  const capacidadTotal = playas.reduce((a, p) => a + (p.capacidad ?? 0), 0);
  const masReciente = playas.reduce<Date | null>((a, p) => {
    if (!p.actualizado) return a;
    const f = new Date(p.actualizado);
    return a === null || f > a ? f : a;
  }, null);
  const desactualizadas = playas.filter((p) => {
    const d = diasDesde(p.actualizado);
    return d === null || d >= DIAS_DATO_VIEJO;
  }).length;

  const capas = Array.from(new Set(playas.map((p) => p.capa)));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">
          Playas de camiones
        </h1>
        <p className="text-xs text-muted-foreground">
          Capacidad y ocupación declaradas por las fuentes provinciales
        </p>
      </div>

      {playas.length === 0 ? (
        <EstadoVacio
          titulo="No hay playas cargadas"
          detalle="La tabla aparcaderos está vacía: todavía no corrió ninguna ingesta que las cargue."
        />
      ) : (
        <>
          <div className="rounded-(--radio-card) border border-(--salud-atencion) bg-(--sev-media-suave) p-3">
            <p className="text-xs font-medium text-foreground">
              Estos datos no son de ahora
            </p>
            <p className="mt-0.5 text-[11px] leading-relaxed text-foreground">
              La lectura más reciente de todo el conjunto es del{" "}
              {formatearFechaHora(masReciente)} —{" "}
              {formatearAntiguedad(masReciente)}. {desactualizadas} de{" "}
              {playas.length} playas tienen más de {DIAS_DATO_VIEJO} días sin
              actualizar, así que sus porcentajes se muestran degradados. Sirven
              para saber qué playas existen y cuánta capacidad hay, no para
              decidir si hoy queda lugar.
            </p>
          </div>

          <div className="grid gap-2 sm:grid-cols-4">
            <Resumen titulo="Playas" valor={formatearNumero(playas.length)} />
            <Resumen
              titulo="Capacidad declarada"
              valor={`${formatearNumero(capacidadTotal)} camiones`}
            />
            <Resumen
              titulo="Con lectura de ocupación"
              valor={`${conOcupacion.length} de ${playas.length}`}
            />
            <Resumen
              titulo="Fuentes"
              valor={capas.join(", ") || "—"}
            />
          </div>

          <Card className="gap-3 py-4">
            <CardHeader className="px-4">
              <CardTitle className="text-sm">
                Detalle por playa ({playas.length})
              </CardTitle>
              <p className="text-[11px] text-muted-foreground">
                Ordenadas por antigüedad de la lectura, de la más fresca a la
                más vieja
              </p>
            </CardHeader>
            <CardContent className="px-4">
              <div className="overflow-x-auto">
                <Table className="text-xs">
                  <TableHeader>
                    <TableRow className="bg-muted">
                      <TableHead className="h-8">Playa</TableHead>
                      <TableHead className="h-8">Provincia</TableHead>
                      <TableHead className="h-8">Ruta / km</TableHead>
                      <TableHead className="h-8 text-right">
                        Capacidad
                      </TableHead>
                      <TableHead className="h-8 text-right">
                        Aparcados
                      </TableHead>
                      <TableHead className="h-8 text-right">Libres</TableHead>
                      <TableHead className="h-8">
                        Ocupación y antigüedad
                      </TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {playas.map((p) => (
                      <TableRow key={p.id}>
                        <TableCell className="py-1.5">
                          <span className="font-medium">{p.nombre}</span>
                          {p.ubicacion_texto ? (
                            <span className="block text-[11px] text-muted-foreground">
                              {p.ubicacion_texto}
                            </span>
                          ) : null}
                        </TableCell>
                        <TableCell className="py-1.5">
                          {p.provincia ?? "—"}
                        </TableCell>
                        <TableCell className="py-1.5 whitespace-nowrap">
                          {p.ruta ?? "—"}{" "}
                          <span className="text-muted-foreground">
                            {p.km !== null ? formatearKm(p.km, null) : ""}
                          </span>
                        </TableCell>
                        <TableCell className="py-1.5 text-right tabular-nums">
                          {p.capacidad !== null
                            ? formatearNumero(p.capacidad)
                            : "—"}
                        </TableCell>
                        <TableCell className="py-1.5 text-right tabular-nums">
                          {p.aparcados !== null
                            ? formatearNumero(p.aparcados)
                            : "—"}
                        </TableCell>
                        <TableCell className="py-1.5 text-right tabular-nums">
                          {p.libre !== null ? formatearNumero(p.libre) : "—"}
                        </TableCell>
                        <TableCell className="py-1.5">
                          <Ocupacion playa={p} />
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

/**
 * El porcentaje y su antigüedad, siempre juntos. Si el dato está viejo el
 * número va degradado (gris, tachado) para que no se lea como un valor actual.
 */
function Ocupacion({ playa }: { playa: FilaAparcadero }) {
  const dias = diasDesde(playa.actualizado);
  const viejo = dias === null || dias >= DIAS_DATO_VIEJO;

  if (playa.ocupacion_pct === null) {
    return (
      <span className="text-[11px] text-muted-foreground">
        sin lectura de ocupación
        {playa.actualizado ? ` · ${formatearAntiguedad(playa.actualizado)}` : ""}
      </span>
    );
  }

  return (
    <div className="min-w-[13rem]">
      <div className="flex items-baseline gap-2">
        <span
          className={`text-sm font-semibold tabular-nums ${clasesDatoViejo(
            playa.actualizado,
          )}`}
          title={
            viejo
              ? "Valor degradado: la lectura no está actualizada"
              : undefined
          }
        >
          {formatearPorcentaje(playa.ocupacion_pct, 0)}
        </span>
        <span
          className={`text-[11px] ${viejo ? "font-medium text-(--salud-atencion)" : "text-muted-foreground"}`}
        >
          {formatearAntiguedad(playa.actualizado)}
        </span>
      </div>
      {/* Una lectura desactualizada NO se dibuja con la misma tinta que una
          fresca: se apaga a `--sev-desconocida`. El color no va solo — el
          porcentaje lleva `title` y la antigüedad va en ámbar. */}
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-muted">
        <div
          className={`h-full ${viejo ? "bg-(--sev-desconocida)" : "bg-foreground"}`}
          style={{
            width: `${Math.min(100, Math.max(0, playa.ocupacion_pct))}%`,
          }}
        />
      </div>
      <p className="mt-0.5 text-[10px] text-muted-foreground">
        Medido el {formatearFechaHora(playa.actualizado)}
      </p>
    </div>
  );
}

function Resumen({ titulo, valor }: { titulo: string; valor: string }) {
  return (
    <div className="rounded-(--radio-card) border border-border bg-card p-3">
      <p className="text-[11px] text-muted-foreground">{titulo}</p>
      <p className="text-lg font-medium tabular-nums">{valor}</p>
    </div>
  );
}
