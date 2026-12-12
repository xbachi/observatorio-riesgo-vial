'use client';

/**
 * Importador de KML/KMZ.
 *
 * El archivo se SUBE y queda guardado en `capas_usuario` (migración 120): está
 * la próxima vez que alguien abra la pantalla, y se va sólo si alguien lo
 * borra desde acá.
 *
 * Hasta el 2026-08-21 esto parseaba en el navegador y descartaba al recargar.
 * El motivo era de licencia —llegan archivos de terceros cuya redistribución
 * no siempre está permitida— y no desapareció, cambió de lugar: este dashboard
 * es INTERNO, subir un archivo acá no lo publica, y quien lo sube decide. Por
 * eso se pide confirmación antes de eliminar el archivo compartido.
 *
 * El parseo lo hace el SERVIDOR, no este componente: el navegador podría
 * mandar cualquier GeoJSON diciendo que salió de ese archivo. `procesador-kml`
 * corre en los dos lados justamente para poder moverlo de lado.
 *
 * Se publica cuántos `Placemark` quedaron afuera por no traer geometría: un
 * archivo de 900 puntos que dibuja 400 no es "un archivo de 400 puntos".
 */
import { formatearFecha, formatearFechaHora } from '@/lib/formato';
import { consultarTablero } from "@/lib/nucleo/consulta-tablero";
import { useCallback, useRef, useState } from 'react';
import { Crosshair, FileUp, Loader2, Trash2, Upload } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';

import { COLORES_ARCHIVO } from '../tokens-3d';
import { useCesium } from '../use-cesium-context';

