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

export function MedicionAhora({
  filas,
  ventanaHoras,
}: {
  filas: FilaMedicionAhora[];
  ventanaHoras: number;
}) {
  if (filas.length === 0) {
    return (
      <section className="card-app flex flex-col gap-1.5 border-2 border-dashed p-4" style={{ borderColor: 'var(--border)' }}>
        <h2 className="text-base font-semibold text-foreground">Qué están midiendo las fuentes</h2>
        <p className="text-xs text-muted-foreground">
          Ninguna señal supera umbral en {ventanaHoras}h. No es no pasa nada.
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
    <section className="card-app flex flex-col gap-2 p-4">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="text-base font-semibold text-foreground">Qué están midiendo las fuentes</h2>
        <p className="text-xs text-muted-foreground">ventana {ventanaHoras}h</p>
      </div>
      <p className="text-xs text-muted-foreground">
        Magnitudes medidas vs umbrales. Sobre umbral no es corte: es por qué el motor sospecha que pueda haberlo.
      </p>

      <div className="space-y-3">
        {[...porFenomeno.entries()].map(([fenomeno, señales]) => (
          <div key={fenomeno}>
            <h3 className="text-xs font-semibold tracking-wide text-foreground uppercase">
              {etiquetaGrupo(fenomeno)}
            </h3>
            <table className="mt-1 w-full text-xs">
              <thead className="text-muted-foreground">
                <tr>
                  <th className="py-1 pr-2 text-left font-normal">Señal</th>
                  <th className="px-2 py-1 text-left font-normal">De dónde</th>
                  <th className="px-2 py-1 text-right font-normal">Tramos</th>
                  <th className="px-2 py-1 text-right font-normal">Midió</th>
                  <th className="px-2 py-1 text-right font-normal">Umbral</th>
                  <th className="px-2 py-1 text-left font-normal">Nivel</th>
                  <th className="px-2 py-1 text-right font-normal" title="Cuándo el motor leyó esta señal por última vez (max de `amenazas.calculado_en`). No es la hora de la medición ni la de publicación de la fuente.">
                    Calculado
                  </th>
                </tr>
              </thead>
              <tbody>
                {señales.map((s) => (
                  <tr key={`${s.senal}-${s.rol}`} style={{ borderTopColor: 'var(--border)' }} className="border-t">
                    <td className="py-1 pr-2 font-mono text-[10px] text-foreground">{s.senal}</td>
                    <td className="px-2 py-1 text-muted-foreground text-xs">
                      {FUENTE_POR_SENAL[s.senal] ?? "—"}
                      {s.rol ? (
                        <span className="ml-1"> · {etiquetaRol(s.rol)}</span>
                      ) : null}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums text-foreground">{s.tramos}</td>
                    <td className="px-2 py-1 text-right tabular-nums text-foreground">
                      {s.magnitud_max ?? "—"}
                    </td>
                    <td className="px-2 py-1 text-right tabular-nums text-muted-foreground">
                      {s.umbral ?? "—"}
                    </td>
                    <td className="px-2 py-1">
                      {s.peor_nivel ? (
                        <span className={`inline-block rounded-sm border px-1.5 py-0.5 text-[10px] font-medium ${colorNivel(s.peor_nivel)}`}>
                          {s.peor_nivel}
                        </span>
                      ) : (
                        <span className="text-muted-foreground">—</span>
                      )}
                    </td>
                    <td className="px-2 py-1 text-right text-muted-foreground">
                      {s.calculado ? formatearHace(s.calculado) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>

      <p style={{ borderTopColor: 'var(--border)' }} className="border-t pt-2 text-[10px] text-muted-foreground">
        Una celda vacía en <b>Midió</b> o <b>Umbral</b> significa que esa señal no
        publica una magnitud comparable —no que valga cero—. Y fuera de la
        Patagonia los umbrales del SMN son percentil climatológico: dicen “esto es
        raro acá”, no “esto rompe cosas acá”.
      </p>
    </section>
  );
}
