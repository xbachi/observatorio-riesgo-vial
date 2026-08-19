import { FUENTE_POR_SENAL, etiquetaGrupo, etiquetaRol } from "@/lib/amenazas";
import { formatearHace } from "@/lib/formato";
import type { FilaMedicionAhora } from "@/lib/consultas";

/** Color de la escala del SMN. Es la del organismo, no una nuestra. */
function colorNivel(nivel: string | null) {
  switch (nivel) {
    case "rojo":
      return "bg-red-100 text-red-900 border-red-300";
    case "naranja":
      return "bg-orange-100 text-orange-900 border-orange-300";
    case "amarillo":
      return "bg-amber-100 text-amber-900 border-amber-300";
    default:
      return "bg-neutral-100 text-neutral-600 border-neutral-200";
  }
}

/**
 * Qué están MIDIENDO las fuentes ahora, por fenómeno.
 *
 * Existe porque el dashboard mostraba hechos reportados e inferencias, y nada de
 * la medición que las sostiene: 258.058 filas de evidencia —un cuarto de lo que
 * arma cada número del motor— sin una sola pantalla.
 *
 * **La distinción que el panel tiene que sostener:** una medición sobre umbral
 * NO es un corte. Es la razón por la que el motor sospecha que puede haberlo.
 * Por eso el título dice "midiendo" y no "pasando", y por eso se muestra el
 * umbral al lado de la magnitud: un número sin su umbral no dice nada.
 */
export function MedicionAhora({
  filas,
  ventanaHoras,
}: {
  filas: FilaMedicionAhora[];
  ventanaHoras: number;
}) {
  if (filas.length === 0) {
    return (
      <section className="rounded-md border border-dashed border-neutral-300 bg-white p-3">
        <h2 className="text-sm font-semibold">Qué están midiendo las fuentes</h2>
        <p className="mt-1 text-xs text-neutral-500">
          Ninguna señal de medición supera su umbral en la ventana de{" "}
          {ventanaHoras} h. No es lo mismo que “no pasa nada”: es que ninguna
          fuente está midiendo algo por encima del umbral con el que se compara.
        </p>
      </section>
    );
  }

  // Se agrupa por fenómeno porque es la unidad con la que razona el motor: dos
  // señales del mismo fenómeno son dos miradas a lo mismo, no dos problemas.
  const porFenomeno = new Map<string, FilaMedicionAhora[]>();
  for (const f of filas) {
    const lista = porFenomeno.get(f.fenomeno) ?? [];
    lista.push(f);
    porFenomeno.set(f.fenomeno, lista);
  }

  return (
    <section className="rounded-md border border-neutral-200 bg-white p-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold">Qué están midiendo las fuentes</h2>
        <p className="text-xs text-neutral-500">ventana de {ventanaHoras} h</p>
      </div>
      <p className="mt-1 text-xs text-neutral-500">
        Es lo que las fuentes <b>midieron</b> y contra qué umbral lo comparó el
        motor. Una medición sobre umbral <b>no es un corte</b>: es la razón por
        la que el motor sospecha que puede haberlo.
      </p>

      <div className="mt-3 space-y-3">
        {[...porFenomeno.entries()].map(([fenomeno, señales]) => (
          <div key={fenomeno}>
            <h3 className="text-xs font-semibold tracking-wide text-neutral-700 uppercase">
              {etiquetaGrupo(fenomeno)}
            </h3>
            <table className="mt-1 w-full text-xs">
              <thead className="text-neutral-500">
                <tr>
                  <th className="py-1 pr-2 text-left font-normal">Señal</th>
                  <th className="px-2 py-1 text-left font-normal">De dónde sale</th>
                  <th className="px-2 py-1 text-right font-normal">Tramos</th>
                  <th className="px-2 py-1 text-right font-normal">Midió</th>
                  <th className="px-2 py-1 text-right font-normal">Umbral</th>
                  <th className="px-2 py-1 text-left font-normal">Nivel</th>
                  {/* «Calculado», no «Dato»: la columna es
                      `max(amenazas.calculado_en)`, o sea cuándo el MOTOR miró
                      esta medición, no cuándo se midió. */}
                  <th
                    className="px-2 py-1 text-right font-normal"
                    title="Cuándo el motor leyó esta señal por última vez (max de `amenazas.calculado_en`). No es la hora de la medición ni la de publicación de la fuente."
                  >
                    Calculado
                  </th>
                </tr>
              </thead>
              <tbody>
                {señales.map((s) => (
                  <tr key={`${s.senal}-${s.rol}`} className="border-t border-neutral-100">
                    <td className="py-1 pr-2 font-mono text-[11px]">{s.senal}</td>
                    <td className="px-2 py-1 text-neutral-600">
                      {FUENTE_POR_SENAL[s.senal] ?? "—"}
                      {s.rol ? (
                        <span className="ml-1 text-neutral-400">· {etiquetaRol(s.rol)}</span>
                      ) : null}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums">{s.tramos}</td>
                    <td className="px-2 py-1 text-right tabular-nums">
                      {s.magnitud_max ?? "—"}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums text-neutral-500">
                      {s.umbral ?? "—"}
                    </td>
                    <td className="px-2 py-1">
                      {s.peor_nivel ? (
                        <span
                          className={`inline-block rounded border px-1.5 py-0.5 text-[10px] font-medium ${colorNivel(s.peor_nivel)}`}
                        >
                          {s.peor_nivel}
                        </span>
                      ) : (
                        <span className="text-neutral-400">—</span>
                      )}
                    </td>
                    <td className="px-2 py-1 text-right text-neutral-500">
                      {s.calculado ? formatearHace(s.calculado) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>

      <p className="mt-3 border-t border-neutral-100 pt-2 text-xs text-neutral-500">
        Una celda vacía en <b>Midió</b> o <b>Umbral</b> significa que esa señal no
        publica una magnitud comparable —no que valga cero—. Y fuera de la
        Patagonia los umbrales del SMN son percentil climatológico: dicen “esto es
        raro acá”, no “esto rompe cosas acá”.
      </p>
    </section>
  );
}
