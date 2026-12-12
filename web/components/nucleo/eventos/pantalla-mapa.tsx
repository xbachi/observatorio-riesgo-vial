'use client';

import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import Link from 'next/link';
import { AlertTriangle } from 'lucide-react';

import { anunciar } from '@/components/nucleo/cascara/anunciador';
import { PanelRendimiento } from '@/components/nucleo/cascara/panel-rendimiento';
import type { MedicionRendimiento } from '@/components/nucleo/cascara/panel-rendimiento';
import { EstadoVacio, HojaAtajos } from '@/components/nucleo/comunes';
import { CAJA_ARGENTINA, MapaNucleo } from '@/components/nucleo/mapa';
import type { IdSeleccion, RefMapaNucleo, Tratamiento, VistaMapa } from '@/components/nucleo/mapa';
import { Sheet, SheetContent, SheetTitle } from '@/components/ui/sheet';
import {
  aColeccionAmenazas,
  CATEGORIAS_AMENAZA,
  aColeccionCrudos,
  aColeccionEventos,
  aColeccionObservaciones,
  repositorio,
  SUBCATEGORIAS,
  TOPE_EVENTOS,
  useAmenazas,
  USA_MOCK,
  useEvento,
  useEventos,
  useFuentes,
  useInstantanea,
  useSalud,
} from '@/data';
import type { CapasVisibles, CategoriaAmenaza, EventoNucleo, FiltrosEventos as FiltrosEventosValor, Subcategoria, CapaConceptual } from '@/data';
import { useAtajos } from '@/lib/nucleo/atajos';
import { useTema } from '@/lib/nucleo/tema';
import { cn } from '@/lib/utils';
import { formatearKm } from '@/lib/formato';
import { escribirParametros, useParametroUrl } from '@/lib/nucleo/url';

import { AvisoCobertura } from './aviso-cobertura';
import type { ClaveBloque } from './bloque-eventos';
import { DialogoCombinar } from './dialogo-combinar';
import { EleccionModo, esModoValido, type ModoMapa } from './eleccion-modo';
import { DialogoEditar } from './dialogo-editar';
import { FiltrosEventos } from './filtros-eventos';
import { alternarCategoria, estadoCategoria, type EstadoVisibilidad } from './visibilidad-categorias';
import { ListaEventos } from './lista-eventos';
import { PanelLateral } from './panel-lateral';
import { RailMapa } from './rail-mapa';
import { TarjetasSalud } from './tarjetas-salud';

// `observaciones` arranca APAGADA con datos reales: la instantánea no trae las
// 11.912 observaciones (ver `consultas-nucleo.instantaneaInicial`), así que la
// capa no dibujaría nada y una casilla prendida sobre un mapa sin puntos se lee
// como un error del mapa.
const VISIBLES_INICIAL: CapasVisibles = {
  conceptuales: { eventos: true, observaciones: USA_MOCK, predicciones: true, crudos: false },
  subcategorias: new Set(SUBCATEGORIAS),
};

/**
 * Qué capas prende cada modo.
 *
 * `predicciones` NO deja los eventos prendidos, y ésa es la decisión entera:
 * un tramo que pinta el motor y un corte que publicó Vialidad son afirmaciones
 * de distinta naturaleza, y superpuestas en el mismo mapa se leen como una
 * sola. Quien quiera las dos juntas las prende a mano en el panel de capas —
 * pero entonces lo hizo a propósito, que es distinto de encontrárselas
 * mezcladas por defecto.
 */
const CAPAS_POR_MODO: Record<ModoMapa, CapasVisibles['conceptuales']> = {
  activos: { eventos: true, observaciones: USA_MOCK, predicciones: false, crudos: false },
  predicciones: { eventos: false, observaciones: false, predicciones: true, crudos: false },
};

const ESTADOS_SALUD_PROBLEMA = new Set(['caida', 'atrasada', 'ok_sin_dato_nuevo', 'sin_cerrar']);

function esTratamientoValido(v: string): v is Tratamiento {
  return v === 'a' || v === 'b' || v === 'c';
}

/** `true` desde 1440px (breakpoint arbitrario `min-[1440px]`, por encima de un `xl` que a 1280px deja el panel
 * derecho vacío comiéndose 360px mientras la lista queda apretada): decide lista fija vs. `Sheet`. */
