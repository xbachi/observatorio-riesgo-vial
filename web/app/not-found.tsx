import Link from "next/link";

export default function NoEncontrado() {
  return (
    <div className="mx-auto max-w-xl space-y-3 px-5 py-12 text-sm text-foreground">
      <h1 className="text-xl font-semibold">No se encontró la página</h1>
      <p>Revisá el enlace o buscá el caso en el historial de partes.</p>
      <div className="flex flex-wrap gap-4">
        <Link href="/" className="underline underline-offset-2">Mapa nacional</Link>
        <Link href="/feed?estado=todos" className="underline underline-offset-2">Historial de partes</Link>
      </div>
    </div>
  );
}
