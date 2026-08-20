'use client';

/**
 * Importador de KML/KMZ.
 *
 * El archivo se parsea EN EL NAVEGADOR y no se sube a ningún lado: el
 * Observatorio recibe archivos de terceros con datos que no siempre se pueden
 * redistribuir (`sources.reuso_comercial`), y mandarlos al servidor los
 * volvería parte del sistema sin que nadie lo haya decidido. Se miran y se
 * descartan al recargar la página.
 *
 * `procesarKML` devuelve además cuántos `Placemark` quedaron afuera por no
 * traer geometría utilizable. Ese número se muestra: un archivo de 900 puntos
 * que dibuja 400 no es "un archivo de 400 puntos".
 */
import { useCallback, useRef, useState } from 'react';
import { Crosshair, FileUp, Loader2, Trash2, Upload } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';

import { procesarKML } from '@/lib/procesamiento/procesador-kml';
import { COLORES_ARCHIVO } from '../tokens-3d';
import { useCesium } from '../use-cesium-context';

export function ImportadorKML() {
  const { archivos, agregarArchivo, alternarArchivo, removerArchivo, mapa } = useCesium();
  const entrada = useRef<HTMLInputElement | null>(null);
  const [procesando, setProcesando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  /** Crece siempre, para que quitar un archivo no le cambie el color a otro. */
  const contador = useRef(0);

  const procesar = useCallback(
    async (lista: FileList | File[]) => {
      const api = mapa.current;
      if (!api) {
        setError('El visor 3D todavía no terminó de cargar');
        return;
      }

      setProcesando(true);
      setError(null);
      try {
        for (const archivo of Array.from(lista)) {
          const resultado = await procesarKML(archivo);
          if (resultado.cantidad === 0) {
            // Un archivo sin ninguna geometría utilizable no se agrega: dejaría
            // una fila prendida en el panel que no dibuja nada.
            throw new Error(
              `"${archivo.name}" no trajo ninguna geometría utilizable` +
                (resultado.descartados > 0
                  ? ` (${resultado.descartados} rasgos sin coordenadas válidas)`
                  : ''),
            );
          }

          const id = `archivo-${contador.current}-${archivo.name}`;
          const indiceColor = contador.current;
          contador.current += 1;

          await api.cargarArchivo(id, resultado.geojson, indiceColor);
          agregarArchivo({
            id,
            nombre: archivo.name,
            cantidad: resultado.cantidad,
            descartados: resultado.descartados,
            formato: resultado.formato,
            bbox: resultado.bbox,
            indiceColor,
          });
          api.volarAArchivo(id);
        }
      } catch (excepcion) {
        setError(excepcion instanceof Error ? excepcion.message : 'No se pudo leer el archivo');
      } finally {
        setProcesando(false);
        if (entrada.current) entrada.current.value = '';
      }
    },
    [agregarArchivo, mapa],
  );

  return (
    <div className="flex flex-col gap-3">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
        Archivos cargados
      </h3>

      <div
        onDragOver={(evento) => {
          evento.preventDefault();
          setArrastrando(true);
        }}
        onDragLeave={() => setArrastrando(false)}
        onDrop={(evento) => {
          evento.preventDefault();
          setArrastrando(false);
          if (evento.dataTransfer.files.length > 0) void procesar(evento.dataTransfer.files);
        }}
        className={`rounded-md border border-dashed p-4 text-center transition-colors ${
          arrastrando ? 'border-primary bg-primary/5' : 'border-border/70'
        }`}
      >
        <FileUp className="mx-auto size-5 text-muted-foreground" />
        <p className="mt-2 text-xs text-muted-foreground">Arrastrá un .kml o .kmz acá</p>
        <input
          ref={entrada}
          type="file"
          accept=".kml,.kmz"
          multiple
          className="hidden"
          onChange={(evento) => {
            const archivos = evento.currentTarget.files;
            if (archivos && archivos.length > 0) void procesar(archivos);
          }}
        />
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="mt-3"
          disabled={procesando}
          onClick={() => entrada.current?.click()}
        >
          {procesando ? (
            <>
              <Loader2 className="size-3.5 animate-spin" />
              Procesando…
            </>
          ) : (
            <>
              <Upload className="size-3.5" />
              Importar KML/KMZ
            </>
          )}
        </Button>
        <p className="mt-2 text-[11px] leading-snug text-muted-foreground">
          El archivo se lee en el navegador. No se sube ni se guarda.
        </p>
      </div>

      {error ? (
        <p className="rounded-md bg-destructive/10 p-2 text-xs text-destructive">{error}</p>
      ) : null}

      {archivos.length === 0 ? (
        <p className="text-xs text-muted-foreground">Todavía no importaste ningún archivo.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {archivos.map((archivo) => (
            <li
              key={archivo.id}
              className="flex items-start gap-2 rounded-md border border-border/60 p-2"
            >
              <Checkbox
                checked={archivo.visible}
                onCheckedChange={() => alternarArchivo(archivo.id)}
                className="mt-0.5"
              />
              <span
                aria-hidden
                className="mt-1 size-2.5 shrink-0 rounded-full ring-1 ring-black/30"
                style={{
                  backgroundColor: COLORES_ARCHIVO[archivo.indiceColor % COLORES_ARCHIVO.length],
                }}
              />
              <div className="min-w-0 flex-1">
                <p className="truncate text-xs font-medium" title={archivo.nombre}>
                  {archivo.nombre}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  <Badge variant="secondary" className="tabular-nums">
                    {archivo.cantidad.toLocaleString('es-AR')} rasgos
                  </Badge>
                  <span className="text-[11px] uppercase text-muted-foreground">
                    {archivo.formato}
                  </span>
                  {archivo.descartados > 0 ? (
                    <span
                      className="text-[11px] text-amber-600 dark:text-amber-500"
                      title="Placemarks del archivo que no traían coordenadas utilizables"
                    >
                      {archivo.descartados} sin geometría
                    </span>
                  ) : null}
                </div>
              </div>
              <button
                type="button"
                title="Encuadrar"
                className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40"
                disabled={!archivo.visible}
                onClick={() => mapa.current?.volarAArchivo(archivo.id)}
              >
                <Crosshair className="size-3.5" />
              </button>
              <button
                type="button"
                title="Quitar"
                className="rounded p-1 text-muted-foreground hover:bg-accent hover:text-destructive"
                onClick={() => removerArchivo(archivo.id)}
              >
                <Trash2 className="size-3.5" />
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
