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
import { tieneWebGL2 } from '@/lib/nucleo/webgl';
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
  alFallar: (fallo: boolean) => void;
  /** Se llama cuando la cámara se mueve, para el indicador de rumbo/inclinación. */
  alCambiarCamara?: (pitch: number, heading: number) => void;
};

export function Mapa3D({ alCambiarCamara, alFallar }: PropsMapa3D) {
  const contenedor = useRef<HTMLDivElement | null>(null);
  const visor = useRef<Viewer | null>(null);
  /** DataSources de las capas del catálogo, por id de capa. */
  const fuentes = useRef<Map<string, DataSource>>(new Map());
  /** DataSources de las capas guardadas, por id de `capas_usuario`. */
  const fuentesArchivo = useRef<Map<number, DataSource>>(new Map());
  const descargas = useRef(new Map<number, AbortController>());
  const porEncuadrar = useRef<number | null>(null);
  const [intento, reintentar] = useState(0);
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
    if (!tieneWebGL2()) {
      alFallar(true);
      return;
    }
    let v: Viewer;
    try {
      inicializarCesium();

      v = new Viewer(contenedor.current, {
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
        showRenderLoopErrors: false,
      });
    } catch {
      alFallar(true);
      return;
    }
    const errorRender = () => alFallar(true);
    v.scene.renderError.addEventListener(errorRender);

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
    const enCurso = descargas.current;

    return () => {
      v.camera.changed.removeEventListener(avisarCamara);
      v.scene.renderError.removeEventListener(errorRender);
      for (const controlador of enCurso.values()) controlador.abort();
      enCurso.clear();
      v.destroy();
      visor.current = null;
      fuentesAlMontar.clear();
      archivosAlMontar.clear();
    };
  }, [alFallar]);

  // El efecto de carga necesita leer la visibilidad SIN volver a correr cuando
  // cambia (volvería a bajar todo).
  const capasVisiblesRef = useRef(capasVisibles);
  capasVisiblesRef.current = capasVisibles;
  const opacidadesRef = useRef(opacidades);
  opacidadesRef.current = opacidades;

  /** Baja cada capa del catálogo y la agrega al visor. */
  useEffect(() => {
    if (!listo || !visor.current) return;
    const v = visor.current;
    const c = new AbortController();
    // Una fuente que demora o no está instalada no bloquea a las demás.
    for (const id of ORDEN_CAPAS) {
      if (fuentes.current.has(id)) continue;
      const capa = CAPAS_3D[id];
      fijarCargando(id, true);
      void (async () => {
        try {
          const respuesta = await consultarTablero(capa.endpoint, {
            signal: AbortSignal.any([c.signal, AbortSignal.timeout(45000)]),
          });
          if (!respuesta.ok) {
            fijarError(id, respuesta.status === 404 ? 'La capa todavía no tiene datos disponibles.' :
              'No se pudo consultar la fuente.');
            fijarConteo(id, 0);
            return;
          }
          const fuente = await GeoJsonDataSource.load(await respuesta.json(), { clampToGround: false });
          if (c.signal.aborted) return;
          aplicarSimboloPunto(fuente, {
            color: (e) => capa.colorDeEntidad(e).withAlpha(opacidadesRef.current[id] ?? 1),
            tamano: capa.tamano,
          });
          fuente.show = capasVisiblesRef.current[id] ?? capa.visiblePorDefecto;
          await v.dataSources.add(fuente);
          if (c.signal.aborted) {
            if (!v.isDestroyed()) v.dataSources.remove(fuente, true);
            return;
          }
          fuentes.current.set(id, fuente);
          fijarConteo(id, fuente.entities.values.length);
          fijarError(id, null);
          v.scene.requestRender();
        } catch {
          if (c.signal.aborted) return;
          fijarError(id, 'No se pudo dibujar la capa.');
          fijarConteo(id, 0);
        } finally {
          if (!c.signal.aborted) fijarCargando(id, false);
        }
      })();
    }
    return () => c.abort();
  }, [listo, intento, fijarCargando, fijarConteo, fijarError]);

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
    const vigentes = new Map(archivos.map((a) => [a.id, a]));
    for (const [id, fuente] of fuentesArchivo.current) {
      const archivo = vigentes.get(id);
      if (!archivo) {
        v.dataSources.remove(fuente, true);
        fuentesArchivo.current.delete(id);
      } else {
        fuente.show = archivo.visible;
      }
    }

    // Una descarga pertenece a su archivo. Agregar o cambiar otra capa no la
    // cancela ni deja una reserva permanente que impida nuevos intentos.
    for (const [id, c] of descargas.current) {
      if (vigentes.get(id)?.visible) continue;
      c.abort();
      descargas.current.delete(id);
      fijarCargando(`archivo-${id}`, false);
    }
    if (porEncuadrar.current && !vigentes.get(porEncuadrar.current)?.visible) porEncuadrar.current = null;

    for (const archivo of archivos) {
      const { id } = archivo;
      if (!archivo.visible || fuentesArchivo.current.has(id) || descargas.current.has(id)) continue;
      const c = new AbortController();
      descargas.current.set(id, c);
      const clave = `archivo-${id}`;
      fijarCargando(clave, true);
      fijarError(clave, null);
      void (async () => {
        try {
          const respuesta = await consultarTablero(`/api/nucleo/explorer3d/capas/${id}`, {
            signal: AbortSignal.any([c.signal, AbortSignal.timeout(60000)]),
          });
          if (!respuesta.ok) throw Error();
          const cuerpo = await respuesta.json();
          if (c.signal.aborted) return;
          const color = colorDeArchivo(archivo.indiceColor);
          const fuente = await GeoJsonDataSource.load(cuerpo.geojson, {
            clampToGround: false, stroke: color, fill: color.withAlpha(0.35), strokeWidth: 3,
          });
          if (c.signal.aborted) return;
          aplicarSimboloPunto(fuente, { color: () => color, tamano: TAMANO_PUNTO.archivo });
          aplicarSimboloArchivo(fuente, color);
          await v.dataSources.add(fuente);
          if (c.signal.aborted) {
            if (!v.isDestroyed()) v.dataSources.remove(fuente, true);
            return;
          }
          fuentesArchivo.current.set(id, fuente);
          v.scene.requestRender();
          if (porEncuadrar.current === id) {
            porEncuadrar.current = null;
            void v.flyTo(fuente, { duration: 1.2 });
          }
        } catch {
          if (!c.signal.aborted) fijarError(clave, 'No se pudo mostrar el archivo guardado.');
        } finally {
          if (descargas.current.get(id) === c) {
            descargas.current.delete(id);
            fijarCargando(clave, false);
          }
        }
      })();
    }
    v.scene.requestRender();
  }, [archivos, listo, intento, fijarCargando, fijarError]);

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
      reintentarCapas: () => reintentar((n) => n + 1),
      volarACapa: (capaId: string) => {
        const v = visor.current;
        const fuente = fuentes.current.get(capaId);
        if (!v || !fuente || fuente.entities.values.length === 0) return;
        void v.flyTo(fuente, { duration: 1.2 });
      },
      volarAArchivo: (archivoId: number) => {
        const v = visor.current;
        const fuente = fuentesArchivo.current.get(archivoId);
        if (!v || !fuente) {
          porEncuadrar.current = archivoId;
          return;
        }
        porEncuadrar.current = null;
        if (fuente.entities.values.length === 0) return;
        void v.flyTo(fuente, { duration: 1.2 });
      },
    }),
    [],
  );

  /** Atajos de teclado (Paso 6.2). No se capturan si el foco está en un input. */
  useEffect(() => {
    const enTecla = (evento: KeyboardEvent) => {
      if (evento.defaultPrevented || evento.altKey || evento.ctrlKey || evento.metaKey) return;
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
