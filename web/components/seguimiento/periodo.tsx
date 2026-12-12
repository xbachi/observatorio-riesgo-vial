import Link from "next/link";
import { formatearFechaHora } from "@/lib/formato";

export function PeriodoParte({ id, desde, hasta, naturaleza, actual }: {
  id: number | null;
  desde: Date | string | null;
  hasta: Date | string | null;
  naturaleza: string | null;
  actual: boolean;
}) {
  const ahora = Date.now();
  const previsto = desde && new Date(desde).getTime() > ahora;
  const termino = hasta && new Date(hasta).getTime() <= ahora;
  const titulo = !actual || termino ? "Horario informado en el parte" :
    previsto ? "Cierre programado" : naturaleza === "anunciada" ?
      "Horario anunciado, verificar inicio" : naturaleza === "observada" ? "Cierre observado" : "Cierre informado";
  return (
    <p className="op-periodo">
      <strong>{titulo}</strong> · {desde ? formatearFechaHora(desde) : "Inicio sin precisar"} ·
      {hasta ? ` hasta ${formatearFechaHora(hasta)}` : " sin fin confirmado"} ART
      {id && <> · <Link href={`/eventos/${id}`} className="op-link" prefetch={false}>Parte #{id}</Link></>}
    </p>
  );
}
