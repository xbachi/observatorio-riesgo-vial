'use client';

import { tieneWebGL2 } from '@/lib/nucleo/webgl';
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
// `maplibre-gl` es un módulo ESM puro (sólo named exports): no tiene default
// export, así que el `import maplibregl from 'maplibre-gl'` de la convención
// documentada de MapLibre no tipa con `moduleResolution: bundler` + sin
// default real. Namespace import: mismo uso (`maplibregl.Map`, …), tipa limpio.
import * as maplibregl from 'maplibre-gl';
import type { AllLayoutProperties, AllPaintProperties, FilterSpecification, GeoJSONSource, Map as MapaLibre, MapGeoJSONFeature } from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';

import { cn } from '@/lib/utils';
import type { Caja, CapaConceptual, CapasVisibles, Coleccion, GeometriaGeoJSON } from '@/data';
import { CAPAS_CONCEPTUALES } from '@/data';

import {
  CAPAS_INTERACTIVAS_AMENAZAS,
  CAPAS_INTERACTIVAS_CRUDOS,
  CAPAS_INTERACTIVAS_EVENTOS,
  CAPAS_INTERACTIVAS_OBSERVACIONES,
  FILTROS_BASE_SUBCATEGORIA,
  HALO_POR_CAPA,
  SOURCE_POR_CAPA,
  construirCapas,
  filtroSeleccion,
  filtroSubcategorias,
  visibilidadPorCapaConceptual,
} from './capas';
import { instalarDibujo, type RefsDibujo } from './dibujo';
import { extremosDeEventos } from './extremos-linea';
import { iniciarMarcaMontaje, medirPan as medirPanDelMapa, medirPrimerRender } from './medicion';
import { registrarSimbolos } from './simbolos';
import { configurarWorkerMapLibre } from './worker-maplibre';
import { aplicarTemaRaster, estiloBase } from './estilo-base';
import { registrarPatrones } from './tratamientos-superposicion';
import { CAJA_ARGENTINA, CAJA_LIMITE_REGION, type CapaSeleccion, type ColeccionesMapa, type IdSeleccion, type PropsMapaNucleo, type RefMapaNucleo, type Tratamiento, type VistaMapa } from './tipos-mapa';
import { useTokensMapa } from './use-tokens-mapa';
import type { TokensMapa } from './tokens-mapa';

/** Lo que acepta `GeoJSONSource.setData` / `addSource(...).data`. Nuestros tipos GeoJSON son propios (ver `data/tipos.ts`): se castean acá, en un único lugar. */
type DatosFuente = Parameters<GeoJSONSource['setData']>[0];

const FUENTE_VACIA = { type: 'FeatureCollection', features: [] } as unknown as DatosFuente;

function comoDatos(coleccion: Coleccion<unknown>): DatosFuente {
  return coleccion as unknown as DatosFuente;
}

const CAPAS_HOVER = [...CAPAS_INTERACTIVAS_EVENTOS, ...CAPAS_INTERACTIVAS_OBSERVACIONES, ...CAPAS_INTERACTIVAS_AMENAZAS, ...CAPAS_INTERACTIVAS_CRUDOS];

const ORDEN_PRIORIDAD_SELECCION: CapaSeleccion[] = ['evento', 'observacion', 'amenaza', 'crudo'];
const CAPA_POR_SOURCE: Record<string, CapaSeleccion> = {
  eventos: 'evento',
  observaciones: 'observacion',
  amenazas: 'amenaza',
  crudos: 'crudo',
};

/** Prioridad eventos > observaciones > amenazas > crudos entre los rasgos que matchearon un click/hover. */
function primeraCapaConPrioridad(rasgos: readonly MapGeoJSONFeature[]): IdSeleccion | null {
  for (const capa of ORDEN_PRIORIDAD_SELECCION) {
    const encontrado = rasgos.find((r) => CAPA_POR_SOURCE[r.source] === capa);
    if (encontrado === undefined) continue;
    const id = Number(encontrado.id);
    if (Number.isFinite(id)) return { capa, id };
  }
  return null;
}

