import Link from "next/link";
import type {
  Corredor,
  EventoGrave,
  ResumenCorredor,
  ResumenFronteras,
  ResumenNaturaleza,
  ResumenProximos,
} from "@/lib/consultas";
import {
  clasesNaturaleza,
  clasesSeveridad,
  esFrontera,
  colorSeveridad,
  etiqueta,
  formatearEn,
  formatearFechaHora,
  formatearHace,
  glosaNaturaleza,
  ubicacionEvento,
} from "@/lib/formato";

const SEVERIDADES_TARJETA = [
  { clave: "critica", campo: "critica" },
  { clave: "alta", campo: "alta" },
  { clave: "media", campo: "media" },
  { clave: "baja", campo: "baja" },
] as const;

/**
 * Franja superior del feed: qué está pasando ahora, qué está anunciado y qué
 * es lo más grave. Solo cuenta eventos con estado activo.
 *
 * La grilla es fluida (`auto-fit`) y no una cantidad fija de columnas: la
 * cantidad de corredores activos cambia y ya no son tres.
 */
export function ResumenAhora({
  corredores,
  porCorredor,
  graves,
  proximos,
  naturaleza,
  fronteras,
}: {
  corredores: Corredor[];
  porCorredor: ResumenCorredor[];
  graves: EventoGrave[];
  proximos: ResumenProximos;
  naturaleza: ResumenNaturaleza;
  fronteras: ResumenFronteras;
}) {
  const porId = new Map(porCorredor.map((r) => [r.corredor, r]));
  const sinCorredor = porId.get(null);
  const activos = corredores.filter((c) => c.activo);
  const nombresCorredores = activos.map((c) => c.id.toUpperCase()).join(", ");

  return (
    <section className="space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-sm font-semibold tracking-tight">
          Qué está pasando ahora
        </h2>
        <p className="text-[11px] text-neutral-500">
          Solo eventos vigentes (estado activo) · dato más reciente{" "}
          {formatearHace(naturaleza.mas_reciente)} · pantalla armada{" "}
          {formatearFechaHora(new Date())}
        </p>
      </div>

      <div
        className="grid gap-2"
        style={{
          gridTemplateColumns: "repeat(auto-fit, minmax(15rem, 1fr))",
        }}
      >
        <TarjetaNaturaleza naturaleza={naturaleza} />
        <TarjetaGraves graves={graves} />
        <TarjetaProximos proximos={proximos} />
        <TarjetaFronteras fronteras={fronteras} />

        {activos.map((c) => (
          <TarjetaCorredor
            key={c.id}
            id={c.id}
            nombre={c.nombre}
            fila={porId.get(c.id)}
          />
        ))}
      </div>

      {sinCorredor && sinCorredor.vigentes > 0 ? (
        <p className="text-[11px] text-neutral-500">
          {sinCorredor.vigentes} evento(s) vigente(s) no caen en ningún corredor
          {nombresCorredores ? ` (${nombresCorredores})` : ""}: el país entero
          está fuera de esas trazas, así que mirá las agrupaciones por provincia
          y por ruta de más abajo.
        </p>
      ) : null}
    </section>
  );
}

/**
 * Hecho, anuncio o pronóstico. Es la distinción más importante del tablero:
 * sin ella, un corte que está ocurriendo y una alerta meteorológica para
 * pasado mañana se leen igual.
 */
