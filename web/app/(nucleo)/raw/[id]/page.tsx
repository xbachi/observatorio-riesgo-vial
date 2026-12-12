import Link from "next/link";
import { notFound } from "next/navigation";
import { EstadoVacio } from "@/components/estado-vacio";
import { obtenerDocumentoCrudo } from "@/lib/consultas";
import { formatearFechaHora } from "@/lib/formato";

export const dynamic = "force-dynamic";

/** Si el contenido es JSON válido lo devuelve indentado; si no, tal cual. */
function embellecer(texto: string, contentType: string | null) {
  const pareceJson =
    (contentType ?? "").includes("json") || /^\s*[[{]/.test(texto);
  if (!pareceJson) return texto;
  try {
    return JSON.stringify(JSON.parse(texto), null, 2);
  } catch {
    return texto;
  }
}

export default async function PaginaRaw({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const documentoId = Number(id);
  if (!Number.isInteger(documentoId) || documentoId <= 0) notFound();

  const doc = await obtenerDocumentoCrudo(documentoId);
  if (!doc) notFound();

  const contenido = doc.contenido_texto
    ? embellecer(doc.contenido_texto, doc.content_type)
    : null;

  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 className="text-lg font-semibold tracking-tight">
          Documento crudo #{doc.id}
        </h1>
        <Link href="/feed" className="text-xs text-blue-700 underline">
          ← Volver al feed
        </Link>
      </div>

      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-(--radio-card) border border-border bg-card p-3 text-xs md:grid-cols-3">
        <Campo titulo="Fuente">
          {doc.fuente_nombre ?? "—"}
          {doc.fuente_clave ? (
            <span className="text-muted-foreground"> ({doc.fuente_clave})</span>
          ) : null}
        </Campo>
        <Campo titulo="Capturado en">
          {formatearFechaHora(doc.capturado_en)}
        </Campo>
        <Campo titulo="Content-Type">{doc.content_type ?? "—"}</Campo>
        <Campo titulo="Corrida">{doc.ingestion_run_id ?? "—"}</Campo>
        <Campo titulo="Hash">
          <code className="break-all font-mono text-[11px]">
            {doc.contenido_hash}
          </code>
        </Campo>
        <Campo titulo="URL">
          {doc.url ? (
            <a
              href={doc.url}
              target="_blank"
              rel="noreferrer"
              className="break-all text-blue-700 underline"
            >
              {doc.url}
            </a>
          ) : (
            "—"
          )}
        </Campo>
      </dl>

      {doc.contenido_binario_path ? (
        <p className="rounded-(--radio-card) border border-(--salud-atencion) bg-(--sev-media-suave) p-3 text-xs text-foreground">
          Este documento tiene contenido binario guardado en disco:{" "}
          <code className="font-mono">{doc.contenido_binario_path}</code>
        </p>
      ) : null}

      {contenido ? (
        <pre className="max-h-[70vh] overflow-auto rounded-(--radio-card) border border-border bg-card p-3 font-mono text-[11px] leading-relaxed whitespace-pre-wrap">
          {contenido}
        </pre>
      ) : (
        <EstadoVacio
          titulo="Sin contenido de texto"
          detalle="El documento no tiene `contenido_texto` guardado."
        />
      )}
    </div>
  );
}

function Campo({
  titulo,
  children,
}: {
  titulo: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-[11px] text-muted-foreground">{titulo}</dt>
      <dd className="text-foreground">{children}</dd>
    </div>
  );
}
