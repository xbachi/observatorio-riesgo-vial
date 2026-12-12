'use client';

/**
 * Panel de capas: qué está prendido, con cuánta opacidad y cuántos rasgos trae.
 *
 * El conteo no es decorativo. Una capa prendida, sin error y con 0 rasgos es
 * una afirmación distinta de una capa que falló: la primera dice "la fuente no
 * tiene nada ahora", la segunda dice "no pudimos mirar". El badge y el cartel
 * de error las mantienen separadas.
 */
import { useId } from 'react';
import { AlertTriangle, Crosshair, Loader2 } from 'lucide-react';

import { Badge } from '@/components/ui/badge';
import { Checkbox } from '@/components/ui/checkbox';
import { Label } from '@/components/ui/label';
import { Separator } from '@/components/ui/separator';

import { CAPAS_3D, NOMBRE_GRUPO, ORDEN_CAPAS, type GrupoCapa } from '../capas-3d';
import { useCesium } from '../use-cesium-context';

const GRUPOS: GrupoCapa[] = ['hidrologia', 'servicios'];

export function SelectorCapas3D() {
  const panel = useId();
  const {
    capasVisibles,
    alternarCapa,
    opacidades,
    fijarOpacidad,
    conteos,
    errores,
    cargando,
    mapa,
  } = useCesium();

  return (
    <div className="flex flex-col gap-4">
      {GRUPOS.map((grupo) => {
        const ids = ORDEN_CAPAS.filter((id) => CAPAS_3D[id].grupo === grupo);
        if (ids.length === 0) return null;

        return (
          <section key={grupo} className="flex flex-col gap-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
              {NOMBRE_GRUPO[grupo]}
            </h3>

            {ids.map((id) => {
              const capa = CAPAS_3D[id];
              const visible = capasVisibles[id] ?? false;
              const opacidad = opacidades[id] ?? 1;
              const conteo = conteos[id];
              const error = errores[id];
              const enCurso = cargando[id];

              return (
                <div key={id} className="rounded-md border border-border/60 p-3">
                  <div className="flex items-start gap-2">
                    <Checkbox
                      id={`${panel}-capa-${id}`}
                      checked={visible}
                      onCheckedChange={() => alternarCapa(id)}
                      disabled={Boolean(error)}
                      className="mt-0.5"
                    />
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2">
                        <Label htmlFor={`${panel}-capa-${id}`} className="cursor-pointer text-sm font-medium">
                          {capa.nombre}
                        </Label>
                        {enCurso ? (
                          <Loader2 className="size-3.5 animate-spin text-muted-foreground" />
                        ) : conteo !== undefined && !error ? (
                          <Badge variant="secondary" className="tabular-nums">
                            {conteo.toLocaleString('es-AR')}
                          </Badge>
                        ) : null}
                        <button
                          type="button"
                          title="Encuadrar esta capa"
                          aria-label={`Encuadrar ${capa.nombre}`}
                          className="ml-auto rounded p-1 text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-40"
                          disabled={!visible || Boolean(error) || !conteo}
                          onClick={() => mapa.current?.volarACapa(id)}
                        >
                          <Crosshair className="size-3.5" />
                        </button>
                      </div>

                      <p className="mt-1 text-xs leading-snug text-muted-foreground">
                        {capa.descripcion}
                      </p>

                      {error ? (
                        <div className="mt-2 flex items-start gap-1.5 text-xs text-foreground">
                          <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                          <p className="min-w-0 break-words">{error}{' '}
                            <button type="button" className="underline underline-offset-2" disabled={enCurso}
                              aria-label={`Reintentar ${capa.nombre}`} onClick={() => mapa.current?.reintentarCapas()}>
                              Reintentar
                            </button>
                          </p>
                        </div>
                      ) : null}

                      {visible && !error ? (
                        <>
                          <ul className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
                            {capa.leyenda.map((entrada) => (
                              <li
                                key={entrada.etiqueta}
                                className="flex items-center gap-1.5 text-[11px] text-muted-foreground"
                              >
                                <span
                                  aria-hidden
                                  className="size-2.5 rounded-full ring-1 ring-black/30"
                                  style={{ backgroundColor: entrada.color }}
                                />
                                {entrada.etiqueta}
                              </li>
                            ))}
                          </ul>

                          <div className="mt-2 flex items-center gap-2">
                            <Label
                              htmlFor={`${panel}-opacidad-${id}`}
                              className="text-[11px] text-muted-foreground"
                            >
                              Opacidad
                            </Label>
                            <input
                              id={`${panel}-opacidad-${id}`}
                              type="range"
                              min={0.1}
                              max={1}
                              step={0.05}
                              value={opacidad}
                              onChange={(evento) =>
                                fijarOpacidad(id, Number(evento.currentTarget.value))
                              }
                              className="h-1 flex-1 cursor-pointer accent-primary"
                            />
                            <span className="w-8 text-right text-[11px] tabular-nums text-muted-foreground">
                              {Math.round(opacidad * 100)}%
                            </span>
                          </div>
                        </>
                      ) : null}
                    </div>
                  </div>
                </div>
              );
            })}
            <Separator className="last:hidden" />
          </section>
        );
      })}
    </div>
  );
}
