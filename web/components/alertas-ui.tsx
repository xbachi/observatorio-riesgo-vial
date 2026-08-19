"use client";

import { useState } from "react";
import { responderAlerta } from "@/app/(nucleo)/amenazas/acciones";
import {
  AYUDA_CONSECUENCIA,
  CLASES_CONSECUENCIA,
  CONSECUENCIAS,
  ETIQUETA_CONSECUENCIA,
  etiquetaConsecuencia,
  type Consecuencia,
} from "@/app/(nucleo)/revision/consecuencias";
import {
  AYUDA_DECISION,
  CLASES_DECISION,
  DECISIONES,
  ETIQUETA_DECISION,
  etiquetaDecision,
  LEYENDA_ALERTAS,
  type Decision,
} from "@/components/alertas-decisiones";
import { Badge } from "@/components/ui/badge";
import { BotonMultiEstado } from "@/components/ui/boton-multiestado";
import { useAvisos } from "@/components/ui/avisos";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { etiquetaGrupo, etiquetaRol } from "@/lib/amenazas";
import type { FilaAlerta, RendimientoAlertas } from "@/lib/consultas";
import {
  clasesEstadoAmenaza,
  etiquetaEstadoAmenaza,
  formatearFechaHora,
  formatearHace,
  formatearKm,
  formatearNumero,
  formatearProbabilidadAmenaza,
} from "@/lib/formato";

/**
 * LA LÍNEA. Va en el cuerpo del webhook y va acá, con el mismo texto.
 *
 * No es una fórmula legal: con los umbrales sin calibrar y buena parte de la
 * red sin ninguna fuente que la mire, el silencio del sistema no significa que
 * la ruta esté bien. Decirlo en la alerta y no en el tablero (o al revés)
 * sería decirlo a medias.
 *
 * El «cuánto» de esa parte se CALCULA y no se escribe a mano. Hasta el
 * 2026-08-19 el texto decía «el 82,7 %», un número fijo en el JSX que ya no
 * daba con ningún corte de `/cobertura` (señal histórica 69,9 %, amenaza
 * calculada 69,9 %, sin ninguna capa 0,1 %). Es exactamente lo que el
 * comentario de `coberturaExposicion` pide evitar: un cartel que discute con
 * la base y no deja saber cuál de los dos está viejo.
 *
 * La medida que se usa es la de esta misma pantalla: los tramos de `red_vial`
 * para los que la corrida vigente NO produjo ninguna fila de amenaza. Si el
 * motor no tuvo nada que decir de un tramo es porque ninguna señal lo alcanzó.
 * Con `tramos = 0` (base vacía) no se afirma ningún porcentaje.
 */
export function LeyendaAlertas({
  tramos,
  tramosMirados,
}: {
  /** Total de tramos de `red_vial`. */
  tramos: number;
  /** Tramos con al menos una fila en la corrida vigente de esta ventana. */
  tramosMirados: number;
}) {
  const sinMirada = Math.max(0, tramos - tramosMirados);
  const porcentaje = tramos > 0 ? (sinMirada / tramos) * 100 : null;

  return (
    <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
      {LEYENDA_ALERTAS}{" "}
      <span className="font-normal">
        Los umbrales no están calibrados y{" "}
        {porcentaje === null ? (
          <>no hay red cargada sobre la que medir la cobertura</>
        ) : (
          <>
            el {formatearNumero(porcentaje, 1)} % de la red (
            {formatearNumero(sinMirada, 0)} de {formatearNumero(tramos, 0)}{" "}
            tramos) no tiene ninguna fuente que la mire en esta ventana
          </>
        )}
        : que no haya un aviso sobre un tramo no es evidencia de que ese tramo
        esté bien, es evidencia de que nadie lo está mirando.
      </span>
    </p>
  );
}

/**
 * El marcador del programa. La columna que importa NO es "emitidas".
 *
 * Alertar no es una función de conveniencia: es el desbloqueo de la
 * calibración. Si `impactos_manuales` se queda en cero, esta pieza no sirvió
 * por más avisos que haya mandado, y el tablero tiene que decirlo así.
 */