function textoTooltip(capa: CapaSeleccion, props: Record<string, unknown>): string {
  switch (capa) {
    case 'evento': {
      const ruta = typeof props.ruta === 'string' ? props.ruta : 'sin ruta';
      const fenomeno = typeof props.fenomeno === 'string' ? props.fenomeno : 'sin fenómeno';
      return `${ruta} · ${String(props.situacion)} · ${String(props.severidad)} · ${fenomeno}`;
    }
    case 'amenaza': {
      if (props.forzada_por_cierre === true) return `Cierre oficial · ${String(props.ventana_horas)} h`;
      const probabilidad = typeof props.probabilidad === 'number' ? `${Math.round(props.probabilidad * 100)} %` : 'sin dato';
      return `Estimación · ${String(props.estado)} · ${String(props.ventana_horas)} h · ${probabilidad}`;
    }
    case 'observacion':
      return `${String(props.fuente_clave)} · ${String(props.tipo)}`;
    case 'crudo':
      return `Documento #${String(props.id)}`;
    default: {
      const _exhaustivo: never = capa;
      return _exhaustivo;
    }
  }
}

/** Recorre coordenadas anidadas de cualquier geometría y extiende la caja `[oeste, sur, este, norte]`. */
function extenderCaja(caja: [number, number, number, number], coordenadas: unknown): void {
  if (!Array.isArray(coordenadas)) return;
  if (typeof coordenadas[0] === 'number' && typeof coordenadas[1] === 'number') {
    const [lng, lat] = coordenadas as [number, number];
    if (!Number.isFinite(lng) || !Number.isFinite(lat)) return;
    caja[0] = Math.min(caja[0], lng);
    caja[1] = Math.min(caja[1], lat);
    caja[2] = Math.max(caja[2], lng);
    caja[3] = Math.max(caja[3], lat);
    return;
  }
  for (const parte of coordenadas) extenderCaja(caja, parte);
}

function bboxDeGeometria(geom: GeometriaGeoJSON): Caja {
  const caja: [number, number, number, number] = [Infinity, Infinity, -Infinity, -Infinity];
  extenderCaja(caja, geom.coordinates);
  return caja;
}

function buscarRasgo(colecciones: ColeccionesMapa, seleccion: IdSeleccion) {
  const coleccion =
    seleccion.capa === 'evento'
      ? colecciones.eventos
      : seleccion.capa === 'observacion'
        ? colecciones.observaciones
        : seleccion.capa === 'amenaza'
          ? colecciones.amenazas
          : colecciones.crudos;
  return coleccion.features.find((f) => f.id === seleccion.id) ?? null;
}

function aplicarVisibilidad(mapa: MapaLibre, visibles: CapasVisibles): void {
  const filtroSub = filtroSubcategorias(visibles.subcategorias);
  for (const conceptual of CAPAS_CONCEPTUALES as readonly CapaConceptual[]) {
    const mostrar = visibles.conceptuales[conceptual];
    for (const idCapa of visibilidadPorCapaConceptual[conceptual]) {
      if (!mapa.getLayer(idCapa)) continue;
      mapa.setLayoutProperty(idCapa, 'visibility', mostrar ? 'visible' : 'none');
      const base = FILTROS_BASE_SUBCATEGORIA[idCapa];
      if (base) mapa.setFilter(idCapa, ['all', base, filtroSub] as FilterSpecification);
    }
  }
}

