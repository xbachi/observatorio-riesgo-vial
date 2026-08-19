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
  colorEstadoAmenaza,
  colorSeveridad,
  esFrontera,
  etiqueta,
  etiquetaEstadoAmenaza,
  formatearFecha,
  formatearFechaHora,
  formatearHace,
  formatearProbabilidadAmenaza,
  glosaEstadoAmenaza,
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
type PropsAmenaza = {
  id: number;
  tramo_id: number;
  ruta: string | null;
  km_desde: number;
  km_hasta: number;
  provincia: string | null;
  ventana_horas: number;
  desde: string;
  hasta: string;
  calculado_en: string;
  probabilidad: number;
  riesgo: number | null;
  estado: string;
  forzada_por_cierre: boolean;
  cobertura_degradada: boolean;
};

type PropsServicio = {
  id: number;
  categoria: string;
  nombre: string;
  telefono: string | null;
  localidad: string | null;
  provincia: string | null;
  provincia_origen: string;
  direccion: string | null;
  camas: number | null;
  autobombas: number | null;
  ambulancias: number | null;
  atencion_24h: boolean | null;
  actualizado_en: string | null;
};

type ColeccionEventos = Coleccion<PropsEvento>;
type ColeccionAmenazas = Coleccion<PropsAmenaza>;
type ColeccionCorredores = Coleccion<Record<string, unknown>>;
type ColeccionServicios = Coleccion<PropsServicio>;

/** Lo que acepta `GeoJSONSource.setData`. */
type DatosFuente = Parameters<GeoJSONSource["setData"]>[0];

