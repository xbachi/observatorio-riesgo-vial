export function EstadoVacio({
  titulo = "Sin datos todavía",
  detalle,
}: {
  titulo?: string;
  detalle?: string;
}) {
  return (
    <div className="rounded-md border border-dashed border-neutral-300 bg-white px-6 py-10 text-center">
      <p className="text-sm font-medium text-neutral-700">{titulo}</p>
      {detalle ? (
        <p className="mt-1 text-xs text-neutral-500">{detalle}</p>
      ) : null}
    </div>
  );
}
