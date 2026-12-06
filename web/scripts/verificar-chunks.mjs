import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { Script } from 'node:vm';

const directorio = new URL('../.next/static/chunks/', import.meta.url);

// SWC puede generar JavaScript inválido para WASM embebido aun si next build pasa.
for (const entrada of readdirSync(directorio, { recursive: true, withFileTypes: true })) {
  if (!entrada.isFile() || !entrada.name.endsWith('.js')) continue;
  const archivo = join(entrada.parentPath, entrada.name);
  try {
    new Script(readFileSync(archivo, 'utf8'), { filename: archivo });
  } catch (error) {
    console.error(`${archivo}\n${error.message}`);
    process.exitCode = 1;
  }
}
