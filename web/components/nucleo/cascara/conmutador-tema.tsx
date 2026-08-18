"use client";

import { Moon, Sun } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useTema } from "@/lib/nucleo/tema";

export function ConmutadorTema() {
  const [tema, setTema] = useTema();
  const esOscuro = tema === "oscuro";
  const etiqueta = esOscuro ? "Cambiar a tema claro" : "Cambiar a tema oscuro";

  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={etiqueta}
      aria-pressed={esOscuro}
      onClick={() => setTema(esOscuro ? "claro" : "oscuro")}
    >
      {esOscuro ? <Sun /> : <Moon />}
    </Button>
  );
}
