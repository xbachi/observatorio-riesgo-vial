'use client';

/**
 * El visor 3D.
 *
 * Patrón: el `Viewer` de Cesium se crea una sola vez en un `useEffect` sin
 * dependencias y se guarda en un `ref`; React no lo vuelve a tocar. Los
 * cambios del panel (prender una capa, mover la opacidad, quitar un archivo)
 * entran por efectos que MUTAN el visor, no por re-render. Es el mismo
 * contrato que `mapa-nucleo.tsx` con MapLibre, y por la misma razón: un
 * `Viewer` recreado en cada render pierde la cámara del usuario y vuelve a
 * bajar todos los tiles.
 */
import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import { useEffect, useImperativeHandle, useRef, useState } from 'react';
import {
  Cartesian2,
  Color,
  ConstantProperty,
  GeoJsonDataSource,
  ImageryLayer,
  Math as MatematicaCesium,
  ScreenSpaceEventType,
  Viewer,
  defined,
  type DataSource,
  type Entity,
} from 'cesium';
import 'cesium/Build/Cesium/Widgets/widgets.css';

import {
  RECTANGULO_ARGENTINA,
  inicializarCesium,
  proveedorImagenBase,
  terrenoPorDefecto,
} from '@/lib/cesium/cesium-config';

import { CAPAS_3D, ORDEN_CAPAS, type CapaEsquema } from './capas-3d';
import {
  aplicarSimboloArchivo,
  aplicarSimboloPunto,
  colorDeArchivo,
  propiedad,
} from './conversor-geojson-3d';
import { COLOR_HOVER, TAMANO_PUNTO } from './tokens-3d';
import { useCesium, type Seleccion } from './use-cesium-context';

/**
 * Marca el lugar de una capa que se está bajando, para que dos renders seguidos
 * no la pidan dos veces. Nunca se agrega al visor.
 */
const PLACEHOLDER = new GeoJsonDataSource('__reservado__');

/** Un fallo al dibujar una capa guardada no puede tumbar el visor. */
function log(mensaje: string, error: unknown): void {
  console.error(`[explorador-3d] ${mensaje}`, error);
}

/** Formatea un valor de `properties` para el popup. `null` = la fuente no lo informa. */
function formatearValor(valor: unknown, unidad?: string): string | null {
  if (valor === null || valor === undefined || valor === '') return null;
  if (typeof valor === 'number') {
    const texto = Number.isInteger(valor) ? valor.toLocaleString('es-AR') : valor.toFixed(2);
    return unidad ? `${texto} ${unidad}` : texto;
  }
  const texto = String(valor);
  // Los timestamps llegan como ISO desde el endpoint.
  if (/^\d{4}-\d{2}-\d{2}T/.test(texto)) {
    const fecha = new Date(texto);
    if (!Number.isNaN(fecha.getTime())) {
      return fecha.toLocaleString('es-AR', { timeZone: 'America/Argentina/Buenos_Aires' });
    }
  }
  return unidad ? `${texto} ${unidad}` : texto;
}

/** Arma el contenido del popup a partir del catálogo de la capa. */
function seleccionDeEntidad(entidad: Entity, capa: CapaEsquema): Seleccion {
  const campos: { etiqueta: string; valor: string }[] = [];
  for (const campo of capa.camposPopup) {
    const valor = formatearValor(propiedad(entidad, campo.clave), campo.unidad);
    if (valor !== null) campos.push({ etiqueta: campo.etiqueta, valor });
  }
  const titulo =
    (propiedad(entidad, 'nombre') as string | undefined) ??
    (entidad.name as string | undefined) ??
    '(sin nombre)';
  return { capaId: capa.id, titulo, campos };
}

/** Popup de un rasgo de archivo importado: se muestran sus propias propiedades. */
function seleccionDeArchivo(entidad: Entity, archivoId: number, nombreArchivo: string): Seleccion {
  const campos: { etiqueta: string; valor: string }[] = [];
  const bolsa = entidad.properties;
  if (bolsa) {
    for (const nombre of bolsa.propertyNames.slice(0, 20)) {
      const valor = formatearValor(propiedad(entidad, nombre));
      if (valor !== null) campos.push({ etiqueta: nombre, valor });
    }
  }
  return {
    capaId: archivoId,
    titulo: (entidad.name as string | undefined) ?? nombreArchivo,
    campos,
  };
}

export type PropsMapa3D = {
  /** Se llama cuando la cámara se mueve, para el indicador de rumbo/inclinación. */
  alCambiarCamara?: (pitch: number, heading: number) => void;
};