/** Recompone TODAS las capas con los tokens/tratamiento actuales y repinta cada clave declarada (cubre tema Y tratamiento a la vez). */
function repintarCapas(mapa: MapaLibre, tokens: TokensMapa, tratamiento: Tratamiento): void {
  for (const capa of construirCapas(tokens, tratamiento)) {
    const conPintura = capa as { id: string; paint?: Record<string, unknown>; layout?: Record<string, unknown> };
    if (!mapa.getLayer(conPintura.id)) continue;
    // Claves dinámicas (vienen de `Object.entries`): `setPaintProperty`/`setLayoutProperty`
    // son genéricos en la clave real de la especificación, que acá no se conoce en
    // tiempo de compilación. `valor as never` es válido (nunca `any`): `never` es
    // asignable a cualquier tipo, así que satisface el `AllPaintProperties[K]` que
    // depende del cast de la clave, sin fingir que conocemos el tipo exacto.
    for (const [clave, valor] of Object.entries(conPintura.paint ?? {})) {
      mapa.setPaintProperty(conPintura.id, clave as keyof AllPaintProperties, valor as never);
    }
    for (const [clave, valor] of Object.entries(conPintura.layout ?? {})) {
      if (clave === 'visibility') continue; // lo gobierna `aplicarVisibilidad`
      mapa.setLayoutProperty(conPintura.id, clave as keyof AllLayoutProperties, valor as never);
    }
  }
}

interface EstadoActual {
  colecciones: ColeccionesMapa;
  visibles: CapasVisibles;
  tokens: TokensMapa;
  tratamiento: Tratamiento;
  modoDibujo: PropsMapaNucleo['modoDibujo'];
  onSeleccionar: PropsMapaNucleo['onSeleccionar'];
  onHover: PropsMapaNucleo['onHover'];
  onMoverVista: PropsMapaNucleo['onMoverVista'];
  onPrimerRender: PropsMapaNucleo['onPrimerRender'];
  onListo: PropsMapaNucleo['onListo'];
}

