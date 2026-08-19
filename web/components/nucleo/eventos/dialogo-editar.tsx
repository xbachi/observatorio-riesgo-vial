'use client';

import { useEffect, useState, type FormEvent } from 'react';

import { Button } from '@/components/ui/button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { Textarea } from '@/components/ui/textarea';
import type { CambiosEdicion, EventoNucleo, Sentido, Severidad, TipoEvento } from '@/data';
import { SENTIDOS, SEVERIDADES, TIPOS_EVENTO } from '@/data';
import { etiqueta } from '@/lib/formato';

const SIN_SEVERIDAD = '__sin_severidad__';

interface DialogoEditarProps {
  evento: EventoNucleo | null;
  abierto: boolean;
  onCerrar: () => void;
  onGuardar: (cambios: CambiosEdicion) => void;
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

/** `datetime-local` (hora local del navegador) desde un ISO. */
function aFechaLocal(valor: string | null): string {
  if (!valor) return '';
  const fecha = new Date(valor);
  if (Number.isNaN(fecha.getTime())) return '';
  const local = new Date(fecha.getTime() - fecha.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 16);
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
    ocurrido_desde: aFechaLocal(evento.ocurrido_desde),
    ocurrido_hasta: aFechaLocal(evento.ocurrido_hasta),
    sentido: evento.sentido,
  };
}

/** Sólo los campos cuyo valor normalizado cambió respecto del evento original. */
function calcularCambios(evento: EventoNucleo, form: FormularioEdicion): CambiosEdicion {
  const cambios: CambiosEdicion = {};
  if (form.tipo !== evento.tipo) cambios.tipo = form.tipo;

  const severidad = form.severidad === SIN_SEVERIDAD ? null : form.severidad;
  if (severidad !== evento.severidad) cambios.severidad = severidad;

  const ruta = form.ruta.trim() || null;
  if (ruta !== evento.ruta) cambios.ruta = ruta;

  const kmDesde = form.km_desde === '' ? null : Number(form.km_desde);
  if (kmDesde !== evento.km_desde) cambios.km_desde = kmDesde;

  const kmHasta = form.km_hasta === '' ? null : Number(form.km_hasta);
  if (kmHasta !== evento.km_hasta) cambios.km_hasta = kmHasta;

  const localidad = form.localidad.trim() || null;
  if (localidad !== evento.localidad) cambios.localidad = localidad;

  const provincia = form.provincia.trim() || null;
  if (provincia !== evento.provincia) cambios.provincia = provincia;

  const resumen = form.resumen.trim() || null;
  if (resumen !== evento.resumen) cambios.resumen = resumen;

  const ocurridoDesde = form.ocurrido_desde ? new Date(form.ocurrido_desde).toISOString() : null;
  if (ocurridoDesde !== evento.ocurrido_desde) cambios.ocurrido_desde = ocurridoDesde;

  const ocurridoHasta = form.ocurrido_hasta ? new Date(form.ocurrido_hasta).toISOString() : null;
  if (ocurridoHasta !== evento.ocurrido_hasta) cambios.ocurrido_hasta = ocurridoHasta;

  if (form.sentido !== evento.sentido) cambios.sentido = form.sentido;

  return cambios;
}

/** Form controlado de edición manual de un evento: sólo envía los campos que cambiaron. */
export function DialogoEditar({ evento, abierto, onCerrar, onGuardar }: DialogoEditarProps) {
  const [form, setForm] = useState<FormularioEdicion | null>(null);

  useEffect(() => {
    if (abierto && evento) setForm(formularioDesdeEvento(evento));
  }, [abierto, evento]);

  function actualizar<K extends keyof FormularioEdicion>(campo: K, valor: FormularioEdicion[K]) {
    setForm((actual) => (actual ? { ...actual, [campo]: valor } : actual));
  }

  function manejarSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!form || !evento) return;
    onGuardar(calcularCambios(evento, form));
    onCerrar();
  }

  if (!evento || !form) {
    return <Dialog open={abierto} onOpenChange={(o) => !o && onCerrar()} />;
  }

  return (
    <Dialog open={abierto} onOpenChange={(o) => !o && onCerrar()}>
      <DialogContent className="max-h-[90dvh] overflow-y-auto sm:max-w-md">
        <form onSubmit={manejarSubmit} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>Editar evento #{evento.id}</DialogTitle>
            <DialogDescription>Sólo se envían los campos que cambiaste.</DialogDescription>
          </DialogHeader>

          <div className="grid grid-cols-2 gap-3">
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
              <Input id="edicion-km-desde" type="number" step="0.1" value={form.km_desde} onChange={(e) => actualizar('km_desde', e.target.value)} />
            </div>

            <div className="flex flex-col gap-1">
              <Label htmlFor="edicion-km-hasta">Km hasta</Label>
              <Input id="edicion-km-hasta" type="number" step="0.1" value={form.km_hasta} onChange={(e) => actualizar('km_hasta', e.target.value)} />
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
          </div>

          <div className="flex flex-col gap-1">
            <Label htmlFor="edicion-resumen">Resumen</Label>
            <Textarea id="edicion-resumen" value={form.resumen} onChange={(e) => actualizar('resumen', e.target.value)} rows={3} />
          </div>

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onCerrar}>
              Cancelar
            </Button>
            <Button type="submit">Guardar</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