export function Mapa3D({ alCambiarCamara }: PropsMapa3D) {
  const contenedor = useRef<HTMLDivElement | null>(null);
  const visor = useRef<Viewer | null>(null);
  /** DataSources de las capas del catálogo, por id de capa. */
  const fuentes = useRef<Map<string, DataSource>>(new Map());
  /** DataSources de las capas guardadas, por id de `capas_usuario`. */
  const fuentesArchivo = useRef<Map<number, DataSource>>(new Map());
  const [listo, setListo] = useState(false);

  const {
    capasVisibles,
    opacidades,
    archivos,
    fijarConteo,
    fijarError,
    fijarCargando,
    fijarSeleccion,
    mapa,
  } = useCesium();

  // Los efectos que mutan el visor leen estos refs para no volver a correr por
  // un cambio de identidad de las callbacks del contexto.
  const archivosRef = useRef(archivos);
  archivosRef.current = archivos;
  const alCambiarCamaraRef = useRef(alCambiarCamara);
  alCambiarCamaraRef.current = alCambiarCamara;

  /** Crea el visor. Sin dependencias: corre una vez. */
  useEffect(() => {
    if (!contenedor.current) return;
    inicializarCesium();

    const v = new Viewer(contenedor.current, {
      baseLayer: new ImageryLayer(proveedorImagenBase(), {}),
      terrainProvider: terrenoPorDefecto(),
      // Se apagan los widgets que Cesium trae de fábrica: el selector de capas
      // base y el geocoder pegan contra servicios de Ion (sin token dan 401), y
      // el infoBox/selectionIndicator los reemplaza el popup de React.
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: false,
      infoBox: false,
      selectionIndicator: false,
    });

    v.scene.globe.enableLighting = false;
    // Sin esto, con terreno liso, el cielo y la atmósfera comen contraste a los
    // puntos cuando la cámara se inclina.
    v.scene.globe.showGroundAtmosphere = false;
    v.camera.setView({ destination: RECTANGULO_ARGENTINA });

    // Cesium avisa cuando la cámara terminó de moverse; sondear con un
    // intervalo agregaría renders en medio de cada vuelo.
    const avisarCamara = () => {
      alCambiarCamaraRef.current?.(
        MatematicaCesium.toDegrees(v.camera.pitch),
        MatematicaCesium.toDegrees(v.camera.heading),
      );
    };
    v.camera.changed.addEventListener(avisarCamara);
    avisarCamara();

    if (process.env.NODE_ENV !== 'production') {
      (window as unknown as { __visor3d?: Viewer }).__visor3d = v;
    }

    visor.current = v;
    setListo(true);

    // Los Map se capturan acá adentro: en la limpieza, `fuentes.current` ya
    // podría apuntar a otra cosa (la regla `exhaustive-deps` avisa de esto).
    const fuentesAlMontar = fuentes.current;
    const archivosAlMontar = fuentesArchivo.current;

    return () => {
      v.camera.changed.removeEventListener(avisarCamara);
      v.destroy();
      visor.current = null;
      fuentesAlMontar.clear();
      archivosAlMontar.clear();
    };
  }, []);

  // El efecto de carga necesita leer la visibilidad SIN volver a correr cuando
  // cambia (volvería a bajar todo).
  const capasVisiblesRef = useRef(capasVisibles);
  capasVisiblesRef.current = capasVisibles;

  /** Baja cada capa del catálogo y la agrega al visor. */
  useEffect(() => {
    if (!listo || !visor.current) return;
    const v = visor.current;
    let cancelado = false;

    (async () => {
      for (const id of ORDEN_CAPAS) {
        const capa = CAPAS_3D[id];
        fijarCargando(id, true);
        try {
          const respuesta = await consultarTablero(capa.endpoint);
          const cuerpo = await respuesta.json();
          if (cancelado) return;
          if (!respuesta.ok) {
            throw new Error(cuerpo?.error ?? `HTTP ${respuesta.status}`);
          }

          const fuente = await GeoJsonDataSource.load(cuerpo, { clampToGround: false });
          if (cancelado) return;

          aplicarSimboloPunto(fuente, { color: capa.colorDeEntidad, tamano: capa.tamano });
          fuente.show = capasVisiblesRef.current[id] ?? capa.visiblePorDefecto;
          await v.dataSources.add(fuente);
          if (cancelado) return;

          fuentes.current.set(id, fuente);
          fijarConteo(id, fuente.entities.values.length);
          fijarError(id, null);
        } catch (error) {
          if (cancelado) return;
          fijarError(id, error instanceof Error ? error.message : 'error desconocido');
          fijarConteo(id, 0);
        } finally {
          if (!cancelado) fijarCargando(id, false);
        }
      }
    })();

    return () => {
      cancelado = true;
    };
    // Corre una sola vez cuando el visor está listo: las capas se bajan una vez
    // y después sólo se prenden y apagan.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [listo]);

  /** Prende y apaga capas. */
  useEffect(() => {
    for (const [id, fuente] of fuentes.current) {
      fuente.show = capasVisibles[id] ?? false;
    }
    if (visor.current) visor.current.scene.requestRender();
  }, [capasVisibles]);

  /** Opacidad por capa: Cesium no la tiene a nivel DataSource, va por entidad. */
  useEffect(() => {
    for (const [id, fuente] of fuentes.current) {
      const capa = CAPAS_3D[id];
      if (!capa) continue;
      const alfa = opacidades[id] ?? 1;
      for (const entidad of fuente.entities.values) {
        if (!entidad.point) continue;
        entidad.point.color = new ConstantProperty(capa.colorDeEntidad(entidad).withAlpha(alfa));
      }
    }
    if (visor.current) visor.current.scene.requestRender();
  }, [opacidades]);

  /**
   * Sincroniza el visor con las capas guardadas: baja las que faltan, saca las
   * que se borraron y ajusta la visibilidad.
   *
   * El GeoJSON se pide acá y no viaja por el estado de React: son megabytes de
   * coordenadas que ningún render necesita leer. Una capa se baja UNA vez —si
   * ya está en `fuentesArchivo` no se vuelve a pedir— porque un archivo
   * guardado, por definición, no cambia.
   */
  useEffect(() => {
    if (!listo) return;
    const v = visor.current;
    if (!v) return;
    let cancelado = false;

    const vigentes = new Set(archivos.map((archivo) => archivo.id));
    for (const [id, fuente] of fuentesArchivo.current) {
      if (!vigentes.has(id)) {
        v.dataSources.remove(fuente, true);
        fuentesArchivo.current.delete(id);
        continue;
      }
      const archivo = archivos.find((item) => item.id === id);
      if (archivo) fuente.show = archivo.visible;
    }

    (async () => {
      for (const archivo of archivos) {
        if (fuentesArchivo.current.has(archivo.id)) continue;
        // Se reserva el lugar ANTES del await: sin esto, dos renders seguidos
        // mientras el fetch está en vuelo bajan la misma capa dos veces y la
        // dibujan encima de sí misma.
        fuentesArchivo.current.set(archivo.id, PLACEHOLDER);
        try {
          const respuesta = await consultarTablero(`/api/nucleo/explorer3d/capas/${archivo.id}`);
          const cuerpo = await respuesta.json();
          if (cancelado) return;
          if (!respuesta.ok) throw new Error(cuerpo?.error ?? `HTTP ${respuesta.status}`);

          const color = colorDeArchivo(archivo.indiceColor);
          const fuente = await GeoJsonDataSource.load(cuerpo.geojson, {
            clampToGround: false,
            stroke: color,
            fill: color.withAlpha(0.35),
            strokeWidth: 3,
          });
          if (cancelado) return;

          aplicarSimboloPunto(fuente, { color: () => color, tamano: TAMANO_PUNTO.archivo });
          aplicarSimboloArchivo(fuente, color);
          fuente.show = archivo.visible;
          await v.dataSources.add(fuente);
          if (cancelado) return;

          // Pudo haberse borrado mientras se bajaba: si ya no está reservada,
          // esta capa no va al visor.
          if (!fuentesArchivo.current.has(archivo.id)) {
            v.dataSources.remove(fuente, true);
            continue;
          }
          fuentesArchivo.current.set(archivo.id, fuente);
          v.scene.requestRender();
        } catch (error) {
          fuentesArchivo.current.delete(archivo.id);
          if (!cancelado) {
            log(`no se pudo dibujar la capa "${archivo.nombre}"`, error);
          }
        }
      }
    })();

    v.scene.requestRender();
    return () => {
      cancelado = true;
    };
  }, [archivos, listo]);

  /** Click y hover sobre los rasgos. */
  useEffect(() => {
    if (!listo || !visor.current) return;
    const v = visor.current;
    const manejador = v.screenSpaceEventHandler;

    /** A qué capa pertenece una entidad: se busca en qué DataSource está. */
    const ubicarEntidad = (entidad: Entity): Seleccion => {
      for (const [id, fuente] of fuentes.current) {
        if (fuente.entities.contains(entidad)) return seleccionDeEntidad(entidad, CAPAS_3D[id]);
      }
      for (const [id, fuente] of fuentesArchivo.current) {
        if (!fuente.entities.contains(entidad)) continue;
        const archivo = archivosRef.current.find((item) => item.id === id);
        return seleccionDeArchivo(entidad, id, archivo?.nombre ?? 'archivo');
      }
      return null;
    };

    manejador.setInputAction((movimiento: { position: Cartesian2 }) => {
      const elegido = v.scene.pick(movimiento.position);
      if (!defined(elegido) || !(elegido.id instanceof Object) || !('properties' in elegido.id)) {
        fijarSeleccion(null);
        return;
      }
      fijarSeleccion(ubicarEntidad(elegido.id as Entity));
    }, ScreenSpaceEventType.LEFT_CLICK);

    // Hover: sólo cambia el cursor y aclara el borde. No se cambia el color de
    // relleno a propósito — el color ES el dato (nivel, caudal, categoría) y
    // pisarlo al pasar el mouse haría dudar de lo que se está viendo.
    let resaltada: Entity | null = null;
    manejador.setInputAction((movimiento: { endPosition: Cartesian2 }) => {
      const elegido = v.scene.pick(movimiento.endPosition);
      const entidad =
        defined(elegido) && elegido.id instanceof Object && 'properties' in elegido.id
          ? (elegido.id as Entity)
          : null;

      if (resaltada && resaltada !== entidad && resaltada.point) {
        resaltada.point.outlineColor = new ConstantProperty(Color.BLACK.withAlpha(0.6));
        resaltada.point.outlineWidth = new ConstantProperty(1);
      }
      if (entidad && entidad.point) {
        entidad.point.outlineColor = new ConstantProperty(Color.fromCssColorString(COLOR_HOVER));
        entidad.point.outlineWidth = new ConstantProperty(3);
      }
      resaltada = entidad;
      v.canvas.style.cursor = entidad ? 'pointer' : 'default';
      v.scene.requestRender();
    }, ScreenSpaceEventType.MOUSE_MOVE);

    return () => {
      manejador.removeInputAction(ScreenSpaceEventType.LEFT_CLICK);
      manejador.removeInputAction(ScreenSpaceEventType.MOUSE_MOVE);
    };
  }, [listo, fijarSeleccion]);

  useImperativeHandle(
    mapa,
    () => ({
      reiniciarVista: () => {
        visor.current?.camera.flyTo({ destination: RECTANGULO_ARGENTINA, duration: 1.2 });
      },
      acercar: (factor: number) => {
        const v = visor.current;
        if (!v) return;
        const altura = v.camera.positionCartographic.height;
        // Zoom relativo: mover una distancia fija sirve a 500 m y no a 3.000 km.
        const paso = altura * (factor > 1 ? 0.4 : -0.7);
        v.camera.zoomIn(paso);
      },
      volarACapa: (capaId: string) => {
        const v = visor.current;
        const fuente = fuentes.current.get(capaId);
        if (!v || !fuente || fuente.entities.values.length === 0) return;
        void v.flyTo(fuente, { duration: 1.2 });
      },
      volarAArchivo: (archivoId: number) => {
        const v = visor.current;
        const fuente = fuentesArchivo.current.get(archivoId);
        if (!v || !fuente || fuente.entities.values.length === 0) return;
        void v.flyTo(fuente, { duration: 1.2 });
      },
    }),
    [],
  );

  /** Atajos de teclado (Paso 6.2). No se capturan si el foco está en un input. */
  useEffect(() => {
    const enTecla = (evento: KeyboardEvent) => {
      const destino = evento.target as HTMLElement | null;
      if (destino && ['INPUT', 'TEXTAREA', 'SELECT'].includes(destino.tagName)) return;
      const api = mapa.current;
      if (!api) return;
      if (evento.key === 'r' || evento.key === 'R' || evento.key === 'c' || evento.key === 'C') {
        api.reiniciarVista();
      } else if (evento.key === '+' || evento.key === '=') {
        api.acercar(2);
      } else if (evento.key === '-' || evento.key === '_') {
        api.acercar(0.5);
      }
    };
    window.addEventListener('keydown', enTecla);
    return () => window.removeEventListener('keydown', enTecla);
  }, [mapa]);

  return <div ref={contenedor} className="h-full w-full" />;
}
