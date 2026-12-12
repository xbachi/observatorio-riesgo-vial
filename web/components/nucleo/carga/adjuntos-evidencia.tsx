'use client';

import { useState } from 'react';
import { FileText, Image as ImageIcon, Link2, Plus, StickyNote, Trash2, Video } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import type { EvidenciaAdjunta, TipoEvidenciaAdjunta } from '@/data';
import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import { formatearNumero } from '@/lib/formato';

import { TituloBloque } from './titulo-bloque';

function tipoDeArchivo({ type, name }: File): TipoEvidenciaAdjunta | null {
  if (type === 'application/pdf' || (!type && /\.pdf$/i.test(name))) return 'pdf';
  if (type.startsWith('image/') || (!type && /\.(jpe?g|png|webp|heic|gif)$/i.test(name))) return 'imagen';
  if (type.startsWith('video/') || (!type && /\.(mp4|mov|webm)$/i.test(name))) return 'video';
  return null;
}

function iconoPorTipo(tipo: TipoEvidenciaAdjunta) {
  switch (tipo) {
    case 'pdf':
      return FileText;
    case 'imagen':
      return ImageIcon;
    case 'video':
      return Video;
    case 'url':
      return Link2;
    case 'texto':
      return StickyNote;
  }
}

function nombreDeUrl(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

interface AdjuntosEvidenciaProps {
  evidencia: EvidenciaAdjunta[];
  onCambiar: (evidencia: EvidenciaAdjunta[]) => void;
}

/** Del archivo sólo se conserva una referencia (nombre, tipo y tamaño). */
export function AdjuntosEvidencia({ evidencia, onCambiar }: AdjuntosEvidenciaProps) {
  const [urlNueva, setUrlNueva] = useState('');
  const [urlInvalida, marcarInvalida] = useState(false);
  const [textoNuevo, setTextoNuevo] = useState('');

  const [avisoArchivo, avisarArchivo] = useState('');

  function agregarArchivos(archivos: FileList) {
    const nuevos: EvidenciaAdjunta[] = [];
    for (const file of Array.from(archivos)) {
      const tipo = tipoDeArchivo(file);
      if (tipo) nuevos.push({ tipo, nombre: file.name, url: null, texto: null, tamano_bytes: file.size });
    }
    avisarArchivo(nuevos.length < archivos.length ? 'Sólo se agregaron referencias de PDF, imagen o video.' : '');
    if (nuevos.length) onCambiar([...evidencia, ...nuevos]);
  }

  function agregarUrl() {
    const valor = urlNueva.trim();
    if (!esEnlaceWeb(valor)) {
      marcarInvalida(true);
      document.getElementById('carga-adjunto-url')?.focus();
      return;
    }
    marcarInvalida(false);
    onCambiar([...evidencia, { tipo: 'url', nombre: nombreDeUrl(valor), url: valor, texto: null, tamano_bytes: null }]);
    setUrlNueva('');
  }

  function agregarTexto() {
    const valor = textoNuevo.trim();
    if (!valor) return;
    onCambiar([...evidencia, { tipo: 'texto', nombre: 'nota', url: null, texto: valor, tamano_bytes: null }]);
    setTextoNuevo('');
  }

  function quitar(indice: number) {
    onCambiar(evidencia.filter((_, i) => i !== indice));
  }

  return (
    <div className="card-app flex flex-col gap-3 p-5">
      <TituloBloque>Evidencia adjunta</TituloBloque>

      <div className="flex flex-col gap-1">
        <Label htmlFor="carga-adjunto-archivo">Referencia de archivo</Label>
        <p className="text-xs text-muted-foreground">Se guardan el nombre, el tipo y el tamaño. El archivo queda en tu equipo.</p>
        <Input
          id="carga-adjunto-archivo"
          type="file"
          multiple
          accept=".pdf,image/*,video/*"
          onChange={(e) => {
            if (e.target.files && e.target.files.length > 0) agregarArchivos(e.target.files);
            e.target.value = '';
          }}
          className="file:mr-2 file:h-6 file:rounded-md file:border file:border-input file:bg-transparent file:px-2 file:text-xs"
        />
        {avisoArchivo && <p role="alert" className="text-xs text-destructive">{avisoArchivo}</p>}
      </div>

      <div className="flex items-end gap-2">
        <div className="flex flex-1 flex-col gap-1">
          <Label htmlFor="carga-adjunto-url">URL</Label>
          <Input id="carga-adjunto-url" type="url" placeholder="https://…" value={urlNueva} aria-invalid={urlInvalida}
            onChange={(e) => { setUrlNueva(e.target.value); marcarInvalida(false); }} />
          {urlInvalida && <p className="text-xs text-destructive" role="alert">Ingresá un enlace que empiece por https:// o http://.</p>}
        </div>
        <Button type="button" variant="outline" size="sm" onClick={agregarUrl} className="gap-1">
          <Plus className="size-3.5" aria-hidden={true} />
          Agregar
        </Button>
      </div>

      <div className="flex flex-col gap-1">
        <Label htmlFor="carga-adjunto-texto">Nota de texto</Label>
        <div className="flex items-end gap-2">
          <Textarea
            id="carga-adjunto-texto"
            rows={2}
            className="flex-1"
            placeholder="Texto libre, por ejemplo lo que dictó un operador por teléfono"
            value={textoNuevo}
            onChange={(e) => setTextoNuevo(e.target.value)}
          />
          <Button type="button" variant="outline" size="sm" onClick={agregarTexto} className="gap-1">
            <Plus className="size-3.5" aria-hidden={true} />
            Agregar
          </Button>
        </div>
      </div>

      {evidencia.length > 0 && (
        <ul className="flex flex-col gap-1.5">
          {evidencia.map((item, indice) => {
            const Icono = iconoPorTipo(item.tipo);
            return (
              <li key={`${item.tipo}-${item.nombre}-${indice}`} className="flex items-center gap-2 rounded-[var(--radio-control)] bg-muted/50 px-3 py-2 text-[13px]">
                <Icono className="size-3.5 shrink-0 text-muted-foreground" aria-hidden={true} />
                <span className="flex-1 truncate text-foreground">{item.nombre}</span>
                {item.tamano_bytes !== null && <span className="dato-mono text-[11px] text-muted-foreground">{formatearNumero(item.tamano_bytes / 1024, 0)} KB</span>}
                <Button type="button" variant="ghost" size="icon-sm" onClick={() => quitar(indice)} aria-label={`Quitar ${item.nombre}`}>
                  <Trash2 className="size-3.5" aria-hidden={true} />
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
