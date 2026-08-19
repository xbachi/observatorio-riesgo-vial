/**
 * "Todavía no hay nada acá, y este es el motivo."
 *
 * NO confundir con `@/components/nucleo/comunes`.EstadoVacio, que es otro
 * componente con otro contrato: aquél toma una `variante` de un vocabulario
 * cerrado (`sin-eventos` | `sin-datos` | `sin-resultados` | `cargando`) y
 * dibuja skeletons y estados propios de la lista de eventos. Éste toma texto
 * libre y sirve para cualquier tabla vacía. Los dos son legítimos y no son
 * intercambiables: cambiar uno por otro no compila, y si compilara mentiría.
 */
export function EstadoVacio({
  titulo = "Sin datos todavía",
  detalle,
}: {
  titulo?: string;
  detalle?: string;
}) {
  return (
    <div className="rounded-(--radio-card) border border-dashed border-border bg-card px-6 py-10 text-center">
      <p className="text-[13px] font-medium text-foreground">{titulo}</p>
      {detalle ? <p className="mt-1 text-[11px] text-muted-foreground">{detalle}</p> : null}
    </div>
  );
}