const VACIA: ColeccionEventos = { type: "FeatureCollection", features: [] };
const VACIA_AMENAZAS: ColeccionAmenazas = {
  type: "FeatureCollection",
  features: [],
};
const VACIA_CORREDORES: ColeccionCorredores = {
  type: "FeatureCollection",
  features: [],
};
const VACIA_SERVICIOS: ColeccionServicios = {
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

/**
 * Un evento CERRADO (`estado = 'vencido'`) no se dibuja como si estuviera
 * pasando, y por eso hay capas aparte para él.
 *
 * La API manda los vencidos de las últimas 24 h a propósito: el deslizador
 * mira hasta 24 h atrás y un corte que terminó hace 3 h es parte de lo que
 * pasaba a −6 h. Pero hasta el 2026-08-19 se pintaban con el color de su
 * severidad y sin fin: 147 vencidos sin `ocurrido_hasta` ni `vigencia_hasta`
 * tenían `fin = Infinity` y se veían en "ahora" y en +72 h igual que los 275
 * activos, indistinguibles salvo abriendo el popup. El mapa decía "pasa" donde
 * el feed decía "pasó".
 *
 * Dos cosas lo arreglan, y las dos hacen falta: (1) el FIN de un vencido es su
 * último reporte (`ultima_actualizacion`) o el fin declarado, lo que llegue
 * antes —`marcar_vencidos` no toca `ultima_actualizacion`, así que es la mejor
 * marca que tenemos de "hasta cuándo lo sostuvo alguien"—, con lo que en
 * "ahora" no aparece ninguno; y (2) cuando el deslizador sí lo alcanza, se
 * dibuja GRIS y punteado, no con su severidad. Igual que con las amenazas
 * forzadas, el punteado va en una capa propia porque `line-dasharray` no es
 * data-driven.
 */
const COLOR_CERRADO = "#a3a3a3";
const ES_CERRADO = ["==", ["get", "estado"], "vencido"];
const NO_CERRADO = ["!=", ["get", "estado"], "vencido"];
const ES_LINEA = [
  "match",
  ["geometry-type"],
  ["LineString", "MultiLineString"],
  true,
  false,
];
const ES_PUNTO = ["match", ["geometry-type"], ["Point", "MultiPoint"], true, false];

const COLOR_POR_ESTADO_AMENAZA = [
  "match",
  ["get", "estado"],
  "CRITICAL",
  colorEstadoAmenaza("CRITICAL"),
  "WARNING",
  colorEstadoAmenaza("WARNING"),
  "WATCH",
  colorEstadoAmenaza("WATCH"),
  colorEstadoAmenaza(null),
];

/**
 * Un cierre confirmado por autoridad vial se dibuja PUNTEADO, y por eso hay
 * DOS capas de amenaza en vez de una con `line-dasharray` por dato.
 *
 * El punteado no es decoración: 303 de los 308 CRITICAL vigentes son
 * `forzada_por_cierre`, o sea un hecho que salta el modelo. Con un solo trazo,
 * el mapa mostraría 308 predicciones acertadas del motor donde hay 5. Es la
 * misma disciplina que la opacidad por `naturaleza_ventana` en los eventos: lo
 * que el sistema AFIRMA y lo que el sistema ESTIMA no pueden verse igual.
 *
 * Son DOS capas con `line-dasharray` constante en vez de UNA con un
 * `["case", ["get", "forzada_por_cierre"], …]`. La especificación declara
 * `line-dasharray` como **no** data-driven (a diferencia de `line-color`, que
 * sí lo es). Medido en esta versión de MapLibre: el `addLayer` con esa
 * expresión NO tira — pero "el validador lo acepta" no es lo mismo que "lo
 * dibuja por rasgo", y no hay forma de comprobar lo segundo sin mirar píxeles.
 * Con dos capas y un valor constante en cada una, el punteado depende de algo
 * que la especificación garantiza.
 */
const FILTRO_FORZADA = ["==", ["get", "forzada_por_cierre"], true];
const FILTRO_NO_FORZADA = ["!=", ["get", "forzada_por_cierre"], true];

/**
 * Servicios de emergencia (CIPET): CONTEXTO OPERATIVO, no inferencia.
 *
 * No salen de `events` ni de `amenazas`: no dicen nada sobre la probabilidad de
 * que un tramo se corte, sólo qué hay cerca si se corta. Por eso van en una
 * paleta propia (verde/azul/rojo institucional), abajo de todo y **apagados por
 * defecto**: son 4.893 puntos y prendidos de arranque taparían los eventos, que
 * es lo que el mapa viene a mostrar.
 */
const CATEGORIAS_SERVICIO = [
  { clave: "hospital", etiqueta: "Hospitales", color: "#0f766e" },
  { clave: "comisaria", etiqueta: "Comisarías", color: "#1d4ed8" },
  { clave: "bomberos", etiqueta: "Bomberos", color: "#b91c1c" },
] as const;

type CategoriaServicio = (typeof CATEGORIAS_SERVICIO)[number]["clave"];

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
  const [amenazas, setAmenazas] = useState<ColeccionAmenazas>(VACIA_AMENAZAS);
  const [verAmenazas, setVerAmenazas] = useState(true);
  // Cerrados en las últimas 24 h: se pueden apagar, y aun prendidos sólo se
  // ven cuando el deslizador vuelve a un instante en que todavía pasaban.
  const [verCerrados, setVerCerrados] = useState(true);
  const [corredores, setCorredores] =
    useState<ColeccionCorredores>(VACIA_CORREDORES);
  // Una colección POR CATEGORÍA, y no una sola: las tres juntas son 2,4 MB de
  // JSON (el peso está en los nombres, direcciones y teléfonos, no en las
  // coordenadas), así que se baja sólo la que el usuario prende y sólo la
  // primera vez que la prende.
  const [servicios, setServicios] = useState<
    Record<CategoriaServicio, ColeccionServicios>
  >({
    hospital: VACIA_SERVICIOS,
    comisaria: VACIA_SERVICIOS,
    bomberos: VACIA_SERVICIOS,
  });
  // Apagadas de arranque: ver la nota de CATEGORIAS_SERVICIO.
  const [verServicios, setVerServicios] = useState<
    Record<CategoriaServicio, boolean>
  >({ hospital: false, comisaria: false, bomberos: false });
  const pedidos = useRef(new Set<CategoriaServicio>());
  const montado = useRef(true);
  const [horas, setHoras] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [ahora, setAhora] = useState<number>(() => Date.now());

  // Instante elegido con el deslizador.
  const instante = useMemo(() => ahora + horas * 3600 * 1000, [ahora, horas]);

  const cerradosCargados = useMemo(
    () => eventos.features.filter((f) => f.properties.estado === "vencido").length,
    [eventos],
  );

  // Eventos cuya ventana [inicio, fin) contiene el instante elegido.
  const visibles = useMemo<ColeccionEventos>(() => {
    const features = eventos.features.filter((f) => {
      const p = f.properties;
      const cerrado = p.estado === "vencido";
      if (cerrado && !verCerrados) return false;
      const inicioTexto =
        p.ocurrido_desde ?? p.vigencia_desde ?? p.primera_vez_visto;
      const inicio = inicioTexto ? new Date(inicioTexto).getTime() : -Infinity;
      const finTexto = p.ocurrido_hasta ?? p.vigencia_hasta;
      const finDeclarado = finTexto ? new Date(finTexto).getTime() : Infinity;
      // Un vencido terminó cuando lo dijo la fuente o cuando dejó de
      // sostenerlo, lo que pase primero. Sin esto, 147 cerrados sin fin
      // declarado eran eternos (ver la nota de `COLOR_CERRADO`).
      const fin =
        cerrado && p.ultima_actualizacion
          ? Math.min(finDeclarado, new Date(p.ultima_actualizacion).getTime())
          : finDeclarado;
      return instante >= inicio && instante < fin;
    });
    return { type: "FeatureCollection", features };
  }, [eventos, instante, verCerrados]);

  const cerradosVisibles = useMemo(
    () => visibles.features.filter((f) => f.properties.estado === "vencido").length,
    [visibles],
  );

  /**
   * Amenazas vigentes en el instante elegido, UNA POR TRAMO.
   *
   * Un tramo tiene hasta cinco ventanas (6/12/24/72/168 h) con probabilidades
   * distintas, y las cinco cubren el instante "ahora". Dibujar las cinco apila
   * la misma traza cinco veces y el color que queda arriba es el de la última
   * que entró, o sea ninguna afirmación en particular.
   *
   * Se elige **la ventana más corta que cubre el instante**: es la afirmación
   * más específica que el motor hace sobre ese tramo en ese momento. Las 168 h
   * también lo cubren, pero "algo puede pasar en la próxima semana" no es lo
   * que hay que pintar cuando existe una lectura a 6 h.
   */
  const amenazasVisibles = useMemo<ColeccionAmenazas>(() => {
    if (!verAmenazas) return VACIA_AMENAZAS;
    const mejorPorTramo = new Map<number, Rasgo<PropsAmenaza>>();
    for (const f of amenazas.features) {
      const p = f.properties;
      const desde = p.desde ? new Date(p.desde).getTime() : -Infinity;
      const hasta = p.hasta ? new Date(p.hasta).getTime() : Infinity;
      if (instante < desde || instante >= hasta) continue;
      const previa = mejorPorTramo.get(p.tramo_id);
      if (!previa || p.ventana_horas < previa.properties.ventana_horas) {
        mejorPorTramo.set(p.tramo_id, f);
      }
    }
    return {
      type: "FeatureCollection",
      features: [...mejorPorTramo.values()],
      total: amenazas.total,
      limite: amenazas.limite,
      truncado: amenazas.truncado,
    };
  }, [amenazas, instante, verAmenazas]);

  /**
   * Los servicios NO se filtran por el deslizador temporal: no son un hecho con
   * ventana, son un catálogo. Un hospital no deja de existir a −6 h. Lo único
   * que decide qué se dibuja es qué categorías están prendidas.
   */
  const serviciosVisibles = useMemo<ColeccionServicios>(() => {
    const prendidas = CATEGORIAS_SERVICIO.filter((c) => verServicios[c.clave]);
    const features = prendidas.flatMap((c) => servicios[c.clave].features);
    const total = prendidas.reduce(
      (n, c) => n + (servicios[c.clave].total ?? 0),
      0,
    );
    return {
      type: "FeatureCollection",
      features,
      total,
      limite: undefined,
      truncado: prendidas.some((c) => servicios[c.clave].truncado),
    };
  }, [servicios, verServicios]);

  const algunServicio = CATEGORIAS_SERVICIO.some((c) => verServicios[c.clave]);

  /**
   * Cada categoría se baja RECIÉN cuando se prende, y una sola vez.
   * Traerlas en la carga inicial sumaría 2,4 MB a todas las visitas para tres
   * capas que arrancan apagadas.
   */
  useEffect(() => {
    for (const c of CATEGORIAS_SERVICIO) {
      if (!verServicios[c.clave] || pedidos.current.has(c.clave)) continue;
      pedidos.current.add(c.clave);
      fetch(`/api/mapa/servicios?categoria=${c.clave}`)
        .then((r) => r.json())
        .then((s) => {
          if (montado.current) {
            setServicios((prev) => ({
              ...prev,
              [c.clave]: s as ColeccionServicios,
            }));
          }
        })
        .catch(() => {
          pedidos.current.delete(c.clave);
          if (montado.current) {
            setError(`No se pudieron cargar los servicios: ${c.etiqueta}.`);
          }
        });
    }
    // Sin cleanup a propósito, y NO es un olvido. Este efecto depende de
    // `verServicios`, así que prender una segunda categoría lo re-ejecuta: un
    // `let vigente` de closure quedaría en `false` por el cleanup de la vuelta
    // anterior y descartaría la respuesta de la categoría que todavía estaba
    // viajando. Medido: con las tres prendidas seguidas sólo entraba la última
    // (1.203 puntos en vez de 4.893). El guard tiene que ser del COMPONENTE
    // (`montado`), no del efecto.
  }, [verServicios]);

  useEffect(() => {
    montado.current = true;
    return () => {
      montado.current = false;
    };
  }, []);

  useEffect(() => {
    setAhora(Date.now());
    let vigente = true;
    Promise.all([
      fetch("/api/mapa/corredores").then((r) => r.json()),
      fetch("/api/mapa/eventos").then((r) => r.json()),
      fetch("/api/mapa/amenazas").then((r) => r.json()),
    ])
      .then(([c, e, a]) => {
        if (!vigente) return;
        setCorredores(c as ColeccionCorredores);
        setEventos(e as ColeccionEventos);
        setAmenazas(a as ColeccionAmenazas);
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
    m.addSource("amenazas", { type: "geojson", data: vacia });
    m.addSource("eventos", { type: "geojson", data: vacia });
    m.addSource("servicios", { type: "geojson", data: vacia });

    // El orden importa: corredores (geografía) abajo, amenazas (inferencia) en
    // el medio y eventos (hechos reportados) arriba. Un hecho nunca queda
    // tapado por una estimación.
    const capas: AddLayerObject[] = [
      // Abajo de todo: es contexto, nunca puede tapar un hecho ni una amenaza.
      {
        id: "servicios-punto",
        type: "circle",
        source: "servicios",
        paint: {
          "circle-radius": 4,
          "circle-color": [
            "match",
            ["get", "categoria"],
            ...CATEGORIAS_SERVICIO.flatMap((c) => [c.clave, c.color]),
            "#525252",
          ],
          "circle-opacity": 0.85,
          "circle-stroke-color": "#ffffff",
          "circle-stroke-width": 1,
        },
      },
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
        id: "amenazas-linea",
        type: "line",
        source: "amenazas",
        filter: FILTRO_NO_FORZADA,
        layout: { "line-cap": "round" },
        paint: {
          "line-color": COLOR_POR_ESTADO_AMENAZA,
          "line-width": 9,
          "line-opacity": 0.55,
        },
      },
      {
        id: "amenazas-linea-forzada",
        type: "line",
        source: "amenazas",
        filter: FILTRO_FORZADA,
        paint: {
          "line-color": COLOR_POR_ESTADO_AMENAZA,
          "line-width": 9,
          "line-opacity": 0.6,
          "line-dasharray": [1, 1.2],
        },
      },
      // Cerrados primero (abajo): un hecho vigente nunca queda tapado por uno
      // que ya terminó.
      {
        id: "eventos-linea-cerrado",
        type: "line",
        source: "eventos",
        filter: ["all", ES_LINEA, ES_CERRADO],
        paint: {
          "line-color": COLOR_CERRADO,
          "line-width": 4,
          "line-opacity": 0.8,
          "line-dasharray": [1.5, 1.5],
        },
      },
      {
        id: "eventos-punto-cerrado",
        type: "circle",
        source: "eventos",
        filter: ["all", ES_PUNTO, ES_CERRADO],
        paint: {
          "circle-radius": 5,
          "circle-color": "#ffffff",
          "circle-opacity": 0.9,
          "circle-stroke-color": COLOR_CERRADO,
          "circle-stroke-width": 2,
        },
      },
      {
        id: "eventos-linea",
        type: "line",
        source: "eventos",
        filter: ["all", ES_LINEA, NO_CERRADO],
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
        filter: ["all", ES_PUNTO, NO_CERRADO],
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
             )}${
               p.estado === "vencido"
                 ? ` — cerrado; último reporte ${escapar(
                     formatearFechaHora(p.ultima_actualizacion),
                   )}`
                 : ""
             }</div>
           </div>`,
        )
        .addTo(m);
    };

    const abrirPopupAmenaza = (
      e: MapMouseEvent & { features?: MapGeoJSONFeature[] },
    ) => {
      const rasgo = e.features?.[0];
      if (!rasgo) return;
      const p = rasgo.properties as unknown as PropsAmenaza;
      // MapLibre serializa los booleanos de las propiedades a string.
      const forzada = String(p.forzada_por_cierre) === "true";
      const degradada = String(p.cobertura_degradada) === "true";
      const donde = p.ruta
        ? `${p.ruta} km ${Math.round(p.km_desde)}–${Math.round(p.km_hasta)}`
        : `Tramo #${p.tramo_id}`;
      const color = colorEstadoAmenaza(p.estado);
      // La probabilidad de un cierre forzado es 1,000 por construcción, no una
      // estimación: mostrarla como "≈ 100 %" haría pasar un hecho por un acierto
      // del modelo.
      const linaProbabilidad = forzada
        ? `<div style="margin-top:4px;font-weight:600;color:#b91c1c">Cierre confirmado por autoridad vial</div>`
        : `<div style="margin-top:4px">Probabilidad ${escapar(
            formatearProbabilidadAmenaza(Number(p.probabilidad)),
          )} en las próximas ${p.ventana_horas} h</div>`;
      new Popup({ closeButton: true, maxWidth: "340px" })
        .setLngLat(e.lngLat)
        .setHTML(
          `<div style="font-size:12px;line-height:1.35">
             <div style="font-weight:600;color:${color}">Amenaza · ${escapar(
               etiquetaEstadoAmenaza(p.estado),
             )}</div>
             <div style="color:#525252">${escapar(donde)}${
               p.provincia ? ` · ${escapar(p.provincia)}` : ""
             }</div>
             ${linaProbabilidad}
             <div style="margin-top:4px;color:#525252">${escapar(
               glosaEstadoAmenaza(p.estado, forzada),
             )}</div>
             <div style="margin-top:4px;color:#737373">Ventana ${escapar(
               formatearFechaHora(p.desde),
             )} → ${escapar(formatearFechaHora(p.hasta))}</div>
             <div style="margin-top:2px;color:#737373">Calculada ${escapar(
               formatearHace(p.calculado_en),
             )}</div>
             ${
               degradada
                 ? `<div style="margin-top:4px;color:#b45309;font-weight:500">Cobertura degradada: se calculó con alguna fuente caída.</div>`
                 : ""
             }
             <div style="margin-top:4px"><a href="/amenazas/${p.id}" style="color:#1d4ed8;text-decoration:underline">Ver de qué está hecha</a></div>
           </div>`,
        )
        .addTo(m);
    };

    for (const capa of [
      "eventos-punto",
      "eventos-linea",
      "eventos-punto-cerrado",
      "eventos-linea-cerrado",
    ]) {
      m.on("click", capa, abrirPopup);
      m.on("mouseenter", capa, () => {
        m.getCanvas().style.cursor = "pointer";
      });
      m.on("mouseleave", capa, () => {
        m.getCanvas().style.cursor = "";
      });
    }
    const abrirPopupServicio = (
      e: MapMouseEvent & { features?: MapGeoJSONFeature[] },
    ) => {
      const rasgo = e.features?.[0];
      if (!rasgo) return;
      const p = rasgo.properties as unknown as PropsServicio;
      const cat = CATEGORIAS_SERVICIO.find((c) => c.clave === p.categoria);
      const donde = [p.direccion, p.localidad, p.provincia]
        .filter(Boolean)
        .join(" · ");
      const extras = [
        p.atencion_24h ? "24 horas" : null,
        p.camas != null ? `${p.camas} camas` : null,
        p.autobombas != null ? `${p.autobombas} autobomba(s)` : null,
        p.ambulancias != null ? `${p.ambulancias} ambulancia(s)` : null,
      ].filter(Boolean) as string[];
      new Popup({ closeButton: true, maxWidth: "320px" })
        .setLngLat(e.lngLat)
        .setHTML(
          `<div style="font-size:12px;line-height:1.35">
             <div style="font-weight:600;color:${cat?.color ?? "#525252"}">${escapar(
               cat?.etiqueta.replace(/s$/, "") ?? p.categoria,
             )}</div>
             <div style="margin-top:2px;font-weight:600">${escapar(p.nombre)}</div>
             ${donde ? `<div style="margin-top:4px;color:#525252">${escapar(donde)}</div>` : ""}
             ${
               p.telefono
                 ? `<div style="margin-top:4px">Tel. ${escapar(p.telefono)}</div>`
                 : `<div style="margin-top:4px;color:#737373">Sin teléfono en el catálogo</div>`
             }
             ${extras.length ? `<div style="margin-top:4px;color:#525252">${escapar(extras.join(" · "))}</div>` : ""}
             <div style="margin-top:6px;color:#737373">Dato del catálogo, actualizado ${
               p.actualizado_en
                 ? escapar(formatearFecha(p.actualizado_en))
                 : "en fecha desconocida"
             }</div>
           </div>`,
        )
        .addTo(m);
    };
    m.on("click", "servicios-punto", abrirPopupServicio);
    m.on("mouseenter", "servicios-punto", () => {
      m.getCanvas().style.cursor = "pointer";
    });
    m.on("mouseleave", "servicios-punto", () => {
      m.getCanvas().style.cursor = "";
    });

    for (const capa of ["amenazas-linea", "amenazas-linea-forzada"]) {
      m.on("click", capa, abrirPopupAmenaza);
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
    // Sin esto, MapLibre se traga sus propios errores: una capa con una
    // propiedad de pintado inválida hace que `addLayer` tire, se corte el
    // bloque entero de `alCargar` y el mapa quede en blanco SIN una sola línea
    // en consola. Un mapa vacío tiene que decir por qué.
    m.on("error", (ev) => {
      console.error("[mapa] MapLibre:", ev?.error?.message ?? ev);
      setError(
        "El mapa reportó un error al dibujar. Ver la consola para el detalle.",
      );
    });
    m.on("load", () => {
      try {
        alCargar(m);
      } catch (e) {
        console.error("[mapa] no se pudieron agregar las capas:", e);
        setError("No se pudieron agregar las capas del mapa.");
        return;
      }
      setListo(true);
    });
    mapa.current = m;
    return () => {
      m.remove();
      mapa.current = null;
      // `listo` vuelve a false con el mapa que se va, y no es cosmético.
      //
      // En dev, StrictMode corre este efecto DOS veces: se crea el mapa A, su
      // `load` pone `listo = true`, la limpieza lo destruye y se crea el mapa
      // B. Sin este `setListo(false)`, `listo` ya vale true cuando B todavía no
      // tiene fuentes, los efectos de `setData` de abajo no vuelven a
      // dispararse —sus dependencias no cambiaron— y B se queda para siempre
      // sin datos: el mapa aparece VACÍO aunque los contadores de arriba digan
      // que se cargaron 254 eventos. En producción no pasa (el efecto corre una
      // sola vez), y por eso venía sin detectarse.
      setListo(false);
      // Y el encuadre se rearma con el mapa nuevo: el `fitBounds` inicial corre
      // una sola vez por mapa, y el que ya corrió fue sobre el que se destruyó.
      encuadrado.current = false;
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

  useEffect(() => {
    const m = mapa.current;
    if (!m || !listo) return;
    const fuente = m.getSource("amenazas") as GeoJSONSource | undefined;
    fuente?.setData(amenazasVisibles as unknown as DatosFuente);
  }, [amenazasVisibles, listo]);

  useEffect(() => {
    const m = mapa.current;
    if (!m || !listo) return;
    const fuente = m.getSource("servicios") as GeoJSONSource | undefined;
    fuente?.setData(serviciosVisibles as unknown as DatosFuente);
  }, [serviciosVisibles, listo]);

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
          <label
            className="flex items-center gap-1.5 text-neutral-600"
            title="Eventos con estado «vencido» en las últimas 24 h. Se dibujan sólo hasta su último reporte (o su fin declarado, lo que llegue antes), en gris y punteado: en «Ahora» no aparece ninguno; hay que mover el deslizador hacia atrás."
          >
            <input
              type="checkbox"
              checked={verCerrados}
              onChange={(e) => setVerCerrados(e.target.checked)}
              className="size-3.5 accent-neutral-900"
            />
            <span
              className="inline-block h-1 w-5"
              style={{
                backgroundImage: `repeating-linear-gradient(90deg,${COLOR_CERRADO} 0 3px,transparent 3px 6px)`,
              }}
            />
            Cerrados (últimas 24 h)
          </label>
        </div>

        {/* Amenazas: la inferencia propia, con paleta distinta de la de
            eventos a propósito (violeta/ámbar vs rojo/naranja). Lo que el
            sistema estima no puede leerse igual que lo que le reportaron. */}
        <div className="flex w-full flex-wrap items-center gap-3 border-t border-neutral-200 pt-3 text-xs">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={verAmenazas}
              onChange={(e) => setVerAmenazas(e.target.checked)}
              className="size-3.5 accent-neutral-900"
            />
            <span className="font-medium">Amenazas del motor</span>
          </label>
          {(["WATCH", "WARNING", "CRITICAL"] as const).map((s) => (
            <span key={s} className="flex items-center gap-1">
              <span
                className="inline-block h-1.5 w-5 rounded-full"
                style={{ backgroundColor: colorEstadoAmenaza(s), opacity: 0.7 }}
              />
              {etiquetaEstadoAmenaza(s)}
            </span>
          ))}
          <span
            className="flex items-center gap-1 text-neutral-600"
            title="Un cierre confirmado por una autoridad vial fuerza el estado sin pasar por el modelo: es un hecho, no una predicción nuestra"
          >
            <span
              className="inline-block h-1.5 w-5"
              style={{
                backgroundImage:
                  "repeating-linear-gradient(90deg,#a21caf 0 3px,transparent 3px 6px)",
              }}
            />
            Cierre confirmado (no lo predijo el motor)
          </span>
          <span className="text-neutral-500">
            {amenazasVisibles.features.length} tramo(s) ≥ Atención
            {verAmenazas && amenazas.truncado
              ? ` · recortado al tope de ${amenazas.limite} sobre ${amenazas.total}`
              : ""}
          </span>
        </div>
        {/* Servicios de emergencia: contexto operativo, catálogo del CIPET.
            Paleta institucional propia, aparte de la de eventos y la de
            amenazas, porque no es ni un hecho reportado ni una inferencia. */}
        <div className="flex w-full flex-wrap items-center gap-3 border-t border-neutral-200 pt-3 text-xs">
          <span className="font-medium">Servicios de emergencia</span>
          {CATEGORIAS_SERVICIO.map((c) => (
            <label key={c.clave} className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={verServicios[c.clave]}
                onChange={(e) =>
                  setVerServicios((v) => ({ ...v, [c.clave]: e.target.checked }))
                }
                className="size-3.5 accent-neutral-900"
              />
              <span
                className="inline-block size-2.5 rounded-full"
                style={{ backgroundColor: c.color }}
              />
              {c.etiqueta}
            </label>
          ))}
          <span className="text-neutral-500">
            {algunServicio
              ? `${serviciosVisibles.features.length} punto(s)${
                  serviciosVisibles.truncado
                    ? ` · recortado sobre ${serviciosVisibles.total}`
                    : ""
                }`
              : "apagados"}
          </span>
        </div>
        <p className="w-full text-xs text-neutral-500">
          Los servicios son <strong>contexto</strong>: no entran al motor de
          riesgo y no cambian ninguna amenaza. Contestan qué hay cerca si un
          tramo se corta, no si va a cortarse. El catálogo es del CIPET y su
          dato más nuevo es de 2023: cada punto muestra su fecha de
          actualización en el globo.
        </p>
        <p className="w-full text-xs text-neutral-500">
          Se dibuja una amenaza por tramo: la de ventana más corta que cubre el
          instante elegido. Los {"«"}Informativo{"»"} no se pintan — son el 99 %
          y significan que no se prevé impacto sobre el tránsito.
        </p>
        <div className="flex items-center gap-2 text-xs text-neutral-500">
          <span>
            {visibles.features.length} de {eventos.features.length} evento(s) con
            geometría en este instante
            {cerradosVisibles > 0
              ? ` (${cerradosVisibles} ya cerrado${cerradosVisibles === 1 ? "" : "s"}, en gris)`
              : ""}
            {cerradosCargados > 0
              ? ` · ${cerradosCargados} cerrado${cerradosCargados === 1 ? "" : "s"} en las últimas 24 h${verCerrados ? "" : " (ocultos)"}`
              : ""}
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