function useEsPantallaAncha(): boolean {
  return useSyncExternalStore(
    (cb) => {
      const mq = window.matchMedia('(min-width: 1440px)');
      mq.addEventListener('change', cb);
      return () => mq.removeEventListener('change', cb);
    },
    () => window.matchMedia('(min-width: 1440px)').matches,
    () => false,
  );
}

function CabeceraModo({
  modo,
  estimaciones,
  cierres,
  onCambiar,
  onVolver,
}: {
  modo: ModoMapa;
  estimaciones: number | null;
  cierres: number | null;
  onCambiar: (m: ModoMapa) => void;
  onVolver: () => void;
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1.5">
      <h1 className="max-lg:sr-only text-lg font-semibold tracking-tight text-foreground">
        {modo === 'activos' ? 'Partes vigentes' : 'Riesgo por tramo'}
      </h1>

      <div role="group" aria-label="Qué mira el mapa" className="flex rounded-md border border-border p-0.5">
        {(['activos', 'predicciones'] as const).map((m) => (
          <button
            key={m}
            type="button"
            aria-pressed={modo === m}
            onClick={() => onCambiar(m)}
            className={cn(
              'rounded-[3px] px-2.5 py-1 text-xs transition-colors duration-(--tiempo) ease-(--curva)',
              'focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring',
              modo === m ? 'bg-accent font-medium text-foreground' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            {m === 'activos' ? 'Partes' : 'Riesgo a 24 h'}
          </button>
        ))}
      </div>

      {modo === 'predicciones' && (
        <>
          <span className="max-lg:order-3 text-xs text-muted-foreground">
            Continua · Estimaciones ({estimaciones ?? '—'})　Punteada · Cierres oficiales ({cierres ?? '—'})
          </span>
          {/* El listado no se duplica acá: ya existe en `/amenazas`, con la
              advertencia metodológica arriba y el corte entre cierres
              confirmados e inferencias. Un segundo listado se desincroniza. */}
          <Link
            href="/amenazas?ventana=24"
            className="max-lg:order-4 text-xs text-foreground underline underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
          >
            Ver el listado
          </Link>
        </>
      )}

      <button
        type="button"
        onClick={onVolver}
        className="ml-auto text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
      >
        Elegir mapa
      </button>
    </div>
  );
}

/** Orquestador de la pantalla A: lista de eventos + mapa sincronizados. */
export function PantallaMapa() {
  const inst = useInstantanea();
  const salud = useSalud();
  const fuentes = useFuentes();
  const amenazas = useAmenazas(USA_MOCK ? undefined : { ventana: 24 });
  const [mostrarLista, alternarLista] = useState(false);
  const esPantallaAncha = useEsPantallaAncha();

  // El modo vive en la URL y no en `useState`: un mapa de predicciones que
  // alguien mandó por chat tiene que abrirse en predicciones, y volver atrás
  // desde el detalle de un evento tiene que devolver al mapa que se estaba
  // mirando y no a la pantalla de elección otra vez.
  const [modoUrl] = useParametroUrl('modo', null);
  const modo: ModoMapa | null = esModoValido(modoUrl) ? modoUrl : null;

  const [filtros, setFiltros] = useState<FiltrosEventosValor>({});
  const [visibles, setVisibles] = useState<CapasVisibles>(() =>
    modo ? { ...VISIBLES_INICIAL, conceptuales: CAPAS_POR_MODO[modo] } : VISIBLES_INICIAL,
  );
  const [soloEnVista, setSoloEnVista] = useState(false);
  const [ultimaVista, setUltimaVista] = useState<VistaMapa | null>(null);
  const [avisoExpandido, setAvisoExpandido] = useState(false);
  const [mostrarAtajos, setMostrarAtajos] = useState(false);
  const [midiendo, setMidiendo] = useState(false);
  const [primerRenderMs, setPrimerRenderMs] = useState<number | null>(null);
  const [ultimaMedicion, setUltimaMedicion] = useState<MedicionRendimiento | null>(null);
  // Congelar la versión vista al abrir. Una actualización de fondo no puede
  // cambiar la base del borrador ni el origen de una combinación en curso.
  const [enEdicion, editar] = useState<EventoNucleo | null>(null);
  const [enCombinacion, combinar] = useState<EventoNucleo | null>(null);

  const [seleccionadoIdUrl, setSeleccionadoIdUrl] = useParametroUrl('seleccionado', null);
  const [seleccionado, setSeleccionadoState] = useState<IdSeleccion | null>(() => {
    const id = seleccionadoIdUrl !== null ? Number(seleccionadoIdUrl) : NaN;
    return modo === 'activos' && Number.isSafeInteger(id) && id > 0 ? { capa: 'evento', id } : null;
  });

  const [tratamientoUrl, setTratamientoUrl] = useParametroUrl('tratamiento', 'c');
  const tratamiento: Tratamiento = esTratamientoValido(tratamientoUrl) ? tratamientoUrl : 'c';
  const [devUrl] = useParametroUrl('dev', '0');
  const dev = devUrl === '1' || inst.escenario === 'quinientos';

  const [tema, setTema] = useTema();

  const mapaRef = useRef<RefMapaNucleo>(null);
  const listaRef = useRef<HTMLDivElement>(null);
  const refTexto = useRef<HTMLInputElement>(null);
  const hoverAnteriorRef = useRef<number | null>(null);

  // Sólo los eventos van a la URL: seleccionar una observación/amenaza/crudo en el mapa no la toca.
  const setSeleccionado = useCallback(
    (sel: IdSeleccion | null) => {
      setSeleccionadoState(sel);
      setSeleccionadoIdUrl(sel?.capa === 'evento' ? String(sel.id) : null);
    },
    [setSeleccionadoIdUrl],
  );

  function elegirModo(siguiente: ModoMapa | null) {
    escribirParametros({ modo: siguiente, seleccionado: null });
    if (siguiente) setVisibles((v) => ({ ...v, conceptuales: CAPAS_POR_MODO[siguiente] }));
    setSeleccionadoState(null);
    alternarLista(false);
    setUltimaVista(null);
  }

  function limpiarFiltros() {
    setFiltros({});
    setSoloEnVista(false);
  }

  // El recorte de pantalla sólo limita la lista. Si también recortara la
  // fuente del mapa, al desplazarlo ya no habría otros puntos que consultar.
  const { eventos: eventosMapa, total } = useEventos(filtros);
  const eventosFiltrados = useMemo(() => soloEnVista && ultimaVista
    ? eventosMapa.filter((e) => !e.geom || ultimaVista.idsVisibles.has(e.id))
    : eventosMapa, [eventosMapa, soloEnVista, ultimaVista]);

  const conteosSubcategoria = useMemo(() => {
    const conteos: Partial<Record<Subcategoria, number>> = {};
    for (const e of eventosFiltrados) conteos[e.subcategoria] = (conteos[e.subcategoria] ?? 0) + 1;
    return conteos;
  }, [eventosFiltrados]);

  // Estado del ojo de cada cabecera. Es lo que el MAPA está dibujando, y no lo
  // mismo que los filtros de la lista: un filtro cambia qué eventos existen en
  // pantalla, el ojo cambia qué se pinta encima del mapa sin sacarlos de la
  // lista. Por eso son dos controles distintos en la misma cabecera.
  const visibilidadPorCategoria = useMemo(() => {
    const estados = {} as Record<CategoriaAmenaza, EstadoVisibilidad>;
    for (const categoria of CATEGORIAS_AMENAZA) estados[categoria] = estadoCategoria(categoria, visibles.subcategorias);
    return estados;
  }, [visibles.subcategorias]);

  const alternarVisibilidadCategoria = useCallback(
    (categoria: CategoriaAmenaza) => setVisibles((actual) => alternarCategoria(actual, categoria)),
    [],
  );

  // Denominador de "visibles/total" en la cabecera de cada bloque: cuenta SIN filtrar, sobre `inst.eventos`.
  const conteosPorCategoriaTotal = useMemo(() => {
    const conteos: Partial<Record<ClaveBloque, number>> = {};
    for (const e of inst.eventos) {
      const clave: ClaveBloque = e.geom === null ? 'sin_geolocalizar' : e.categoria;
      conteos[clave] = (conteos[clave] ?? 0) + 1;
    }
    return conteos;
  }, [inst.eventos]);

  const manejarFiltrarCategoria = useCallback((categoria: CategoriaAmenaza) => {
    setFiltros((f) => ({ ...f, categorias: [categoria] }));
  }, []);

  const pendientesTotal = useMemo(() => inst.eventos.filter((e) => e.pendiente_validacion).length, [inst.eventos]);

  // Lo que la tarjeta de riesgo cuenta. `INFO` queda afuera: son casi
  // todas las filas y casi todo ruido de fondo (14.796 de 15.024 en la ventana
  // de 24 h), así que un contador que las incluyera diría «15.024» sobre un
  // mapa donde nada pide atención.
  const prediccionesQueImportan = useMemo(
    () => amenazas.filter((a) => !a.forzada_por_cierre && a.estado !== 'INFO').length,
    [amenazas],
  );

  const cierres = amenazas.filter((a) => a.forzada_por_cierre).length;
  const sinConteos = inst.cargando || (!!inst.errorCarga && !inst.eventos.length && !amenazas.length);
  const programados = eventosMapa.filter((e) => e.ocurrido_desde && Date.parse(e.ocurrido_desde) > Date.parse(inst.ahora)).length;
  const sinUbicar = eventosMapa.filter((e) => e.geom === null).length;

  // El mapa refleja `filtros` en la capa de eventos; observaciones/crudos/amenazas son otra capa: todo el conjunto.
  const colecciones = useMemo(
    () => ({
      eventos: aColeccionEventos(eventosMapa),
      observaciones: aColeccionObservaciones(inst.observaciones),
      amenazas: aColeccionAmenazas(amenazas),
      crudos: aColeccionCrudos(inst.documentos, inst.observaciones),
    }),
    [eventosMapa, inst.observaciones, amenazas, inst.documentos],
  );

  // Se calcula sobre las colecciones YA armadas y no sobre el flag del
  // repositorio: así vale igual para el escenario vacío del mock.
  const capasVacias = useMemo(() => {
    const vacias = new Set<CapaConceptual>();
    if (colecciones.observaciones.features.length === 0) vacias.add('observaciones');
    if (colecciones.crudos.features.length === 0) vacias.add('crudos');
    return vacias;
  }, [colecciones]);

  const fuentesConProblema = useMemo(() => fuentes.filter((f) => ESTADOS_SALUD_PROBLEMA.has(f.estado_salud)), [fuentes]);

  const eventoSeleccionado = useMemo(() => (seleccionado?.capa === 'evento' ? (inst.eventos.find((e) => e.id === seleccionado.id) ?? null) : null), [seleccionado, inst.eventos]);
  const amenazaSeleccionada = seleccionado?.capa === 'amenaza' ? amenazas.find((a) => a.id === seleccionado.id) : null;
  const porCentrar = useRef(seleccionado?.id);
  useEffect(() => {
    if (eventoSeleccionado?.caja && porCentrar.current === eventoSeleccionado.id && mapaRef.current?.obtenerMapa()) {
      mapaRef.current.encuadrar(eventoSeleccionado.caja, { animar: false, maxZoom: 11 });
      porCentrar.current = undefined;
    }
  }, [eventoSeleccionado, primerRenderMs]);

  // Las observaciones del evento seleccionado salen de su DETALLE, no de la
  // instantánea: con datos reales la instantánea no las trae (son 11.768) y
  // filtrar sobre un arreglo vacío daba un "Observaciones (0)" que era falso.
  const detalleSeleccionado = useEvento(eventoSeleccionado?.id ?? null);
  const observacionesSeleccionado = detalleSeleccionado?.observaciones ?? [];

  const manejarSeleccionLista = useCallback(
    (evento: EventoNucleo) => {
      setSeleccionado({ capa: 'evento', id: evento.id });
      if (evento.geom) {
        alternarLista(false);
        requestAnimationFrame(() => {
          mapaRef.current?.obtenerMapa()?.resize();
          mapaRef.current?.volarA({ capa: 'evento', id: evento.id });
        });
      }
    },
    [setSeleccionado],
  );

  const manejarSeleccionMapa = useCallback(
    (sel: IdSeleccion | null) => {
      setSeleccionado(sel);
      if (sel && sel.capa === 'evento') {
        listaRef.current?.querySelector(`[data-evento-id="${sel.id}"]`)?.scrollIntoView({ block: 'nearest' });
      }
    },
    [setSeleccionado],
  );

  const manejarHoverFila = useCallback((evento: EventoNucleo | null) => {
    mapaRef.current?.resaltar(evento ? { capa: 'evento', id: evento.id } : null);
  }, []);

  const manejarHoverMapa = useCallback((sel: IdSeleccion | null) => {
    if (hoverAnteriorRef.current !== null) {
      listaRef.current?.querySelector(`[data-evento-id="${hoverAnteriorRef.current}"]`)?.removeAttribute('data-hover');
    }
    if (sel && sel.capa === 'evento') {
      listaRef.current?.querySelector(`[data-evento-id="${sel.id}"]`)?.setAttribute('data-hover', '');
      hoverAnteriorRef.current = sel.id;
    } else {
      hoverAnteriorRef.current = null;
    }
  }, []);

  useAtajos(
    {
      '/': () => {
        if (modo !== 'activos') return;
        alternarLista(true);
        requestAnimationFrame(() => refTexto.current?.focus());
      },
      v: () => setSoloEnVista((v) => !v),
      p: () => setFiltros((f) => ({ ...f, soloPendientes: !f.soloPendientes })),
      f: () => {
        if (eventoSeleccionado?.caja) mapaRef.current?.encuadrar(eventoSeleccionado.caja, { animar: true });
        else mapaRef.current?.encuadrar(CAJA_ARGENTINA, { animar: true });
      },
      t: () => setTema(tema === 'claro' ? 'oscuro' : 'claro'),
      '1': () => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, eventos: !v.conceptuales.eventos } })),
      '2': () => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, observaciones: !v.conceptuales.observaciones } })),
      '3': () => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, predicciones: !v.conceptuales.predicciones } })),
      '4': () => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, crudos: !v.conceptuales.crudos } })),
      Escape: () => setSeleccionado(null),
      '?': () => setMostrarAtajos(true),
    },
    { activo: !enEdicion && !enCombinacion && !mostrarAtajos },
  );

  async function manejarConfirmar() {
    if (!eventoSeleccionado) return;
    await repositorio.validacion.confirmar(eventoSeleccionado.id);
    anunciar(`Evento #${eventoSeleccionado.id} confirmado`);
  }

  async function manejarDescartar(veredicto: 'incorrecto' | 'no_es_vial') {
    if (!eventoSeleccionado) return;
    await repositorio.validacion.descartar(eventoSeleccionado.id, veredicto);
    anunciar(`Evento #${eventoSeleccionado.id} descartado`);
  }

  async function manejarMedirPan() {
    setMidiendo(true);
    const medicion = await mapaRef.current?.medirPan();
    if (medicion) setUltimaMedicion(medicion);
    setMidiendo(false);
  }

  const panel = (
    <PanelLateral
      key={eventoSeleccionado?.id ?? 'vacio'}
      evento={eventoSeleccionado}
      observaciones={observacionesSeleccionado}
      fuentes={fuentes}
      onCerrar={() => setSeleccionado(null)}
      onConfirmar={manejarConfirmar}
      onEditar={() => editar(eventoSeleccionado)}
      onDescartar={manejarDescartar}
      onCombinar={() => combinar(eventoSeleccionado)}
    />
  );

  const sinDatosPorFuentes = salud.fuentes_con_error > 0;
  const variante = total > 0 ? 'sin-resultados' : sinDatosPorFuentes || inst.errorCarga ? 'sin-datos' : 'sin-eventos';

  // Sin modo elegido no se dibuja el mapa. El `return` va acá abajo y no arriba
  // porque todos los hooks de este componente tienen que haber corrido igual:
  // la instantánea que alimenta los dos contadores es la misma que después
  // alimenta el mapa, y montarla recién al elegir haría que la pantalla de
  // elección mostrara guiones y el mapa arrancara en frío.
  if (modo === null) {
    return (
      <EleccionModo
        activos={inst.eventos.length}
        predicciones={prediccionesQueImportan}
        cierres={cierres}
        cargando={sinConteos}
        onElegir={elegirModo}
      />
    );
  }

  return (
    <div key={modo} className="animar-abrir-mapa flex h-full min-h-0 flex-col gap-2 p-2 lg:gap-3 lg:p-3">
      <CabeceraModo modo={modo} onCambiar={elegirModo} onVolver={() => elegirModo(null)}
        estimaciones={sinConteos ? null : prediccionesQueImportan} cierres={sinConteos ? null : cierres} />

      {/* La tira de salud cuenta eventos activos, observaciones y pendientes de
          revisar: son los números del pipeline de HECHOS. Encima de un mapa de
          predicciones daría a entender que esos 381 eventos son lo que el mapa
          está dibujando, y no lo son. El aviso de cobertura sí queda en los dos
          modos: una fuente caída degrada tanto el hecho como la inferencia. */}
      {modo === 'activos' && (
      <TarjetasSalud
        salud={{ ...salud, eventos_activos: total, pendientes_revision: pendientesTotal,
          fuentes_total: fuentes.filter((f) => !['apagada', 'pausada'].includes(f.estado_salud)).length }}
        escenario={inst.escenario}
        ahora={inst.ahora}
        onLimpiarFiltros={limpiarFiltros}
        onFiltrarPendientes={() => { alternarLista(true); setSoloEnVista(false); setFiltros({ soloPendientes: true }); }}
        onActivarObservaciones={() => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, observaciones: true } }))}
        cargando={sinConteos}
      />
      )}

      {fuentesConProblema.length > 0 && (
        <AvisoCobertura fuentes={fuentesConProblema} expandido={avisoExpandido} onAlternar={() => setAvisoExpandido((v) => !v)} />
      )}

      {modo === 'activos' && <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 text-xs">
        <div role="group" aria-label="Vista de partes" className="flex rounded-md border border-border p-0.5 min-[900px]:hidden">
          {['Mapa', 'Lista'].map((nombre) => {
            const lista = nombre === 'Lista';
            return <button type="button" key={nombre} aria-pressed={mostrarLista === lista}
              onClick={() => alternarLista(lista)}
              className={cn('min-h-8 rounded px-3 focus-visible:outline-ring', mostrarLista === lista && 'bg-accent font-medium')}>
              {nombre}
            </button>;
          })}
        </div>
        {!sinConteos && <span className="text-muted-foreground" role="status">
          {eventosMapa.length} de {total} partes · {programados} programados · {sinUbicar} sin ubicación
        </span>}
      </div>}
      {!sinConteos && modo === 'predicciones' && !amenazas.length && <span role="status" className="text-xs">
        Sin avisos vigentes sobre el nivel informativo. <Link className="underline" href="/cobertura">Revisar cobertura</Link>
      </span>}
      {(modo === 'activos' ? total : amenazas.length) >= TOPE_EVENTOS && <p className="shrink-0 text-xs" role="status">
        El mapa muestra hasta {TOPE_EVENTOS} registros por capa.{' '}
        <Link className="underline" href={modo === 'activos' ? '/feed' : '/amenazas?ventana=24'}>Consultar el listado</Link>
      </p>}

      {/* En predicciones el mapa se queda con todo el ancho: la columna de la
          izquierda lista EVENTOS, y una lista de hechos al lado de un mapa de
          inferencias es justamente la mezcla que este modo existe para evitar.
          El listado de amenazas ya vive en `/amenazas`, con su propia
          advertencia arriba de todo. */}
      <div
        className={cn(
          'grid min-h-[310px] flex-1 grid-rows-[minmax(0,1fr)] gap-3',
          modo === 'activos'
            ? 'grid-cols-1 min-[900px]:grid-cols-[350px_minmax(0,1fr)] min-[1440px]:grid-cols-[340px_minmax(0,1fr)_360px]'
            : 'grid-cols-1',
        )}
      >
        <div className={cn('card-app flex min-h-0 min-w-0 flex-col overflow-hidden', modo !== 'activos' ? 'hidden' : !mostrarLista && 'max-[900px]:hidden')}>
          <FiltrosEventos
            filtros={filtros}
            onCambiar={setFiltros}
            total={total}
            visibles={eventosFiltrados.length}
            soloEnVista={soloEnVista}
            onSoloEnVista={setSoloEnVista}
            pendientes={pendientesTotal}
            refTexto={refTexto}
          />
          <div className="flex min-h-0 flex-1">
            {inst.cargando ? (
              <EstadoVacio variante="cargando" />
            ) : eventosFiltrados.length === 0 ? (
              <EstadoVacio variante={variante} fuentesConProblema={salud.fuentes_con_error} ultimaActualizacion={inst.ahora} onLimpiarFiltros={total > 0 ? limpiarFiltros : undefined} />
            ) : (
              <ListaEventos
                eventos={eventosFiltrados}
                conteosTotal={conteosPorCategoriaTotal}
                seleccionadoId={eventoSeleccionado?.id ?? null}
                onSeleccionar={manejarSeleccionLista}
                onHover={manejarHoverFila}
                onFiltrarCategoria={manejarFiltrarCategoria}
                visibilidadPorCategoria={visibilidadPorCategoria}
                onAlternarVisibilidad={alternarVisibilidadCategoria}
                refLista={listaRef}
              />
            )}
          </div>
        </div>

        <div className={cn("card-app relative min-h-0 min-w-0 overflow-hidden", modo === 'activos' && mostrarLista && 'max-[900px]:hidden')}>
          <MapaNucleo
            ref={mapaRef}
            colecciones={colecciones}
            visibles={visibles}
            seleccionado={seleccionado}
            onSeleccionar={manejarSeleccionMapa}
            onHover={manejarHoverMapa}
            onMoverVista={setUltimaVista}
            onPrimerRender={setPrimerRenderMs}
            tema={tema}
            tratamiento={tratamiento}
            ariaLabel={modo === 'activos' ? 'Mapa de eventos viales' : 'Riesgo por tramo a 24 horas'}
            className="absolute inset-0"
          />
          {fuentesConProblema.length > 0 && (
            <div
              className="absolute top-2 right-12 z-20 flex size-6 items-center justify-center rounded-full bg-(--salud-error) shadow-[var(--sombra-flotante)]"
              title="Cobertura degradada"
            >
              <AlertTriangle className="size-3.5 text-(--mapa-halo)" aria-hidden="true" />
            </div>
          )}
          <RailMapa
            visibles={visibles}
            onCambiarVisibles={setVisibles}
            conteos={conteosSubcategoria}
            capasVacias={capasVacias}
            tratamiento={tratamiento}
            onCambiarTratamiento={(t) => setTratamientoUrl(t)}
          />
          {amenazaSeleccionada && visibles.conceptuales.predicciones && (
            <div className="absolute right-2 bottom-7 left-2 z-20 mx-auto flex max-w-sm items-center justify-between gap-2 rounded-md border border-border bg-card p-3 text-xs shadow-md" role="status">
              <div className="min-w-0">
                <strong>{amenazaSeleccionada.forzada_por_cierre ? 'Cierre oficial' : 'Estimación del motor'}</strong>
                <p>{amenazaSeleccionada.ruta ?? amenazaSeleccionada.provincia} {formatearKm(amenazaSeleccionada.km_desde, amenazaSeleccionada.km_hasta)}</p>
                {!USA_MOCK && <Link className="font-medium underline underline-offset-2" href={`/amenazas/${amenazaSeleccionada.id}`}>Ver evidencia del tramo</Link>}
              </div>
              <button type="button" className="min-h-9 rounded border px-2" onClick={() => setSeleccionado(null)}>Cerrar</button>
            </div>
          )}
          {dev && <PanelRendimiento primerRenderMs={primerRenderMs} ultimaMedicion={ultimaMedicion} midiendo={midiendo} onMedir={manejarMedirPan} />}
        </div>

        {modo === 'activos' && <div className="card-app hidden min-h-0 overflow-hidden min-[1440px]:block">{panel}</div>}
      </div>

      <Sheet open={(!esPantallaAncha || modo === 'predicciones') && !!eventoSeleccionado} onOpenChange={(o) => !o && setSeleccionado(null)}>
        <SheetContent side="right" showCloseButton={false} className="data-[side=right]:w-[min(100%,24rem)]">
          <SheetTitle className="sr-only">Detalle del evento</SheetTitle>
          {panel}
        </SheetContent>
      </Sheet>

      {enEdicion && <DialogoEditar evento={enEdicion} onCerrar={() => editar(null)} />}
      {enCombinacion && <DialogoCombinar origen={enCombinacion} candidatos={inst.eventos}
        onCerrar={() => combinar(null)} />}

      <HojaAtajos
        abierto={mostrarAtajos}
        onCerrar={() => setMostrarAtajos(false)}
        atajos={[
          { teclas: ['/'], descripcion: 'Buscar' },
          { teclas: ['v'], descripcion: 'Sólo en vista' },
          { teclas: ['p'], descripcion: 'Pendientes de validar' },
          { teclas: ['f'], descripcion: 'Encuadrar selección' },
          { teclas: ['t'], descripcion: 'Cambiar tema' },
          { teclas: ['1'], descripcion: 'Capa: eventos' },
          { teclas: ['2'], descripcion: 'Capa: observaciones' },
          { teclas: ['3'], descripcion: 'Capa: predicciones' },
          { teclas: ['4'], descripcion: 'Capa: datos crudos' },
          { teclas: ['Escape'], descripcion: 'Deseleccionar' },
          { teclas: ['?'], descripcion: 'Esta ayuda' },
        ]}
      />
    </div>
  );
}