function TarjetaNaturaleza({ naturaleza }: { naturaleza: ResumenNaturaleza }) {
  const filas = [
    { clave: "observada", n: naturaleza.observada },
    { clave: "anunciada", n: naturaleza.anunciada },
    { clave: "pronosticada", n: naturaleza.pronosticada },
    { clave: "desconocida", n: naturaleza.desconocida },
  ];
  const total = filas.reduce((a, f) => a + f.n, 0);

  return (
    <div className="rounded-md border border-neutral-200 bg-white p-3">
      <p className="text-xs font-medium text-neutral-900">Hecho o anuncio</p>
      <p className="text-[11px] text-neutral-500">
        Qué clase de afirmación es cada evento vigente
      </p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">
        {total}{" "}
        <span className="text-xs font-normal text-neutral-500">
          evento(s) vigente(s)
        </span>
      </p>
      <ul className="mt-1.5 space-y-1">
        {filas.map(({ clave, n }) => (
          <li key={clave}>
            <Link
              href={`/?naturaleza=${clave}&estado=activo`}
              className="flex items-center gap-1.5 text-[11px] text-neutral-700 hover:underline"
              title={glosaNaturaleza(clave)}
            >
              <span
                className={`rounded border px-1 text-[10px] ${clasesNaturaleza(clave)}`}
              >
                {etiqueta(clave)}
              </span>
              <span className="tabular-nums">{n}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="mt-2 text-[11px] text-neutral-500">
        {naturaleza.frescos_6h} con dato de las últimas 6 h ·{" "}
        {naturaleza.viejos_24h} sin refrescar hace más de 24 h
      </p>
    </div>
  );
}

/** Pasos fronterizos: no tienen ruta, se identifican por el nombre del paso. */
function TarjetaFronteras({ fronteras }: { fronteras: ResumenFronteras }) {
  const total = fronteras.cerrados + fronteras.con_demora;
  return (
    <div className="rounded-md border border-neutral-200 bg-white p-3">
      <p className="text-xs font-medium text-neutral-900">Pasos fronterizos</p>
      <p className="text-[11px] text-neutral-500">
        Se ubican por el nombre del paso, no por ruta
      </p>
      {total === 0 ? (
        <p className="mt-1.5 text-[11px] text-neutral-600">
          Ninguna fuente reporta pasos con novedad.
        </p>
      ) : (
        <>
          <p className="mt-1 text-2xl font-semibold tabular-nums">
            {fronteras.cerrados}{" "}
            <span className="text-xs font-normal text-neutral-500">
              paso(s) cerrado(s)
            </span>
          </p>
          <p className="mt-1 text-[11px] text-neutral-700">
            {fronteras.con_demora} con demora · {fronteras.provincias}{" "}
            provincia(s)
          </p>
          <Link
            href="/?tipo=frontera_cerrada&estado=activo"
            className="mt-1 inline-block text-[11px] text-blue-700 underline"
          >
            Ver los pasos cerrados
          </Link>
        </>
      )}
    </div>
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

/**
 * "RN9 km 120–134 · Santa Fe", o "Paso Cardenal Samoré · Neuquén" cuando el
 * evento es fronterizo y no tiene ruta.
 */
function ubicacion(e: EventoGrave) {
  const { principal, secundario } = ubicacionEvento(e);
  return [
    [principal, secundario].filter(Boolean).join(" "),
    e.provincia,
  ]
    .filter(Boolean)
    .join(" · ");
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
                  <span
                    className={`rounded border px-1 text-[10px] ${clasesNaturaleza(
                      e.naturaleza_ventana,
                    )}`}
                    title={glosaNaturaleza(e.naturaleza_ventana)}
                  >
                    {etiqueta(e.naturaleza_ventana)}
                  </span>
                </span>
                <span className="block text-[11px] text-neutral-600">
                  {ubicacion(e)} · dato {formatearHace(e.ultima_actualizacion)}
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
        Todavía no pasaron: la ventana declarada empieza en el futuro
      </p>

      {proximos.cantidad === 0 ? (
        <p className="mt-1.5 text-[11px] text-neutral-600">
          Ningún evento con ventana futura declarada.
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
            {proximos.anunciados} anuncio(s) · {proximos.pronosticados}{" "}
            pronóstico(s)
          </p>
          <p className="mt-1 text-[11px] text-neutral-700">
            <span
              className={`rounded border px-1 text-[10px] ${clasesNaturaleza(
                proximos.proximo_naturaleza,
              )}`}
            >
              {etiqueta(proximos.proximo_naturaleza)}
            </span>{" "}
            {etiqueta(proximos.proximo_tipo)} en{" "}
            {proximos.proximo_ruta ??
              (proximos.proximo_localidad
                ? esFrontera(proximos.proximo_tipo)
                  ? `paso ${proximos.proximo_localidad}`
                  : proximos.proximo_localidad
                : "ubicación sin dato")}{" "}
            · {formatearFechaHora(proximos.proximo_desde)} (
            {formatearEn(proximos.proximo_desde)})
          </p>
          <Link
            href="/?futuros=1&estado=todos"
            className="mt-1 inline-block text-[11px] text-blue-700 underline"
          >
            Ver lo que todavía no pasó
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
