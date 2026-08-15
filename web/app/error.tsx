"use client";

export default function ErrorGlobal({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="rounded-md border border-red-300 bg-red-50 p-4 text-sm text-red-900">
      <p className="font-medium">Ocurrió un error al cargar la pantalla.</p>
      <p className="mt-1 text-xs">
        Verificá que PostgreSQL esté corriendo y que{" "}
        <code className="font-mono">DATABASE_URL</code> apunte a la base
        correcta.
      </p>
      <pre className="mt-2 overflow-auto rounded bg-white p-2 font-mono text-[11px]">
        {error.message}
      </pre>
      <button
        type="button"
        onClick={reset}
        className="mt-3 rounded bg-red-700 px-2.5 py-1 text-xs text-white"
      >
        Reintentar
      </button>
    </div>
  );
}
