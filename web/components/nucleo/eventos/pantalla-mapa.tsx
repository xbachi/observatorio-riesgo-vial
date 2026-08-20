'use client';

import { useCallback, useMemo, useRef, useState, useSyncExternalStore } from 'react';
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
  useAmenazas,
  USA_MOCK,
  useEvento,
  useEventos,
  useFuentes,
  useInstantanea,
  useSalud,
} from '@/data';
import type { CambiosEdicion, CapasVisibles, CategoriaAmenaza, EventoNucleo, FiltrosEventos as FiltrosEventosValor, Subcategoria, CapaConceptual } from '@/data';
import { useAtajos } from '@/lib/nucleo/atajos';
import { useTema } from '@/lib/nucleo/tema';
import { cn } from '@/lib/utils';
import { useParametroUrl } from '@/lib/nucleo/url';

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

/**
 * Cabecera del mapa ya elegido: qué se está mirando y cómo cambiarlo.
 *
 * El interruptor está siempre a la vista y no escondido en el panel de capas
 * porque es la pregunta que la pantalla contesta, no una preferencia de
 * dibujo: quien mira predicciones tiene que saber en todo momento que ninguna
 * autoridad afirmó lo que está viendo.
 */
function CabeceraModo({
  modo,
  onCambiar,
  onVolver,
}: {
  modo: ModoMapa;
  onCambiar: (m: ModoMapa) => void;
  onVolver: () => void;
}) {
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-3">
      <h1 className="text-lg font-semibold tracking-tight text-foreground">
        {modo === 'activos' ? 'Lo que está pasando' : 'Lo que puede pasar'}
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
            {m === 'activos' ? 'Hechos' : 'Predicciones'}
          </button>
        ))}
      </div>

      {modo === 'predicciones' && (
        <>
          <span className="text-[0.7rem] text-muted-foreground">
            Inferencia nuestra: ninguna autoridad afirmó esto.
          </span>
          {/* El listado no se duplica acá: ya existe en `/amenazas`, con la
              advertencia metodológica arriba y el corte entre cierres
              confirmados e inferencias. Un segundo listado se desincroniza. */}
          <Link
            href="/amenazas"
            className="text-xs text-muted-foreground underline-offset-2 hover:text-foreground hover:underline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-ring"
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
        Cambiar de mapa
      </button>
    </div>
  );
}

