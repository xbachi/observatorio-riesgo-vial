"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  GeoJSONSource,
  MapLibreMap,
  NavigationControl,
  Popup,
  type AddLayerObject,
  type MapGeoJSONFeature,
  type MapMouseEvent,
  type MapOptions,
} from "maplibre-gl";
import "maplibre-gl/dist/maplibre-gl.css";
import { colorSeveridad, etiqueta, formatearFechaHora } from "@/lib/formato";

type PropsEvento = {
  id: number;
  tipo: string;
  severidad: string | null;
  ruta: string | null;
  resumen: string | null;
  vigencia_desde: string | null;
  vigencia_hasta: string | null;
  primera_vez_visto: string;
  estado: string;
  confianza: number;
};

// Tipos GeoJSON mínimos propios (no dependemos de @types/geojson).
type Rasgo<P> = {
  type: "Feature";
  id?: number | string;
  geometry: { type: string; coordinates: unknown } | null;
  properties: P;
};
type Coleccion<P> = { type: "FeatureCollection"; features: Rasgo<P>[] };
type ColeccionEventos = Coleccion<PropsEvento>;
type ColeccionCorredores = Coleccion<Record<string, unknown>>;

/** Lo que acepta `GeoJSONSource.setData`. */
type DatosFuente = Parameters<GeoJSONSource["setData"]>[0];

const VACIA: ColeccionEventos = { type: "FeatureCollection", features: [] };
const VACIA_CORREDORES: ColeccionCorredores = {
  type: "FeatureCollection",
  features: [],
};

const ESTILO_OSM = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: "© OpenStreetMap contributors",
    },
  },
  layers: [{ id: "osm", type: "raster", source: "osm" }],
} as unknown as MapOptions["style"];

const COLOR_POR_SEVERIDAD = [
  "match",
  ["get", "severidad"],
  "baja",
  colorSeveridad("baja"),
  "media",
  colorSeveridad("media"),
  "alta",
  colorSeveridad("alta"),
  "critica",
  colorSeveridad("critica"),
  colorSeveridad(null),
];