export function MarcadorAlertas({ r }: { r: RendimientoAlertas }) {
  const tasa =
    r.emitidas > 0 ? Math.round((r.respondidas / r.emitidas) * 100) : null;
  return (
    <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
      <Contador titulo="Alertas emitidas" valor={r.emitidas} />
      <Contador
        titulo="Respondidas"
        valor={r.respondidas}
        pie={tasa === null ? "—" : `${tasa}% de las emitidas`}
      />
      <Contador
        titulo="Dicen qué pasó"
        valor={r.con_verdad_de_campo}
        pie="verdad de campo"
      />
      <Contador
        titulo="Filas de catálogo firmadas"
        valor={r.impactos_manuales}
        pie="impactos con origen manual"
        destacado
      />
    </div>
  );
}

function Contador({
  titulo,
  valor,
  pie,
  destacado = false,
}: {
  titulo: string;
  valor: number;
  pie?: string;
  destacado?: boolean;
}) {
  return (
    <div
      className={`rounded-md border p-2.5 ${
        destacado
          ? "border-emerald-300 bg-emerald-50"
          : "border-neutral-200 bg-white"
      }`}
    >
      <p className="text-[11px] text-neutral-600">{titulo}</p>
      <p className="text-lg font-semibold tabular-nums text-neutral-900">
        {formatearNumero(valor)}
      </p>
      {pie ? <p className="text-[10px] text-neutral-500">{pie}</p> : null}
    </div>
  );
}

/**
 * Una alerta con su formulario de respuesta al lado.
 *
 * El orden de la tarjeta es el orden de las preguntas que el operador se hace:
 *   1. qué tramo y qué pasó de estado (el titular);
 *   2. POR QUÉ lo creemos: las señales, con su antigüedad y si más de un rol
 *      independiente la sostiene. Un aviso sin el porqué se ignora a la segunda;
 *   3. qué decidí;
 *   4. qué pasó realmente.
 *
 * Las dos últimas están separadas y no se pueden fundir: ver la nota en
 * `components/alertas-decisiones.ts`.
 */
