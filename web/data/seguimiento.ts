export interface Anotacion {
  id: number;
  clave: string;
  registrado_en: string;
  responsable: string;
  nota: string;
  abierto: boolean;
  revisar_en: string | null;
  evento_id: number | null;
  amenaza_id: number | null;
  ventana_horas: number | null;
  tramo_id: number | null;
  referencia: {
    ruta: string | null;
    provincia: string | null;
    localidad?: string | null;
    km_desde: number | null;
    km_hasta: number | null;
    km_oficial?: boolean | null;
    tipo?: string;
    estado: string;
  };
}

export interface Seguimiento extends Anotacion {
  vencido: boolean;
  vigencia: string;
  cambio: boolean;
  calculo_actual: number | null;
  unificado_en: number | null;
}

export interface Historial {
  cambios: Anotacion[];
  anteriores: boolean;
}

export interface Actualizacion {
  clave: string;
  anterior: number | null;
  amenaza: number | null;
  abierto: boolean;
  responsable: string;
  nota: string;
  revisar: string | null;
}

export const claveValida = (clave: string) => /^(?:e|t-(?:6|12|24|72|168))-[1-9]\d{0,15}$/.test(clave);

export function horaArgentina(iso: string | null) {
  return iso ? new Date(Date.parse(iso) - 3 * 3600000).toISOString().slice(0, 16) : "";
}

export function conZona(valor: string) {
  return valor ? `${valor}-03:00` : undefined;
}

// Un enlace de retorno sólo puede reconstruir el visor en el mismo sitio.
export function volverAlMapa(valor?: string | string[]) {
  if (!valor || typeof valor !== "string" || valor.length > 2000) return "/";
  return `/?${new URLSearchParams(valor).toString()}`;
}

export function errorDeRegistro(error: unknown) {
  const codigo = (error as { code?: string })?.code;
  if (codigo === "P0152") return "Otro operador guardó cambios. Revisá la última versión antes de volver a guardar.";
  if (codigo?.startsWith("22")) return "Revisá los datos y las horas ingresadas. El registro no se pudo guardar.";
  return "No se pudo confirmar el registro. Revisá la conexión y consultá el historial antes de reintentar.";
}
