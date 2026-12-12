"use client";

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { NOMBRES_ESCENARIO, USA_MOCK, repositorio, useInstantanea, type NombreEscenario } from "@/data";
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
  const ruta = usePathname();
  const independiente = ruta === "/" || /^\/(amenazas|metricas|revision|seguimiento|cobertura)(\/|$)/.test(ruta);
  const { errorCarga } = useInstantanea();
  const desdePortada = useRef(false);
  const [sesionVencida, marcarSesion] = useState(false);
  useEffect(() => {
    const vencida = () => marcarSesion(true);
    const renovada = () => marcarSesion(false);
    window.addEventListener("observatorio:sesion-vencida", vencida);
    window.addEventListener("observatorio:sesion-activa", renovada);
    return () => {
      window.removeEventListener("observatorio:sesion-vencida", vencida);
      window.removeEventListener("observatorio:sesion-activa", renovada);
    };
  }, []);
  const [escenarioUrl] = useParametroUrl("escenario", null);

  useEffect(() => {
    if (!USA_MOCK) {
      // La portada ya tiene su propia instantánea. Evita otra descarga nacional
      // de eventos, amenazas y documentos hasta abrir la primera ficha.
      if (independiente) {
        desdePortada.current = true;
        return;
      }
      if (!desdePortada.current && !repositorio.instantanea().cargando) return;
      desdePortada.current = false;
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
  }, [escenarioUrl, independiente]);

  if (sesionVencida) return <div role="alert" className="vt-aviso">
    La sesión venció. <a className="op-link" target="_blank" rel="noopener" href="/login">Ingresá en otra pestaña</a>
    {" "}y volvé acá para continuar con los cambios.
  </div>;
  if (independiente || !errorCarga || USA_MOCK) return null;
  return <div role="alert" className="vt-aviso">
    {errorCarga} <button type="button" className="op-link" onClick={() => void repositorio.cargarEscenario("base")}>Reintentar</button>
  </div>;
}
