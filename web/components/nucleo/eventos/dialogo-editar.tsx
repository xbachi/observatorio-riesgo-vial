'use client';

import { useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import type { CambiosEdicion, EventoNucleo, Sentido, Severidad, TipoEvento } from '@/data';
import { repositorio, SENTIDOS, SEVERIDADES, TIPOS_EVENTO, USA_MOCK } from '@/data';
import { conZona, horaArgentina } from '@/data/seguimiento';
import { validarEdicion } from '@/lib/nucleo/validar-carga';
import { rutaCanonica } from "@/lib/nucleo/normalizar";
import { useAvisos } from '@/components/ui/avisos';
import { etiqueta } from '@/lib/formato';

const SIN_SEVERIDAD = '__sin_severidad__';

interface DialogoEditarProps {
  evento: EventoNucleo;
  onCerrar: () => void;
}

interface FormularioEdicion {
  tipo: TipoEvento;
  severidad: Severidad | typeof SIN_SEVERIDAD;
  ruta: string;
  km_desde: string;
  km_hasta: string;
  localidad: string;
  provincia: string;
  resumen: string;
  ocurrido_desde: string;
  ocurrido_hasta: string;
  sentido: Sentido;
}

function formularioDesdeEvento(evento: EventoNucleo): FormularioEdicion {
  return {
    tipo: evento.tipo,
    severidad: evento.severidad ?? SIN_SEVERIDAD,
    ruta: evento.ruta ?? '',
    km_desde: evento.km_desde !== null ? String(evento.km_desde) : '',
    km_hasta: evento.km_hasta !== null ? String(evento.km_hasta) : '',
    localidad: evento.localidad ?? '',
    provincia: evento.provincia ?? '',
    resumen: evento.resumen ?? '',
    ocurrido_desde: horaArgentina(evento.ocurrido_desde),
    ocurrido_hasta: horaArgentina(evento.ocurrido_hasta),
    sentido: evento.sentido,
  };
}

/** Sólo los campos cuyo valor normalizado cambió respecto del evento original. */
function calcularCambios(evento: EventoNucleo, form: FormularioEdicion): CambiosEdicion {
  const cambios: CambiosEdicion = {};
  if (form.tipo !== evento.tipo) cambios.tipo = form.tipo;

  const severidad = form.severidad === SIN_SEVERIDAD ? null : form.severidad;
  if (severidad !== evento.severidad) cambios.severidad = severidad;

  if (form.ruta !== (evento.ruta ?? '')) {
    const ruta = rutaCanonica(form.ruta) || null;
    if (ruta !== evento.ruta) cambios.ruta = ruta;
  }
  for (const campo of ['km_desde', 'km_hasta'] as const) {
    const valor = form[campo] === '' ? null : Number(form[campo]);
    if (valor !== evento[campo]) cambios[campo] = valor;
  }
  for (const campo of ['localidad', 'provincia', 'resumen'] as const) {
    if (form[campo] !== (evento[campo] ?? '')) cambios[campo] = form[campo].trim() || null;
  }
  for (const campo of ['ocurrido_desde', 'ocurrido_hasta'] as const) {
    if (form[campo] !== horaArgentina(evento[campo])) cambios[campo] = conZona(form[campo]) ?? null;
  }

  if (form.sentido !== evento.sentido) cambios.sentido = form.sentido;

  return cambios;
}

/** Form controlado de edición manual de un evento: sólo envía los campos que cambiaron. */
export function DialogoEditar({ evento, onCerrar }: DialogoEditarProps) {
  const { avisar } = useAvisos();
  const [form, setForm] = useState(() => formularioDesdeEvento(evento));
  const [error, indicar] = useState('');
  const [ocupado, ocupar] = useState(false);

  function actualizar<K extends keyof FormularioEdicion>(campo: K, valor: FormularioEdicion[K]) {
    setForm((actual) => ({ ...actual, [campo]: valor }));
    indicar('');
  }

  async function manejarSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado) return;
    const cambios = calcularCambios(evento, form);
    if (!Object.keys(cambios).length) return indicar('Todavía no hay cambios para guardar.');
    const actor = String(new FormData(e.currentTarget).get('actor') || '').trim();
    if (!USA_MOCK && !actor) return indicar('Indicá tu nombre o turno.');
    ocupar(true);
    indicar('');
    try {
      validarEdicion(evento, cambios);
      await repositorio.validacion.editar(evento.id, cambios, { actor, version: evento.version_revision ?? '' });
      avisar({ estado: 'INFO', clave: `editar-${evento.id}`, titulo: `Parte #${evento.id} actualizado` });
      onCerrar();
    } catch (e) {
      indicar(e instanceof Error ? e.message : 'No se pudo guardar. Reintentá sin cerrar el formulario.');
    } finally { ocupar(false); }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && !ocupado && onCerrar()}>
      <DialogContent showCloseButton={!ocupado} className="max-h-[90dvh] overflow-y-auto sm:max-w-md">
        <form onSubmit={manejarSubmit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>Editar evento #{evento.id}</DialogTitle>
            <DialogDescription>Sólo se envían los cambios. Horarios de Argentina (UTC−3).</DialogDescription>
          </DialogHeader>

          <fieldset disabled={ocupado} className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2">
            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-tipo">Tipo</Label>
              <Select value={form.tipo} onValueChange={(v) => actualizar('tipo', v as TipoEvento)}>
                <SelectTrigger id="edicion-tipo">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {TIPOS_EVENTO.map((t) => (
                    <SelectItem key={t} value={t}>
                      {etiqueta(t)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-severidad">Severidad</Label>
              <Select value={form.severidad} onValueChange={(v) => actualizar('severidad', v as FormularioEdicion['severidad'])}>
                <SelectTrigger id="edicion-severidad">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value={SIN_SEVERIDAD}>Sin severidad</SelectItem>
                  {SEVERIDADES.map((s) => (
                    <SelectItem key={s} value={s}>
                      {etiqueta(s)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-ruta">Ruta</Label>
              <Input id="edicion-ruta" value={form.ruta} onChange={(e) => actualizar('ruta', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-sentido">Sentido</Label>
              <Select value={form.sentido} onValueChange={(v) => actualizar('sentido', v as Sentido)}>
                <SelectTrigger id="edicion-sentido">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SENTIDOS.map((s) => (
                    <SelectItem key={s} value={s}>
                      {etiqueta(s)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-km-desde">Km desde</Label>
              <Input id="edicion-km-desde" type="number" min="0" step="any" value={form.km_desde} onChange={(e) => actualizar('km_desde', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-km-hasta">Km hasta</Label>
              <Input id="edicion-km-hasta" type="number" min="0" step="any" value={form.km_hasta} onChange={(e) => actualizar('km_hasta', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-localidad">Localidad</Label>
              <Input id="edicion-localidad" value={form.localidad} onChange={(e) => actualizar('localidad', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-provincia">Provincia</Label>
              <Input id="edicion-provincia" value={form.provincia} onChange={(e) => actualizar('provincia', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-ocurrido-desde">Ocurrido desde</Label>
              <Input id="edicion-ocurrido-desde" type="datetime-local" value={form.ocurrido_desde} onChange={(e) => actualizar('ocurrido_desde', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-ocurrido-hasta">Ocurrido hasta</Label>
              <Input id="edicion-ocurrido-hasta" type="datetime-local" value={form.ocurrido_hasta} onChange={(e) => actualizar('ocurrido_hasta', e.target.value)} />
            </div>
          </fieldset>

          <div className="flex flex-col gap-1">
            <Label htmlFor="edicion-resumen">Resumen</Label>
            <Textarea disabled={ocupado} id="edicion-resumen" value={form.resumen} onChange={(e) => actualizar('resumen', e.target.value)} rows={3} />
          </div>

          {!USA_MOCK && <div className="flex flex-col gap-1">
            <Label htmlFor="edicion-actor">Responsable</Label>
            <Input required disabled={ocupado} id="edicion-actor" name="actor" placeholder="Tu nombre o turno" maxLength={160} />
          </div>}
          {error && <p role="alert" className="text-sm text-destructive">{error}
            {error.startsWith('La sesión') && <a className="ml-1 underline" href="/login" target="_blank" rel="noopener">Ingresar</a>}
          </p>}
          <DialogFooter>
            <Button type="button" disabled={ocupado} variant="outline" onClick={onCerrar}>
              Cancelar
            </Button>
            <Button type="submit" disabled={ocupado}>{ocupado ? 'Guardando…' : 'Guardar'}</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
