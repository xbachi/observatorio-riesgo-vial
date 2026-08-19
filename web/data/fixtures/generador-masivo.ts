/**
 * ESTO LO HACE EL BACKEND; el front sólo lo consume. Generador masivo determinista de
 * eventos/observaciones/documentos/revisiones para el escenario `quinientos`. Mismo
 * `(cantidad, semilla)` ⇒ misma salida byte a byte (nada de `Math.random`, nada de `Date.now()`).
 */
import type { EventoNucleo, FuenteNucleo, ObservacionNucleo, Situacion } from '../tipos-front';
import type { ClaseVehiculo, Contradiccion, DocumentoCrudo, EventoRevision, GeometriaGeoJSON, NaturalezaVentana, Posicion, Sentido, Severidad, TipoEvento, VeredictoHumano } from '../tipos';
import { TIPOS_EVENTO, SEVERIDADES } from '../tipos';
import { TAXONOMIA_POR_TIPO } from '../taxonomia';
import { cajaDe, provinciaAproximada, puntoEnKm, segmentoEntreKm, TRAZAS } from './trazas-rutas';
import { crearAleatorio } from './semilla';
import { dentroDeHoras, haceMin } from './tiempo';

const RUTAS = Object.keys(TRAZAS);

/** pares de tipos operacionalmente incompatibles, para armar contradicciones bien formadas */
const PARES_CONTRADICTORIOS: Array<[TipoEvento, TipoEvento]> = [
  ['frontera_cerrada', 'frontera_demora'],
  ['corte_total', 'corte_parcial'],
];

interface ResultadoGenerador {
  eventos: EventoNucleo[];
  observaciones: ObservacionNucleo[];
  documentos: DocumentoCrudo[];
  revisiones: EventoRevision[];
}

type UnidadActiva = { situacion: Exclude<Situacion, 'EN_CONFLICTO'> };
type UnidadConflicto = { situacion: 'EN_CONFLICTO' };
type Unidad = UnidadActiva | UnidadConflicto;

