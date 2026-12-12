'use client';

import { useState, type ComponentType, type FormEvent, type RefObject } from 'react';
import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import { Building2, Newspaper, Radio, Truck, UserCog } from 'lucide-react';

import { IconoFenomeno } from '@/components/nucleo/comunes';
import type { RefMapaNucleo } from '@/components/nucleo/mapa';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import type { ClaseCarga, Posicion, Severidad, TipoEvento, TipoOrigenCarga, UbicacionCarga } from '@/data';
import { ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA, SEVERIDADES, TAXONOMIA_POR_TIPO, TIPOS_EVENTO } from '@/data';
import { etiqueta } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { AdjuntosEvidencia } from './adjuntos-evidencia';
import { SelectorClaseCarga } from './selector-clase-carga';
import { SelectorUbicacion } from './selector-ubicacion';
import { MapaCarga } from './mapa-carga';
import { ResumenPrevio } from './resumen-previo';
import { TituloBloque } from './titulo-bloque';
import type { BorradorCarga, ModoUbicacion, VerticesDibujo } from './tipos-carga';

const SEVERIDAD_SENTINEL = '__sin_severidad__';

// Clases literales (no interpoladas) para que Tailwind las detecte.
const PUNTO_POR_SEVERIDAD: Record<Severidad, string> = {
  baja: 'bg-(--sev-baja)',
  media: 'bg-(--sev-media)',
  alta: 'bg-(--sev-alta)',
  critica: 'bg-(--sev-critica)',
};

const ETIQUETA_BOTON: Record<ClaseCarga, string> = {
  observacion: 'observación',
  evento_confirmado: 'evento confirmado',
  prediccion: 'predicción',
  reporte_sin_verificar: 'reporte',
};

interface InfoOrigen {
  tipo: TipoOrigenCarga;
  etiqueta: string;
  icono: ComponentType<{ className?: string; 'aria-hidden'?: boolean }>;
}

const ORIGENES: InfoOrigen[] = [
  { tipo: 'organismo', etiqueta: 'Organismo', icono: Building2 },
  { tipo: 'medio', etiqueta: 'Medio', icono: Newspaper },
  { tipo: 'operador_interno', etiqueta: 'Operador interno', icono: UserCog },
  { tipo: 'conductor', etiqueta: 'Conductor', icono: Truck },
  { tipo: 'sensor', etiqueta: 'Sensor', icono: Radio },
];

interface FormularioCargaProps {
  ahora: string;
  borrador: BorradorCarga;
  onCambiar: (cambios: Partial<BorradorCarga>) => void;
  onEnviar: () => void;
  enviando: boolean;
  errores: Record<string, string>;
  modoUbicacion: ModoUbicacion;
  onCambiarModoUbicacion: (modo: ModoUbicacion) => void;
  verticesDibujo: VerticesDibujo;
  onCambiarVerticesDibujo: (modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]) => void;
  onCambiarUbicacion: (ubicacion: UbicacionCarga | null) => void;
  refMapa: RefObject<RefMapaNucleo | null>;
}

