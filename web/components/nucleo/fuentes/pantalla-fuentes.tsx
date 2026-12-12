'use client';

import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';

import { InsigniaSalud } from '@/components/nucleo/comunes';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import { useFuentes, useInstantanea } from '@/data';
import type { EstadoSalud } from '@/data';
import { ETIQUETA_ESTADO_SALUD } from '@/data';
import { formatearNumero } from '@/lib/formato';
import { useParametroUrl } from '@/lib/nucleo/url';

import { ORDEN_ESTADO_SALUD, OPCIONES_ORDEN, TablaFuentes } from './tabla-fuentes';
import type { CriterioOrden } from './tabla-fuentes';

function EsqueletoFuentes() {
  return (
    <div className="mx-auto flex h-full max-w-[1600px] flex-col gap-3 overflow-y-auto p-5" role="status" aria-label="Cargando fuentes">
      <div className="h-6 w-32 animate-pulse rounded bg-muted" />
      <div className="h-3 w-72 animate-pulse rounded bg-muted" />
      <div className="h-9 w-full animate-pulse rounded-full bg-muted" />
      <div className="flex flex-col gap-1.5">
        {Array.from({ length: 10 }, (_, i) => (
          <div key={i} className="h-[52px] animate-pulse rounded-[var(--radio-control)] bg-muted" />
        ))}
      </div>
    </div>
  );
}

// Los mismos cuatro estados que la pantalla A cuenta como "fuentes con
// problemas": entrar desde esa tarjeta tiene que mostrar exactamente ese
// conjunto, no una versión parecida.
const ESTADOS_PROBLEMA: EstadoSalud[] = ['caida', 'atrasada', 'ok_sin_dato_nuevo', 'sin_cerrar'];

/** Pantalla C: tabla de fuentes con salud, resumen por estado y controles de filtro/orden. */
export function PantallaFuentes() {
  const fuentes = useFuentes();
  const { cargando, ahora } = useInstantanea();
  const [texto, setTexto] = useState('');
  const [problemas, limitar] = useState(false);
  const conFaltantes = fuentes.filter((f) => f.activa && f.estado_datos &&
    ['sin_corridas','sin_finalizar','error','incompleta','atrasada'].includes(f.estado_datos));
  // `?estado=problema` es el destino de la tarjeta-métrica "fuentes con
  // problemas" de la pantalla A; sirve como estado inicial, después el usuario
  // manda con los toggles.
  const [estadoUrl] = useParametroUrl('estado', null);
  const [estadosFiltrados, setEstadosFiltrados] = useState<EstadoSalud[]>(estadoUrl === 'problema' ? ESTADOS_PROBLEMA : []);
  const [orden, setOrden] = useState<CriterioOrden>('estado');

  const estadosPresentes = useMemo(() => {
    const presentes = new Set(fuentes.map((f) => f.estado_salud));
    return ORDEN_ESTADO_SALUD.filter((e) => presentes.has(e));
  }, [fuentes]);

  const conteoPorEstado = useMemo(() => {
    const conteo = new Map<EstadoSalud, number>();
    for (const f of fuentes) conteo.set(f.estado_salud, (conteo.get(f.estado_salud) ?? 0) + 1);
    return conteo;
  }, [fuentes]);

  if (cargando) return <EsqueletoFuentes />;

  return (
    <div className="h-full overflow-y-auto">
      <div className="animar-escalonado mx-auto flex max-w-[1600px] flex-col gap-4 p-5">
        <div className="flex flex-col gap-1">
          <h1 className="text-[22px] font-semibold text-foreground">Fuentes</h1>
          <p className="text-[12px] text-muted-foreground">{fuentes.length} fuentes · {conFaltantes.length} {conFaltantes.length === 1 ? "activa" : "activas"} con fallos, atraso o entregas incompletas</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button type="button" className={problemas ? "vt-boton vt-primario" : "vt-boton"}
            aria-pressed={problemas} onClick={() => limitar(!problemas)}>Revisar entregas ({conFaltantes.length})</button>
          {estadosPresentes.length > 0 && (
            <ToggleGroup
              multiple
              value={estadosFiltrados}
              onValueChange={(v) => setEstadosFiltrados(v as EstadoSalud[])}
              className="flex flex-wrap gap-1.5"
              aria-label="Filtrar por estado"
            >
              {estadosPresentes.map((estado) => (
                <ToggleGroupItem
                  key={estado}
                  value={estado}
                  aria-label={`${ETIQUETA_ESTADO_SALUD[estado]} (${conteoPorEstado.get(estado) ?? 0})`}
                  className="h-8 gap-1.5 rounded-full border border-transparent bg-card px-3 text-[11px] shadow-[var(--sombra-card)] transition-colors data-pressed:border-(--mapa-seleccion) data-pressed:bg-accent"
                >
                  <InsigniaSalud estado={estado} compacta />
                  {ETIQUETA_ESTADO_SALUD[estado]}
                  <span className="dato-mono text-muted-foreground">{formatearNumero(conteoPorEstado.get(estado) ?? 0)}</span>
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          )}

          <div className="relative ml-auto w-56">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-3.5 -translate-y-1/2 text-muted-foreground" aria-hidden="true" />
            <Input
              value={texto}
              onChange={(e) => setTexto(e.target.value)}
              placeholder="Buscar fuente…"
              aria-label="Buscar fuente por nombre o clave"
              className="h-9 rounded-full border-transparent bg-card pl-8 text-[13px] shadow-[var(--sombra-card)]"
            />
          </div>

          <Select value={orden} onValueChange={(v) => setOrden(v as CriterioOrden)}>
            <SelectTrigger size="sm" className="h-9 rounded-full border-transparent bg-card text-[12px] shadow-[var(--sombra-card)]" aria-label="Ordenar tabla de fuentes por">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {OPCIONES_ORDEN.map((o) => (
                <SelectItem key={o.valor} value={o.valor}>
                  {o.etiqueta}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <TablaFuentes fuentes={problemas ? conFaltantes : fuentes} ahora={ahora} orden={orden} filtro={{ texto, estados: estadosFiltrados }} />

        <p className="text-[11px] text-muted-foreground">
          Una corrida exitosa puede repetir los datos anteriores. El último dato nuevo indica cuándo se incorporó
          una novedad. Abrí una fuente para consultar sus entregas y registros útiles.
        </p>
      </div>
    </div>
  );
}