function escapar(texto: string) {
  return texto.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function MapaCliente() {
  const contenedor = useRef<HTMLDivElement | null>(null);
  const mapa = useRef<MapLibreMap | null>(null);
  const [listo, setListo] = useState(false);
  const [eventos, setEventos] = useState<ColeccionEventos>(VACIA);
  const [corredores, setCorredores] =
    useState<ColeccionCorredores>(VACIA_CORREDORES);
  const [horas, setHoras] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [ahora, setAhora] = useState<number>(() => Date.now());

  // Instante elegido con el deslizador.
  const instante = useMemo(() => ahora + horas * 3600 * 1000, [ahora, horas]);

  // Eventos cuya ventana [inicio, fin) contiene el instante elegido.
  const visibles = useMemo<ColeccionEventos>(() => {
    const features = eventos.features.filter((f) => {
      const p = f.properties;
      const inicioTexto = p.vigencia_desde ?? p.primera_vez_visto;
      const inicio = inicioTexto ? new Date(inicioTexto).getTime() : -Infinity;
      const fin = p.vigencia_hasta
        ? new Date(p.vigencia_hasta).getTime()
        : Infinity;
      return instante >= inicio && instante < fin;
    });
    return { type: "FeatureCollection", features };
  }, [eventos, instante]);

  useEffect(() => {
    setAhora(Date.now());
    let vigente = true;
    Promise.all([
      fetch("/api/mapa/corredores").then((r) => r.json()),
      fetch("/api/mapa/eventos").then((r) => r.json()),
    ])
      .then(([c, e]) => {
        if (!vigente) return;
        setCorredores(c as ColeccionCorredores);
        setEventos(e as ColeccionEventos);
      })
      .catch(() => {
        if (vigente) setError("No se pudieron cargar los datos del mapa.");
      });
    return () => {
      vigente = false;
    };
  }, []);

  const alCargar = useCallback((m: MapLibreMap) => {
    const vacia = VACIA as unknown as DatosFuente;
    m.addSource("corredores", { type: "geojson", data: vacia });
    m.addSource("eventos", { type: "geojson", data: vacia });

    const capas: AddLayerObject[] = [
      {
        id: "corredores-linea",
        type: "line",
        source: "corredores",
        paint: {
          "line-color": "#64748b",
          "line-width": 2.5,
          "line-opacity": 0.7,
        },
      },
      {
        id: "eventos-linea",
        type: "line",
        source: "eventos",
        filter: [
          "match",
          ["geometry-type"],
          ["LineString", "MultiLineString"],
          true,
          false,
        ],
        paint: {
          "line-color": COLOR_POR_SEVERIDAD,
          "line-width": 6,
          "line-opacity": 0.85,
        },
      },
      {
        id: "eventos-punto",
        type: "circle",
        source: "eventos",
        filter: ["match", ["geometry-type"], ["Point", "MultiPoint"], true, false],
        paint: {
          "circle-radius": 6,
          "circle-color": COLOR_POR_SEVERIDAD,
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 1.5,
        },
      },
    ] as unknown as AddLayerObject[];

    for (const capa of capas) m.addLayer(capa);

    const abrirPopup = (
      e: MapMouseEvent & { features?: MapGeoJSONFeature[] },
    ) => {
      const rasgo = e.features?.[0];
      if (!rasgo) return;
      const p = rasgo.properties as unknown as PropsEvento;
      const vigencia = `${
        p.vigencia_desde ? formatearFechaHora(p.vigencia_desde) : "sin inicio"
      } → ${p.vigencia_hasta ? formatearFechaHora(p.vigencia_hasta) : "sin fin"}`;
      new Popup({ closeButton: true, maxWidth: "320px" })
        .setLngLat(e.lngLat)
        .setHTML(
          `<div style="font-size:12px;line-height:1.35">
             <div style="font-weight:600">${escapar(etiqueta(p.tipo))}</div>
             <div style="color:#525252">${escapar(p.ruta ?? "sin ruta")} · ${escapar(
               etiqueta(p.severidad),
             )}</div>
             <div style="margin-top:4px">${escapar(p.resumen ?? "Sin resumen")}</div>
             <div style="margin-top:4px;color:#525252">${escapar(vigencia)}</div>
             <div style="margin-top:4px;color:#737373">Evento #${p.id} · ${escapar(
               etiqueta(p.estado),
             )}</div>
           </div>`,
        )
        .addTo(m);
    };

    for (const capa of ["eventos-punto", "eventos-linea"]) {
      m.on("click", capa, abrirPopup);
      m.on("mouseenter", capa, () => {
        m.getCanvas().style.cursor = "pointer";
      });
      m.on("mouseleave", capa, () => {
        m.getCanvas().style.cursor = "";
      });
    }
  }, []);

  useEffect(() => {
    if (!contenedor.current || mapa.current) return;
    const m = new MapLibreMap({
      container: contenedor.current,
      style: ESTILO_OSM,
      center: [-61.5, -34.5],
      zoom: 6,
    });
    m.addControl(new NavigationControl({ showCompass: false }), "top-right");
    m.on("load", () => {
      alCargar(m);
      setListo(true);
    });
    mapa.current = m;
    return () => {
      m.remove();
      mapa.current = null;
    };
  }, [alCargar]);

  useEffect(() => {
    const m = mapa.current;
    if (!m || !listo) return;
    const fuente = m.getSource("corredores") as GeoJSONSource | undefined;
    fuente?.setData(corredores as unknown as DatosFuente);
  }, [corredores, listo]);

  useEffect(() => {
    const m = mapa.current;
    if (!m || !listo) return;
    const fuente = m.getSource("eventos") as GeoJSONSource | undefined;
    fuente?.setData(visibles as unknown as DatosFuente);
  }, [visibles, listo]);

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-4 rounded-md border border-neutral-200 bg-white p-3">
        <div className="flex min-w-[22rem] flex-1 items-center gap-3">
          <span className="text-xs whitespace-nowrap text-neutral-600">−24 h</span>
          <input
            type="range"
            min={-24}
            max={72}
            step={1}
            value={horas}
            onChange={(e) => setHoras(Number(e.target.value))}
            className="h-1.5 w-full accent-neutral-900"
            aria-label="Instante a visualizar"
          />
          <span className="text-xs whitespace-nowrap text-neutral-600">+72 h</span>
        </div>
        <div className="text-xs">
          <span className="text-neutral-500">Instante: </span>
          <span className="font-medium tabular-nums">
            {formatearFechaHora(new Date(instante))}
          </span>
          <span className="ml-2 text-neutral-500">
            ({horas >= 0 ? `+${horas}` : horas} h)
          </span>
          <button
            type="button"
            onClick={() => setHoras(0)}
            className="ml-3 text-blue-700 underline"
          >
            Ahora
          </button>
        </div>
        <div className="flex items-center gap-3 text-xs">
          {(["baja", "media", "alta", "critica"] as const).map((s) => (
            <span key={s} className="flex items-center gap-1">
              <span
                className="inline-block size-2.5 rounded-full"
                style={{ backgroundColor: colorSeveridad(s) }}
              />
              {etiqueta(s)}
            </span>
          ))}
          <span className="flex items-center gap-1">
            <span
              className="inline-block h-0.5 w-4"
              style={{ backgroundColor: "#64748b" }}
            />
            Trazas
          </span>
        </div>
        <div className="text-xs text-neutral-500">
          {visibles.features.length} de {eventos.features.length} evento(s) con
          geometría
        </div>
      </div>

      {error ? (
        <p className="rounded-md border border-red-300 bg-red-50 p-3 text-xs text-red-800">
          {error}
        </p>
      ) : null}

      {!error && eventos.features.length === 0 ? (
        <p className="rounded-md border border-dashed border-neutral-300 bg-white p-3 text-xs text-neutral-500">
          Sin datos todavía: no hay eventos con geometría para mostrar. Las trazas
          de los corredores sí se dibujan si están cargadas.
        </p>
      ) : null}

      <div
        ref={contenedor}
        className="h-[70vh] w-full overflow-hidden rounded-md border border-neutral-200"
      />
    </div>
  );
}