export function ImportadorKML() {
  const {
    archivos, cargandoArchivos, errorArchivos, recargarArchivos, agregarArchivo, guardarVisibilidad,
    removerArchivo, mapa, errores, cargando, fijarError,
  } = useCesium();
  const entrada = useRef<HTMLInputElement | null>(null);
  const [confirmar, pedirConfirmacion] = useState<number | null>(null);
  const [informe, informar] = useState('');
  const [procesando, setProcesando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [arrastrando, setArrastrando] = useState(false);
  const [borrando, setBorrando] = useState<number | null>(null);

  const subir = useCallback(
    async (lista: FileList | File[]) => {
      if (procesando || cargandoArchivos || borrando !== null || errorArchivos) return;
      setProcesando(true);
      setError(null);
      informar('');
      const fallos: string[] = [];
      const mensajes: string[] = [];
      for (const archivo of Array.from(lista)) {
        const cuerpo = new FormData();
        cuerpo.append('archivo', archivo);
        try {
          const respuesta = await consultarTablero('/api/nucleo/explorer3d/capas', { method: 'POST', body: cuerpo });
          const datos = await respuesta.json();
          if (!respuesta.ok) {
            fallos.push(`${archivo.name} · ${datos?.error ?? 'No se pudo guardar.'}`);
            if (respuesta.status === 401) break;
            continue;
          }
          const guardada = agregarArchivo(datos.capa);
          if (!guardada) continue;
          if (datos.ya_existia) {
            mensajes.push(`${archivo.name} ya estaba guardado como ${guardada.nombre}.${guardada.visible ? '' : ' Activá la capa para verla.'}`);
          } else {
            mensajes.push(`Se guardó ${guardada.nombre}.`);
          }
          if (guardada.visible) mapa.current?.volarAArchivo(guardada.id);
        } catch {
          fallos.push(`${archivo.name} · Verificá en la lista si llegó a guardarse.`);
        }
      }
      informar(mensajes.join(' '));
      setError(fallos.join(' ') || null);
      setProcesando(false);
      if (entrada.current) entrada.current.value = '';
    },
    [agregarArchivo, mapa, procesando, cargandoArchivos, borrando, errorArchivos],
  );

  const borrar = useCallback(
    async (id: number, nombre: string) => {
      setBorrando(id);
      setError(null);
      try {
        await removerArchivo(id);
        informar(`Se eliminó ${nombre}.`);
        pedirConfirmacion(null);
      } catch (excepcion) {
        setError(
          excepcion instanceof Error
            ? excepcion.message
            : `No se pudo borrar "${nombre}"`,
        );
      } finally {
        setBorrando(null);
      }
    },
    [removerArchivo],
  );

  const ocupado = procesando || cargandoArchivos || borrando !== null;
  return (
    <div className="flex min-w-0 flex-col gap-3 [overflow-wrap:anywhere]">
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
          if (evento.dataTransfer.files.length > 0) void subir(evento.dataTransfer.files);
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
            if (archivos && archivos.length > 0) void subir(archivos);
          }}
        />
        <Button
          type="button"
          variant="secondary"
          size="sm"
          className="mt-3"
          disabled={ocupado || !!errorArchivos}
          onClick={() => entrada.current?.click()}
        >
          {procesando ? (
            <>
              <Loader2 className="size-3.5 animate-spin" />
              Subiendo…
            </>
          ) : (
            <>
              <Upload className="size-3.5" />
              Importar KML/KMZ
            </>
          )}
        </Button>
        <p className="mt-2 text-[11px] leading-snug text-muted-foreground">
          Los archivos quedan disponibles para todas las guardias del observatorio.
        </p>
      </div>

      {informe && <p role="status" className="text-xs">{informe}</p>}
      {error && <p role="alert" className="rounded-md bg-muted p-2 text-xs text-foreground">{error}</p>}
      {errorArchivos && (
        <p role="alert" className="rounded-md bg-muted p-2 text-xs">
          {errorArchivos}{' '}
          <button type="button" className="underline" disabled={ocupado} onClick={() => void recargarArchivos()}>
            Reintentar lista
          </button>
        </p>
      )}

      {cargandoArchivos ? (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="size-3.5 animate-spin" />
          Buscando capas guardadas…
        </p>
      ) : errorArchivos ? null : archivos.length === 0 ? (
        <p className="text-xs text-muted-foreground">Todavía no subiste ningún archivo.</p>
      ) : (
        <ul className="flex flex-col gap-2">
          {archivos.map((archivo) => (
            <li
              key={archivo.id}
              className="flex min-w-0 flex-wrap items-start gap-2 rounded-md border border-border/60 p-2"
            >
              <Checkbox
                aria-label={`Mostrar ${archivo.nombre}`}
                checked={archivo.visible}
                disabled={ocupado || cargando[`guardar-${archivo.id}`]}
                onCheckedChange={(visible) => void guardarVisibilidad(archivo.id, visible)}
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
                    {archivo.cantidad.toLocaleString('es-AR')} {archivo.cantidad === 1 ? 'rasgo' : 'rasgos'}
                  </Badge>
                  <span className="text-[11px] uppercase text-muted-foreground">
                    {archivo.formato}
                  </span>
                  <span
                    className="text-[11px] text-muted-foreground"
                    title={formatearFechaHora(archivo.subidoEn) + ' ART'}
                  >
                    {formatearFecha(archivo.subidoEn)}
                  </span>
                  {archivo.descartados > 0 ? (
                    <span
                      className="text-[11px] text-foreground"
                      title="Placemarks del archivo que no traían coordenadas utilizables"
                    >
                      {archivo.descartados} sin geometría
                    </span>
                  ) : null}
                </div>
              </div>
              <button
                type="button"
                aria-label={`Encuadrar ${archivo.nombre}`}
                title="Encuadrar"
                className="flex size-8 items-center justify-center rounded text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40"
                disabled={!archivo.visible || Boolean(errores[`archivo-${archivo.id}`])}
                onClick={() => mapa.current?.volarAArchivo(archivo.id)}
              >
                <Crosshair className="size-3.5" />
              </button>
              <button
                type="button"
                title="Eliminar capa"
                aria-label={`Eliminar ${archivo.nombre}`}
                aria-expanded={confirmar === archivo.id}
                className="flex size-8 items-center justify-center rounded text-muted-foreground hover:bg-accent hover:text-destructive disabled:opacity-40"
                disabled={ocupado || cargando[`guardar-${archivo.id}`]}
                onClick={() => pedirConfirmacion(confirmar === archivo.id ? null : archivo.id)}
              >
                {borrando === archivo.id ? (
                  <Loader2 className="size-3.5 animate-spin" />
                ) : (
                  <Trash2 className="size-3.5" />
                )}
              </button>
              {cargando[`archivo-${archivo.id}`] && <p role="status" className="w-full text-xs">Dibujando capa…</p>}
              {archivo.visible && errores[`archivo-${archivo.id}`] && (
                <p role="alert" className="w-full text-xs">{errores[`archivo-${archivo.id}`]}{' '}
                  <button type="button" className="underline" onClick={() => mapa.current?.reintentarCapas()}>
                    Reintentar dibujo
                  </button>
                </p>
              )}
              {errores[`guardar-${archivo.id}`] && (
                <p role="alert" className="w-full text-xs">{errores[`guardar-${archivo.id}`]}{' '}
                  <button type="button" className="underline" disabled={ocupado}
                    onClick={() => { fijarError(`guardar-${archivo.id}`, null); void recargarArchivos(); }}>
                    Actualizar lista
                  </button>
                </p>
              )}
              {confirmar === archivo.id && (
                <div role="group" aria-label="Confirmación de borrado" className="flex w-full flex-wrap gap-2 border-t pt-2">
                  <p className="text-xs">Se eliminará {archivo.nombre} para todas las guardias. No se puede deshacer.</p>
                  <Button size="sm" type="button" variant="outline" disabled={ocupado}
                    onClick={() => pedirConfirmacion(null)}>Cancelar</Button>
                  <Button size="sm" type="button" variant="destructive"
                    disabled={ocupado || cargando[`guardar-${archivo.id}`]}
                    onClick={() => void borrar(archivo.id, archivo.nombre)}>Eliminar capa</Button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
