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
import {
  colorSeveridad,
  esFrontera,
  etiqueta,
  formatearFechaHora,
  formatearHace,
  glosaNaturaleza,
} from "@/lib/formato";

type PropsEvento = {
  id: number;
  tipo: string;
  severidad: string | null;
  ruta: string | null;
  localidad: string | null;
  provincia: string | null;
  resumen: string | null;
  naturaleza_ventana: string;
  ocurrido_desde: string | null;
  ocurrido_hasta: string | null;
  publicado_en: string | null;
  vigencia_desde: string | null;
  vigencia_hasta: string | null;
  primera_vez_visto: string;
  ultima_actualizacion: string;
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
type Coleccion<P> = {
  type: "FeatureCollection";
  features: Rasgo<P>[];
  /** Metadatos que agrega la API: cuántos hay en total y si se recortó. */
  total?: number;
  limite?: number;
  truncado?: boolean;
};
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

/**
 * Lo observado se dibuja lleno; lo anunciado o pronosticado, translúcido:
 * en el mapa tiene que verse de un vistazo qué está pasando y qué todavía no.
 */
const OPACIDAD_POR_NATURALEZA = [
  "match",
  ["get", "naturaleza_ventana"],
  "observada",
  0.95,
  "anunciada",
  0.5,
  "pronosticada",
  0.4,
  0.75,
];

type Caja = [number, number, number, number];

/** Extiende `caja` con todas las coordenadas de una geometría GeoJSON. */
function extender(caja: Caja, coords: unknown): void {
  if (!Array.isArray(coords)) return;
  if (typeof coords[0] === "number" && typeof coords[1] === "number") {
    const [lng, lat] = coords as [number, number];
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    if (Math.abs(lng) > 180 || Math.abs(lat) > 90) return;
    caja[0] = Math.min(caja[0], lng);
    caja[1] = Math.min(caja[1], lat);
    caja[2] = Math.max(caja[2], lng);
    caja[3] = Math.max(caja[3], lat);
    return;
  }
  for (const parte of coords) extender(caja, parte);
}

/**
 * Caja que contiene todos los rasgos, o `null` si no hay ninguno con
 * coordenadas usables. Reemplaza al centro/zoom fijos sobre los tres
 * corredores del Litoral: a escala nacional, un corte en Salta quedaba fuera
 * de pantalla.
 */
function cajaDe(...colecciones: Coleccion<unknown>[]): Caja | null {
  const caja: Caja = [Infinity, Infinity, -Infinity, -Infinity];
  for (const c of colecciones) {
    for (const f of c.features) {
      if (f.geometry) extender(caja, f.geometry.coordinates);
    }
  }
  return Number.isFinite(caja[0]) && caja[2] > -Infinity ? caja : null;
}

function escapar(texto: string) {
  return texto.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

export function MapaCliente() {
  const contenedor = useRef<HTMLDivElement | null>(null);
  const mapa = useRef<MapLibreMap | null>(null);
  const [listo, setListo] = useState(false);
  const encuadrado = useRef(false);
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
      const inicioTexto =
        p.ocurrido_desde ?? p.vigencia_desde ?? p.primera_vez_visto;
      const inicio = inicioTexto ? new Date(inicioTexto).getTime() : -Infinity;
      const finTexto = p.ocurrido_hasta ?? p.vigencia_hasta;
      const fin = finTexto ? new Date(finTexto).getTime() : Infinity;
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
          "line-opacity": OPACIDAD_POR_NATURALEZA,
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
          "circle-opacity": OPACIDAD_POR_NATURALEZA,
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
      const desde = p.ocurrido_desde ?? p.vigencia_desde;
      const hasta = p.ocurrido_hasta ?? p.vigencia_hasta;
      const ventana = `${
        desde ? formatearFechaHora(desde) : "sin inicio"
      } → ${hasta ? formatearFechaHora(hasta) : "sin fin"}`;
      // Los pasos fronterizos no tienen ruta: se ubican por el nombre del paso.
      const donde = esFrontera(p.tipo)
        ? `Paso ${p.localidad ?? "sin nombre"}`
        : (p.ruta ?? p.localidad ?? "sin ruta");
      const naturaleza = p.naturaleza_ventana ?? "desconocida";
      const colorNat =
        naturaleza === "observada"
          ? "#9f1239"
          : naturaleza === "desconocida"
            ? "#737373"
            : "#3730a3";
      new Popup({ closeButton: true, maxWidth: "320px" })
        .setLngLat(e.lngLat)
        .setHTML(
          `<div style="font-size:12px;line-height:1.35">
             <div style="font-weight:600">${escapar(etiqueta(p.tipo))}</div>
             <div style="color:#525252">${escapar(donde)} · ${escapar(
               etiqueta(p.severidad),
             )}</div>
             <div style="margin-top:4px;color:${colorNat};font-weight:500">${escapar(
               etiqueta(naturaleza),
             )} — ${escapar(glosaNaturaleza(naturaleza))}</div>
             <div style="margin-top:4px">${escapar(p.resumen ?? "Sin resumen")}</div>
             <div style="margin-top:4px;color:#525252">${escapar(ventana)}</div>
             <div style="margin-top:4px;color:#737373">Dato ${escapar(
               formatearHace(p.ultima_actualizacion ?? p.primera_vez_visto),
             )}${
               p.publicado_en
                 ? ` · publicado ${escapar(formatearFechaHora(p.publicado_en))}`
                 : ""
             }</div>
             <div style="margin-top:2px;color:#737373">Evento #${p.id} · ${escapar(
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
      // Encuadre provisional (Argentina continental) hasta que llegan los
      // datos: el encuadre real lo hace el `fitBounds` de más abajo.
      bounds: [
        [-73.6, -55.2],
        [-53.6, -21.8],
      ],
      fitBoundsOptions: { padding: 24 },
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

  // Encuadre inicial sobre los datos realmente cargados. Se hace una sola vez
  // (`encuadrado`) para no pelear con el usuario cuando mueve el mapa o
  // cambia el instante del deslizador.
  useEffect(() => {
    const m = mapa.current;
    if (!m || !listo || encuadrado.current) return;
    if (eventos.features.length === 0 && corredores.features.length === 0) return;
    const caja = cajaDe(eventos, corredores);
    encuadrado.current = true;
    if (!caja) return;
    const [oeste, sur, este, norte] = caja;
    m.fitBounds(
      [
        [oeste, sur],
        [este, norte],
      ],
      { padding: 40, maxZoom: 11, duration: 0 },
    );
  }, [eventos, corredores, listo]);

  const reencuadrar = useCallback(() => {
    const m = mapa.current;
    if (!m) return;
    const caja = cajaDe(visibles.features.length > 0 ? visibles : eventos);
    if (!caja) return;
    m.fitBounds(
      [
        [caja[0], caja[1]],
        [caja[2], caja[3]],
      ],
      { padding: 40, maxZoom: 11 },
    );
  }, [visibles, eventos]);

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
          <span
            className="flex items-center gap-1 text-neutral-600"
            title="Lo observado se dibuja lleno; lo anunciado o pronosticado, translúcido"
          >
            <span
              className="inline-block size-2.5 rounded-full"
              style={{ backgroundColor: "#525252", opacity: 0.4 }}
            />
            Anuncio / pronóstico
          </span>
        </div>
        <div className="flex items-center gap-2 text-xs text-neutral-500">
          <span>
            {visibles.features.length} de {eventos.features.length} evento(s) con
            geometría
            {eventos.truncado
              ? ` · recortado al tope de ${eventos.limite} sobre ${eventos.total} (se priorizan los más graves)`
              : ""}
          </span>
          <button
            type="button"
            onClick={reencuadrar}
            className="text-blue-700 underline"
          >
            Encuadrar
          </button>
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
