"use client";

import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import type { DetalleEvento } from "@/data";
import { escribirParametros } from "@/lib/nucleo/url";
import { consultarTablero } from "@/lib/nucleo/consulta-tablero";

type Pagina = Pick<DetalleEvento, "amenazas" | "calculos">;

export function useCalculos(id: number, parte: DetalleEvento | null | undefined) {
  const params = useSearchParams();
  const pagina = params.get("pagCalculos") ?? "1";
  const ruta = params.get("rutaCalculos") ?? "";
  const ventana = params.get("horasCalculos") ?? "";
  const vigentes = params.get("vigentes") === "1";
  const version = params.get("corteCalculos");
  const inicial = parte?.calculos;
  const filtrado = !!(ruta || ventana || vigentes);
  const consulta = new URLSearchParams({ pagina });
  if (ruta) consulta.set("ruta", ruta);
  if (ventana) consulta.set("ventana", ventana);
  if (vigentes) consulta.set("vigentes", "1");
  const url = inicial && (filtrado || pagina !== "1") ? `/api/nucleo/eventos/${id}/calculos?${consulta}` : "";
  const [intento, reintentar] = useState(0);
  const clave = `${url}/${inicial?.version}/${intento}`;
  const [respuesta, guardar] = useState<{ clave: string; datos?: Pagina; error?: string }>();

  useEffect(() => {
    if (!url) return;
    let activa = true;
    const cancelar = new AbortController();
    const reloj = window.setTimeout(() => cancelar.abort(), 30000);
    async function leer() {
      try {
        const r = await consultarTablero(url, { signal: cancelar.signal, cache: "no-store" });
        if (!r.ok) {
          if (activa) guardar({ clave, error: r.status === 400 ? "Revisá los filtros de cálculos." :
            "No se pudieron cargar los cálculos. Volvé a intentar." });
          return;
        }
        const datos = await r.json() as Pagina;
        if (activa) guardar({ clave, datos });
      } catch {
        if (activa) guardar({ clave, error: "Se interrumpió la consulta de cálculos." });
      } finally {
        clearTimeout(reloj);
      }
    }
    void leer();
    return () => { activa = false; clearTimeout(reloj); cancelar.abort(); };
  }, [url, clave]);

  const actual = respuesta?.clave === clave ? respuesta : undefined;
  const datos = url ? actual?.datos : parte;
  const cambio = !!(datos?.calculos && version && version !== datos.calculos.version);
  function filtrar(cambios: Record<string, string | null>) {
    escribirParametros({ pagCalculos: null, corteCalculos: null, ...cambios });
  }

  return {
    id, ruta, ventana, vigentes, filtrado, filtrar, inicial, params,
    calculos: datos?.calculos,
    amenazas: cambio ? [] : datos?.amenazas ?? [],
    cambio, cargando: !!url && !actual, error: url && actual?.error,
    reintentar: () => reintentar((i) => i + 1),
    ir: (n: number) => filtrar(n === 1 ? {} : {
      pagCalculos: String(n), corteCalculos: datos?.calculos?.version ?? null,
    }),
  };
}
