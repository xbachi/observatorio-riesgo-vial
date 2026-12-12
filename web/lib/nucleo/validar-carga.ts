import { esEnlaceWeb, rutaCanonica } from "@/lib/nucleo/normalizar";
import { SENTIDOS, SEVERIDADES, TIPOS_EVENTO } from "@/data/tipos";
import { CLASES_CARGA, type CargaManual, type UbicacionCarga, type CambiosEdicion } from "@/data/tipos-front";
import { TAXONOMIA_POR_TIPO } from "@/data/taxonomia";

export class EntradaInvalida extends Error {}

function exigir(valor: unknown, mensaje: string): asserts valor {
  if (!valor) throw new EntradaInvalida(mensaje);
}

function texto(valor: unknown): valor is string {
  return typeof valor === "string" && valor.trim() !== "";
}

function punto(par: unknown) {
  return Array.isArray(par) && par.length === 2 && par.every(Number.isFinite)
    && Math.abs(par[0]) <= 180 && Math.abs(par[1]) <= 90;
}

// Mantener en el hash sólo los datos que la base va a usar.
function normalizarUbicacion(u: UbicacionCarga): UbicacionCarga {
  switch (u.modo) {
    case "punto":
    case "pin": return { modo: u.modo, coordenadas: u.coordenadas };
    case "linea": return { modo: u.modo, coordenadas: u.coordenadas };
    case "poligono": return { modo: u.modo, anillo: u.anillo };
    case "ruta_km": return { modo: u.modo, ruta: rutaCanonica(u.ruta),
      km_desde: u.km_desde, km_hasta: u.km_hasta, sentido: u.sentido };
    case "localidad": return { modo: u.modo, localidad: u.localidad.trim(), provincia: u.provincia.trim() };
  }
}

function ubicacionValida(u: UbicacionCarga) {
  switch (u?.modo) {
    case "punto":
    case "pin": return punto(u.coordenadas);
    case "linea":
    case "poligono": {
      const puntos = u.modo === "linea" ? u.coordenadas : u.anillo;
      return Array.isArray(puntos) && puntos.every(punto)
        && new Set(puntos.map((p) => p.join(","))).size >= (u.modo === "linea" ? 2 : 3);
    }
    case "ruta_km":
      return texto(u.ruta) && Number.isFinite(u.km_desde) && u.km_desde >= 0
        && (u.km_hasta === null || (Number.isFinite(u.km_hasta) && u.km_hasta >= u.km_desde))
        && SENTIDOS.includes(u.sentido);
    case "localidad": return texto(u.localidad) && texto(u.provincia);
    default: return false;
  }
}

export function fechaConZona(valor: unknown) {
  if (!texto(valor) || !/^\d{4}-\d\d-\d\dT\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)$/.test(valor)
    || !Number.isFinite(Date.parse(valor))) return false;
  if (Number(valor.slice(11, 13)) >= 24) return false;
  const dia = valor.slice(0, 10);
  return new Date(dia).toISOString().slice(0, 10) === dia;
}

