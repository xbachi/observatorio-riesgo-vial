import { cn } from "@/lib/utils";
import { ESTADO_VIGENTE } from "@/lib/vigencia";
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
 * es lo más grave. La definición de vigencia es la misma que en la tabla.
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
    <section className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-[15px] font-semibold text-foreground">
          Partes vigentes en el país
        </h2>
        <p className="text-[11px] text-muted-foreground">
          Vigentes · más reciente {formatearHace(naturaleza.mas_reciente)}
        </p>
      </div>

      <div
        className="grid gap-2"
        style={{
          gridTemplateColumns: "repeat(auto-fit, minmax(min(16rem, 100%), 1fr))",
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
    <div className="card-app card-app-interactiva flex flex-col gap-1.5 p-4">
      <div>
        <p className="text-[13px] font-semibold text-foreground">Hecho o anuncio</p>
        <p className="text-[11px] text-muted-foreground">
          Clasificación de los eventos vigentes
        </p>
      </div>
      <p className="text-[20px] font-semibold tabular-nums text-foreground">
        {total}
      </p>
      <ul className="space-y-0.5">
        {filas.map(({ clave, n }) => (
          <li key={clave}>
            <Link
              href={`/feed?naturaleza=${clave}&estado=${ESTADO_VIGENTE}`}
              className="transicion-rapida flex min-h-8 items-center gap-1.5 rounded px-1.5 py-1 text-[11px] text-foreground hover:bg-muted"
              title={glosaNaturaleza(clave)}
            >
              <span
                className={`rounded-[4px] border px-1.5 text-[10px] font-medium ${clasesNaturaleza(clave)}`}
              >
                {etiqueta(clave)}
              </span>
              <span className="tabular-nums">{n}</span>
            </Link>
          </li>
        ))}
      </ul>
      <p className="text-[10px] text-muted-foreground">
        {naturaleza.frescos_6h} últimas 6 h · {naturaleza.viejos_24h} sin refrescar 24 h
      </p>
    </div>
  );
}