/** Orquestador de la pantalla A: lista de eventos + mapa sincronizados. */
export function PantallaMapa() {
  const inst = useInstantanea();
  const salud = useSalud();
  const fuentes = useFuentes();
  const amenazas = useAmenazas();
  const esPantallaAncha = useEsPantallaAncha();

  // El modo vive en la URL y no en `useState`: un mapa de predicciones que
  // alguien mandó por chat tiene que abrirse en predicciones, y volver atrás
  // desde el detalle de un evento tiene que devolver al mapa que se estaba
  // mirando y no a la pantalla de elección otra vez.
  const [modoUrl, setModoUrl] = useParametroUrl('modo', null);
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
  const [dialogoEditarAbierto, setDialogoEditarAbierto] = useState(false);
  const [dialogoCombinarAbierto, setDialogoCombinarAbierto] = useState(false);

  const [seleccionadoIdUrl, setSeleccionadoIdUrl] = useParametroUrl('seleccionado', null);
  const [seleccionado, setSeleccionadoState] = useState<IdSeleccion | null>(() => {
    const id = seleccionadoIdUrl !== null ? Number(seleccionadoIdUrl) : NaN;
    return Number.isFinite(id) ? { capa: 'evento', id } : null;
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
      if (sel === null || sel.capa === 'evento') setSeleccionadoIdUrl(sel ? String(sel.id) : null);
    },
    [setSeleccionadoIdUrl],
  );

  const elegirModo = useCallback(
    (siguiente: ModoMapa) => {
      setModoUrl(siguiente);
      // Las capas se reponen al preset del modo. Es a propósito que pisen lo
      // que el usuario hubiera prendido a mano: cambiar de modo es cambiar de
      // mapa, no acumular capas de los dos.
      setVisibles((v) => ({ ...v, conceptuales: CAPAS_POR_MODO[siguiente] }));
      setSeleccionadoState(null);
    },
    [setModoUrl],
  );

  const filtrosEfectivos = useMemo<FiltrosEventosValor>(
    () => (soloEnVista && ultimaVista ? { ...filtros, idsVisibles: ultimaVista.idsVisibles } : filtros),
    [filtros, soloEnVista, ultimaVista],
  );

  const { eventos: eventosFiltrados, total } = useEventos(filtrosEfectivos);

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

  // Lo que la tarjeta de predicciones cuenta. `INFO` queda afuera: son casi
  // todas las filas y casi todo ruido de fondo (14.796 de 15.024 en la ventana
  // de 24 h), así que un contador que las incluyera diría «15.024» sobre un
  // mapa donde nada pide atención.
  const prediccionesQueImportan = useMemo(
    () => amenazas.filter((a) => a.estado !== 'INFO').length,
    [amenazas],
  );

  // El mapa refleja `filtros` en la capa de eventos; observaciones/crudos/amenazas son otra capa: todo el conjunto.
  const colecciones = useMemo(
    () => ({
      eventos: aColeccionEventos(eventosFiltrados),
      observaciones: aColeccionObservaciones(inst.observaciones),
      amenazas: aColeccionAmenazas(amenazas),
      crudos: aColeccionCrudos(inst.documentos, inst.observaciones),
    }),
    [eventosFiltrados, inst.observaciones, amenazas, inst.documentos],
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
  // Las observaciones del evento seleccionado salen de su DETALLE, no de la
  // instantánea: con datos reales la instantánea no las trae (son 11.768) y
  // filtrar sobre un arreglo vacío daba un "Observaciones (0)" que era falso.
  const detalleSeleccionado = useEvento(eventoSeleccionado?.id ?? null);
  const observacionesSeleccionado = detalleSeleccionado?.observaciones ?? [];

  const manejarSeleccionLista = useCallback(
    (evento: EventoNucleo) => {
      setSeleccionado({ capa: 'evento', id: evento.id });
      mapaRef.current?.volarA({ capa: 'evento', id: evento.id });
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
      '/': () => refTexto.current?.focus(),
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
    { activo: !dialogoEditarAbierto && !dialogoCombinarAbierto && !mostrarAtajos },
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

  async function manejarGuardarEdicion(cambios: CambiosEdicion) {
    if (!eventoSeleccionado) return;
    await repositorio.validacion.editar(eventoSeleccionado.id, cambios);
    anunciar(`Evento #${eventoSeleccionado.id} editado`);
  }

  async function manejarCombinar(idDestino: number) {
    if (!eventoSeleccionado) return;
    const idOrigen = eventoSeleccionado.id;
    await repositorio.validacion.combinar(idOrigen, idDestino);
    anunciar(`Evento #${idOrigen} combinado en #${idDestino}`);
    setDialogoCombinarAbierto(false);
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
      onEditar={() => setDialogoEditarAbierto(true)}
      onDescartar={manejarDescartar}
      onCombinar={() => setDialogoCombinarAbierto(true)}
    />
  );

  const sinDatosPorFuentes = salud.fuentes_con_error > 0;
  const variante = sinDatosPorFuentes ? 'sin-datos' : total > 0 ? 'sin-resultados' : 'sin-eventos';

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
        cargando={inst.cargando}
        onElegir={elegirModo}
      />
    );
  }

  return (
    <div key={modo} className="animar-abrir-mapa flex h-full min-h-0 flex-col gap-3 p-3">
      <CabeceraModo modo={modo} onCambiar={elegirModo} onVolver={() => setModoUrl(null)} />

      {/* La tira de salud cuenta eventos activos, observaciones y pendientes de
          revisar: son los números del pipeline de HECHOS. Encima de un mapa de
          predicciones daría a entender que esos 381 eventos son lo que el mapa
          está dibujando, y no lo son. El aviso de cobertura sí queda en los dos
          modos: una fuente caída degrada tanto el hecho como la inferencia. */}
      {modo === 'activos' && (
      <TarjetasSalud
        salud={salud}
        escenario={inst.escenario}
        ahora={inst.ahora}
        onLimpiarFiltros={() => setFiltros({})}
        onFiltrarPendientes={() => setFiltros((f) => ({ ...f, soloPendientes: true }))}
        onActivarObservaciones={() => setVisibles((v) => ({ ...v, conceptuales: { ...v.conceptuales, observaciones: true } }))}
        cargando={inst.cargando}
      />
      )}

      {fuentesConProblema.length > 0 && (
        <AvisoCobertura fuentes={fuentesConProblema} expandido={avisoExpandido} onAlternar={() => setAvisoExpandido((v) => !v)} />
      )}

      {/* En predicciones el mapa se queda con todo el ancho: la columna de la
          izquierda lista EVENTOS, y una lista de hechos al lado de un mapa de
          inferencias es justamente la mezcla que este modo existe para evitar.
          El listado de amenazas ya vive en `/amenazas`, con su propia
          advertencia arriba de todo. */}
      <div
        className={cn(
          'grid min-h-0 flex-1 gap-3',
          modo === 'activos'
            ? 'grid-cols-[360px_1fr] min-[1440px]:grid-cols-[340px_1fr_360px]'
            : 'grid-cols-1',
        )}
      >
        <div className={cn('card-app flex min-h-0 min-w-0 flex-col overflow-hidden', modo !== 'activos' && 'hidden')}>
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
              <EstadoVacio variante={variante} fuentesConProblema={salud.fuentes_con_error} ultimaActualizacion={inst.ahora} onLimpiarFiltros={total > 0 ? () => setFiltros({}) : undefined} />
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

        <div className="card-app relative min-h-0 overflow-hidden">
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
            ariaLabel="Mapa de eventos viales"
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
          {dev && <PanelRendimiento primerRenderMs={primerRenderMs} ultimaMedicion={ultimaMedicion} midiendo={midiendo} onMedir={manejarMedirPan} />}
        </div>

        {modo === 'activos' && <div className="card-app hidden min-h-0 overflow-hidden min-[1440px]:block">{panel}</div>}
      </div>

      <Sheet open={!esPantallaAncha && !!eventoSeleccionado} onOpenChange={(o) => !o && setSeleccionado(null)}>
        <SheetContent side="right">
          <SheetTitle className="sr-only">Detalle del evento</SheetTitle>
          {panel}
        </SheetContent>
      </Sheet>

      <DialogoEditar evento={eventoSeleccionado} abierto={dialogoEditarAbierto} onCerrar={() => setDialogoEditarAbierto(false)} onGuardar={manejarGuardarEdicion} />
      <DialogoCombinar origen={eventoSeleccionado} candidatos={inst.eventos} abierto={dialogoCombinarAbierto} onCerrar={() => setDialogoCombinarAbierto(false)} onCombinar={manejarCombinar} />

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
