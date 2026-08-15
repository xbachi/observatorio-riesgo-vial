import Link from "next/link";
import type {
  Corredor,
  EventoGrave,
  ResumenCorredor,
  ResumenProximos,
} from "@/lib/consultas";
import {
  clasesSeveridad,
  colorSeveridad,
  etiqueta,
  formatearEn,
  formatearFechaHora,
  formatearHace,
  formatearKm,
} from "@/lib/formato";

const SEVERIDADES_TARJETA = [
  { clave: "critica", campo: "critica" },
  { clave: "alta", campo: "alta" },
  { clave: "media", campo: "media" },
  { clave: "baja", campo: "baja" },
] as const;

/**
 * Franja superior del feed: qué está pasando ahora en los tres corredores,
 * lo más grave vigente y lo que viene. Solo cuenta eventos con estado activo.
 */
export function ResumenAhora({
  corredores,
  porCorredor,
  graves,
  proximos,
}: {
  corredores: Corredor[];
  porCorredor: ResumenCorredor[];
  graves: EventoGrave[];
  proximos: ResumenProximos;
}) {
  const porId = new Map(porCorredor.map((r) => [r.corredor, r]));
  const sinCorredor = porId.get(null);

  return (
    <section className="space-y-2">
      <div className="flex items-baseline justify-between">
        <h2 className="text-sm font-semibold tracking-tight">
          Qué está pasando ahora
        </h2>
        <p className="text-[11px] text-neutral-500">
          Solo eventos vigentes (estado activo) · actualizado{" "}
          {formatearFechaHora(new Date())}
        </p>
      </div>

      <div className="grid gap-2 lg:grid-cols-5">
        {corredores.map((c) => (
          <TarjetaCorredor
            key={c.id}
            id={c.id}
            nombre={c.nombre}
            fila={porId.get(c.id)}
          />
        ))}

        <TarjetaGraves graves={graves} />
        <TarjetaProximos proximos={proximos} />
      </div>

      {sinCorredor && sinCorredor.vigentes > 0 ? (
        <p className="text-[11px] text-neutral-500">
          Además hay {sinCorredor.vigentes} evento(s) vigente(s) sin corredor
          asignado: caen fuera de las trazas de c1, c2 y c3 y no se cuentan en
          las tarjetas de arriba.
        </p>
      ) : null}
    </section>
  );
}

function TarjetaCorredor({
  id,
  nombre,
  fila,
}: {
  id: string;
  nombre: string;
  fila: ResumenCorredor | undefined;
}) {
  const vigentes = fila?.vigentes ?? 0;
  const graves = (fila?.alta ?? 0) + (fila?.critica ?? 0);
  const destacar = graves > 0;

  return (
    <Link
      href={`/?corredor=${id}&estado=activo`}
      className={`block rounded-md border p-3 transition-colors ${
        destacar
          ? "border-orange-400 bg-orange-50 hover:bg-orange-100"
          : "border-neutral-200 bg-white hover:bg-neutral-50"
      }`}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-xs font-medium text-neutral-900">
          {id.toUpperCase()} · {nombre}
        </span>
      </div>
      <p className="mt-1 text-2xl font-semibold tabular-nums">
        {vigentes}{" "}
        <span className="text-xs font-normal text-neutral-500">
          evento(s) vigente(s)
        </span>
      </p>

      {vigentes === 0 ? (
        <p className="mt-1.5 text-[11px] text-neutral-500">
          Ningún evento vigente en este corredor.
        </p>
      ) : (
        <ul className="mt-1.5 space-y-0.5">
          {SEVERIDADES_TARJETA.map(({ clave, campo }) => {
            const n = fila?.[campo] ?? 0;
            if (n === 0) return null;
            return (
              <li
                key={clave}
                className="flex items-center gap-1.5 text-[11px] text-neutral-700"
              >
                <span
                  className="inline-block size-2 rounded-full"
                  style={{ backgroundColor: colorSeveridad(clave) }}
                />
                <span className="tabular-nums">{n}</span>
                <span>severidad {etiqueta(clave).toLowerCase()}</span>
              </li>
            );
          })}
          {fila && fila.sin_severidad > 0 ? (
            <li className="flex items-center gap-1.5 text-[11px] text-neutral-700">
              <span
                className="inline-block size-2 rounded-full"
                style={{ backgroundColor: colorSeveridad(null) }}
              />
              <span className="tabular-nums">{fila.sin_severidad}</span>
              <span>sin severidad asignada</span>
            </li>
          ) : null}
        </ul>
      )}

      {destacar ? (
        <p className="mt-2 text-[11px] font-medium text-orange-900">
          {graves} de severidad alta o crítica
        </p>
      ) : null}
    </Link>
  );
}

