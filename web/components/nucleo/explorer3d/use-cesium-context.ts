'use client';

/**
 * Estado compartido del explorador 3D.
 *
 * Qué vive acá y qué no: acá vive lo que el panel necesita LEER (qué capas
 * están prendidas, con cuánta opacidad, qué archivos se cargaron, qué entidad
 * está seleccionada). El `Viewer` de Cesium NO vive acá — es un objeto
 * imperativo, mutable y enorme, y meterlo en el estado de React lo haría
 * participar de cada render. El mapa expone su API por `ref`, igual que
 * `mapa-nucleo.tsx`, y este contexto sólo guarda esa referencia.
 */
import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react';

import { capasIniciales } from './capas-3d';

const RUTA_CAPAS = '/api/nucleo/explorer3d/capas';

/**
 * Un KML/KMZ guardado en `capas_usuario` (migración 120).
 *
 * Persiste: sobrevive a recargar la página y a cerrar el navegador. El GeoJSON
 * NO viaja acá — son megabytes y ningún render lo necesita; el mapa lo pide por
 * separado a `/capas/{id}` cuando le toca dibujarlo.
 */
export type ArchivoCargado = {
  id: number;
  nombre: string;
  /** Rasgos con geometría utilizable. */
  cantidad: number;
  /** `Placemark` que el archivo traía pero no se pudieron dibujar. */
  descartados: number;
  formato: 'kml' | 'kmz';
  visible: boolean;
  /** Índice en la paleta, asignado al subir y estable para siempre. */
  indiceColor: number;
  bbox: [number, number, number, number] | null;
  subidoEn: string;
};

/** Lo que devuelve la API, en snake_case como sale de Postgres. */
type CapaApi = {
  id: number;
  nombre: string;
  formato: 'kml' | 'kmz';
  cantidad: number;
  descartados: number;
  bbox: [number, number, number, number] | null;
  indice_color: number;
  visible: boolean;
  subido_en: string;
};

function deApi(capa: CapaApi): ArchivoCargado {
  return {
    id: capa.id,
    nombre: capa.nombre,
    cantidad: capa.cantidad,
    descartados: capa.descartados,
    formato: capa.formato,
    visible: capa.visible,
    indiceColor: capa.indice_color,
    bbox: capa.bbox,
    subidoEn: capa.subido_en,
  };
}

export type Seleccion = {
  capaId: string | number;
  titulo: string;
  campos: { etiqueta: string; valor: string }[];
} | null;

/** API imperativa que el mapa expone y el panel invoca. */
export type ApiMapa3D = {
  reintentarCapas: () => void;
  volarACapa: (capaId: string) => void;
  volarAArchivo: (archivoId: number) => void;
  /** `factor > 1` acerca, `< 1` aleja. */
  acercar: (factor: number) => void;
  reiniciarVista: () => void;
};

export type EstadoCesium = {
  capasVisibles: Record<string, boolean>;
  alternarCapa: (id: string) => void;
  opacidades: Record<string, number>;
  fijarOpacidad: (id: string, valor: number) => void;
  conteos: Record<string, number>;
  fijarConteo: (id: string, valor: number) => void;
  errores: Record<string, string>;
  fijarError: (id: string, mensaje: string | null) => void;
  cargando: Record<string, boolean>;
  fijarCargando: (id: string, valor: boolean) => void;

  archivos: ArchivoCargado[];
  cargandoArchivos: boolean;
  errorArchivos: string | null;
  /** Reemplaza la lista con lo que hay guardado. Se llama al montar. */
  recargarArchivos: () => Promise<void>;
  /** Suma al estado una capa recién subida (la API ya la persistió). */
  agregarArchivo: (capa: unknown) => ArchivoCargado | null;
  guardarVisibilidad: (id: number, visible: boolean) => Promise<void>;
  /** Borra la capa de la base. No hay deshacer. */
  removerArchivo: (id: number) => Promise<void>;

  seleccion: Seleccion;
  fijarSeleccion: (valor: Seleccion) => void;

  mapa: RefObject<ApiMapa3D | null>;
};

const ContextoCesium = createContext<EstadoCesium | null>(null);