/** Formulario de carga manual: mismas 6 secciones que el brief — clase, qué, dónde, cuándo, evidencia y fuente/origen. */
export function FormularioCarga({
  ahora,
  borrador,
  onCambiar,
  onEnviar,
  enviando,
  errores,
  modoUbicacion,
  onCambiarModoUbicacion,
  verticesDibujo,
  onCambiarVerticesDibujo,
  onCambiarUbicacion,
  refMapa,
}: FormularioCargaProps) {
  const taxonomia = borrador.tipo ? TAXONOMIA_POR_TIPO[borrador.tipo] : null;
  const cantidadErrores = Object.keys(errores).length;

  const [aviso, indicar] = useState('');
  function manejarSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    for (const id of ['carga-adjunto-url', 'carga-adjunto-texto']) {
      const campo = e.currentTarget.querySelector<HTMLInputElement | HTMLTextAreaElement>(`#${id}`);
      if (campo?.value.trim()) {
        indicar('Quedó evidencia sin agregar. Pulsá Agregar o vaciá el campo antes de guardar.');
        campo.focus();
        return;
      }
    }
    if (borrador.origen.url?.trim() && !esEnlaceWeb(borrador.origen.url.trim())) {
      indicar('Revisá la URL del origen. Debe comenzar por https:// o http://.');
      document.getElementById('carga-origen-url')?.focus();
      return;
    }
    indicar('');
    onEnviar();
  }

  return (
    <form noValidate onInput={() => indicar('')} onSubmit={manejarSubmit} className="animar-escalonado flex flex-col gap-5">
      <fieldset disabled={enviando} className="grid min-w-0 grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_460px] xl:grid-rows-[repeat(8,auto)] xl:gap-5">
        {/* 1. Clase */}
        <div className="card-app flex min-w-0 flex-col gap-3 p-3 sm:p-5">
          <TituloBloque>Clase de carga</TituloBloque>
          <SelectorClaseCarga value={borrador.clase} onChange={(clase) => onCambiar({ clase })} error={errores.clase} />
        </div>

        {/* 2. Qué */}
        <div className="card-app flex min-w-0 flex-col gap-3 p-3 sm:p-5">
          <TituloBloque>Qué</TituloBloque>

          <div className="flex flex-col gap-1">
            <Label htmlFor="carga-tipo">Tipo de amenaza</Label>
            <Select value={borrador.tipo} onValueChange={(v) => onCambiar({ tipo: v as TipoEvento })}>
              <SelectTrigger id="carga-tipo" className="w-full" aria-invalid={!!errores.tipo} aria-describedby={errores.tipo ? 'carga-tipo-error' : undefined}>
                <SelectValue placeholder="Elegí un tipo" />
              </SelectTrigger>
              <SelectContent>
                {TIPOS_EVENTO.map((t) => (
                  <SelectItem key={t} value={t}>
                    {etiqueta(t)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {errores.tipo && (
              <p id="carga-tipo-error" className="text-[11px] text-destructive">
                {errores.tipo}
              </p>
            )}
          </div>

          {taxonomia && (
            <div
              className="flex items-center gap-1.5 rounded-[var(--radio-control)] bg-muted/50 px-3 py-2 text-[13px]"
              title="la clasificación la asigna el sistema a partir del tipo"
            >
              <IconoFenomeno fenomeno={taxonomia.fenomeno} categoria={taxonomia.categoria} tamano={16} />
              <span className="text-foreground">
                {ETIQUETA_CATEGORIA[taxonomia.categoria]} · {ETIQUETA_SUBCATEGORIA[taxonomia.subcategoria]}
              </span>
            </div>
          )}

          <div className="flex flex-col gap-1">
            <Label>Severidad</Label>
            <ToggleGroup
              value={[borrador.severidad ?? SEVERIDAD_SENTINEL]}
              onValueChange={(v) => onCambiar({ severidad: v[0] && v[0] !== SEVERIDAD_SENTINEL ? (v[0] as Severidad) : null })}
              aria-label="Severidad" className="flex max-w-full flex-wrap gap-1.5"
            >
              <ToggleGroupItem value={SEVERIDAD_SENTINEL} className="gap-1 rounded-full px-3 text-[13px] data-pressed:bg-accent">
                Sin severidad
              </ToggleGroupItem>
              {SEVERIDADES.map((s) => (
                <ToggleGroupItem key={s} value={s} className="gap-1 rounded-full px-3 text-[13px] data-pressed:bg-accent">
                  <span className={cn('inline-block size-2 rounded-full', PUNTO_POR_SEVERIDAD[s])} aria-hidden={true} />
                  {etiqueta(s)}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>

          <div className="flex flex-col gap-1">
            <Label htmlFor="carga-descripcion">Descripción</Label>
            <Textarea
              id="carga-descripcion"
              rows={3}
              minLength={10}
              value={borrador.descripcion}
              onChange={(e) => onCambiar({ descripcion: e.target.value })}
              placeholder="Qué se observó, cómo, en qué condiciones — texto original, sin interpretar"
              aria-invalid={!!errores.descripcion}
              aria-describedby={errores.descripcion ? 'carga-descripcion-error' : undefined}
            />
            {errores.descripcion && (
              <p id="carga-descripcion-error" className="text-[11px] text-destructive">
                {errores.descripcion}
              </p>
            )}
          </div>

          <div className="flex flex-col gap-1">
            <Label htmlFor="carga-causa">Causa (opcional)</Label>
            <Input id="carga-causa" value={borrador.causa ?? ''} onChange={(e) => onCambiar({ causa: e.target.value || null })} />
          </div>
        </div>

        {/* 3. Dónde */}
        <div className="card-app flex min-w-0 flex-col gap-3 p-3 sm:p-5">
          <TituloBloque>Dónde</TituloBloque>
          <SelectorUbicacion
            modo={modoUbicacion}
            onCambiarModo={onCambiarModoUbicacion}
            verticesDibujo={verticesDibujo}
            onCambiarVerticesDibujo={onCambiarVerticesDibujo}
            onCambiarUbicacion={onCambiarUbicacion}
            refMapa={refMapa}
            error={errores.ubicacion}
          />
        </div>

        <div className="flex min-w-0 flex-col gap-4 xl:sticky xl:top-4 xl:col-start-2 xl:row-span-full xl:self-start">
          <MapaCarga ubicacion={borrador.ubicacion} modo={modoUbicacion} verticesDibujo={verticesDibujo}
            onCambioDibujo={onCambiarVerticesDibujo} refMapa={refMapa} />
          <div className="hidden xl:block"><ResumenPrevio borrador={borrador} ahora={ahora} /></div>
        </div>

        {/* 4. Cuándo */}
        <div className="card-app flex min-w-0 flex-col gap-3 p-3 sm:p-5">
          <TituloBloque>Cuándo</TituloBloque>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="carga-ocurrido-desde">Inicio estimado (Argentina)</Label>
              <Input
                id="carga-ocurrido-desde"
                type="datetime-local"
                value={borrador.ocurrido_desde ?? ''}
                onChange={(e) => onCambiar({ ocurrido_desde: e.target.value || null })}
                aria-invalid={!!errores.ocurrido_desde}
                aria-describedby={errores.ocurrido_desde ? 'carga-ocurrido-desde-error' : undefined}
              />
              {errores.ocurrido_desde && (
                <p id="carga-ocurrido-desde-error" className="text-[11px] text-destructive">
                  {errores.ocurrido_desde}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="carga-ocurrido-hasta">Fin estimado (Argentina)</Label>
              <Input
                id="carga-ocurrido-hasta"
                type="datetime-local"
                value={borrador.ocurrido_hasta ?? ''}
                onChange={(e) => onCambiar({ ocurrido_hasta: e.target.value || null })}
                aria-invalid={!!errores.ocurrido_hasta}
                aria-describedby={errores.ocurrido_hasta ? 'carga-ocurrido-hasta-error' : undefined}
              />
              {errores.ocurrido_hasta && (
                <p id="carga-ocurrido-hasta-error" className="text-[11px] text-destructive">
                  {errores.ocurrido_hasta}
                </p>
              )}
            </div>
          </div>
          <p className="text-[11px] text-muted-foreground">Ingresá la hora de Argentina (UTC−3). Dejá en blanco los horarios desconocidos.</p>
        </div>

        {/* 5. Evidencia */}
        <AdjuntosEvidencia evidencia={borrador.evidencia} onCambiar={(evidencia) => onCambiar({ evidencia })} />

        {/* 6. Fuente / origen */}
        <div className="card-app flex min-w-0 flex-col gap-3 p-3 sm:p-5">
          <TituloBloque>Fuente / origen</TituloBloque>

          <RadioGroup
            value={borrador.origen.tipo ?? ''}
            onValueChange={(v) => onCambiar({ origen: { ...borrador.origen, tipo: v as TipoOrigenCarga } })}
            aria-invalid={!!errores.origen_tipo}
            aria-describedby={errores.origen_tipo ? 'carga-origen-tipo-error' : undefined}
            className="grid grid-cols-2 gap-2 md:grid-cols-5"
          >
            {ORIGENES.map(({ tipo, etiqueta: etq, icono: Icono }) => (
              <label
                key={tipo}
                htmlFor={`carga-origen-${tipo}`}
                className={cn(
                  'flex cursor-pointer items-center gap-1.5 rounded-[var(--radio-control)] bg-muted/50 px-2.5 py-2 text-[13px] ring-2 ring-transparent transition-[box-shadow,background-color] duration-(--tiempo)',
                  borrador.origen.tipo === tipo && 'bg-primary/5 ring-primary',
                )}
              >
                <RadioGroupItem value={tipo} id={`carga-origen-${tipo}`} />
                <Icono className="size-3.5 text-muted-foreground" aria-hidden={true} />
                {etq}
              </label>
            ))}
          </RadioGroup>
          {errores.origen_tipo && (
            <p id="carga-origen-tipo-error" className="text-[11px] text-destructive">
              {errores.origen_tipo}
            </p>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="carga-origen-nombre">Nombre del origen</Label>
              <Input
                id="carga-origen-nombre"
                value={borrador.origen.nombre}
                onChange={(e) => onCambiar({ origen: { ...borrador.origen, nombre: e.target.value } })}
                placeholder="Vialidad Nacional, La Nación, Operador turno tarde…"
                aria-invalid={!!errores.origen_nombre}
                aria-describedby={errores.origen_nombre ? 'carga-origen-nombre-error' : undefined}
              />
              {errores.origen_nombre && (
                <p id="carga-origen-nombre-error" className="text-[11px] text-destructive">
                  {errores.origen_nombre}
                </p>
              )}
            </div>
            <div className="flex flex-col gap-1">
              <Label htmlFor="carga-origen-url">URL (opcional)</Label>
              <Input id="carga-origen-url" type="url" value={borrador.origen.url ?? ''} onChange={(e) => onCambiar({ origen: { ...borrador.origen, url: e.target.value || null } })} />
            </div>
          </div>

          <div className="flex flex-col gap-1">
            <Label htmlFor="carga-cargado-por">Cargado por</Label>
            <Input
              id="carga-cargado-por"
              value={borrador.cargado_por}
              onChange={(e) => onCambiar({ cargado_por: e.target.value })}
              aria-invalid={!!errores.cargado_por}
              aria-describedby={errores.cargado_por ? 'carga-cargado-por-error' : undefined}
            />
            {errores.cargado_por && (
              <p id="carga-cargado-por-error" className="text-[11px] text-destructive">
                {errores.cargado_por}
              </p>
            )}
          </div>
        </div>

        <div className="xl:hidden"><ResumenPrevio borrador={borrador} ahora={ahora} /></div>
        {aviso && <p role="alert" className="text-sm text-destructive">{aviso}</p>}
        <div className="flex flex-wrap items-center justify-between gap-3">
          {cantidadErrores > 0 && (
            <p className="text-[13px] text-destructive">
              {cantidadErrores} error{cantidadErrores === 1 ? '' : 'es'} en el formulario
            </p>
          )}
          <Button type="submit" disabled={enviando} size="lg" className="ml-auto rounded-full px-5">
            {enviando ? 'Creando…' : `Crear ${ETIQUETA_BOTON[borrador.clase ?? 'observacion']}`}
          </Button>
        </div>
      </fieldset>
    </form>
  );
}