export const MapaNucleo = forwardRef<RefMapaNucleo, PropsMapaNucleo>(function MapaNucleo(
  {
    colecciones,
    visibles,
    seleccionado,
    onSeleccionar,
    onHover,
    onMoverVista,
    onPrimerRender,
    onListo,
    tema,
    tratamiento = 'c',
    modoDibujo = null,
    encuadreInicial = null,
    interactivo = true,
    className,
    ariaLabel,
    alternativa,
  },
  ref,
) {
  const contenedorRef = useRef<HTMLDivElement | null>(null);
  const tooltipRef = useRef<HTMLDivElement | null>(null);
  const mapaRef = useRef<MapaLibre | null>(null);
  const [listo, setListo] = useState(false);
  // Sin WebGL2 (VMs, escritorios remotos, headless viejo) MapLibre lanza en el
  // constructor; sin esta guarda tumba la pantalla entera. Acá el mapa se
  // reemplaza por un aviso y la lista sigue funcionando.
  const [errorMapa, setErrorMapa] = useState<string | null>(null);
  const tokens = useTokensMapa(tema);

  const montajeRef = useRef(0);
  const seleccionadoAnteriorRef = useRef<IdSeleccion | null>(null);
  const hoverActualRef = useRef<IdSeleccion | null>(null);
  const hoverPendienteRef = useRef<IdSeleccion | null>(null);
  const hoverFrameRef = useRef<number | null>(null);
  const dibujoRefsRef = useRef<RefsDibujo>({ coordenadas: [] });
  const prefersReducedMotionRef = useRef(false);

  // Espejo síncrono de props/estado que el código instalado UNA sola vez (al
  // `load` del mapa) necesita leer en el momento de un evento, no en el
  // momento en que se instaló el handler.
  const estadoRef = useRef<EstadoActual>({
    colecciones,
    visibles,
    tokens,
    tratamiento,
    modoDibujo,
    onSeleccionar,
    onHover,
    onMoverVista,
    onPrimerRender,
    onListo,
  });
  useEffect(() => {
    estadoRef.current = { colecciones, visibles, tokens, tratamiento, modoDibujo, onSeleccionar, onHover, onMoverVista, onPrimerRender, onListo };
  });

  function aplicarHover(mapa: MapaLibre, nueva: IdSeleccion | null): void {
    // `setFeatureState` tira "Style is not done loading" si la lista dispara un
    // hover antes del `load` del mapa (pasa en frío y en StrictMode).
    if (!mapa.isStyleLoaded()) return;
    const anterior = hoverActualRef.current;
    const cambia = !anterior || !nueva || anterior.capa !== nueva.capa || anterior.id !== nueva.id;
    if (!cambia) return;
    if (anterior) mapa.setFeatureState({ source: SOURCE_POR_CAPA[anterior.capa], id: anterior.id }, { hover: false });
    if (nueva) mapa.setFeatureState({ source: SOURCE_POR_CAPA[nueva.capa], id: nueva.id }, { hover: true });
    hoverActualRef.current = nueva;
  }

  function encolarOnHover(seleccion: IdSeleccion | null): void {
    hoverPendienteRef.current = seleccion;
    if (hoverFrameRef.current !== null) return;
    hoverFrameRef.current = requestAnimationFrame(() => {
      hoverFrameRef.current = null;
      estadoRef.current.onHover?.(hoverPendienteRef.current);
    });
  }

  function actualizarTooltip(seleccion: IdSeleccion | null, punto: { x: number; y: number }, rasgo: MapGeoJSONFeature | undefined): void {
    const el = tooltipRef.current;
    if (!el) return;
    if (!seleccion || !rasgo) {
      el.style.display = 'none';
      return;
    }
    el.style.display = 'block';
    el.textContent = textoTooltip(seleccion.capa, rasgo.properties as Record<string, unknown>);
    const host = contenedorRef.current;
    const x = Math.max(4, Math.min(punto.x + 14, (host?.clientWidth ?? 0) - el.offsetWidth - 4));
    const y = Math.max(4, Math.min(punto.y + 14, (host?.clientHeight ?? 0) - el.offsetHeight - 4));
    el.style.transform = `translate3d(${x}px, ${y}px, 0)`;
  }

  function ocultarTooltip(): void {
    const el = tooltipRef.current;
    if (el) el.style.display = 'none';
  }

  function instalarInteraccion(mapa: MapaLibre): void {
    mapa.on('mousemove', CAPAS_HOVER, (e) => {
      mapa.getCanvas().style.cursor = 'pointer';
      const seleccion = primeraCapaConPrioridad(e.features ?? []);
      aplicarHover(mapa, seleccion);
      const rasgo = e.features?.find((r) => seleccion && CAPA_POR_SOURCE[r.source] === seleccion.capa && Number(r.id) === seleccion.id);
      actualizarTooltip(seleccion, e.point, rasgo);
      encolarOnHover(seleccion);
    });

    mapa.on('mouseleave', CAPAS_HOVER, () => {
      mapa.getCanvas().style.cursor = '';
      aplicarHover(mapa, null);
      ocultarTooltip();
      encolarOnHover(null);
    });

    mapa.on('click', (e) => {
      if (estadoRef.current.modoDibujo) return;
      const rasgos = mapa.queryRenderedFeatures(e.point, { layers: CAPAS_HOVER });
      estadoRef.current.onSeleccionar(primeraCapaConPrioridad(rasgos));
    });

    let temporizador: ReturnType<typeof setTimeout> | null = null;
    function actualizarVista() {
      if (!estadoRef.current.onMoverVista || !mapa.getContainer().clientWidth) return;
      if (temporizador) clearTimeout(temporizador);
      temporizador = setTimeout(() => {
        if (mapaRef.current !== mapa || !mapa.getContainer().clientWidth) return;
        const bounds = mapa.getBounds();
        const caja: Caja = [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()];
        const rasgos = mapa.queryRenderedFeatures({ layers: CAPAS_INTERACTIVAS_EVENTOS });
        const idsVisibles = new Set<number>();
        for (const rasgo of rasgos) {
          const id = Number(rasgo.id);
          if (Number.isFinite(id)) idsVisibles.add(id);
        }
        const vista: VistaMapa = { caja, zoom: mapa.getZoom(), idsVisibles };
        estadoRef.current.onMoverVista?.(vista);
      }, 120);
    }
    // También tras la carga inicial, un filtro o un cambio de capa sin mover el mapa.
    mapa.on('moveend', actualizarVista);
    mapa.on('idle', actualizarVista);
    mapa.once('remove', () => { if (temporizador) clearTimeout(temporizador); });
  }

  async function alCargar(mapa: MapaLibre): Promise<void> {
    const inicial = estadoRef.current;
    try {
      const activo = () => mapaRef.current === mapa;
      await registrarSimbolos(mapa, inicial.tokens, inicial.tokens.halo, activo);
      if (!activo()) return;
      registrarPatrones(mapa, inicial.tokens);

      mapa.addSource('eventos', { type: 'geojson', data: comoDatos(inicial.colecciones.eventos) });
      mapa.addSource('observaciones', { type: 'geojson', data: comoDatos(inicial.colecciones.observaciones) });
      mapa.addSource('amenazas', { type: 'geojson', data: comoDatos(inicial.colecciones.amenazas) });
      mapa.addSource('crudos', { type: 'geojson', data: comoDatos(inicial.colecciones.crudos) });
      // Puntas de los tramos afectados (principio/fin), derivadas en cliente
      // de la misma colección de eventos: ver `extremos-linea.ts`.
      mapa.addSource('eventos-extremos', { type: 'geojson', data: comoDatos(extremosDeEventos(inicial.colecciones.eventos)) });
      mapa.addSource('dibujo', { type: 'geojson', data: FUENTE_VACIA });

      for (const capa of construirCapas(inicial.tokens, inicial.tratamiento)) {
        mapa.addLayer(capa);
      }

      aplicarVisibilidad(mapa, inicial.visibles);
      instalarInteraccion(mapa);

      medirPrimerRender(mapa, montajeRef.current)
        .then((ms) => estadoRef.current.onPrimerRender?.(ms))
        .catch(() => {});

      setListo(true);
      estadoRef.current.onListo?.();
    } catch (error) {
      if (mapaRef.current === mapa) setErrorMapa('No se pudieron dibujar las capas.');
      console.error('[mapa-nucleo] no se pudieron agregar las fuentes/capas:', error);
    }
  }

  // (a) Montaje — una única vez. StrictMode corre este efecto dos veces en
  // dev: `remove()` en el cleanup destruye la instancia vieja y `listo`
  // vuelve a `false` para que los efectos de datos, atados a `listo`, corran
  // de nuevo sobre el mapa nuevo (igual que en `mapa-cliente.tsx`).
  useEffect(() => {
    if (!contenedorRef.current || mapaRef.current) return;
    if (!tieneWebGL2()) {
      setErrorMapa('WebGL2 no está disponible en este navegador.');
      return;
    }
    montajeRef.current = iniciarMarcaMontaje();

    let mapa: MapaLibre;
    try {
      configurarWorkerMapLibre();
      mapa = new maplibregl.Map({
        container: contenedorRef.current,
        style: estiloBase(tema, tokens.fondo),
        bounds: encuadreInicial ?? CAJA_ARGENTINA,
        // El encuadre no puede salir de la región: ni paneando ni alejándose.
        maxBounds: CAJA_LIMITE_REGION,
        renderWorldCopies: false,
        // `maxZoom` obligatorio: una caja degenerada (evento `Point`: oeste ===
        // este) sin tope da zoom infinito y el mapa queda en blanco.
        fitBoundsOptions: { padding: 24, maxZoom: 12 },
        attributionControl: { compact: true },
        interactive: interactivo,
        keyboard: true,
      });
      mapa.addControl(new maplibregl.NavigationControl({ showCompass: false }), 'top-right');
      mapa.addControl(new maplibregl.ScaleControl({ unit: 'metric' }), 'bottom-left');
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : String(e);
      console.warn('[mapa-nucleo] no se pudo crear el mapa:', mensaje);
      setErrorMapa('No se pudo iniciar el mapa.');
      return;
    }

    // Sin esto, un `addLayer` con una propiedad inválida tira y deja el mapa
    // en blanco sin una sola línea en consola (ver `mapa-cliente.tsx`).
    mapa.on('error', (ev) => {
      const mensaje = ev?.error?.message ?? '';
      if (/40[34]|aborted|Failed to fetch/i.test(mensaje)) return; // ruido de tiles: no es un error del mapa
      console.warn('[mapa-nucleo] MapLibre:', mensaje || ev);
    });

    mapa.on('load', () => {
      void alCargar(mapa);
    });

    // El contenedor puede cambiar de tamaño después del montaje (grid que
    // termina de acomodarse, Sheet, cambio de columna); sin esto el canvas
    // queda con el tamaño del primer layout y deja bandas sin pintar.
    const observador = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(([e]) => { if (e.contentRect.width && e.contentRect.height) mapa.resize(); }) : null;
    if (observador && contenedorRef.current) observador.observe(contenedorRef.current);

    mapaRef.current = mapa;
    if (process.env.NODE_ENV !== 'production') {
      // Sólo en desarrollo: deja la instancia a mano para inspeccionar capas
      // y medir desde la consola. No forma parte de la API del componente.
      (window as unknown as { __mapaNucleo?: MapaLibre }).__mapaNucleo = mapa;
    }

    return () => {
      observador?.disconnect();
      mapa.remove();
      mapaRef.current = null;
      setListo(false);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // `prefers-reduced-motion`, para desactivar animaciones de cámara.
  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)');
    const actualizar = () => {
      prefersReducedMotionRef.current = media.matches;
    };
    actualizar();
    media.addEventListener('change', actualizar);
    return () => media.removeEventListener('change', actualizar);
  }, []);

  // (b) `colecciones` cambian → `setData` (encolado hasta que el mapa esté `load`-eado vía `listo`).
  useEffect(() => {
    const mapa = mapaRef.current;
    if (!mapa || !listo) return;
    for (const [nombre, coleccion] of Object.entries(colecciones) as [string, Coleccion<unknown>][]) {
      const fuente = mapa.getSource(nombre) as GeoJSONSource | undefined;
      fuente?.setData(comoDatos(coleccion));
    }
    const fuenteExtremos = mapa.getSource('eventos-extremos') as GeoJSONSource | undefined;
    fuenteExtremos?.setData(comoDatos(extremosDeEventos(colecciones.eventos)));
  }, [colecciones, listo]);

  // (b) `visibles` → visibilidad por capa conceptual + filtro de subcategorías.
  useEffect(() => {
    const mapa = mapaRef.current;
    if (!mapa || !listo) return;
    aplicarVisibilidad(mapa, visibles);
  }, [visibles, listo]);

  // (c)+(d) `tema`/`tokens` y `tratamiento` comparten el mismo repintado: recomputan
  // `construirCapas` y aplican cada clave declarada. Un cambio de tema en frío (SSR →
  // primer `getComputedStyle`) también pasa por acá, porque `tokens` cambia de
  // identidad aunque `tema` no haya cambiado.
  useEffect(() => {
    const mapa = mapaRef.current;
    if (!mapa || !listo) return;
    aplicarTemaRaster(mapa, tema);
    let vigente = true;
    const activo = () => vigente && mapaRef.current === mapa;
    void registrarSimbolos(mapa, tokens, tokens.halo, activo).catch((error) => {
      if (activo()) console.error('[mapa-nucleo] no se pudieron repintar los símbolos', error);
    });
    registrarPatrones(mapa, tokens);
    repintarCapas(mapa, tokens, tratamiento);
    return () => { vigente = false; };
  }, [tokens, tema, tratamiento, listo]);

  // (e) `seleccionado` → filtro de halo + feature-state, limpiando el anterior.
  useEffect(() => {
    const mapa = mapaRef.current;
    if (!mapa || !listo) return;
    const anterior = seleccionadoAnteriorRef.current;
    if (anterior) {
      mapa.setFeatureState({ source: SOURCE_POR_CAPA[anterior.capa], id: anterior.id }, { seleccionado: false });
      const halo = HALO_POR_CAPA[anterior.capa];
      if (halo.linea && mapa.getLayer(halo.linea)) mapa.setFilter(halo.linea, filtroSeleccion(null));
      if (halo.punto && mapa.getLayer(halo.punto)) mapa.setFilter(halo.punto, filtroSeleccion(null));
    }
    if (seleccionado) {
      mapa.setFeatureState({ source: SOURCE_POR_CAPA[seleccionado.capa], id: seleccionado.id }, { seleccionado: true });
      const halo = HALO_POR_CAPA[seleccionado.capa];
      if (halo.linea && mapa.getLayer(halo.linea)) mapa.setFilter(halo.linea, filtroSeleccion(seleccionado.id));
      if (halo.punto && mapa.getLayer(halo.punto)) mapa.setFilter(halo.punto, filtroSeleccion(seleccionado.id));
    }
    seleccionadoAnteriorRef.current = seleccionado;
  }, [seleccionado, listo]);

  // (f) `modoDibujo` → instala/reinstala la herramienta de dibujo.
  useEffect(() => {
    const mapa = mapaRef.current;
    if (!mapa || !listo) return;
    dibujoRefsRef.current = { coordenadas: modoDibujo?.coordenadas ?? [] };
    const limpiar = instalarDibujo(mapa, modoDibujo ?? null, dibujoRefsRef.current);
    return limpiar;
  }, [modoDibujo, listo]);

  useImperativeHandle(
    ref,
    (): RefMapaNucleo => ({
      encuadrar(caja, opciones) {
        const mapa = mapaRef.current;
        if (!mapa) return;
        const animar = (opciones?.animar ?? true) && !prefersReducedMotionRef.current;
        mapa.fitBounds(caja, { padding: 48, maxZoom: opciones?.maxZoom ?? 12, duration: animar ? 600 : 0 });
      },
      volarA(seleccion) {
        const mapa = mapaRef.current;
        if (!mapa) return;
        const rasgo = buscarRasgo(estadoRef.current.colecciones, seleccion);
        if (!rasgo?.geometry) return;
        const caja = bboxDeGeometria(rasgo.geometry);
        const animar = !prefersReducedMotionRef.current;
        // Un `Point` da una caja degenerada (oeste===este): `fitBounds` la
        // centra al `maxZoom` pedido, que es exactamente el comportamiento
        // "Point → maxZoom 11" sin necesitar una rama aparte.
        mapa.fitBounds(caja, { padding: 48, maxZoom: 11, duration: animar ? 600 : 0 });
      },
      resaltar(seleccion) {
        const mapa = mapaRef.current;
        if (!mapa) return;
        aplicarHover(mapa, seleccion);
      },
      medirPan() {
        const mapa = mapaRef.current;
        if (!mapa) return Promise.reject(new Error('El mapa todavía no está inicializado.'));
        return medirPanDelMapa(mapa);
      },
      obtenerMapa() {
        return mapaRef.current;
      },
    }),
    [],
  );

  return (
    <div ref={contenedorRef} className={cn('relative h-full w-full bg-(--mapa-fondo)', className)} role="region" aria-label={ariaLabel} tabIndex={0}>
      <div
        ref={tooltipRef}
        role="tooltip"
        style={{ display: 'none' }}
        className="pointer-events-none absolute left-0 top-0 z-20 max-w-64 rounded-md border border-border bg-card px-2 py-1 text-xs text-card-foreground shadow-md"
      />
      {errorMapa ? (
        <div role="alert" className="absolute inset-0 z-20 flex items-center justify-center overflow-auto bg-background p-4 text-center text-sm text-foreground">
          <p className="max-w-md rounded-md border border-border bg-card px-4 py-3">
            {errorMapa} {alternativa ?? 'Podés consultar la lista y las fichas.'}
          </p>
        </div>
      ) : null}
    </div>
  );
});
