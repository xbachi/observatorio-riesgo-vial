"use client";

import { useState } from "react";
import { Badge } from "@/components/ui/badge";
import { BotonMultiEstado } from "@/components/ui/boton-multiestado";
import { useAvisos } from "@/components/ui/avisos";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { guardarConsecuencia } from "@/app/(nucleo)/revision/acciones";
import {
  AYUDA_CONSECUENCIA,
  CLASES_CONSECUENCIA,
  CONSECUENCIAS,
  ETIQUETA_CONSECUENCIA,
  etiquetaConsecuencia,
  etiquetaFenomeno,
  type Consecuencia,
} from "@/app/(nucleo)/revision/consecuencias";
import type { CasoImpacto } from "@/lib/consultas";
import { clasesSeveridad, etiqueta, formatearFechaHora } from "@/lib/formato";

function formatearMagnitud(magnitud: number | null, unidad: string | null) {
  if (magnitud === null || magnitud === undefined) return "sin dato";
  const redondeada = Math.abs(magnitud) >= 100 ? Math.round(magnitud) : magnitud;
  return `${redondeada}${unidad ? ` ${unidad}` : ""}`;
}

/**
 * Un caso de la cola de "¿qué pasó en la ruta?".
 *
 * Muestra el hecho, dónde cayó y CON QUÉ MAGNITUDES, y pide una sola respuesta.
 * Las magnitudes van arriba de los botones a propósito: son el dato que el que
 * verifica no tiene en la cabeza y el que le da sentido a la fila del catálogo.
 */
export function TarjetaImpacto({ caso }: { caso: CasoImpacto }) {
  const [notas, setNotas] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  // Se relanza el error: el botón pinta `hecho` sólo si la promesa resolvió.
  async function decidir(consecuencia: Consecuencia) {
    setError(null);
    try {
      await guardarConsecuencia(caso.hecho_id, consecuencia, notas);
      avisar({
        estado: "INFO",
        clave: `impacto-${caso.hecho_id}`,
        titulo: `Consecuencia firmada: ${ETIQUETA_CONSECUENCIA[consecuencia]}`,
        detalle: "Es la fila del catálogo que no se puede recuperar después.",
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : "No se pudo guardar";
      setError(mensaje);
      avisar({
        estado: "WARNING",
        clave: `impacto-error-${caso.hecho_id}`,
        titulo: "No se firmó la consecuencia",
        detalle: mensaje,
      });
      throw e;
    }
  }

  const derivada = caso.consecuencia as Consecuencia;

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          {caso.alertado ? (
            <Badge
              variant="outline"
              className="border-red-400 text-red-800"
              title="Hubo una amenaza WARNING o CRITICAL sobre este tramo durante la ventana del hecho"
            >
              Llegó a alerta
              {caso.prob_alerta !== null
                ? ` · ${caso.prob_alerta.toFixed(2)}`
                : ""}
            </Badge>
          ) : (
            <Badge
              variant="outline"
              className="border-neutral-300 text-neutral-600"
              title="Muestra aleatoria: sin ella sólo se medirían los falsos positivos"
            >
              Muestra
            </Badge>
          )}
          <Badge variant="outline" className={clasesSeveridad(caso.severidad)}>
            {etiqueta(caso.severidad)}
          </Badge>
          <span>{etiqueta(caso.tipo)}</span>
          <span className="text-neutral-500">
            {caso.rutas_tramo.length > 0
              ? caso.rutas_tramo.join(", ")
              : (caso.ruta ?? "sin ruta")}
          </span>
          <span className="ml-auto text-[11px] font-normal text-neutral-500">
            #{caso.hecho_id}
          </span>
        </CardTitle>
        <p className="text-xs text-neutral-700">{caso.resumen ?? "Sin resumen"}</p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-neutral-500">
          <span>
            Ventana: {formatearFechaHora(caso.desde)} → {formatearFechaHora(caso.hasta)}
          </span>
          <span>
            {caso.tramos} tramo{caso.tramos === 1 ? "" : "s"} · {caso.filas} fila
            {caso.filas === 1 ? "" : "s"} de catálogo
          </span>
          <span>{caso.provincia ?? "sin provincia"}</span>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 px-4 text-xs">
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-500">
            Qué se midió sobre el tramo en esa ventana
          </p>
          <div className="flex flex-wrap gap-1.5">
            {caso.magnitudes.map((m) => (
              <span
                key={m.fenomeno}
                className={
                  m.fenomeno === "sin_medicion"
                    ? "rounded border border-dashed border-neutral-300 bg-neutral-50 px-2 py-1 text-neutral-500"
                    : "rounded border border-neutral-200 bg-neutral-50 px-2 py-1"
                }
              >
                <span className="text-neutral-500">
                  {etiquetaFenomeno(m.fenomeno)}
                </span>{" "}
                <span className="font-medium tabular-nums">
                  {m.fenomeno === "sin_medicion"
                    ? "no había dato"
                    : formatearMagnitud(m.magnitud, m.unidad)}
                </span>
              </span>
            ))}
          </div>
        </div>

        <p className="text-[11px] text-neutral-500">
          Derivado automáticamente del tipo del evento:{" "}
          <span className="font-medium text-neutral-800">
            {etiquetaConsecuencia(derivada)}
          </span>
          . Eso es lo que dijo la fuente, no lo que pasó.
        </p>

        <Textarea
          value={notas}
          onChange={(e) => setNotas(e.target.value)}
          placeholder="Nota (opcional): cómo se verificó, qué se vio"
          rows={2}
          className="text-xs"
        />

        {error ? <p className="text-red-600">{error}</p> : null}

        <div className="flex flex-wrap items-center gap-1.5">
          {CONSECUENCIAS.map((c) => (
            <BotonMultiEstado
              key={c}
              tamano="sm"
              etiqueta={ETIQUETA_CONSECUENCIA[c]}
              titulo={AYUDA_CONSECUENCIA[c]}
              etiquetaCargando="Firmando…"
              etiquetaHecho="Firmado"
              etiquetaError="No se firmó"
              clasesListo={`border bg-white ${CLASES_CONSECUENCIA[c]} ${
                c === derivada ? "ring-1 ring-neutral-400" : ""
              }`}
              onAccion={() => decidir(c)}
            />
          ))}
        </div>
      </CardContent>
    </Card>
  );
}
