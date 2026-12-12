import { esEnlaceWeb } from '@/lib/nucleo/normalizar';
import { formatearNumero } from '@/lib/formato';

function registro(valor: unknown): valor is Record<string, unknown> {
  return typeof valor === 'object' && valor !== null && !Array.isArray(valor);
}

function texto(valor: unknown) {
  return typeof valor === 'string' ? valor.trim() : '';
}

function Referencia({ nombre, url }: { nombre: string; url: string }) {
  if (!esEnlaceWeb(url)) return <>{nombre || 'Enlace no disponible'}</>;
  return <a className="underline underline-offset-2" href={url} target="_blank" rel="noreferrer">
    {nombre || url}
  </a>;
}

/** Los documentos antiguos pueden contener referencias locales que ya caducaron. */
export function EvidenciaManual({ metadatos }: { metadatos: unknown }) {
  if (!registro(metadatos)) return null;
  const nombre = texto(metadatos.cargado_por);
  const origen = registro(metadatos.origen) ? metadatos.origen : null;
  const adjuntos = Array.isArray(metadatos.evidencia) ? metadatos.evidencia.filter(registro) : [];
  if (!nombre && !origen && !adjuntos.length) return null;
  return (
    <section aria-label="Evidencia manual" className="card-app space-y-3 p-4 text-[13px] [overflow-wrap:anywhere]">
      <h2 className="text-sm font-semibold">Evidencia manual</h2>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {nombre && <><dt className="text-muted-foreground">Registró</dt><dd>{nombre}</dd></>}
        {origen && <><dt className="text-muted-foreground">Origen</dt><dd>
          <Referencia nombre={texto(origen.nombre)} url={texto(origen.url)} />
        </dd></>}
      </dl>
      {adjuntos.length > 0 && (
        <ul className="divide-y divide-border">
          {adjuntos.map((a, indice) => (
            <li key={indice} className="py-2 last:pb-0">
              {a.tipo === 'texto' ? (
                <p className="whitespace-pre-wrap">{texto(a.texto) || 'Nota sin texto'}</p>
              ) : a.tipo === 'url' ? (
                <Referencia nombre={texto(a.url)} url={texto(a.url)} />
              ) : (
                <>
                  {texto(a.nombre) || 'Referencia de archivo'}
                  {typeof a.tamano_bytes === 'number' && a.tamano_bytes >= 0 &&
                    <span className="text-muted-foreground"> · {formatearNumero(a.tamano_bytes)} bytes</span>}
                  <p className="text-xs text-muted-foreground">Sólo se guardó la referencia. El archivo queda con quien hizo la carga.</p>
                </>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