/** Pasos fronterizos: no tienen ruta, se identifican por el nombre del paso. */
function TarjetaFronteras({ fronteras }: { fronteras: ResumenFronteras }) {
  const total = fronteras.cerrados + fronteras.con_demora;
  return (
    <div className="card-app card-app-interactiva flex flex-col gap-1.5 p-4">
      <div>
        <p className="text-[13px] font-semibold text-foreground">Pasos fronterizos</p>
        <p className="text-[11px] text-muted-foreground">
          Identificados por nombre del paso, no por ruta
        </p>
      </div>
      {total === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          Ningún paso con novedad.
        </p>
      ) : (
        <>
          <p className="text-[20px] font-semibold tabular-nums text-foreground">
            {fronteras.cerrados}
          </p>
          <p className="text-[11px] text-foreground">
            {fronteras.con_demora} con demora · {fronteras.provincias} provincia(s)
          </p>
          <Link
            href={`/feed?tipo=frontera_cerrada&estado=${ESTADO_VIGENTE}`}
            className="text-[11px] text-ring hover:underline"
          >
            Ver pasos cerrados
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
      href={`/feed?corredor=${id}&estado=${ESTADO_VIGENTE}`}
      /*
       * El corredor con eventos graves se marca con un BORDE, no lavando la
       * tarjeta entera. Hoy los tres corredores tienen graves, así que el
       * lavado los pintaba a los tres y dejaba de distinguir nada — además de
       * leerse como una advertencia sobre el corredor cuando lo que dice es
       * "acá adentro hay N graves", y eso ya está escrito abajo.
       */
      className={cn(
        'card-app card-app-interactiva flex flex-col gap-1.5 p-4',
        destacar && 'border-l-2 border-l-(--sev-alta)',
      )}
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[13px] font-semibold text-foreground">
          {id.toUpperCase()} · {nombre}
        </span>
      </div>
      <p className="text-[20px] font-semibold tabular-nums text-foreground">
        {vigentes}
      </p>

      {vigentes === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          Sin eventos vigentes.
        </p>
      ) : (
        <ul className="space-y-0.5 text-[11px]">
          {SEVERIDADES_TARJETA.map(({ clave, campo }) => {
            const n = fila?.[campo] ?? 0;
            if (n === 0) return null;
            return (
              <li key={clave} className="flex items-center gap-1.5 text-foreground">
                <span
                  className="inline-block size-1.5 rounded-full shrink-0"
                  style={{ backgroundColor: colorSeveridad(clave) }}
                />
                <span className="tabular-nums">{n}</span>
                <span className="text-muted-foreground">{etiqueta(clave).toLowerCase()}</span>
              </li>
            );
          })}
          {fila && fila.sin_severidad > 0 ? (
            <li className="flex items-center gap-1.5 text-foreground">
              <span
                className="inline-block size-1.5 rounded-full shrink-0"
                style={{ backgroundColor: colorSeveridad(null) }}
              />
              <span className="tabular-nums">{fila.sin_severidad}</span>
              <span className="text-muted-foreground">sin asignar</span>
            </li>
          ) : null}
        </ul>
      )}

      {destacar ? (
        <p className="text-[11px] font-medium text-foreground">
          {graves} alta/crítica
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
    <div className="card-app card-app-interactiva flex flex-col gap-1.5 p-4">
      <p className="text-[13px] font-semibold text-foreground">Lo más grave ahora</p>
      {graves.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          Sin partes en curso. Revisá los próximos anuncios y la cobertura.
        </p>
      ) : (
        <ul className="space-y-1.5">
          {graves.map((e) => (
            <li key={e.id}>
              <Link
                href={`/feed?evento=${e.id}`}
                className="transicion-rapida flex flex-col gap-0.5 rounded px-1.5 py-0.5 hover:bg-muted"
              >
                <span className="flex items-center gap-1 flex-wrap">
                  <span
                    className={`rounded-[4px] border px-1.5 text-[10px] font-medium ${clasesSeveridad(e.severidad)}`}
                  >
                    {etiqueta(e.severidad)}
                  </span>
                  <span className="text-[11px] font-medium text-foreground">
                    {etiqueta(e.tipo)}
                  </span>
                  <span
                    className={`rounded-[4px] border px-1.5 text-[10px] ${clasesNaturaleza(
                      e.naturaleza_ventana,
                    )}`}
                    title={glosaNaturaleza(e.naturaleza_ventana)}
                  >
                    {etiqueta(e.naturaleza_ventana)}
                  </span>
                </span>
                <span className="text-[11px] text-muted-foreground">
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
    <div className="card-app card-app-interactiva flex flex-col gap-1.5 p-4">
      <div>
        <p className="text-[13px] font-semibold text-foreground">Próximos</p>
        <p className="text-[11px] text-muted-foreground">
          Todavía no pasaron
        </p>
      </div>

      {proximos.cantidad === 0 ? (
        <p className="text-[11px] text-muted-foreground">
          Sin eventos con ventana futura.
        </p>
      ) : (
        <>
          <p className="text-[20px] font-semibold tabular-nums text-foreground">
            {proximos.cantidad}
          </p>
          <p className="text-[11px] text-foreground">
            {proximos.anunciados} anuncio(s) · {proximos.pronosticados} pronóstico(s)
          </p>
          <p className="text-[11px] text-foreground">
            <span
              className={`rounded-[4px] border px-1.5 text-[10px] inline-block ${clasesNaturaleza(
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
            · {formatearEn(proximos.proximo_desde)}
          </p>
          <Link
            href="/feed?futuros=1&estado=vigente"
            className="text-[11px] text-ring hover:underline"
          >
            Ver lo que todavía no pasó
          </Link>
        </>
      )}

      {proximos.vencidos_con_inicio_futuro > 0 ? (
        <p className="text-[10px] text-muted-foreground">
          {proximos.vencidos_con_inicio_futuro} con inicio futuro figuran vencidos (sin reporte).
        </p>
      ) : null}
    </div>
  );
}
