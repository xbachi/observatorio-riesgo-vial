let comprobado = false;

/** En algunas sesiones remotas el constructor devuelve un mapa sin contexto
 * y el primer control falla después. Probar antes de montar y liberar la prueba. */
export function tieneWebGL2() {
  if (comprobado) return true;
  try {
    const gl = document.createElement('canvas').getContext('webgl2');
    if (!gl) return false;
    gl.getExtension('WEBGL_lose_context')?.loseContext();
    comprobado = true;
    return true;
  } catch {
    return false;
  }
}
