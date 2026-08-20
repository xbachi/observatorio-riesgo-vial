'use client';

import type { ReactNode, RefObject } from 'react';
import { ChevronDown, ClipboardList, Eye, Filter, Search, X } from 'lucide-react';

import { GlifoSeveridad, SimboloSituacion } from '@/components/nucleo/comunes';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Separator } from '@/components/ui/separator';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import type { CategoriaAmenaza, FiltrosEventos as FiltrosEventosValor, Severidad, Situacion } from '@/data';
import { ETIQUETA_CATEGORIA, ETIQUETA_SEVERIDAD, ETIQUETA_SITUACION, SEVERIDADES, SITUACIONES } from '@/data';

/**
 * VENCIDO y REVOCADO no se ofrecen como filtro porque no pueden estar en la
 * pantalla: la instantánea trae sólo lo que está pasando (ver
 * `EVENTOS_VIGENTES` en `lib/nucleo/consultas-nucleo.ts`). Un chip que siempre
 * devuelve cero no es un filtro, es una trampa — se prueba, no pasa nada, y a
 * partir de ahí no se confía en los otros.
 *
 * Se derivan de `SITUACIONES` en vez de escribirse a mano para que una
 * situación nueva aparezca sola.
 */
const SITUACIONES_EN_PANTALLA = SITUACIONES.filter((s) => s !== 'VENCIDO' && s !== 'REVOCADO');

const CLASE_CHIP_TEXTO =
  'transicion-rapida h-7 gap-1 rounded-(--radio-pastilla) border border-transparent px-2.5 text-[11px] data-pressed:border-(--mapa-seleccion) data-pressed:bg-accent';

interface FiltrosEventosProps {
  filtros: FiltrosEventosValor;
  onCambiar: (filtros: FiltrosEventosValor) => void;
  total: number;
  visibles: number;
  soloEnVista: boolean;
  onSoloEnVista: (valor: boolean) => void;
  /** total de eventos pendientes de validar (sin filtrar): rótulo del chip "Pendientes (n)" */
  pendientes: number;
  refTexto: RefObject<HTMLInputElement | null>;
}

function quitarDe<T>(lista: T[] | undefined, valor: T): T[] | undefined {
  const siguiente = (lista ?? []).filter((v) => v !== valor);
  return siguiente.length > 0 ? siguiente : undefined;
}

/** Pastilla removible: un filtro activo, con su propia cruz para sacarlo sin abrir el popover. */
function PastillaActiva({ children, onQuitar, etiquetaQuitar }: { children: ReactNode; onQuitar: () => void; etiquetaQuitar: string }) {
  return (
    <span className="animar-desplegar flex w-fit items-center gap-1 rounded-(--radio-pastilla) border border-(--mapa-seleccion) bg-accent py-0.5 pr-1 pl-2 text-[11px] text-foreground">
      {children}
      <button
        type="button"
        onClick={onQuitar}
        aria-label={etiquetaQuitar}
        className="transicion-rapida flex size-3.5 items-center justify-center rounded-full hover:bg-(--mapa-seleccion)/20"
      >
        <X className="size-2.5" aria-hidden="true" />
      </button>
    </span>
  );
}

