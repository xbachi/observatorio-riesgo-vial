/**
 * ESTO LO ESCRIBE EL BACKEND (`impactos.verificado_por/verificado_en`, migración
 * 043, firmado desde la pantalla de revisión); acá es un stand-in determinista.
 *
 * A propósito NO cubre a todos los eventos: la mayoría no tiene firma y la ficha
 * tiene que decir "sin verificación humana" con esas palabras. Si todos los
 * fixtures tuvieran firma, el estado que más se ve en producción sería el único
 * que nunca se mira en desarrollo.
 */
import type { VerificacionHumana } from '../tipos';
import { haceHoras } from './tiempo';

/** Firmas por `event_id`. Un id ausente = nadie miró todavía. */
export function crearVerificacionesBase(ahora: Date): Record<number, VerificacionHumana[]> {
  return {
    // Evento 1 (RN9 285-290): corte confirmado y firmado por un analista.
    1: [
      {
        id: 1,
        tramo_id: 9285,
        ruta: 'RN9',
        km_desde: 280,
        km_hasta: 290,
        fenomeno: 'manifestacion',
        consecuencia: 'corte_total',
        origen: 'corroborado',
        verificado_por: 'dashboard',
        verificado_en: haceHoras(ahora, 3),
        nota: 'Confirmado contra el parte de Vialidad Nacional de las 09:40.',
      },
    ],
    // Evento 3 (RN7 km 120): el analista miró y la consecuencia fue MENOR que
    // la catalogada. Una firma que corrige vale igual que una que confirma.
    3: [
      {
        id: 2,
        tramo_id: 7120,
        ruta: 'RN7',
        km_desde: 120,
        km_hasta: 130,
        fenomeno: 'accidente',
        consecuencia: 'precaucion',
        origen: 'corroborado',
        verificado_por: 'dashboard',
        verificado_en: haceHoras(ahora, 11),
        nota: 'Media calzada habilitada; el medio hablaba de corte total.',
      },
    ],
  };
}
