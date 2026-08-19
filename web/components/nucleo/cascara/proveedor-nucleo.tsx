"use client";

import { useEffect } from "react";

import { NOMBRES_ESCENARIO, USA_MOCK, repositorio, type NombreEscenario } from "@/data";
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
 * Sin UI: pone en marcha el repositorio de datos.
 *
 * Contra Postgres NO hay escenarios: `?escenario=` se ignora a propósito. Un
 * escenario es un conjunto de fixtures, y con datos reales sólo hay uno —el
 * mundo—; dejar que la URL pretenda cambiarlo daría un selector que no cambia
 * nada. La carga se hace una sola vez y a partir de ahí el repositorio se
 * refresca solo.
 *
 * Con el mock, la precedencia es: `?escenario=` en la URL → último escenario
 * usado en esta pestaña (`sessionStorage`) → `base`. Sin la segunda regla,
 * navegar de la lista a la ficha (sin parámetro) volvía a `base` y el evento
 * 1000, que sólo existe en `quinientos`, aparecía como inexistente.
 */
export function ProveedorNucleo() {
  const [escenarioUrl] = useParametroUrl("escenario", null);

  useEffect(() => {
    if (!USA_MOCK) {
      if (!repositorio.instantanea().cargando) return;
      void repositorio.cargarEscenario("base");
      return;
    }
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