export function generarEventos(cantidad: number, semilla: number, ahora: Date, fuentes: readonly FuenteNucleo[]): ResultadoGenerador {
  const aleatorio = crearAleatorio(semilla);
  const fuentesUtilizables = fuentes.filter((f) => f.clave !== 'manual');

  const eventos: EventoNucleo[] = [];
  const observaciones: ObservacionNucleo[] = [];
  const documentos: DocumentoCrudo[] = [];
  const revisiones: EventoRevision[] = [];

  let idEvento = 1000;
  let idObs = 1000;
  let idDoc = 1000;
  let idRev = 1000;

  // -- distribución de situaciones --
  const nPronosticado = Math.round(cantidad * 0.15);
  const nSinConfirmar = Math.round(cantidad * 0.1);
  let nEnConflicto = Math.round(cantidad * 0.05);
  if (nEnConflicto % 2 !== 0) nEnConflicto -= 1; // se arman de a pares
  const nVencido = Math.round(cantidad * 0.07);
  const nRevocado = Math.round(cantidad * 0.03);
  const nActivo = Math.max(0, cantidad - nPronosticado - nSinConfirmar - nEnConflicto - nVencido - nRevocado);

  const unidades: Unidad[] = [];
  for (let i = 0; i < nActivo; i++) unidades.push({ situacion: 'ACTIVO' });
  for (let i = 0; i < nPronosticado; i++) unidades.push({ situacion: 'PRONOSTICADO' });
  for (let i = 0; i < nSinConfirmar; i++) unidades.push({ situacion: 'SIN_CONFIRMAR' });
  for (let i = 0; i < nVencido; i++) unidades.push({ situacion: 'VENCIDO' });
  for (let i = 0; i < nRevocado; i++) unidades.push({ situacion: 'REVOCADO' });
  const paresConflicto = nEnConflicto / 2;
  for (let i = 0; i < paresConflicto; i++) unidades.push({ situacion: 'EN_CONFLICTO' });

  // Fisher-Yates determinista: mismo semilla ⇒ mismo orden siempre
  for (let i = unidades.length - 1; i > 0; i--) {
    const j = aleatorio.entero(0, i);
    const tmp = unidades[i]!;
    unidades[i] = unidades[j]!;
    unidades[j] = tmp;
  }

  function fuenteAleatoria(): FuenteNucleo {
    return aleatorio.elegir(fuentesUtilizables);
  }

  function elegirSentido(): Sentido {
    return aleatorio.elegir(['ambos', 'ambos', 'ambos', 'ambos', 'ambos', 'ambos', 'ambos', 'ascendente', 'descendente', 'desconocido'] as const);
  }

  interface Geometria {
    ruta: string | null;
    geom: GeometriaGeoJSON | null;
    derivada: boolean;
    kmDesde: number | null;
    kmHasta: number | null;
  }

  function elegirGeometria(): Geometria {
    const r = aleatorio.siguiente();
    // ~4% Polygon chico (no ligado a un km exacto de la traza)
    if (r < 0.04) {
      const ruta = aleatorio.elegir(RUTAS);
      const traza = TRAZAS[ruta]!;
      const kmCentro = aleatorio.entero(traza.km[0]!, traza.km[traza.km.length - 1]!);
      const centro = puntoEnKm(ruta, kmCentro);
      if (!centro) return { ruta, geom: null, derivada: false, kmDesde: null, kmHasta: null };
      const delta = 0.05 + aleatorio.siguiente() * 0.1;
      const anillo: Posicion[] = [
        [centro[0] - delta, centro[1] - delta],
        [centro[0] + delta, centro[1] - delta],
        [centro[0] + delta, centro[1] + delta],
        [centro[0] - delta, centro[1] + delta],
        [centro[0] - delta, centro[1] - delta],
      ];
      return { ruta, geom: { type: 'Polygon', coordinates: [anillo] }, derivada: false, kmDesde: kmCentro, kmHasta: kmCentro };
    }
    // 8%: sin geolocalizar (geom null, pero la ruta se conoce por texto)
    if (r < 0.12) {
      return { ruta: aleatorio.elegir(RUTAS), geom: null, derivada: false, kmDesde: null, kmHasta: null };
    }
    // 22%: Point
    if (r < 0.34) {
      const ruta = aleatorio.elegir(RUTAS);
      const traza = TRAZAS[ruta]!;
      const km = aleatorio.entero(traza.km[0]!, traza.km[traza.km.length - 1]!);
      const p = puntoEnKm(ruta, km);
      return { ruta, geom: p ? { type: 'Point', coordinates: p } : null, derivada: true, kmDesde: km, kmHasta: null };
    }
    // resto (~66%): LineString de 3-25 km
    const ruta = aleatorio.elegir(RUTAS);
    const traza = TRAZAS[ruta]!;
    const kmMax = traza.km[traza.km.length - 1]!;
    const largo = aleatorio.entero(3, 25);
    const kmDesde = aleatorio.entero(0, Math.max(0, kmMax - largo));
    const kmHasta = Math.min(kmMax, kmDesde + largo);
    const puntos = segmentoEntreKm(ruta, kmDesde, kmHasta);
    return { ruta, geom: puntos ? { type: 'LineString', coordinates: puntos } : null, derivada: true, kmDesde, kmHasta };
  }

  function corredoresDe(ruta: string | null): string[] {
    if (ruta === 'RN9') return ['c1'];
    if (ruta === 'RN33' || ruta === 'RN35') return ['c2'];
    return [];
  }

  function contentTypePorTipoFuente(tipo: FuenteNucleo['tipo']): string {
    switch (tipo) {
      case 'api':
        return 'application/json';
      case 'rss':
        return 'application/rss+xml';
      case 'pdf':
        return 'application/pdf';
      default:
        return 'text/html';
    }
  }

  /** crea 1 observación + 1 documento crudo para un evento, devuelve la observación creada */
  function crearObservacion(params: {
    eventId: number;
    fuente: FuenteNucleo;
    tipo: TipoEvento;
    severidad: Severidad | null;
    geom: GeometriaGeoJSON | null;
    ruta: string | null;
    kmDesde: number | null;
    kmHasta: number | null;
    sentido: Sentido;
    naturalezaVentana: NaturalezaVentana;
    ocurridoDesde: string | null;
    ocurridoHasta: string | null;
    creadoEn: string;
    publicadoEn: string;
    restriccionTonelaje: number | null;
    restriccionCadenas: boolean | null;
    restriccionClase: ClaseVehiculo | null;
  }): ObservacionNucleo {
    const taxonomia = TAXONOMIA_POR_TIPO[params.tipo];
    const esLlm = params.fuente.tipo === 'rss' || (params.fuente.tipo === 'scraper' && aleatorio.probabilidad(0.5));
    const obsId = idObs++;
    const docId = idDoc++;
    const provincia = params.ruta ? provinciaAproximada(params.ruta, params.kmDesde ?? 0) : null;

    documentos.push({
      id: docId,
      source_id: params.fuente.id,
      ingestion_run_id: null,
      url: params.fuente.url_base ? `${params.fuente.url_base}#evt-${params.eventId}-${obsId}` : null,
      contenido_hash: `gen-${obsId.toString(16).padStart(12, '0')}`,
      contenido_texto: `${params.tipo} en ${params.ruta ?? 'ruta sin identificar'}${params.kmDesde !== null ? ` km ${params.kmDesde}` : ''}, reportado por ${params.fuente.nombre}.`,
      contenido_binario_path: null,
      capturado_en: params.creadoEn,
      content_type: contentTypePorTipoFuente(params.fuente.tipo),
      metadatos: {},
    });

    const probabilidadOcurrencia = params.fuente.clave === 'tomtom' ? Number((0.5 + aleatorio.siguiente() * 0.45).toFixed(2)) : null;

    return {
      id: obsId,
      raw_document_id: docId,
      source_id: params.fuente.id,
      event_id: params.eventId,
      tipo: params.tipo,
      ruta: params.ruta,
      jurisdiccion: params.ruta ? 'nacional' : null,
      km_desde: params.kmDesde,
      km_hasta: params.kmHasta,
      sentido: params.sentido,
      localidad: null,
      provincia,
      causa: null,
      descripcion_original: `${params.tipo} en ${params.ruta ?? 'ruta sin identificar'}${params.kmDesde !== null ? ` km ${params.kmDesde}` : ''}.`,
      severidad: params.severidad,
      extraido_por: esLlm ? 'llm' : 'regla',
      modelo_llm: esLlm ? 'claude-sonnet-4-6' : null,
      confianza_extraccion: esLlm ? Number((0.5 + aleatorio.siguiente() * 0.45).toFixed(2)) : null,
      geom: params.geom,
      id_externo: aleatorio.probabilidad(0.4) ? `${params.fuente.clave}-${obsId}` : null,
      creado_en: params.creadoEn,
      ocurrido_desde: params.ocurridoDesde,
      ocurrido_hasta: params.ocurridoHasta,
      publicado_en: params.publicadoEn,
      naturaleza_ventana: params.naturalezaVentana,
      probabilidad_ocurrencia: probabilidadOcurrencia,
      restriccion_tonelaje_max_kg: params.restriccionTonelaje,
      restriccion_cadenas: params.restriccionCadenas,
      restriccion_clase_vehiculo: params.restriccionClase,
      fuente_clave: params.fuente.clave,
      linaje_raiz: params.fuente.linaje_raiz,
      categoria: taxonomia.categoria,
      subcategoria: taxonomia.subcategoria,
    };
  }

  function crearRevisionAlta(evento: EventoNucleo, conocidoDesde: string, conocidoHasta: string | null): void {
    revisiones.push({
      id: idRev++,
      event_id: evento.id,
      conocido_desde: conocidoDesde,
      conocido_hasta: conocidoHasta,
      motivo: 'alta',
      campos_cambiados: [],
      ingestion_run_id: null,
      tipo: evento.tipo,
      severidad: evento.severidad,
      estado: conocidoHasta === null ? evento.estado : 'activo',
      naturaleza_ventana: evento.naturaleza_ventana,
      ruta: evento.ruta,
      km_desde: evento.km_desde,
      km_hasta: evento.km_hasta,
      confianza: evento.confianza,
      probabilidad_ocurrencia: evento.probabilidad_ocurrencia,
      cantidad_fuentes: evento.cantidad_fuentes,
      contradicho: evento.contradicciones.length > 0,
      ocurrido_desde: evento.ocurrido_desde,
      ocurrido_hasta: evento.ocurrido_hasta,
      publicado_en: evento.publicado_en,
      primera_vez_visto: evento.primera_vez_visto,
      ultima_actualizacion: conocidoHasta === null ? evento.ultima_actualizacion : conocidoDesde,
    });
  }

  function crearRevisionCambioEstado(evento: EventoNucleo, conocidoDesde: string): void {
    revisiones.push({
      id: idRev++,
      event_id: evento.id,
      conocido_desde: conocidoDesde,
      conocido_hasta: null,
      motivo: 'cambio',
      campos_cambiados: ['estado'],
      ingestion_run_id: null,
      tipo: evento.tipo,
      severidad: evento.severidad,
      estado: evento.estado,
      naturaleza_ventana: evento.naturaleza_ventana,
      ruta: evento.ruta,
      km_desde: evento.km_desde,
      km_hasta: evento.km_hasta,
      confianza: evento.confianza,
      probabilidad_ocurrencia: evento.probabilidad_ocurrencia,
      cantidad_fuentes: evento.cantidad_fuentes,
      contradicho: evento.contradicciones.length > 0,
      ocurrido_desde: evento.ocurrido_desde,
      ocurrido_hasta: evento.ocurrido_hasta,
      publicado_en: evento.publicado_en,
      primera_vez_visto: evento.primera_vez_visto,
      ultima_actualizacion: evento.ultima_actualizacion,
    });
  }

  function construirEventoBase(situacion: Exclude<Situacion, 'EN_CONFLICTO'>, tipoForzado: TipoEvento | null): void {
    const id = idEvento++;
    const geometria = elegirGeometria();
    const tipo = tipoForzado ?? aleatorio.elegir(TIPOS_EVENTO);
    const taxonomia = TAXONOMIA_POR_TIPO[tipo];
    const severidad = aleatorio.probabilidad(0.9) ? aleatorio.elegir(SEVERIDADES) : null;
    const multiFuente = situacion === 'ACTIVO' && aleatorio.probabilidad(0.15);
    const sentido = elegirSentido();

    let naturalezaVentana: NaturalezaVentana = 'observada';
    let ocurridoDesde: string | null;
    let ocurridoHasta: string | null = null;
    let primeraVezVisto: string;
    let ultimaActualizacion: string;
    let confianza: number;
    let estado: EventoNucleo['estado'] = 'activo';
    let revisadoPorHumano = false;
    let veredictoHumano: VeredictoHumano | null = null;
    let pendienteValidacion = false;

    switch (situacion) {
      case 'PRONOSTICADO': {
        naturalezaVentana = aleatorio.elegir(['pronosticada', 'anunciada'] as const);
        const horasInicio = aleatorio.entero(2, 72);
        ocurridoDesde = dentroDeHoras(ahora, horasInicio);
        ocurridoHasta = dentroDeHoras(ahora, horasInicio + aleatorio.entero(6, 48));
        primeraVezVisto = haceMin(ahora, aleatorio.entero(10, 600));
        ultimaActualizacion = haceMin(ahora, aleatorio.entero(0, 60));
        confianza = Number((0.4 + aleatorio.siguiente() * 0.4).toFixed(2));
        break;
      }
      case 'SIN_CONFIRMAR': {
        ocurridoDesde = haceMin(ahora, aleatorio.entero(5, 300));
        primeraVezVisto = ocurridoDesde;
        ultimaActualizacion = ocurridoDesde;
        confianza = Number((0.2 + aleatorio.siguiente() * 0.3).toFixed(2));
        pendienteValidacion = true;
        break;
      }
      case 'VENCIDO': {
        const minutosSinReporte = aleatorio.entero(2900, 6000); // > 48h
        ultimaActualizacion = haceMin(ahora, minutosSinReporte);
        primeraVezVisto = haceMin(ahora, minutosSinReporte + aleatorio.entero(60, 3000));
        ocurridoDesde = primeraVezVisto;
        confianza = Number((0.3 + aleatorio.siguiente() * 0.3).toFixed(2));
        estado = 'vencido';
        break;
      }
      case 'REVOCADO': {
        primeraVezVisto = haceMin(ahora, aleatorio.entero(60, 2000));
        ultimaActualizacion = haceMin(ahora, aleatorio.entero(5, 500));
        ocurridoDesde = primeraVezVisto;
        ocurridoHasta = ultimaActualizacion;
        confianza = Number((0.1 + aleatorio.siguiente() * 0.2).toFixed(2));
        estado = 'desmentido';
        revisadoPorHumano = true;
        veredictoHumano = aleatorio.probabilidad(0.7) ? 'incorrecto' : 'no_es_vial';
        break;
      }
      default: {
        // ACTIVO
        ultimaActualizacion = haceMin(ahora, aleatorio.entero(1, 400));
        primeraVezVisto = haceMin(ahora, aleatorio.entero(400, 4000));
        ocurridoDesde = primeraVezVisto;
        confianza = Number((0.5 + aleatorio.siguiente() * 0.45).toFixed(2));
        revisadoPorHumano = aleatorio.probabilidad(0.35);
        veredictoHumano = revisadoPorHumano ? 'correcto' : null;
      }
    }

    const restriccionTonelaje = tipo === 'restriccion_vehicular' ? aleatorio.elegir([15000, 20000, 30000, 45000]) : null;
    const restriccionClase: ClaseVehiculo | null = tipo === 'restriccion_vehicular' ? 'pesado' : null;
    const restriccionCadenas = tipo === 'nieve_hielo' && aleatorio.probabilidad(0.4) ? true : null;

    const primeraFuente = fuenteAleatoria();
    const obs1 = crearObservacion({
      eventId: id,
      fuente: primeraFuente,
      tipo,
      severidad,
      geom: geometria.geom,
      ruta: geometria.ruta,
      kmDesde: geometria.kmDesde,
      kmHasta: geometria.kmHasta,
      sentido,
      naturalezaVentana,
      ocurridoDesde,
      ocurridoHasta,
      creadoEn: primeraVezVisto,
      publicadoEn: primeraVezVisto,
      restriccionTonelaje,
      restriccionCadenas,
      restriccionClase,
    });
    const obsEvento = [obs1];

    if (multiFuente) {
      const cantidadExtra = aleatorio.entero(1, 2);
      const linajesUsados = new Set([primeraFuente.linaje_raiz]);
      for (let i = 0; i < cantidadExtra; i++) {
        const candidatas = fuentesUtilizables.filter((f) => !linajesUsados.has(f.linaje_raiz));
        if (candidatas.length === 0) break;
        const fuenteExtra = aleatorio.elegir(candidatas);
        linajesUsados.add(fuenteExtra.linaje_raiz);
        obsEvento.push(
          crearObservacion({
            eventId: id,
            fuente: fuenteExtra,
            tipo,
            severidad,
            geom: geometria.geom,
            ruta: geometria.ruta,
            kmDesde: geometria.kmDesde,
            kmHasta: geometria.kmHasta,
            sentido,
            naturalezaVentana,
            ocurridoDesde,
            ocurridoHasta,
            creadoEn: haceMin(ahora, Math.max(0, aleatorio.entero(0, 200))),
            publicadoEn: primeraVezVisto,
            restriccionTonelaje,
            restriccionCadenas,
            restriccionClase,
          }),
        );
      }
    }
    observaciones.push(...obsEvento);

    const linajesDistintos = new Set(obsEvento.map((o) => o.linaje_raiz));
    const cantidadFuentes = linajesDistintos.size;
    const probabilidadOcurrencia = obsEvento.find((o) => o.probabilidad_ocurrencia !== null)?.probabilidad_ocurrencia ?? null;

    let urgencia: EventoNucleo['urgencia'];
    let certeza: EventoNucleo['certeza'];
    switch (situacion) {
      case 'PRONOSTICADO':
        urgencia = aleatorio.elegir(['futura', 'esperada'] as const);
        certeza = 'probable';
        break;
      case 'SIN_CONFIRMAR':
        urgencia = 'inmediata';
        certeza = 'posible';
        break;
      case 'VENCIDO':
        urgencia = 'pasada';
        certeza = 'desconocida';
        break;
      case 'REVOCADO':
        urgencia = 'pasada';
        certeza = 'improbable';
        break;
      default:
        urgencia = 'inmediata';
        certeza = revisadoPorHumano ? 'observada' : 'posible';
    }

    const geom = geometria.geom;
    const evento: EventoNucleo = {
      id,
      tipo,
      ruta: geometria.ruta,
      jurisdiccion: geometria.ruta ? 'nacional' : null,
      km_desde: geometria.kmDesde,
      km_hasta: geometria.kmHasta,
      sentido,
      localidad: null,
      provincia: geometria.ruta ? provinciaAproximada(geometria.ruta, geometria.kmDesde ?? 0) : null,
      causa: null,
      resumen: `${tipo} en ${geometria.ruta ?? 'ruta sin identificar'}${geometria.kmDesde !== null ? ` km ${geometria.kmDesde}` : ''}.`,
      severidad,
      estado,
      confianza,
      cantidad_fuentes: cantidadFuentes,
      corredores: corredoresDe(geometria.ruta),
      geom,
      geom_derivada: geometria.derivada,
      primera_vez_visto: primeraVezVisto,
      ultima_actualizacion: ultimaActualizacion,
      revisado_por_humano: revisadoPorHumano,
      veredicto_humano: veredictoHumano,
      notas_revision: null,
      revisado_en: revisadoPorHumano ? ultimaActualizacion : null,
      ocurrido_desde: ocurridoDesde,
      ocurrido_hasta: ocurridoHasta,
      publicado_en: primeraVezVisto,
      naturaleza_ventana: naturalezaVentana,
      contradicciones: [],
      probabilidad_ocurrencia: probabilidadOcurrencia,
      clave_estable: `${geometria.ruta ?? 'sin-ruta'}-${geometria.kmDesde ?? 'x'}-${tipo}-${id}`,
      restriccion_tonelaje_max_kg: restriccionTonelaje,
      restriccion_cadenas: restriccionCadenas,
      restriccion_clase_vehiculo: restriccionClase,
      situacion,
      urgencia,
      certeza,
      categoria: taxonomia.categoria,
      subcategoria: taxonomia.subcategoria,
      fenomeno: taxonomia.fenomeno,
      pendiente_validacion: pendienteValidacion,
      caja: cajaDe(geom),
    };
    eventos.push(evento);

    if (situacion === 'VENCIDO') {
      crearRevisionAlta(evento, primeraVezVisto, evento.ultima_actualizacion);
      crearRevisionCambioEstado(evento, evento.ultima_actualizacion);
    } else if (situacion === 'REVOCADO') {
      crearRevisionAlta(evento, primeraVezVisto, evento.ultima_actualizacion);
      crearRevisionCambioEstado(evento, evento.ultima_actualizacion);
    } else {
      crearRevisionAlta(evento, primeraVezVisto, null);
    }
  }

  function construirParEnConflicto(): void {
    const [tipoA, tipoB] = aleatorio.elegir(PARES_CONTRADICTORIOS);
    const geometria = elegirGeometria();
    const idA = idEvento++;
    const idB = idEvento++;
    const primeraVezVisto = haceMin(ahora, aleatorio.entero(30, 500));
    const ultimaActualizacion = haceMin(ahora, aleatorio.entero(0, 30));
    const sentido = elegirSentido();

    const fuenteA = fuenteAleatoria();
    let fuenteB = fuenteAleatoria();
    let intentos = 0;
    while (fuenteB.clave === fuenteA.clave && intentos < 10) {
      fuenteB = fuenteAleatoria();
      intentos++;
    }

    function construirLado(id: number, otroId: number, tipo: TipoEvento, fuente: FuenteNucleo, estado: EventoNucleo['estado']): EventoNucleo {
      const taxonomia = TAXONOMIA_POR_TIPO[tipo];
      const severidad = aleatorio.elegir(SEVERIDADES);
      const confianza = Number((0.3 + aleatorio.siguiente() * 0.25).toFixed(2));
      const obs = crearObservacion({
        eventId: id,
        fuente,
        tipo,
        severidad,
        geom: geometria.geom,
        ruta: geometria.ruta,
        kmDesde: geometria.kmDesde,
        kmHasta: geometria.kmHasta,
        sentido,
        naturalezaVentana: 'observada',
        ocurridoDesde: primeraVezVisto,
        ocurridoHasta: null,
        creadoEn: primeraVezVisto,
        publicadoEn: primeraVezVisto,
        restriccionTonelaje: null,
        restriccionCadenas: null,
        restriccionClase: null,
      });
      observaciones.push(obs);

      const contradiccion: Contradiccion = {
        fuente: fuente.clave,
        tipo,
        categoria: fuente.categoria_confianza,
        fuente_contraria: fuente.clave === fuenteA.clave ? fuenteB.clave : fuenteA.clave,
        tipo_contrario: fuente.clave === fuenteA.clave ? tipoB : tipoA,
        categoria_contraria: fuente.clave === fuenteA.clave ? fuenteB.categoria_confianza : fuenteA.categoria_confianza,
        evento_contrario: otroId,
      };

      const geom = geometria.geom;
      const evento: EventoNucleo = {
        id,
        tipo,
        ruta: geometria.ruta,
        jurisdiccion: geometria.ruta ? 'nacional' : null,
        km_desde: geometria.kmDesde,
        km_hasta: geometria.kmHasta,
        sentido,
        localidad: null,
        provincia: geometria.ruta ? provinciaAproximada(geometria.ruta, geometria.kmDesde ?? 0) : null,
        causa: null,
        resumen: `${tipo} en ${geometria.ruta ?? 'ruta sin identificar'}, en conflicto con el evento ${otroId}.`,
        severidad,
        estado,
        confianza,
        cantidad_fuentes: 1,
        corredores: corredoresDe(geometria.ruta),
        geom,
        geom_derivada: geometria.derivada,
        primera_vez_visto: primeraVezVisto,
        ultima_actualizacion: ultimaActualizacion,
        revisado_por_humano: false,
        veredicto_humano: null,
        notas_revision: null,
        revisado_en: null,
        ocurrido_desde: primeraVezVisto,
        ocurrido_hasta: null,
        publicado_en: primeraVezVisto,
        naturaleza_ventana: 'observada',
        contradicciones: [contradiccion],
        probabilidad_ocurrencia: obs.probabilidad_ocurrencia,
        clave_estable: `${geometria.ruta ?? 'sin-ruta'}-${geometria.kmDesde ?? 'x'}-${tipo}-${id}`,
        restriccion_tonelaje_max_kg: null,
        restriccion_cadenas: null,
        restriccion_clase_vehiculo: null,
        situacion: 'EN_CONFLICTO',
        urgencia: 'inmediata',
        certeza: fuente.categoria_confianza === 'oficial' ? 'observada' : 'posible',
        categoria: taxonomia.categoria,
        subcategoria: taxonomia.subcategoria,
        fenomeno: taxonomia.fenomeno,
        pendiente_validacion: false,
        caja: cajaDe(geom),
      };
      eventos.push(evento);
      crearRevisionAlta(evento, primeraVezVisto, null);
      return evento;
    }

    // el lado "oficial" (si alguna de las 2 fuentes lo es) queda activo; el otro, dudoso
    const aEsOficial = fuenteA.categoria_confianza === 'oficial';
    construirLado(idA, idB, tipoA, fuenteA, aEsOficial ? 'activo' : 'dudoso');
    construirLado(idB, idA, tipoB, fuenteB, aEsOficial ? 'dudoso' : 'activo');
  }

  for (const unidad of unidades) {
    if (unidad.situacion === 'EN_CONFLICTO') {
      construirParEnConflicto();
    } else {
      construirEventoBase(unidad.situacion, null);
    }
  }

  return { eventos, observaciones, documentos, revisiones };
}
