// Todos los clientes de la API deben poder avisar que caducó la sesión,
// incluso si la primera respuesta llega de una capa o de la bitácora.
let solicitud = 0;
let ultimoEstado = 0;

export async function consultarTablero(ruta: string, init?: RequestInit): Promise<Response> {
  const numero = ++solicitud;
  const respuesta = await fetch(ruta, {
    ...init,
    signal: init?.signal ?? AbortSignal.timeout(60000),
  });
  // Un refresco antiguo puede responder después de volver a ingresar.
  if (typeof window !== "undefined" && ruta.startsWith("/api/") && numero > ultimoEstado &&
      (respuesta.ok || respuesta.status === 401)) {
    ultimoEstado = numero;
    const nombre = respuesta.ok ? "observatorio:sesion-activa" : "observatorio:sesion-vencida";
    window.dispatchEvent(new Event(nombre));
  }
  return respuesta;
}

/** Next no expone el código HTTP al fallar una acción de servidor.
 * Consultar la sesión sólo al fallar, sin repetir nunca la escritura. */
export async function mensajeFalloAccion(alternativa: string): Promise<string> {
  try {
    const respuesta = await consultarTablero("/api/nucleo/sesion", {
      method: "HEAD", cache: "no-store", signal: AbortSignal.timeout(5000),
    });
    if (respuesta.status === 401) return "La sesión venció. Conservamos el borrador en esta pestaña.";
  } catch {
    // Un error de red no confirma si la operación llegó a guardarse.
  }
  return alternativa;
}

export function sesionConfirmada() {
  ultimoEstado = ++solicitud;
  window.dispatchEvent(new Event("observatorio:sesion-activa"));
}
