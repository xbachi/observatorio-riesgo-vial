/**
 * Validación de formulario (nativa, sin zod): sólo forma y completitud de lo
 * que el operador tipeó. Cero regla de negocio — eso lo decide el backend al
 * recibir el `CargaManual`.
 */
import { conZona } from '@/data/seguimiento';
import type { BorradorCarga } from './tipos-carga';

export function validarCarga(borrador: BorradorCarga, ahoraIso: string): Record<string, string> {
  const errores: Record<string, string> = {};

  if (!borrador.clase) errores.clase = 'Elegí una clase de carga.';
  if (!borrador.tipo) errores.tipo = 'Elegí un tipo de amenaza.';
  if (borrador.descripcion.trim().length < 10) errores.descripcion = 'Describí qué se observó (mínimo 10 caracteres).';
  if (!borrador.ubicacion) errores.ubicacion = 'Definí una ubicación completa.';

  if (borrador.ocurrido_desde && borrador.ocurrido_hasta) {
    const desde = new Date(conZona(borrador.ocurrido_desde)!).getTime();
    const hasta = new Date(conZona(borrador.ocurrido_hasta)!).getTime();
    if (Number.isFinite(desde) && Number.isFinite(hasta) && hasta < desde) {
      errores.ocurrido_hasta = 'El fin no puede ser anterior al inicio.';
    }
  }

  if (borrador.clase === 'prediccion') {
    if (!borrador.ocurrido_desde) {
      errores.ocurrido_desde = 'Una predicción necesita un inicio estimado.';
    } else {
      const desde = new Date(conZona(borrador.ocurrido_desde)!).getTime();
      const ahora = new Date(ahoraIso).getTime();
      if (Number.isFinite(desde) && desde <= ahora) {
        errores.ocurrido_desde = 'El inicio de una predicción tiene que ser futuro.';
      }
    }
  }

  if (!borrador.origen.tipo) errores.origen_tipo = 'Elegí el tipo de origen.';
  if (!borrador.origen.nombre.trim()) errores.origen_nombre = 'Indicá el nombre del origen.';
  if (!borrador.cargado_por.trim()) errores.cargado_por = 'Indicá quién carga el dato.';

  return errores;
}
