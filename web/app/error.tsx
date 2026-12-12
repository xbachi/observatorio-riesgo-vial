"use client";

import Link from "next/link";

export default function ErrorGlobal({ error, reset }: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div role="alert" className="mx-auto max-w-xl space-y-3 px-5 py-12 text-sm text-foreground">
      <h1 className="text-xl font-semibold">No se pudo abrir esta pantalla</h1>
      <p>Reintentá la consulta. Si estabas guardando un cambio, revisá el historial antes de enviarlo de nuevo.</p>
      {error.digest && <p className="text-xs text-muted-foreground">Referencia para soporte · {error.digest}</p>}
      <div className="flex flex-wrap items-center gap-4">
        <button type="button" onClick={reset} className="rounded-md bg-primary px-4 py-2 text-primary-foreground">
          Reintentar
        </button>
        <Link href="/" className="underline underline-offset-2">Ir al mapa nacional</Link>
      </div>
    </div>
  );
}
