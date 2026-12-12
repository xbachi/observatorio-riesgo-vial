import { ESTADO_VIGENTE } from "@/lib/vigencia";
import Link from "next/link";
import type { FilaTerritorio } from "@/lib/consultas";
import { formatearHace, formatearNumero } from "@/lib/formato";

/**
 * Agrupación territorial de los eventos vigentes.
 *
 * Por qué va acá y no solo en Métricas: con 13 fuentes y cobertura nacional el
 * corredor dejó de ser el eje de lectura —la mayoría de los eventos no cae en
 * ninguno de los corredores definidos—. Lo que un operador necesita responder
 * al abrir el tablero es "¿dónde está el problema?", y las dos respuestas
 * útiles a escala país son la provincia (jurisdicción, a quién llamar) y la
 * ruta (el corredor real por donde va el camión). Cada fila filtra el feed.
 */
export function ResumenTerritorio({
  porProvincia,
  porRuta,
  sinProvincia,
  sinRuta,
}: {
  porProvincia: FilaTerritorio[];
  porRuta: FilaTerritorio[];
  sinProvincia: number;
  sinRuta: number;
}) {
  return (
    <section className="grid gap-2 lg:grid-cols-2">
      <Tabla
        titulo="Por provincia"
        detalle="Eventos vigentes agrupados por jurisdicción"
        parametro="provincia"
        filas={porProvincia}
        sinDato={sinProvincia}
        leyendaSinDato="sin provincia en el dato de la fuente"
        encabezado="Provincia"
      />
      <Tabla
        titulo="Por ruta"
        detalle="Eventos vigentes agrupados por ruta"
        parametro="ruta"
        filas={porRuta}
        sinDato={sinRuta}
        leyendaSinDato="sin ruta (pasos fronterizos y partes sin tramo)"
        encabezado="Ruta"
      />
    </section>
  );
}

function Tabla({
  titulo,
  detalle,
  parametro,
  filas,
  sinDato,
  leyendaSinDato,
  encabezado,
}: {
  titulo: string;
  detalle: string;
  parametro: "provincia" | "ruta";
  filas: FilaTerritorio[];
  sinDato: number;
  leyendaSinDato: string;
  encabezado: string;
}) {
  const maximo = Math.max(1, ...filas.map((f) => f.vigentes));

  return (
    <div className="card-app flex flex-col gap-1.5 p-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="text-[13px] font-semibold text-foreground">{titulo}</h3>
        <p className="text-[11px] text-muted-foreground">{detalle}</p>
      </div>

      {filas.length === 0 ? (
        <p className="text-[11px] text-muted-foreground">Sin datos.</p>
      ) : (
        <table className="w-full text-[11px]">
          <thead>
            <tr className="text-muted-foreground">
              <th className="pb-1 text-left font-normal">{encabezado}</th>
              <th className="pb-1 text-right font-normal">Vigentes</th>
              <th className="pb-1 text-right font-normal" title="Alta o crítica">
                Graves
              </th>
              <th
                className="pb-1 text-right font-normal"
                title="Todavía no empezaron"
              >
                Futuro
              </th>
              <th
                className="pb-1 text-right font-normal"
                title="Antigüedad del dato más fresco"
              >
                Dato
              </th>
            </tr>
          </thead>
          <tbody>
            {filas.map((f) => {
              const clave = f.clave ?? "";
              return (
                <tr key={clave || "(sin dato)"} className="transicion-rapida hover:bg-muted">
                  <td className="py-1 text-foreground">
                    {clave ? (
                      <Link
                        href={`/feed?${parametro}=${encodeURIComponent(clave)}&estado=${ESTADO_VIGENTE}`}
                        className="hover:underline"
                      >
                        {clave}
                      </Link>
                    ) : (
                      <span className="text-muted-foreground">sin dato</span>
                    )}
                    <span
                      className="ml-1.5 inline-block h-0.5 rounded-full bg-muted-foreground/30 align-middle"
                      style={{
                        width: `${Math.round((f.vigentes / maximo) * 40)}px`,
                      }}
                    />
                  </td>
                  <td className="py-1 text-right tabular-nums text-foreground">
                    {formatearNumero(f.vigentes)}
                  </td>
                  <td
                    className={`py-1 text-right tabular-nums ${
                      f.graves > 0 ? "font-medium text-foreground" : "text-muted-foreground"
                    }`}
                  >
                    {f.graves}
                  </td>
                  <td className="py-1 text-right tabular-nums text-foreground">
                    {f.futuros}
                  </td>
                  <td className="py-1 text-right whitespace-nowrap text-muted-foreground">
                    {formatearHace(f.ultima_actualizacion)}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}

      {sinDato > 0 ? (
        <p className="text-[11px] text-muted-foreground">
          {sinDato} vigente(s) {leyendaSinDato}.
        </p>
      ) : null}
    </div>
  );
}
