// Web Crypto funciona tanto en el middleware de Next como en el control de publicación.
export const duracionSegundos = 12 * 60 * 60;
const texto = new TextEncoder();
const segundos = () => Math.floor(Date.now() / 1000);

async function clave(password) {
  return crypto.subtle.importKey("raw", texto.encode(password),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign", "verify"]);
}

function contenido(valor) {
  return texto.encode("observatorio-vial:sesion:" + valor);
}

export async function emitirSesion(password, ahora = segundos()) {
  if (!password) throw new Error("Falta la contraseña del tablero");
  const identificador = ["v1", ahora, crypto.randomUUID()].join(".");
  const firma = await crypto.subtle.sign("HMAC", await clave(password), contenido(identificador));
  return identificador + "." + btoa(String.fromCharCode(...new Uint8Array(firma))).replaceAll("+", "-").replaceAll("/", "_").slice(0, -1);
}

export async function sesionValida(valor, password, ahora = segundos()) {
  if (!password || typeof valor !== "string" ||
      !/^v1\.\d{10}\.[0-9a-f-]{36}\.[A-Za-z0-9_-]{43}$/.test(valor)) return false;
  const [version, inicio, id, firma] = valor.split(".");
  const edad = ahora - Number(inicio);
  if (edad < 0 || edad >= duracionSegundos) return false;
  const bytes = Uint8Array.from(atob(firma.replaceAll("-", "+").replaceAll("_", "/") + "="), c => c.charCodeAt(0));
  return crypto.subtle.verify("HMAC", await clave(password), bytes, contenido([version, inicio, id].join(".")));
}