export function useEstadoCesium(): EstadoCesium {
  const [capasVisibles, setCapasVisibles] = useState<Record<string, boolean>>(() => capasIniciales());
  const [opacidades, setOpacidades] = useState<Record<string, number>>({});
  const [conteos, setConteos] = useState<Record<string, number>>({});
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [cargando, setCargando] = useState<Record<string, boolean>>({});
  const [archivos, setArchivos] = useState<ArchivoCargado[]>([]);
  const [cargandoArchivos, setCargandoArchivos] = useState(true);
  const [errorArchivos, setErrorArchivos] = useState<string | null>(null);
  const [seleccion, setSeleccion] = useState<Seleccion>(null);

  const mapa = useRef<ApiMapa3D | null>(null);

  const alternarCapa = useCallback((id: string) => {
    setSeleccion((actual) => actual?.capaId === id ? null : actual);
    setCapasVisibles((previo) => ({ ...previo, [id]: !previo[id] }));
  }, []);

  const fijarOpacidad = useCallback((id: string, valor: number) => {
    setOpacidades((previo) => ({ ...previo, [id]: valor }));
  }, []);

  const fijarConteo = useCallback((id: string, valor: number) => {
    setConteos((previo) => ({ ...previo, [id]: valor }));
  }, []);

  const fijarError = useCallback((id: string, mensaje: string | null) => {
    setErrores((previo) => {
      if (mensaje === null) {
        if (!(id in previo)) return previo;
        const copia = { ...previo };
        delete copia[id];
        return copia;
      }
      return { ...previo, [id]: mensaje };
    });
  }, []);

  const fijarCargando = useCallback((id: string, valor: boolean) => {
    setCargando((previo) => ({ ...previo, [id]: valor }));
  }, []);

  const peticion = useRef(0);
  const recargarArchivos = useCallback(async () => {
    const numero = ++peticion.current;
    setCargandoArchivos(true);
    try {
      const respuesta = await consultarTablero(RUTA_CAPAS);
      const cuerpo = await respuesta.json();
      if (numero !== peticion.current) return;
      if (!respuesta.ok) throw new Error(cuerpo?.error ?? `HTTP ${respuesta.status}`);
      setArchivos((cuerpo.capas as CapaApi[]).map(deApi));
      setErrorArchivos(null);
    } catch {
      if (numero === peticion.current) setErrorArchivos('No se pudieron leer las capas guardadas.');
    } finally {
      if (numero === peticion.current) setCargandoArchivos(false);
    }
  }, []);

  const agregarArchivo = useCallback((capa: unknown) => {
    const archivo = deApi(capa as CapaApi);
    setArchivos((previo) => {
      // Subir dos veces el mismo archivo devuelve la capa que ya estaba (el
      // hash es único): se reemplaza en vez de duplicar la fila del panel.
      const sinRepetido = previo.filter((item) => item.id !== archivo.id);
      return [archivo, ...sinRepetido];
    });
    return archivo;
  }, []);

  // La casilla envía el valor que pidió el usuario. Leer el valor anterior
  // desde un actualizador de React daba resultados distintos según el render.
  const guardarVisibilidad = useCallback(async (id: number, visible: boolean) => {
    const clave = `guardar-${id}`;
    fijarCargando(clave, true);
    fijarError(clave, null);
    try {
      const respuesta = await consultarTablero(`${RUTA_CAPAS}/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ visible }),
      });
      if (!respuesta.ok) throw Error();
      const cambio = await respuesta.json();
      if (cambio.id !== id || cambio.visible !== visible) throw Error();
      setArchivos((previo) => previo.map((a) => a.id === id ? { ...a, visible } : a));
      if (!visible) setSeleccion((previo) => previo?.capaId === id ? null : previo);
    } catch {
      fijarError(clave, 'No se pudo confirmar la visibilidad. Actualizá la lista o reintentá.');
    } finally {
      fijarCargando(clave, false);
    }
  }, [fijarCargando, fijarError]);

  const removerArchivo = useCallback(async (id: number) => {
    // Acá NO se es optimista: borrar no tiene deshacer. Primero se confirma que
    // la base lo borró, después se saca de la pantalla.
    const respuesta = await consultarTablero(`${RUTA_CAPAS}/${id}`, { method: 'DELETE' });
    if (!respuesta.ok) {
      const cuerpo = await respuesta.json().catch(() => null);
      throw new Error(cuerpo?.error ?? `no se pudo borrar (HTTP ${respuesta.status})`);
    }
    setArchivos((previo) => previo.filter((archivo) => archivo.id !== id));
    // La selección puede estar apuntando a una entidad del archivo que se va.
    setSeleccion((previo) => (previo && previo.capaId === id ? null : previo));
  }, []);

  // Lo guardado se trae una vez, al montar.
  useEffect(() => {
    void recargarArchivos();
  }, [recargarArchivos]);

  return useMemo(
    () => ({
      capasVisibles,
      alternarCapa,
      opacidades,
      fijarOpacidad,
      conteos,
      fijarConteo,
      errores,
      fijarError,
      cargando,
      fijarCargando,
      archivos,
      cargandoArchivos,
      errorArchivos,
      recargarArchivos,
      agregarArchivo,
      guardarVisibilidad,
      removerArchivo,
      seleccion,
      fijarSeleccion: setSeleccion,
      mapa,
    }),
    [
      capasVisibles,
      alternarCapa,
      opacidades,
      fijarOpacidad,
      conteos,
      fijarConteo,
      errores,
      fijarError,
      cargando,
      fijarCargando,
      archivos,
      cargandoArchivos,
      errorArchivos,
      recargarArchivos,
      agregarArchivo,
      guardarVisibilidad,
      removerArchivo,
      seleccion,
    ],
  );
}

export const ProveedorCesium = ContextoCesium.Provider;

export function useCesium(): EstadoCesium {
  const contexto = useContext(ContextoCesium);
  if (!contexto) {
    throw new Error('useCesium se usó fuera de <Explorador3D />');
  }
  return contexto;
}