export function TarjetaAlerta({ a }: { a: FilaAlerta }) {
  const [notas, setNotas] = useState("");
  const [decision, setDecision] = useState<Decision | null>(
    (a.decision as Decision) ?? null,
  );
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  // Se relanza: el botón sólo puede decir "guardado" si de verdad se guardó.
  async function guardar(d: Decision, quePaso: Consecuencia | null) {
    setError(null);
    setDecision(d);
    try {
      await responderAlerta(a.id, d, quePaso, notas);
      avisar({
        estado: "INFO",
        clave: `alerta-respondida-${a.id}`,
        titulo: `Alerta #${a.id} respondida`,
        detalle: quePaso
          ? "Queda verdad de campo con origen manual."
          : "Falta decir qué pasó en la calzada.",
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : "No se pudo guardar";
      setError(mensaje);
      avisar({
        estado: "WARNING",
        clave: `alerta-error-${a.id}`,
        titulo: `No se guardó la respuesta de #${a.id}`,
        detalle: mensaje,
      });
      throw e;
    }
  }

  return (
    <Card
      className={`gap-3 py-4 ${
        a.respondida ? "border-neutral-200" : "border-violet-300"
      }`}
    >
      <CardHeader className="px-4">
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant="outline" className={clasesEstadoAmenaza(a.estado)}>
            {etiquetaEstadoAmenaza(a.estado)}
          </Badge>
          {a.forzada_por_cierre ? (
            <Badge
              variant="outline"
              className="border-red-400 text-red-900"
              title="Una autoridad con potestad sobre la calzada reportó el cierre. No es una estimación nuestra."
            >
              Cierre confirmado por autoridad
            </Badge>
          ) : null}
          {a.corroborada ? (
            <Badge
              variant="outline"
              className="border-emerald-400 text-emerald-900"
              title="El mismo fenómeno lo ven más de un rol independiente (pronóstico, observación, reporte en el terreno)"
            >
              Corroborada · {a.roles.map(etiquetaRol).join(" + ")}
            </Badge>
          ) : null}
          {/* Vencida y sin-vencimiento son estados DISTINTOS y ninguno se
              esconde: una vencida sigue siendo respondible (la verdad de campo
              llega tarde muchas veces) y una sin vencimiento calculable no es ni
              una cosa ni la otra. */}
          {a.vigencia === "expirada" ? (
            <Badge
              variant="outline"
              className="border-neutral-300 text-neutral-500"
              title="La ventana de la amenaza terminó y pasó el margen de gracia. No se borra ni se cierra: se puede responder igual."
            >
              Vencida
            </Badge>
          ) : null}
          {a.vigencia === "sin_vencimiento" ? (
            <Badge
              variant="outline"
              className="border-amber-300 text-amber-800"
              title="No se pudo calcular cuándo deja de importar. No es vigente para siempre ni está vencida: es un dato que falta."
            >
              Sin vencimiento calculable
            </Badge>
          ) : null}
          <span className="font-medium">{a.ruta}</span>
          <span className="text-neutral-600">
            {formatearKm(a.km_desde, a.km_hasta)}
          </span>
          <span className="text-[11px] font-normal text-neutral-500">
            {a.tramos} {a.tramos === 1 ? "tramo" : "tramos"} de 10 km
          </span>
          <span className="ml-auto text-[11px] font-normal text-neutral-500">
            #{a.id}
          </span>
        </CardTitle>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-500">
          <span>
            {a.motivo === "primera_vez" ? (
              <span title="El tramo no tenía ninguna amenaza previa: no se puede afirmar que empeoró, sólo que apareció">
                apareció directo en {etiquetaEstadoAmenaza(a.estado)}
              </span>
            ) : (
              <>
                {etiquetaEstadoAmenaza(a.estado_previo)} →{" "}
                <strong>{etiquetaEstadoAmenaza(a.estado)}</strong>
              </>
            )}
          </span>
          <span>emitida {formatearHace(a.emitida_en)}</span>
          <span>
            ventana {formatearFechaHora(a.desde)} → {formatearFechaHora(a.hasta)}
          </span>
          <span
            title={
              a.expira_en
                ? "Fin de la ventana de la amenaza más el margen de gracia, calculado al emitir. Pasado ese instante la alerta sale del listado por defecto, pero no se borra ni deja de poder responderse."
                : "No se pudo calcular el vencimiento de esta alerta."
            }
          >
            {a.expira_en === null
              ? "sin vencimiento calculable"
              : a.vigencia === "expirada"
                ? `venció ${formatearHace(a.expira_en)}`
                : `vence ${formatearFechaHora(a.expira_en)}`}
          </span>
          <span>
            probabilidad máx.{" "}
            {formatearProbabilidadAmenaza(a.probabilidad_max)}
          </span>
          {a.provincias.length > 0 ? <span>{a.provincias.join(", ")}</span> : null}
          <span
            title={
              a.entrega === "sin_canal"
                ? "No hay webhook configurado. La alerta se registra igual: el registro no depende del canal."
                : undefined
            }
          >
            entrega: {a.entrega}
          </span>
        </div>
      </CardHeader>

      <CardContent className="space-y-3 px-4 text-xs">
        {/* --------------------------------------------- Por qué lo creemos */}
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-500">
            Qué sostiene esta alerta
          </p>
          {a.senales.length === 0 ? (
            <p className="text-neutral-500">
              Sin desglose guardado para esta alerta.
            </p>
          ) : (
            <div className="flex flex-wrap gap-1.5">
              {a.senales.map((s, i) => (
                <span
                  key={`${s.senal}-${i}`}
                  className="rounded border border-neutral-200 bg-neutral-50 px-2 py-1"
                >
                  <span className="font-medium text-neutral-800">
                    {etiquetaGrupo(s.fenomeno ?? s.senal ?? "—")}
                  </span>
                  {s.rol ? (
                    <span className="text-neutral-500"> · {etiquetaRol(s.rol)}</span>
                  ) : null}
                  {s.antiguedad_horas !== null ? (
                    <span
                      className={
                        s.antiguedad_horas > 24
                          ? "text-amber-700"
                          : "text-neutral-500"
                      }
                      title="Hace cuánto se midió o se reportó lo que sostiene esta alerta"
                    >
                      {" "}
                      · hace {s.antiguedad_horas.toFixed(1)} h
                    </span>
                  ) : (
                    <span className="text-neutral-400" title="La señal no informa antigüedad">
                      {" "}
                      · sin fecha
                    </span>
                  )}
                </span>
              ))}
            </div>
          )}
          {a.senales.some((s) => s.resumen) ? (
            <ul className="mt-1 list-disc pl-4 text-[11px] text-neutral-600">
              {a.senales
                .filter((s) => s.resumen)
                .slice(0, 3)
                .map((s, i) => (
                  <li key={i}>{s.resumen}</li>
                ))}
            </ul>
          ) : null}
        </div>

        <p className="rounded border border-amber-200 bg-amber-50 px-2 py-1 text-[11px] text-amber-900">
          {LEYENDA_ALERTAS}
        </p>

        {/* ------------------------------------------------ Qué decidí */}
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-700">
            1. ¿Qué hiciste con este aviso?
            <span className="ml-1 font-normal text-neutral-500">
              — mide si la alerta sirvió, no si acertó.
            </span>
          </p>
          <div className="flex flex-wrap gap-1.5">
            {DECISIONES.map((d) => (
              <BotonMultiEstado
                key={d}
                tamano="sm"
                etiqueta={ETIQUETA_DECISION[d]}
                titulo={AYUDA_DECISION[d]}
                etiquetaCargando="Guardando…"
                etiquetaHecho="Guardado"
                etiquetaError="No se guardó"
                clasesListo={`border bg-white ${CLASES_DECISION[d]} ${
                  decision === d ? "ring-1 ring-neutral-500" : ""
                }`}
                onAccion={() =>
                  guardar(d, (a.que_paso as Consecuencia) ?? null)
                }
              />
            ))}
          </div>
        </div>

        {/* ------------------------------------------ Qué pasó realmente */}
        <div>
          <p className="mb-1 text-[11px] font-medium text-neutral-700">
            2. ¿Qué pasó realmente en la calzada?
            <span className="ml-1 font-normal text-neutral-500">
              — esto es verdad de campo: escribe una fila en el catálogo de
              impactos con origen manual. Se puede contestar después.
            </span>
          </p>
          <div className="flex flex-wrap gap-1.5">
            {CONSECUENCIAS.map((c) => (
              <BotonMultiEstado
                key={c}
                tamano="sm"
                deshabilitado={decision === null}
                etiqueta={ETIQUETA_CONSECUENCIA[c]}
                titulo={
                  decision === null
                    ? "Primero contestá qué hiciste con el aviso"
                    : AYUDA_CONSECUENCIA[c]
                }
                etiquetaCargando="Guardando…"
                etiquetaHecho="Guardado"
                etiquetaError="No se guardó"
                clasesListo={`border bg-white ${CLASES_CONSECUENCIA[c]} ${
                  a.que_paso === c ? "ring-1 ring-neutral-500" : ""
                }`}
                onAccion={() => guardar(decision ?? "sin_accion", c)}
              />
            ))}
          </div>
        </div>

        <Textarea
          value={notas}
          onChange={(e) => setNotas(e.target.value)}
          placeholder="Nota (opcional): qué se vio, cómo se verificó"
          rows={2}
          className="text-xs"
        />

        {error ? <p className="text-red-600">{error}</p> : null}

        {a.respondida ? (
          <p className="text-[11px] text-neutral-600">
            Respondida por {a.respondido_por} {formatearHace(a.respondida_en)}:{" "}
            <strong>{etiquetaDecision(a.decision)}</strong>
            {a.que_paso ? (
              <>
                {" "}
                · en la calzada:{" "}
                <strong>{etiquetaConsecuencia(a.que_paso)}</strong>
                {a.impacto_id ? (
                  <span className="text-neutral-500">
                    {" "}
                    (impacto #{a.impacto_id})
                  </span>
                ) : null}
              </>
            ) : (
              <span className="text-amber-700">
                {" "}
                · falta decir qué pasó en la calzada
              </span>
            )}
            {a.respuesta_nota ? (
              <span className="text-neutral-500"> — {a.respuesta_nota}</span>
            ) : null}
          </p>
        ) : null}
      </CardContent>
    </Card>
  );
}
