// Sólo comprueba la sesión. El middleware devuelve 401 si ya venció.
// No leer datos del tablero para diagnosticar un fallo al guardar.
export function HEAD() {
  return new Response(null, { status: 204, headers: { "Cache-Control": "no-store" } });
}
