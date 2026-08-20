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
import {
  createContext,
  useCallback,
  useContext,
  useMemo,
  useRef,
  useState,
  type RefObject,
} from 'react';

import { capasIniciales } from './capas-3d';

/** Un KML/KMZ que el usuario subió en esta sesión. Nada de esto se persiste. */
export type ArchivoCargado = {
  id: string;
  nombre: string;
  /** Rasgos con geometría utilizable. */
  cantidad: number;
  /** `Placemark` que el archivo traía pero no se pudieron dibujar. */
  descartados: number;
  formato: 'kml' | 'kmz';
  visible: boolean;
  /** Índice en la paleta rotativa, para que el color no cambie al remover otro. */
  indiceColor: number;
  bbox: [number, number, number, number] | null;
};

export type Seleccion = {
  capaId: string;
  titulo: string;
  campos: { etiqueta: string; valor: string }[];
} | null;

/** API imperativa que el mapa expone y el panel invoca. */
export type ApiMapa3D = {
  volarACapa: (capaId: string) => void;
  volarAArchivo: (archivoId: string) => void;
  /** `factor > 1` acerca, `< 1` aleja. */
  acercar: (factor: number) => void;
  reiniciarVista: () => void;
  /**
   * Mete en el visor un GeoJSON ya parseado por el importador. El GeoJSON no
   * pasa por el estado de React: son megabytes de coordenadas que ningún
   * render necesita leer.
   */
  cargarArchivo: (id: string, geojson: unknown, indiceColor: number) => Promise<void>;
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
  agregarArchivo: (archivo: Omit<ArchivoCargado, 'visible'>) => void;
  alternarArchivo: (id: string) => void;
  removerArchivo: (id: string) => void;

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
  const [seleccion, setSeleccion] = useState<Seleccion>(null);

  const mapa = useRef<ApiMapa3D | null>(null);

  const alternarCapa = useCallback((id: string) => {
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

  const agregarArchivo = useCallback((archivo: Omit<ArchivoCargado, 'visible'>) => {
    setArchivos((previo) => [...previo, { ...archivo, visible: true }]);
  }, []);

  const alternarArchivo = useCallback((id: string) => {
    setArchivos((previo) =>
      previo.map((archivo) =>
        archivo.id === id ? { ...archivo, visible: !archivo.visible } : archivo,
      ),
    );
  }, []);

  const removerArchivo = useCallback((id: string) => {
    setArchivos((previo) => previo.filter((archivo) => archivo.id !== id));
    // La selección puede estar apuntando a una entidad del archivo que se va.
    setSeleccion((previo) => (previo && previo.capaId === id ? null : previo));
  }, []);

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
      agregarArchivo,
      alternarArchivo,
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
      agregarArchivo,
      alternarArchivo,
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