// Reconstruir los valores derivados en el servidor antes de comparar el hash.
// Las URL blob: de versiones anteriores sólo existían dentro de esa pestaña.
export function leerCarga(entrada: unknown): CargaManual {
  const c = entrada as CargaManual;
  exigir(CLASES_CARGA.includes(c?.clase), "Elegí la clase de carga.");
  exigir(TIPOS_EVENTO.includes(c.tipo), "Elegí un tipo de incidente válido.");
  exigir(c.severidad === null || SEVERIDADES.includes(c.severidad), "Revisá la severidad.");
  exigir(texto(c.descripcion) && c.descripcion.trim().length >= 10, "La descripción debe tener al menos 10 caracteres.");
  exigir(c.causa == null || typeof c.causa === "string", "Revisá la causa.");
  exigir(texto(c.cargado_por) && texto(c.origen?.nombre)
    && ["organismo", "medio", "operador_interno", "conductor", "sensor"].includes(c.origen.tipo),
    "Identificá el origen y quién registra el dato.");
  exigir(c.origen.url == null || (texto(c.origen.url) && esEnlaceWeb(c.origen.url)),
    "El enlace de origen debe comenzar por https:// o http://.");
  exigir(ubicacionValida(c.ubicacion), "Revisá la ubicación y el orden de los kilómetros o los puntos.");
  const desde = c.ocurrido_desde, hasta = c.ocurrido_hasta;
  exigir((desde === null || fechaConZona(desde)) && (hasta === null || fechaConZona(hasta)),
    "El horario del parte debe incluir la zona horaria.");
  exigir(!desde || !hasta || Date.parse(hasta) >= Date.parse(desde), "El fin no puede ser anterior al inicio.");
  exigir(c.clase !== "prediccion" || (desde && Date.parse(desde) > Date.now()),
    "El inicio de la predicción debe ser futuro. Revisá la hora de Argentina.");
  exigir(Array.isArray(c.evidencia), "Revisá la evidencia adjunta.");
  const evidencia = c.evidencia.map((a) => {
    exigir(texto(a?.nombre) && ["texto", "imagen", "video", "pdf", "url"].includes(a.tipo),
      "Revisá el tipo y el nombre del adjunto.");
    if (a.tipo === "url") exigir(texto(a.url) && esEnlaceWeb(a.url), "Revisá el enlace de evidencia.");
    if (a.tipo === "texto") exigir(texto(a.texto), "La nota de evidencia está vacía.");
    return { tipo: a.tipo, nombre: a.nombre.trim(), url: a.tipo === "url" ? a.url!.trim() : null,
      texto: a.tipo === "texto" ? a.texto!.trim() : null,
      tamano_bytes: a.tamano_bytes != null && Number.isSafeInteger(a.tamano_bytes) && a.tamano_bytes >= 0 ? a.tamano_bytes : null };
  });
  const { categoria, subcategoria } = TAXONOMIA_POR_TIPO[c.tipo];
  return { clase: c.clase, tipo: c.tipo, categoria, subcategoria, severidad: c.severidad,
    ubicacion: normalizarUbicacion(c.ubicacion),
    ocurrido_desde: desde ? new Date(desde).toISOString() : null,
    ocurrido_hasta: hasta ? new Date(hasta).toISOString() : null,
    origen: { tipo: c.origen.tipo, nombre: c.origen.nombre.trim(), url: c.origen.url?.trim() || null },
    descripcion: c.descripcion.trim(), causa: c.causa?.trim() || null,
    cargado_por: c.cargado_por.trim(), evidencia };
}

// Al revisar un documento antiguo pueden faltar datos. Sólo exigir coherencia
// en los grupos modificados y conservar los segundos de las fechas sin tocar.
export function validarEdicion(original: CambiosEdicion, cambios: CambiosEdicion) {
  const c = { ...original, ...cambios };
  if ("tipo" in cambios) exigir(c.tipo && TIPOS_EVENTO.includes(c.tipo), "Revisá el tipo de evento.");
  if ("sentido" in cambios) exigir(c.sentido && SENTIDOS.includes(c.sentido), "Revisá el sentido.");
  if ("severidad" in cambios) exigir(c.severidad === null || (c.severidad && SEVERIDADES.includes(c.severidad)), "Revisá la severidad.");
  for (const k of ["ruta", "localidad", "provincia", "resumen"] as const) {
    if (k in cambios) exigir(c[k] === null || texto(c[k]), "Revisá los campos de texto.");
  }
  if ("km_desde" in cambios || "km_hasta" in cambios || "ruta" in cambios) {
    const { km_desde: a, km_hasta: b } = c;
    exigir(a == null || (Number.isFinite(a) && a >= 0), "Revisá el kilómetro de inicio.");
    exigir(b == null || (Number.isFinite(b) && a != null && b >= a), "Indicá un km inicial menor o igual al final.");
    exigir(a == null || texto(c.ruta), "Indicá la ruta para esos kilómetros.");
  }
  if ("ocurrido_desde" in cambios || "ocurrido_hasta" in cambios) {
    const { ocurrido_desde: a, ocurrido_hasta: b } = c;
    for (const k of ["ocurrido_desde", "ocurrido_hasta"] as const) {
      if (k in cambios) exigir(c[k] === null || fechaConZona(c[k]), "Revisá la fecha y su zona horaria.");
    }
    exigir(!a || !b || Date.parse(a) <= Date.parse(b), "El fin no puede ser anterior al inicio.");
  }
}
