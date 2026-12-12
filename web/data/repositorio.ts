/**
 * Contrato del acceso a datos del dashboard.
 * La implementación mock vive en `./repositorio-mock.ts` y se re-exporta desde `./index.ts`.
 */
import type { DocumentoCrudo, EstadoAmenaza, VentanaHoras } from './tipos';
import type {
  AmenazaNucleo,
  CambiosEdicion,
  FirmaEdicion,
  CargaManual,
  DetalleDocumento,
  DetalleEvento,
  DetalleFuente,
  EventoNucleo,
  FiltrosEventos,
  FuenteNucleo,
  Instantanea,
  NombreEscenario,
  ObservacionNucleo,
  ResultadoCarga,
  SaludSistema,
} from './tipos-front';

export interface Repositorio {
  cargarEscenario(nombre: NombreEscenario): Promise<void>;
  /** filtra y ORDENA (severidad → urgencia → certeza → confianza desc → id) */
  listarEventos(filtros?: FiltrosEventos): Promise<EventoNucleo[]>;
  obtenerEvento(id: number): Promise<DetalleEvento | null>;
  listarObservaciones(f?: { eventId?: number; sourceId?: number; desde?: string }): Promise<ObservacionNucleo[]>;
  listarAmenazas(f?: { ventana?: VentanaHoras; estados?: EstadoAmenaza[] }): Promise<AmenazaNucleo[]>;
  listarFuentes(): Promise<FuenteNucleo[]>;
  obtenerFuente(id: number): Promise<DetalleFuente | null>;
  listarDocumentosCrudos(f?: { sourceId?: number; limite?: number }): Promise<DocumentoCrudo[]>;
  obtenerDocumentoCrudo(id: number): Promise<DetalleDocumento | null>;
  saludSistema(): Promise<SaludSistema>;
  validacion: {
    confirmar(id: number, nota?: string): Promise<EventoNucleo>;
    editar(id: number, cambios: CambiosEdicion, firma: FirmaEdicion): Promise<EventoNucleo>;
    descartar(id: number, veredicto: 'incorrecto' | 'no_es_vial', nota?: string): Promise<EventoNucleo>;
    /** las observaciones del origen pasan al destino; el origen queda `desmentido` */
    combinar(idOrigen: number, idDestino: number, firma: FirmaEdicion): Promise<EventoNucleo>;
  };
  crearCargaManual(carga: CargaManual): Promise<ResultadoCarga>;
  /** para useSyncExternalStore */
  suscribir(cb: () => void): () => void;
  /** snapshot inmutable (misma referencia si no cambió) */
  instantanea(): Instantanea;
}