/** "RN9 km 120–134 · Santa Fe", omitiendo lo que no vino en el dato. */
function ubicacion(e: EventoGrave) {
  const km = formatearKm(e.km_desde, e.km_hasta);
  const partes = [
    [e.ruta, km !== "—" ? km : null].filter(Boolean).join(" ") || "ruta sin dato",
    e.provincia ?? e.localidad,
  ].filter(Boolean);
  return partes.join(" · ");
}

function TarjetaGraves({ graves }: { graves: EventoGrave[] }) {
  return (
    <div className="rounded-md border border-neutral-200 bg-white p-3">
      <p className="text-xs font-medium text-neutral-900">Lo más grave ahora</p>
      {graves.length === 0 ? (
        <p className="mt-1.5 text-[11px] text-neutral-500">
          No hay eventos vigentes. O no pasa nada en los corredores, o la
          ingesta todavía no corrió hoy: mirá Fuentes.
        </p>
      ) : (
        <ul className="mt-1.5 space-y-1.5">
          {graves.map((e) => (
            <li key={e.id}>
              <Link
                href={`/?evento=${e.id}`}
                className="block rounded px-1 py-0.5 -mx-1 hover:bg-neutral-50"
              >
                <span className="flex items-center gap-1.5">
                  <span
                    className={`rounded border px-1 text-[10px] ${clasesSeveridad(e.severidad)}`}
                  >
                    {etiqueta(e.severidad)}
                  </span>
                  <span className="text-[11px] font-medium text-neutral-900">
                    {etiqueta(e.tipo)}
                  </span>
                </span>
                <span className="block text-[11px] text-neutral-600">
                  {ubicacion(e)} · {formatearHace(e.ultima_actualizacion)}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function TarjetaProximos({ proximos }: { proximos: ResumenProximos }) {
  return (
    <div className="rounded-md border border-neutral-200 bg-white p-3">
      <p className="text-xs font-medium text-neutral-900">Próximos</p>
      <p className="text-[11px] text-neutral-500">
        Anunciados que todavía no empezaron
      </p>

      {proximos.cantidad === 0 ? (
        <p className="mt-1.5 text-[11px] text-neutral-600">
          Ningún evento anunciado para las próximas horas.
        </p>
      ) : (
        <>
          <p className="mt-1 text-2xl font-semibold tabular-nums">
            {proximos.cantidad}{" "}
            <span className="text-xs font-normal text-neutral-500">
              evento(s)
            </span>
          </p>
          <p className="mt-1 text-[11px] text-neutral-700">
            El más próximo: {etiqueta(proximos.proximo_tipo)} en{" "}
            {proximos.proximo_ruta ?? "ruta sin dato"} ·{" "}
            {formatearFechaHora(proximos.proximo_desde)} (
            {formatearEn(proximos.proximo_desde)})
          </p>
          <Link
            href="/?futuros=1&estado=todos"
            className="mt-1 inline-block text-[11px] text-blue-700 underline"
          >
            Ver los anunciados
          </Link>
        </>
      )}

      {proximos.vencidos_con_inicio_futuro > 0 ? (
        <p className="mt-2 text-[11px] text-neutral-500">
          {proximos.vencidos_con_inicio_futuro} evento(s) con inicio futuro
          figuran como vencidos porque ninguna fuente los volvió a reportar; no
          se cuentan acá.
        </p>
      ) : null}
    </div>
  );
}
