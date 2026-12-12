import { ESTADO_VIGENTE } from "@/lib/vigencia";
import Link from "next/link";
import { buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Corredor } from "@/lib/consultas";
import {
  ESTADOS_EVENTO,
  NATURALEZAS,
  SEVERIDADES,
  TIPOS_EVENTO,
  etiqueta,
  glosaNaturaleza,
} from "@/lib/formato";

const CLASES_SELECT =
  "h-8 w-full rounded-(--radio-control) border border-border bg-card text-foreground px-2 text-[12px] focus:outline-none focus:ring-2 focus:ring-ring";

/** Formulario de filtros: GET puro, sin estado en el cliente. */
export function FiltrosFeed({
  valores,
  corredores,
}: {
  valores: Record<string, string>;
  corredores: Corredor[];
}) {
  return (
    <form
      method="get"
      action="/feed#partes"
      className="card-app grid grid-cols-2 gap-3 p-3 md:grid-cols-4 xl:grid-cols-6 [&>label]:min-w-0"
    >
      <label className="flex flex-col gap-1 text-[11px] text-muted-foreground">
        Corredor
        <select
          name="corredor"
          defaultValue={valores.corredor ?? ""}
          className={CLASES_SELECT}
        >
          <option value="">Todos</option>
          {corredores.map((c) => (
            <option key={c.id} value={c.id}>
              {c.id} — {c.nombre}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Tipo
        <select
          name="tipo"
          defaultValue={valores.tipo ?? ""}
          className={CLASES_SELECT}
        >
          <option value="">Todos</option>
          {TIPOS_EVENTO.map((t) => (
            <option key={t} value={t}>
              {etiqueta(t)}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Severidad
        <select
          name="severidad"
          defaultValue={valores.severidad ?? ""}
          className={CLASES_SELECT}
        >
          <option value="">Todas</option>
          {SEVERIDADES.map((s) => (
            <option key={s} value={s}>
              {etiqueta(s)}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Estado
        <select
          name="estado"
          defaultValue={valores.estado || ESTADO_VIGENTE}
          className={CLASES_SELECT}
        >
          {/* "Está pasando" NO es un valor del enum: es la misma pregunta que
              contesta el mapa, y la define `lib/vigencia.ts` para todo el
              sitio. Antes acá decía "Activo (vigente)" y filtraba por el enum
              `activo` a secas, que no es lo mismo: dejaba entrar eventos que
              un humano ya había marcado como incorrectos. Los valores del enum
              siguen abajo, para pedir el histórico de uno en particular. */}
          <option value={ESTADO_VIGENTE}>Vigentes y programados</option>
          <option value="todos">Todos (incluye vencidos)</option>
          {ESTADOS_EVENTO.map((e) => (
            <option key={e} value={e}>
              Sólo {etiqueta(e)}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Qué es
        <select
          name="naturaleza"
          defaultValue={valores.naturaleza ?? ""}
          className={CLASES_SELECT}
        >
          <option value="">Todo</option>
          {NATURALEZAS.map((n) => (
            <option key={n} value={n} title={glosaNaturaleza(n)}>
              {etiqueta(n)}
            </option>
          ))}
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Provincia informada
        <Input
          type="text"
          name="provincia"
          placeholder="Todas"
          defaultValue={valores.provincia ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Ruta informada
        <Input
          type="text"
          name="ruta"
          placeholder="Todas (ej. RN9)"
          defaultValue={valores.ruta ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Desde (actualización)
        <Input
          type="date"
          name="desde"
          defaultValue={valores.desde ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Hasta (actualización)
        <Input
          type="date"
          name="hasta"
          defaultValue={valores.hasta ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Confianza mínima
        <Input
          type="number"
          name="confianza"
          min="0"
          max="1"
          step="any"
          placeholder="0.00"
          defaultValue={valores.confianza ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-muted-foreground">
        Emisión posterior a la recepción
        <select name="revisarEmision" defaultValue={valores.revisarEmision} className={CLASES_SELECT}>
          <option value="">Sin filtrar</option>
          {[...new Set([7, 30, 90, Number(valores.revisarEmision)])].filter(Boolean).map((dias) => (
            <option value={dias} key={dias}>Recibidos en {dias} {dias === 1 ? "día" : "días"}</option>
          ))}
        </select>
      </label>
      <label className="flex flex-col justify-between gap-1 text-xs text-muted-foreground">
        Inicio
        <select name="futuros" defaultValue={valores.futuros} className={CLASES_SELECT}>
          <option value="">Cualquier inicio</option>
          <option value="1">Sólo futuros</option>
          <option value="0">En curso o sin inicio declarado</option>
        </select>
      </label>
      <div className="col-span-full flex justify-end gap-1.5">
        <button
          type="submit"
          className={buttonVariants({ size: "sm", className: "h-8" })}
        >
          Filtrar
        </button>
        <Link
          href="/feed#partes"
          className={buttonVariants({
            variant: "outline",
            size: "sm",
            className: "h-8",
          })}
        >
          Limpiar
        </Link>
      </div>
    </form>
  );
}
