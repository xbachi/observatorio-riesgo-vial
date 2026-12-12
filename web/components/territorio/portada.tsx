"use client";

import { useRef, useState } from "react";
import { CircleAlert, RotateCcw } from "lucide-react";
import { Bandeja } from "./bandeja";
import { Controles, Encabezado } from "./controles";
import { InspectorCapas, type Panel } from "./capas";
import { MapaTerritorial, type ControlMapa } from "./mapa";
import { posicionDato } from "./proyeccion";
import { useCapas, useSituacion, type Inicio } from "./use-situacion";

export function PortadaTerritorial(inicio: Inicio) {
  const q = useSituacion(inicio);
  const lecturas = useCapas(q);
  const mapa = useRef<ControlMapa>(null);
  const [ampliado, ampliar] = useState(false);
  const [enfasis, resaltar] = useState<string>();
  const [panel, ver] = useState<Panel>(null);
  const [dia, cambiarDia] = useState(0);
  const f = q.filtros;
  const cargaFallida = !!q.problema || (q.error && !q.datos);

  function abrir(id: string) {
    ver(null);
    ampliar(false);
    resaltar(undefined);
    q.seleccionar(id);
  }

  function mostrar(panel: Panel, centrar = false) {
    ampliar(false);
    ver(panel);
    if (!centrar || !panel?.capa || !panel.id) return;
    const r = lecturas[panel.capa];
    if (r?.estado !== "lista") return;
    const d = r.capa.datos.find((f) => f.id === panel.id);
    const pos = d && posicionDato(d);
    if (pos) mapa.current?.localizar(...pos, true);
  }
  const manejo = { consulta: q, panel, lecturas, mostrar, dia };

  return (
    <div className="vt" data-ampliado={ampliado && !cargaFallida}>
      <Encabezado q={q}/>
      <Controles q={q}/>
      {cargaFallida ? (
        <div className="vt-fallo" role="alert">
          <CircleAlert size={27}/>
          <h2>{q.problema || "No se pudo consultar la situación vial"}</h2>
          <p>{q.problema ? "Revisá los filtros del enlace." :
            "No se conocen los casos de esta consulta. Verificá la conexión o volvé a intentar."}</p>
          <button className="vt-boton" onClick={q.problema ? q.limpiar : q.actualizar}>
            <RotateCcw size={16}/> {q.problema ? "Restablecer vista nacional" : "Reintentar"}
          </button>
        </div>
      ) : (
        <div className="vt-trabajo" aria-busy={q.cargando}>
          <MapaTerritorial key={JSON.stringify([f.provincia, f.zona, f.area])} {...manejo}
            control={mapa} ampliado={ampliado} ampliarMapa={() => ampliar((v) => !v)}
            enfasis={enfasis} resaltar={resaltar} abrir={abrir}/>
          <div className="vt-columna">
            {q.datos ? (panel ?
              <InspectorCapas {...manejo} cambiarDia={cambiarDia}/> :
              <Bandeja consulta={q} abrir={abrir} enfasis={enfasis} resaltar={resaltar}
                localizar={(c) => { if (c.lon != null && c.lat != null) mapa.current?.localizar(c.lon, c.lat, true); }}/>
            ) : (
              <div className="vt-cargando" role="status">
                <h2>Consultando casos…</h2>
                {[1, 2, 3, 4].map((x) => <div key={x}/>)}
              </div>
            )}
          </div>
        </div>
      )}
      <span className="sr-only" aria-live="polite">
        {q.datos ? `${q.datos.total} casos, ${q.datos.sin_ubicacion} sin ubicación. ${q.datos.oficiales} cierres oficiales.` : ""}
      </span>
    </div>
  );
}
