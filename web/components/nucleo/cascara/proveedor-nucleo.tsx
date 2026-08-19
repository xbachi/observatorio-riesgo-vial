"use client";

import { useEffect } from "react";

import { NOMBRES_ESCENARIO, repositorio, type NombreEscenario } from "@/data";
import { useParametroUrl } from "@/lib/nucleo/url";

const CLAVE_ESCENARIO = "nucleo:escenario";

function esNombreEscenario(valor: string | null): valor is NombreEscenario {
  return valor !== null && (NOMBRES_ESCENARIO as readonly string[]).includes(valor);
}

function escenarioRecordado(): NombreEscenario | null {
  try {
    const guardado = window.sessionStorage.getItem(CLAVE_ESCENARIO);
    return esNombreEscenario(guardado) ? guardado : null;
  } catch {
    return null;
  }
}

/**
 * Sin UI: sincroniza el escenario de fixtures con el repositorio de datos.
 * Precedencia: `?escenario=` en la URL → último escenario usado en esta pestaña
 * (`sessionStorage`) → `base`. Sin la segunda regla, navegar de la lista a la
 * ficha (`/nucleo/eventos/1000`, sin parámetro) volvía a `base` y el evento
 * 1000, que sólo existe en `quinientos`, aparecía como inexistente.
 */
export function ProveedorNucleo() {
  const [escenarioUrl] = useParametroUrl("escenario", null);

  useEffect(() => {
    const nombre: NombreEscenario = esNombreEscenario(escenarioUrl) ? escenarioUrl : (escenarioRecordado() ?? "base");
    try {
      window.sessionStorage.setItem(CLAVE_ESCENARIO, nombre);
    } catch {
      // sessionStorage no disponible: se sigue sin recordar
    }
    if (repositorio.instantanea().escenario === nombre && !repositorio.instantanea().cargando) return;
    repositorio.cargarEscenario(nombre);
  }, [escenarioUrl]);

  return null;
}
