"use client";

import * as React from "react";
import Link from "next/link";
import {
  animate,
  motion,
  useMotionValue,
  useReducedMotion,
  useTransform,
} from "motion/react";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { formatearNumero } from "@/lib/formato";

export function TarjetaKpi({
  titulo,
  descripcion,
  valor,
  icono,
  href,
  indice = 0,
}: {
  titulo: string;
  descripcion: string;
  valor: number;
  /** Elemento ya renderizado: un componente no cruza el borde servidor→cliente. */
  icono: React.ReactNode;
  href: string;
  indice?: number;
}) {
  const sinMovimiento = useReducedMotion();
  const contador = useMotionValue(sinMovimiento ? valor : 0);
  const texto = useTransform(contador, (v) => formatearNumero(Math.round(v)));

  React.useEffect(() => {
    if (sinMovimiento) {
      contador.set(valor);
      return;
    }
    const control = animate(contador, valor, {
      duration: 0.9,
      delay: 0.1 + indice * 0.08,
      ease: "easeOut",
    });
    return () => control.stop();
  }, [contador, valor, indice, sinMovimiento]);

  return (
    <motion.div
      initial={sinMovimiento ? false : { opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: indice * 0.08, duration: 0.4, ease: "easeOut" }}
    >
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
            <motion.span>{texto}</motion.span>
          </div>
        </Card>
      </Link>
    </motion.div>
  );
}
