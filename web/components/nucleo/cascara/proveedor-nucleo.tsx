"use client";

import { useEffect } from "react";

// `repositorio` todavía no existe como export de valor en `@/data`
// (pendiente del agente de datos, que sólo exporta el tipo `Repositorio`
// hoy). El nombre y la firma usados acá son los pactados en el handoff.
import { NOMBRES_ESCENARIO, repositorio, type NombreEscenario } from "@/data";
import { useParametroUrl } from "@/lib/nucleo/url";

function esNombreEscenario(valor: string): valor is NombreEscenario {
  return (NOMBRES_ESCENARIO as readonly string[]).includes(valor);
}

/** Sin UI: sincroniza `?escenario=` de la URL con el repositorio de datos. */
export function ProveedorNucleo() {
  const [escenarioUrl] = useParametroUrl("escenario", "base");
  const nombre: NombreEscenario = esNombreEscenario(escenarioUrl) ? escenarioUrl : "base";

  useEffect(() => {
    repositorio.cargarEscenario(nombre);
  }, [nombre]);

  return null;
}
