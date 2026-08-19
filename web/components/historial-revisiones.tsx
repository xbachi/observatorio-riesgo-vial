"use client";

import { Badge } from "@/components/ui/badge";
import type { FilaRevision } from "@/lib/consultas";
import {
  clasesEstadoEvento,
  clasesSeveridad,
  etiqueta,
  formatearConfianza,
  formatearFechaHora,
  formatearHace,
} from "@/lib/formato";
import { cn } from "@/lib/utils";

/**
 * Historial de revisiones de un evento (`event_revisiones`, migración 053).
 *
 * `events` se actualiza EN SU LUGAR: la ficha de arriba muestra el ahora y
 * nada más. Acá se ve el antes — si el evento entró como corte parcial y tres
 * horas después pasó a total, se ve el salto y la hora. Es lo mismo que la
 * pantalla de amenazas ya hacía con su historial; los hechos reportados no lo
 * tenían.
 *
 * Dos cosas se dicen de frente en vez de esconderse:
 *   * `backfill` no es un estado observado. La migración le puso a cada evento
 *     preexistente una revisión inicial con los valores de HOY, porque de antes
 *     no quedó registro. Si el evento cambió alguna vez antes de la migración,
 *     esa revisión miente sobre el pasado y por eso va marcada.
 *   * `reproceso` no es un cambio del mundo: es que volvimos a leer el mismo
 *     documento y esta vez lo leímos distinto.
 */

const GLOSA_MOTIVO: Record<string, string> = {
  alta: "el evento apareció por primera vez",
  cambio: "una fuente cambió lo que decía del hecho",
  reproceso:
    "cambió porque volvimos a leer el mismo documento, no porque cambiara la realidad",
  latido:
    "nada cambió; se registra cada 24 h para que el silencio no sea ambiguo",
  backfill:
    "reconstruida por la migración 053 con los valores de hoy: NO es un estado observado",
};

const CLASES_MOTIVO: Record<string, string> = {
  alta: "border-(--ring) bg-(--accent) text-foreground",
  cambio: "border-border bg-card text-foreground",
  reproceso: "border-(--sev-media) bg-(--sev-media-suave) text-foreground",
  latido: "border-border bg-muted text-muted-foreground",
  backfill: "border-(--conflicto) bg-(--accent) text-foreground",
};

const ETIQUETA_CAMPO: Record<string, string> = {
  tipo: "tipo",
  severidad: "severidad",
  estado: "estado",
  naturaleza_ventana: "qué es el dato",
  ruta: "ruta",
  km_desde: "km desde",
  km_hasta: "km hasta",
  confianza: "confianza",
  probabilidad_ocurrencia: "probabilidad informada",
  cantidad_fuentes: "fuentes",
  contradicho: "contradicción",
  vigencia_desde: "vigencia desde",
  vigencia_hasta: "vigencia hasta",
  ocurrido_desde: "ocurre desde",
  ocurrido_hasta: "ocurre hasta",
  publicado_en: "publicado",
};

/** Valor de un campo vigilado, ya legible. `null` se dice, no se oculta. */
function valorDe(r: FilaRevision, campo: string): string {
  const bruto = (r as unknown as Record<string, unknown>)[campo];
  if (bruto === null || bruto === undefined) return "—";
  switch (campo) {
    case "tipo":
    case "severidad":
    case "estado":
    case "naturaleza_ventana":
      return etiqueta(String(bruto));
    case "confianza":
      return formatearConfianza(Number(bruto));
    case "contradicho":
      return bruto ? "sí" : "no";
    case "vigencia_desde":
    case "vigencia_hasta":
    case "ocurrido_desde":
    case "ocurrido_hasta":
    case "publicado_en":
      return formatearFechaHora(bruto as string | Date);
    default:
      return String(bruto);
  }
}

export function HistorialRevisiones({
  revisiones,
}: {
  revisiones: FilaRevision[];
}) {
  if (revisiones.length === 0) {
    return (
      <p className="text-muted-foreground text-[11px]">
        Sin revisiones.
      </p>
    );
  }

  // Vienen de la más nueva a la más vieja: la anterior de cada una es la
  // siguiente de la lista. Con eso se muestra «de qué a qué» cambió cada
  // campo, que es lo único que hace legible un historial.
  const reales = revisiones.filter(
    (r) => r.motivo === "alta" || r.motivo === "cambio",
  ).length;

  return (
    <div className="space-y-2">
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        Qué decía el sistema en cada momento. Se registra cuando cambia (tipo, severidad, estado, confianza ≥0,05, ejes temporales, posición, fuentes) + latido cada 24 h.{" "}
        {reales <= 1
          ? "Sin cambios reales: una revisión con contenido."
          : `${reales} de ${revisiones.length} son cambios reales.`}
      </p>

      <ol className="space-y-2">
        {revisiones.map((r, i) => {
          const anterior = revisiones[i + 1] ?? null;
          const cambios = r.campos_cambiados ?? [];
          return (
            <li
              key={r.id}
              className={cn(
                "rounded-(--radio-control) border p-2",
                CLASES_MOTIVO[r.motivo] ?? "border-border bg-card",
              )}
            >
              <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-medium tabular-nums text-[11px]">
                  {formatearFechaHora(r.conocido_desde)}
                </span>
                <span className="text-muted-foreground">→</span>
                <span className="tabular-nums text-[11px] text-foreground">
                  {r.conocido_hasta
                    ? formatearFechaHora(r.conocido_hasta)
                    : "vigente"}
                </span>
                <Badge variant="outline" className="text-[10px]">
                  {r.motivo}
                </Badge>
                {r.ingestion_run_id !== null ? (
                  <span className="text-[10px] text-muted-foreground">
                    corrida #{r.ingestion_run_id}
                  </span>
                ) : null}
                <span className="text-[10px] text-muted-foreground">
                  ({formatearHace(r.conocido_desde)})
                </span>
              </div>

              <p className="mt-0.5 text-[11px] leading-relaxed text-muted-foreground">
                {GLOSA_MOTIVO[r.motivo] ?? ""}
              </p>

              <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                <Badge variant="outline" className={clasesSeveridad(r.severidad)}>
                  {etiqueta(r.severidad)}
                </Badge>
                <Badge variant="outline" className={clasesEstadoEvento(r.estado)}>
                  {etiqueta(r.estado)}
                </Badge>
                <span className="text-[11px] text-foreground">
                  {etiqueta(r.tipo)} · {formatearConfianza(r.confianza)}{" "}
                  · {r.cantidad_fuentes} fuente{r.cantidad_fuentes === 1 ? "" : "s"}
                  {r.contradicho ? " · contradicho" : ""}
                </span>
              </div>

              {cambios.length > 0 ? (
                <ul className="mt-1.5 space-y-0.5">
                  {cambios.map((campo) => (
                    <li key={campo} className="text-[11px]">
                      <span className="text-muted-foreground">
                        {ETIQUETA_CAMPO[campo] ?? campo}:{" "}
                      </span>
                      <span className="text-muted-foreground line-through">
                        {anterior ? valorDe(anterior, campo) : "?"}
                      </span>
                      <span className="text-muted-foreground"> → </span>
                      <span className="font-medium text-foreground">
                        {valorDe(r, campo)}
                      </span>
                    </li>
                  ))}
                </ul>
              ) : null}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
