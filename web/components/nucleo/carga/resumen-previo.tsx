import { InsigniaSeveridad, InsigniaSituacion } from '@/components/nucleo/comunes';
import type { ClaseCarga, Situacion } from '@/data';
import { ETIQUETA_CATEGORIA, ETIQUETA_SUBCATEGORIA, TAXONOMIA_POR_TIPO } from '@/data';
import { conZona } from '@/data/seguimiento';
import { etiqueta, formatearEn, formatearVigencia } from '@/lib/formato';

import type { BorradorCarga } from './tipos-carga';
import { TituloBloque } from './titulo-bloque';

const ROTULO_POR_CLASE: Record<ClaseCarga, string> = {
  observacion: 'observación suelta, sin evento',
  evento_confirmado: 'evento ACTIVO',
  prediccion: 'evento PRONOSTICADO',
  reporte_sin_verificar: 'evento SIN CONFIRMAR, entra a la cola de validación',
};

const SITUACION_POR_CLASE: Record<ClaseCarga, Situacion | null> = {
  observacion: null,
  evento_confirmado: 'ACTIVO',
  prediccion: 'PRONOSTICADO',
  reporte_sin_verificar: 'SIN_CONFIRMAR',
};

function textoUbicacion(ubicacion: BorradorCarga['ubicacion']): string {
  if (!ubicacion) return '—';
  switch (ubicacion.modo) {
    case 'pin':
    case 'punto':
      return `Lat. ${ubicacion.coordenadas[1].toFixed(4)} · Long. ${ubicacion.coordenadas[0].toFixed(4)}`;
    case 'linea':
      return `Línea · ${ubicacion.coordenadas.length} vértices`;
    case 'poligono':
      return `Polígono · ${ubicacion.anillo.length} vértices`;
    case 'ruta_km':
      return `${ubicacion.ruta} · km ${ubicacion.km_desde}${ubicacion.km_hasta !== null ? `–${ubicacion.km_hasta}` : ''} · ${etiqueta(ubicacion.sentido)}`;
    case 'localidad':
      return `${ubicacion.localidad}, ${ubicacion.provincia}`;
  }
}

interface ResumenPrevioProps {
  borrador: BorradorCarga;
  ahora: string;
}

/** "Así va a quedar": refleja el borrador tal cual está, sin calcular nada (ni severidad ni confianza). */
export function ResumenPrevio({ borrador, ahora }: ResumenPrevioProps) {
  const taxonomia = borrador.tipo ? TAXONOMIA_POR_TIPO[borrador.tipo] : null;
  const inicio = conZona(borrador.ocurrido_desde ?? '');
  const fin = conZona(borrador.ocurrido_hasta ?? '');
  const vencido = fin && Date.parse(fin) <= Date.parse(ahora);
  const futuro = inicio && Date.parse(inicio) > Date.parse(ahora);
  const base = borrador.clase ? SITUACION_POR_CLASE[borrador.clase] : null;
  const situacion = !base ? null : vencido ? 'VENCIDO' : futuro ? 'PRONOSTICADO' : base;

  const faltantes: string[] = [];
  if (!borrador.clase) faltantes.push('Clase');
  if (!borrador.tipo) faltantes.push('Tipo');
  if (borrador.descripcion.trim().length < 10) faltantes.push('Descripción');
  if (!borrador.ubicacion) faltantes.push('Ubicación');
  if (!borrador.origen.tipo) faltantes.push('Tipo de origen');
  if (!borrador.origen.nombre.trim()) faltantes.push('Nombre del origen');
  if (!borrador.cargado_por.trim()) faltantes.push('Cargado por');
  if (borrador.clase === 'prediccion' && !borrador.ocurrido_desde) faltantes.push('Inicio estimado (requerido en una predicción)');

  return (
    <div className="card-app flex flex-col gap-3 p-5">
      <TituloBloque>Así va a quedar</TituloBloque>

      <div className="flex flex-wrap items-center gap-1.5">
        {situacion ? (
          <InsigniaSituacion situacion={situacion} severidad={borrador.severidad} />
        ) : (
          <span className="inline-flex w-fit items-center gap-1 rounded-full bg-muted px-2 py-0.5 text-xs font-medium text-muted-foreground">Sin evento</span>
        )}
        {borrador.severidad && <InsigniaSeveridad severidad={borrador.severidad} />}
      </div>

      <dl className="flex flex-col gap-1.5 rounded-[var(--radio-control)] bg-muted/40 p-3 text-[13px]">
        <div className="flex justify-between gap-2">
          <dt className="text-muted-foreground">Tipo</dt>
          <dd className="text-foreground">{borrador.tipo ? etiqueta(borrador.tipo) : '—'}</dd>
        </div>
        {taxonomia && (
          <div className="flex justify-between gap-2">
            <dt className="text-muted-foreground">Clasificación</dt>
            <dd className="text-right text-foreground">
              {ETIQUETA_CATEGORIA[taxonomia.categoria]} · {ETIQUETA_SUBCATEGORIA[taxonomia.subcategoria]}
            </dd>
          </div>
        )}
        <div className="flex justify-between gap-2">
          <dt className="shrink-0 text-muted-foreground">Ubicación</dt>
          <dd className="dato-mono text-right text-foreground">{textoUbicacion(borrador.ubicacion)}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="shrink-0 text-muted-foreground">Vigencia</dt>
          <dd className="text-right text-foreground">{formatearVigencia(conZona(borrador.ocurrido_desde ?? '') ?? null, conZona(borrador.ocurrido_hasta ?? '') ?? null)}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-muted-foreground">Origen</dt>
          <dd className="text-right text-foreground">
            {borrador.origen.nombre || '—'}
            {borrador.origen.tipo ? ` (${etiqueta(borrador.origen.tipo)})` : ''}
          </dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-muted-foreground">Evidencia</dt>
          <dd className="text-foreground">
            {borrador.evidencia.length} adjunto{borrador.evidencia.length === 1 ? '' : 's'}
          </dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt className="text-muted-foreground">Extraído por</dt>
          <dd className="text-foreground">Regla</dd>
        </div>
      </dl>

      {borrador.clase && <p className="text-[11px] text-muted-foreground">{base && vencido ? 'Queda en el historial. El fin informado ya pasó.' :
        base && futuro && borrador.clase !== 'prediccion' ? 'Inicio anunciado para más adelante.' : ROTULO_POR_CLASE[borrador.clase]}</p>}

      {borrador.clase === 'prediccion' && borrador.ocurrido_desde && (
        <p className="text-[11px] text-muted-foreground">
          {new Date(conZona(borrador.ocurrido_desde)!).getTime() > new Date(ahora).getTime() ? `Empieza ${formatearEn(conZona(borrador.ocurrido_desde)!)}` : 'El inicio ya no es futuro: revisá la fecha.'}
        </p>
      )}

      {faltantes.length > 0 && (
        <div className="flex flex-col gap-1.5 rounded-[var(--radio-control)] border border-dashed border-border bg-muted/40 p-3">
          <p className="text-[11px] font-medium text-muted-foreground">Falta completar</p>
          <ul className="flex flex-wrap gap-1">
            {faltantes.map((f) => (
              <li key={f} className="rounded-full bg-card px-2 py-0.5 text-[11px] text-muted-foreground shadow-[var(--sombra-card)]">
                {f}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
