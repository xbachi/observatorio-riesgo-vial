/**
 * ESTO LO ESCRIBE EL BACKEND (`impactos.verificado_por/verificado_en`, migración
 * 043, firmado desde la pantalla de revisión); acá es un stand-in determinista.
 *
 * Una fila = UNA FIRMA, no un `impacto`: el veredicto es sobre el hecho y toca
 * todas sus filas de un solo UPDATE. Ver `VerificacionDeHecho`.
 *
 * A propósito NO cubre a todos los eventos: la mayoría no tiene firma y la ficha
 * tiene que decir "sin verificación humana" con esas palabras. Si todos los
 * fixtures tuvieran firma, el estado que más se ve en producción sería el único
 * que nunca se mira en desarrollo.
 */
import type { VerificacionDeHecho } from '../tipos';
import { haceHoras } from './tiempo';

/** Firmas por `event_id`. Un id ausente = nadie miró todavía. */
export function crearVerificacionesBase(ahora: Date): Record<number, VerificacionDeHecho[]> {
  return {
    // Evento 1 (RN9 285-290): corte confirmado y firmado por un analista.
    1: [
      {
        verificado_por: 'dashboard',
        verificado_en: haceHoras(ahora, 3),
        consecuencia: 'corte_total',
        origen: 'corroborado',
        tramos: 2,
        fenomenos: ['manifestacion'],
        rutas: ['RN9'],
        nota: 'Confirmado contra el parte de Vialidad Nacional de las 09:40.',
      },
    ],
    // Evento 3 (RN7 km 120): el analista miró y la consecuencia fue MENOR que
    // la catalogada. Una firma que corrige vale igual que una que confirma.
    // Varios fenómenos y varios tramos en UNA firma: el caso que hace falta
    // mirar en desarrollo, porque es el que se descontrola en producción.
    3: [
      {
        verificado_por: 'dashboard',
        verificado_en: haceHoras(ahora, 11),
        consecuencia: 'precaucion',
        origen: 'corroborado',
        tramos: 27,
        fenomenos: ['lluvia', 'rafaga', 'temperatura_min', 'visibilidad'],
        rutas: ['RN7', 'RP31'],
        nota: 'Media calzada habilitada; el medio hablaba de corte total.',
      },
    ],
  };
}
