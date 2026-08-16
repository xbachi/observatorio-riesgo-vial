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
  "h-8 w-full rounded-md border border-neutral-300 bg-white px-2 text-sm text-neutral-900 focus:outline-none focus:ring-2 focus:ring-neutral-400";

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
      action="/"
      className="grid grid-cols-2 gap-2 rounded-md border border-neutral-200 bg-white p-3 md:grid-cols-4 lg:grid-cols-8"
    >
      <label className="flex flex-col gap-1 text-xs text-neutral-600">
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

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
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

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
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

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Estado
        <select
          name="estado"
          defaultValue={valores.estado || "activo"}
          className={CLASES_SELECT}
        >
          {ESTADOS_EVENTO.map((e) => (
            <option key={e} value={e}>
              {e === "activo" ? "Activo (vigente)" : etiqueta(e)}
            </option>
          ))}
          <option value="todos">Todos (incluye vencidos)</option>
        </select>
      </label>

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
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

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Provincia
        <Input
          type="text"
          name="provincia"
          placeholder="Todas"
          defaultValue={valores.provincia ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Ruta
        <Input
          type="text"
          name="ruta"
          placeholder="Todas (ej. RN9)"
          defaultValue={valores.ruta ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Desde (actualización)
        <Input
          type="date"
          name="desde"
          defaultValue={valores.desde ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Hasta (actualización)
        <Input
          type="date"
          name="hasta"
          defaultValue={valores.hasta ?? ""}
          className="h-8"
        />
      </label>

      <label className="flex flex-col gap-1 text-xs text-neutral-600">
        Confianza mínima
        <Input
          type="number"
          name="confianza"
          min="0"
          max="1"
          step="0.05"
          placeholder="0.00"
          defaultValue={valores.confianza ?? ""}
          className="h-8"
        />
      </label>

      <div className="flex flex-col justify-end gap-2">
        <label className="flex items-center gap-1.5 text-xs text-neutral-700">
          <input
            type="checkbox"
            name="futuros"
            value="1"
            defaultChecked={valores.futuros === "1"}
            className="size-3.5 accent-neutral-900"
          />
          Solo lo que todavía no pasó
        </label>
        <div className="flex gap-1.5">
          <button
            type="submit"
            className={buttonVariants({ size: "sm", className: "h-8" })}
          >
            Filtrar
          </button>
          <Link
            href="/"
            className={buttonVariants({
              variant: "outline",
              size: "sm",
              className: "h-8",
            })}
          >
            Limpiar
          </Link>
        </div>
      </div>
    </form>
  );
}
