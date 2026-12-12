import type { ReactNode } from "react";
import Link from "next/link";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatearNumero } from "@/lib/formato";

export function TarjetaKpi({
  titulo,
  descripcion,
  valor,
  icono,
  href,
}: {
  titulo: string;
  descripcion: string;
  valor: number;
  /** Elemento ya renderizado: un componente no cruza el borde servidor→cliente. */
  icono: ReactNode;
  href: string;
}) {
  // Un contador que parte de cero comunica una cifra falsa durante la carga.
  return (
    <Link href={href} className="block">
      <Card className="card-app card-app-interactiva border-0">
        <CardHeader>
          <CardTitle>{titulo}</CardTitle>
          <CardDescription>{descripcion}</CardDescription>
          <div className="col-start-2 row-span-2 row-start-1 self-start justify-self-end text-muted-foreground/60">
            {icono}
          </div>
        </CardHeader>
        <div className="px-(--card-spacing) text-3xl font-semibold tabular-nums">
          {formatearNumero(valor)}
        </div>
      </Card>
    </Link>
  );
}
