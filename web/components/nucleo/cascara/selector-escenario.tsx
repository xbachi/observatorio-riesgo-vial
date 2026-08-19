"use client";

import { NOMBRES_ESCENARIO, useInstantanea, type NombreEscenario } from "@/data";
import { useParametroUrl } from "@/lib/nucleo/url";

const ETIQUETAS: Record<NombreEscenario, string> = {
  base: "Base (12 casos)",
  quinientos: "500 eventos",
  vacio: "Cero eventos",
  apagon: "Apagón de fuentes",
  sano: "Todo sano",
};

/** Selector de escenario de fixtures + chip que aclara que esto no es dato real. */
export function SelectorEscenario() {
  // Se muestra el escenario CARGADO (no el de la URL): en la ficha, sin
  // `?escenario=`, el proveedor mantiene el último usado y el selector tiene
  // que reflejar eso. Al cambiar sí se escribe la URL.
  const [, setEscenario] = useParametroUrl("escenario", "base");
  const escenario = useInstantanea().escenario;

  return (
    <div className="flex items-center gap-1.5">
      <span
        className="rounded border border-border px-1.5 py-0.5 text-[10px] font-medium tracking-wide text-muted-foreground uppercase"
        title="Datos de prueba: ningún dato de esta pantalla viene de una fuente real"
      >
        Fixtures
      </span>
      <select
        aria-label="Escenario de datos"
        value={escenario}
        onChange={(e) => setEscenario(e.target.value)}
        className="h-7 rounded-md border border-border bg-background px-2 text-xs text-foreground outline-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        {NOMBRES_ESCENARIO.map((nombre) => (
          <option key={nombre} value={nombre}>
            {ETIQUETAS[nombre]}
          </option>
        ))}
      </select>
    </div>
  );
}