/** Filtros de la lista/mapa de eventos: búsqueda siempre visible + "Filtros" en un popover con contador + pastillas removibles. */
export function FiltrosEventos({ filtros, onCambiar, total, visibles, soloEnVista, onSoloEnVista, pendientes, refTexto }: FiltrosEventosProps) {
  const categoriaUnica: CategoriaAmenaza | null = filtros.categorias?.length === 1 ? filtros.categorias[0] : null;

  const contadorPopover = (filtros.situaciones?.length ?? 0) + (filtros.severidades?.length ?? 0) + (filtros.soloPendientes ? 1 : 0) + (soloEnVista ? 1 : 0);

  /** controla si se muestra la fila de pastillas removibles */
  const hayPastillas = contadorPopover > 0 || !!categoriaUnica;
  /** controla si "Limpiar todo" está habilitado: también cuenta el texto de búsqueda, aunque no tenga pastilla propia */
  const hayAlgoActivo = hayPastillas || !!filtros.texto?.trim();

  function limpiarTodo() {
    onCambiar({});
    onSoloEnVista(false);
  }

  function alternarVista(valores: string[]) {
    onSoloEnVista(valores.includes('vista'));
    onCambiar({ ...filtros, soloPendientes: valores.includes('pendientes') || undefined });
  }

  const chipsVista = [soloEnVista ? 'vista' : null, filtros.soloPendientes ? 'pendientes' : null].filter((v): v is string => v !== null);

  return (
    <div className="flex flex-col gap-2 border-b border-border p-2.5 text-sm">
      <div className="flex items-center gap-1.5">
        <div className="relative flex flex-1 items-center">
          <Search className="pointer-events-none absolute left-2 size-3.5 text-muted-foreground" aria-hidden="true" />
          <Input
            ref={refTexto}
            value={filtros.texto ?? ''}
            onChange={(e) => onCambiar({ ...filtros, texto: e.target.value || undefined })}
            placeholder="Buscar ruta, localidad o número…"
            aria-label="Buscar eventos"
            className="h-8 pr-16 pl-7 text-[13px]"
          />
          <span className="dato-mono pointer-events-none absolute right-2 text-[11px] text-muted-foreground">
            {visibles}/{total}
          </span>
        </div>

        <Popover>
          <PopoverTrigger render={<Button variant="outline" size="sm" className="group h-8 shrink-0 gap-1 px-2.5 text-[12px]" />}>
            <Filter className="size-3.5" aria-hidden="true" />
            Filtros
            {contadorPopover > 0 && (
              <span className="dato-mono flex size-4 items-center justify-center rounded-full bg-(--mapa-seleccion) text-[10px] font-semibold text-(--mapa-halo)">
                {contadorPopover}
              </span>
            )}
            <ChevronDown className="size-3.5 transition-transform duration-(--tiempo) ease-(--curva) group-data-[popup-open]:rotate-180" aria-hidden="true" />
          </PopoverTrigger>
          <PopoverContent className="flex w-72 flex-col gap-2.5" align="start">
            <p className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">Situación</p>
            <ToggleGroup
              multiple
              value={filtros.situaciones ?? []}
              onValueChange={(v) => onCambiar({ ...filtros, situaciones: v.length > 0 ? (v as Situacion[]) : undefined })}
              className="flex flex-wrap gap-1"
            >
              {SITUACIONES_EN_PANTALLA.map((s) => (
                <ToggleGroupItem key={s} value={s} title={ETIQUETA_SITUACION[s]} aria-label={ETIQUETA_SITUACION[s]} className={CLASE_CHIP_TEXTO}>
                  <SimboloSituacion situacion={s} severidad="media" tamano={14} />
                  {ETIQUETA_SITUACION[s]}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>

            <p className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">Severidad</p>
            <ToggleGroup
              multiple
              value={filtros.severidades ?? []}
              onValueChange={(v) => onCambiar({ ...filtros, severidades: v.length > 0 ? (v as Severidad[]) : undefined })}
              className="flex flex-wrap gap-1"
            >
              {SEVERIDADES.map((sv) => (
                <ToggleGroupItem key={sv} value={sv} title={ETIQUETA_SEVERIDAD[sv]} aria-label={ETIQUETA_SEVERIDAD[sv]} className={CLASE_CHIP_TEXTO}>
                  <GlifoSeveridad severidad={sv} tamano={10} />
                  {ETIQUETA_SEVERIDAD[sv]}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>

            <p className="text-[11px] font-medium tracking-[0.04em] text-muted-foreground uppercase">Vista</p>
            <ToggleGroup multiple value={chipsVista} onValueChange={alternarVista} className="flex flex-wrap gap-1">
              <ToggleGroupItem value="vista" aria-label="Sólo en vista" className={CLASE_CHIP_TEXTO}>
                <Eye className="size-3" aria-hidden="true" />
                En vista
              </ToggleGroupItem>
              <ToggleGroupItem value="pendientes" aria-label="Pendientes de validar" className={CLASE_CHIP_TEXTO}>
                <ClipboardList className="size-3" aria-hidden="true" />
                Pendientes ({pendientes})
              </ToggleGroupItem>
            </ToggleGroup>

            <Separator />
            <Button variant="ghost" size="sm" onClick={limpiarTodo} disabled={!hayAlgoActivo} className="w-fit gap-1 self-end">
              <X className="size-3.5" aria-hidden="true" />
              Limpiar todo
            </Button>
          </PopoverContent>
        </Popover>
      </div>

      {hayPastillas && (
        <div className="flex flex-wrap items-center gap-1.5">
          {categoriaUnica && (
            <PastillaActiva onQuitar={() => onCambiar({ ...filtros, categorias: undefined })} etiquetaQuitar={`Quitar filtro de categoría ${ETIQUETA_CATEGORIA[categoriaUnica]}`}>
              Categoría: {ETIQUETA_CATEGORIA[categoriaUnica]}
            </PastillaActiva>
          )}
          {(filtros.situaciones ?? []).map((s) => (
            <PastillaActiva
              key={s}
              onQuitar={() => onCambiar({ ...filtros, situaciones: quitarDe(filtros.situaciones, s) })}
              etiquetaQuitar={`Quitar filtro de situación ${ETIQUETA_SITUACION[s]}`}
            >
              {ETIQUETA_SITUACION[s]}
            </PastillaActiva>
          ))}
          {(filtros.severidades ?? []).map((sv) => (
            <PastillaActiva
              key={sv}
              onQuitar={() => onCambiar({ ...filtros, severidades: quitarDe(filtros.severidades, sv) })}
              etiquetaQuitar={`Quitar filtro de severidad ${ETIQUETA_SEVERIDAD[sv]}`}
            >
              {ETIQUETA_SEVERIDAD[sv]}
            </PastillaActiva>
          ))}
          {filtros.soloPendientes && (
            <PastillaActiva onQuitar={() => onCambiar({ ...filtros, soloPendientes: undefined })} etiquetaQuitar="Quitar filtro de pendientes">
              Pendientes
            </PastillaActiva>
          )}
          {soloEnVista && (
            <PastillaActiva onQuitar={() => onSoloEnVista(false)} etiquetaQuitar="Quitar filtro de sólo en vista">
              En vista
            </PastillaActiva>
          )}
        </div>
      )}
    </div>
  );
}
