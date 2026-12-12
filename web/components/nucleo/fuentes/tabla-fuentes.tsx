'use client';

import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { FileText, Globe, MessageSquare, PenLine, Plug, Radio, Repeat, Rss } from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

import { EstadoVacio, InsigniaSalud, MarcaTiempo } from '@/components/nucleo/comunes';
import { Table, TableBody, TableCaption, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { estadoDeDatos } from './estado-datos';
import type { EstadoSalud, FuenteNucleo, MetodoIngesta } from '@/data';
import { etiqueta, formatearFechaHora, formatearHace, formatearNumero, truncar } from '@/lib/formato';
import { cn } from '@/lib/utils';

import { BarraLatencia } from './barra-latencia';

/** Orden fijo por estado: lo peor primero. Compartido con `PantallaFuentes` (chips de resumen y `Select` de orden). */
export const ORDEN_ESTADO_SALUD: readonly EstadoSalud[] = ['caida', 'sin_cerrar', 'atrasada', 'ok_sin_dato_nuevo', 'pausada', 'apagada', 'sana'];

export type CriterioOrden = 'estado' | 'latencia' | 'nombre' | 'dato_nuevo';

export const OPCIONES_ORDEN: ReadonlyArray<{ valor: CriterioOrden; etiqueta: string }> = [
  { valor: 'estado', etiqueta: 'Estado' },
  { valor: 'latencia', etiqueta: 'Latencia' },
  { valor: 'nombre', etiqueta: 'Nombre' },
  { valor: 'dato_nuevo', etiqueta: 'Último dato nuevo' },
];

export interface FiltroFuentes {
  texto: string;
  estados: readonly EstadoSalud[];
}

const ICONO_METODO: Record<MetodoIngesta, LucideIcon> = {
  api: Plug,
  scraper: Globe,
  rss: Rss,
  pdf: FileText,
  manual: PenLine,
  sensor: Radio,
  social: MessageSquare,
};

/** Fondo de fila por estado: el caso clave (`ok_sin_dato_nuevo`) comparte el mismo tratamiento que `atrasada`/`sin_cerrar` — ninguna se ve como `sana`. */
const CLASE_FILA_POR_ESTADO: Record<EstadoSalud, string> = {
  sana: '',
  ok_sin_dato_nuevo: 'bg-(--salud-atencion-suave) [&_.text-muted-foreground]:text-foreground',
  atrasada: 'bg-(--salud-atencion-suave) [&_.text-muted-foreground]:text-foreground',
  sin_cerrar: 'bg-(--salud-atencion-suave) [&_.text-muted-foreground]:text-foreground',
  caida: 'bg-(--salud-error-suave) [&_.text-muted-foreground]:text-foreground',
  pausada: 'bg-muted/30',
  apagada: 'bg-muted/30',
};

function detalleEstado(f: FuenteNucleo): string | undefined {
  switch (f.estado_salud) {
    case 'caida':
      return f.ultima_clase_fallo ? `${etiqueta(f.ultima_clase_fallo)} · ${formatearNumero(f.fallidas_24h)} fallidas` : `${formatearNumero(f.fallidas_24h)} fallidas`;
    case 'atrasada':
      return f.atraso_ciclos !== null ? `×${formatearNumero(f.atraso_ciclos, 1)} ciclos` : undefined;
    case 'ok_sin_dato_nuevo':
      return `OK ${formatearHace(f.ultima_corrida_ok)} · sin dato nuevo ${formatearHace(f.ultimo_dato_nuevo_en)}`;
    case 'sin_cerrar':
      return 'corrida abierta';
    case 'pausada':
      return f.pausada_motivo ? truncar(f.pausada_motivo, 44) : undefined;
    case 'apagada':
      return f.motivo_desactivacion ? truncar(f.motivo_desactivacion, 44) : undefined;
    case 'sana':
      return undefined;
    default: {
      const _exhaustivo: never = f.estado_salud;
      return _exhaustivo;
    }
  }
}

function coincideTexto(f: FuenteNucleo, texto: string): boolean {
  const q = texto.trim().toLowerCase();
  if (!q) return true;
  return f.nombre.toLowerCase().includes(q) || f.clave.toLowerCase().includes(q);
}

function ratioLatencia(f: FuenteNucleo): number {
  if (f.atraso_min === null || f.frecuencia_minutos <= 0) return -1;
  return f.atraso_min / f.frecuencia_minutos;
}

function comparar(a: FuenteNucleo, b: FuenteNucleo, criterio: CriterioOrden): number {
  switch (criterio) {
    case 'estado': {
      const diff = ORDEN_ESTADO_SALUD.indexOf(a.estado_salud) - ORDEN_ESTADO_SALUD.indexOf(b.estado_salud);
      return diff !== 0 ? diff : a.nombre.localeCompare(b.nombre, 'es');
    }
    case 'latencia':
      return ratioLatencia(b) - ratioLatencia(a);
    case 'nombre':
      return a.nombre.localeCompare(b.nombre, 'es');
    case 'dato_nuevo': {
      if (a.ultimo_dato_nuevo_en === null && b.ultimo_dato_nuevo_en === null) return 0;
      if (a.ultimo_dato_nuevo_en === null) return 1;
      if (b.ultimo_dato_nuevo_en === null) return -1;
      return b.ultimo_dato_nuevo_en.localeCompare(a.ultimo_dato_nuevo_en);
    }
    default: {
      const _exhaustivo: never = criterio;
      return _exhaustivo;
    }
  }
}

interface TablaFuentesProps {
  fuentes: readonly FuenteNucleo[];
  ahora: string;
  orden: CriterioOrden;
  filtro: FiltroFuentes;
}

/** Tabla densa de fuentes: presentacional, ordena/filtra sobre las props que le pasa `PantallaFuentes`. */
export function TablaFuentes({ fuentes, ahora, orden, filtro }: TablaFuentesProps) {
  const router = useRouter();
  const filtradas = fuentes.filter((f) => coincideTexto(f, filtro.texto) && (filtro.estados.length === 0 || filtro.estados.includes(f.estado_salud)));
  const ordenadas = [...filtradas].sort((a, b) => comparar(a, b, orden));

  if (ordenadas.length === 0) {
    return (
      <div className="card-app">
        <EstadoVacio variante="sin-resultados" />
      </div>
    );
  }

  return (
    <div className="card-app animar-aparecer overflow-hidden op-fuentes">
      <ul className="op-fuentes-movil">
        {ordenadas.map((f) => <li key={f.id}>
          <Link prefetch={false} href={`/fuentes/${f.id}`}>
            <strong>{f.nombre}</strong>
            <span className="op-linea">
              <InsigniaSalud estado={f.estado_salud}/>
              <span>{estadoDeDatos(f)}</span>
              {f.registros_utiles != null && <span>{formatearNumero(f.registros_utiles,0)} útiles</span>}
            </span>
            <span className="op-referencia">
              {f.clave} · Último dato nuevo <MarcaTiempo valor={f.ultimo_dato_nuevo_en} modo="relativo" vacio="sin registro"/>
            </span>
          </Link>
        </li>)}
      </ul>
      <Table className="text-[12px]">
        <TableCaption className="sr-only">Estado de fuentes al {formatearFechaHora(ahora)}</TableCaption>
        <TableHeader>
          <TableRow className="sticky top-0 z-10 h-11 bg-card hover:bg-card">
            <TableHead scope="col" className="pl-4" aria-sort={orden === 'nombre' ? 'ascending' : 'none'}>
              Fuente
            </TableHead>
            <TableHead scope="col">Datos recibidos</TableHead>
            <TableHead scope="col">Categoría</TableHead>
            <TableHead scope="col">Método</TableHead>
            <TableHead scope="col">Última corrida exitosa</TableHead>
            <TableHead scope="col" aria-sort={orden === 'dato_nuevo' ? 'descending' : 'none'}>
              Último dato nuevo
            </TableHead>
            <TableHead scope="col" aria-sort={orden === 'latencia' ? 'descending' : 'none'}>
              Latencia
            </TableHead>
            <TableHead scope="col" aria-sort={orden === 'estado' ? 'ascending' : 'none'}>
              Estado
            </TableHead>
            <TableHead scope="col" className="text-right">
              Hoy
            </TableHead>
            <TableHead scope="col" className="pr-4 text-right">
              Parser 24 h
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {ordenadas.map((f) => {
            const Icono = ICONO_METODO[f.metodo_ingesta];
            return (
              <TableRow
                key={f.id}
                tabIndex={0}
                onClick={() => router.push(`/fuentes/${f.id}`)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') router.push(`/fuentes/${f.id}`);
                }}
                className={cn('h-[52px] cursor-pointer transition-colors focus-visible:bg-accent focus-visible:outline-none', CLASE_FILA_POR_ESTADO[f.estado_salud])}
              >
                <TableCell className="pl-4">
                  <Link href={`/fuentes/${f.id}`} className="flex flex-col gap-0.5" onClick={(e) => e.stopPropagation()} tabIndex={-1}>
                    <span className="flex items-center gap-1.5">
                      <span className="font-medium text-foreground">{f.nombre}</span>
                      {f.metodo_ingesta === 'manual' && <span className="rounded-full bg-muted px-1.5 text-[10px] text-muted-foreground">manual</span>}
                    </span>
                    <span className="flex items-center gap-1.5">
                      <span className="dato-mono text-[11px] text-muted-foreground">{f.clave}</span>
                      {f.linaje_raiz !== f.clave && (
                        <span
                          title={`repite a ${f.linaje_raiz}`}
                          className="inline-flex items-center gap-0.5 rounded-full bg-muted px-1.5 text-[10px] text-muted-foreground"
                        >
                          <Repeat className="size-2.5" aria-hidden="true" />
                          repite a {f.linaje_raiz}
                        </span>
                      )}
                    </span>
                  </Link>
                </TableCell>
                <TableCell>
                  <span className={f.estado_datos === 'error' || f.estado_datos === 'incompleta' ? 'op-alerta' : ''}>
                    {estadoDeDatos(f)}
                  </span>
                  {f.registros_utiles != null && <span className="block text-xs text-muted-foreground">
                    {formatearNumero(f.registros_utiles,0)} {f.registros_utiles === 1 ? 'registro útil' : 'registros útiles'}
                  </span>}
                </TableCell>
                <TableCell>{etiqueta(f.categoria_confianza)}</TableCell>
                <TableCell>
                  <span className="inline-flex items-center gap-1.5">
                    <Icono className="size-3.5 text-muted-foreground" aria-hidden="true" />
                    {etiqueta(f.metodo_ingesta)}
                  </span>
                </TableCell>
                <TableCell>
                  <MarcaTiempo valor={f.ultima_corrida_ok} modo="relativo" vacio="nunca" />
                </TableCell>
                <TableCell className={cn(f.estado_salud === 'ok_sin_dato_nuevo' && 'font-semibold text-(--salud-atencion)')}>
                  <MarcaTiempo valor={f.ultimo_dato_nuevo_en} modo="relativo" vacio="nunca" />
                </TableCell>
                <TableCell>
                  <BarraLatencia atrasoMin={f.atraso_min} frecuenciaMinutos={f.frecuencia_minutos} estado={f.estado_salud} />
                </TableCell>
                <TableCell className="max-w-[300px]">
                  <div className="truncate" title={detalleEstado(f)}>
                    <InsigniaSalud estado={f.estado_salud} detalle={detalleEstado(f)} />
                  </div>
                </TableCell>
                <TableCell className="dato-mono text-right">{formatearNumero(f.observaciones_hoy)}</TableCell>
                <TableCell className={cn('dato-mono pr-4 text-right', f.errores_parser_24h > 0 && 'text-(--salud-atencion)')}>
                  {formatearNumero(f.errores_parser_24h)}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
