import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { EstadoVacio } from "@/components/estado-vacio";
import {
  CAUSAS_SIN_TRAMO,
  RADIO_GEOM_M,
  TOPE_DISTANCIA_M,
  coberturaDeLaRed,
  coberturaEventosSinTramo,
  coberturaEventosSinUbicacion,
  coberturaFenomenoRol,
  coberturaFuentes,
  eventosRecuperadosPorFrontera,
  type CausaSinTramo,
  type CoberturaEventosSinTramo,
  type CoberturaEventosSinUbicacion,
  type CoberturaFuente,
  type EventoRecuperadoPorFrontera,
  type FilaCoberturaFenomenoRol,
} from "@/lib/consultas";
import {
  etiquetaGrupo,
  etiquetaRol,
  FUENTE_POR_SENAL,
} from "@/lib/amenazas";
import {
  clasesEstadoEvento,
  etiqueta,
  formatearFechaHora,
  formatearNumero,
  formatearPorcentaje,
} from "@/lib/formato";

export const dynamic = "force-dynamic";

/**
 * Tablero de cobertura: qué sabemos de la red vial y qué tan al día está cada
 * fuente. No es una pantalla de eventos — es el tablero de progreso del plan.
 * Cada capa vacía de acá es una celda que va a cambiar cuando entre la fuente
 * que le corresponde, así que el hueco se muestra explícito en vez de
 * esconderse detrás de un promedio.
 */

/** Cuántos ciclos perdidos ya son un problema (ámbar) y cuántos una alarma. */
const CICLOS_ATENCION = 3;
const CICLOS_ALARMA = 6;

type Capa = {
  clave: string;
  titulo: string;
  glosa: string;
  cubiertos: number;
  total: number;
  /** Hueco conocido y esperado: se pinta distinto para que no se lea como bug. */
  pendiente?: string;
};

/** Los 8 fenómenos, en el orden fijo que pide la pantalla. */
const FENOMENOS_COBERTURA = [
  "lluvia",
  "viento",
  "nieve",
  "visibilidad",
  "crecida",
  "fuego",
  "bloqueo",
  "conflicto",
] as const;

/** Las 3 columnas del tablero. `sin_rol` (prior_crecida / focos antorcha) no entra. */
const ROLES_COBERTURA = ["pronostico", "observacion", "reporte"] as const;

export default async function PaginaCobertura() {
  const [red, fuentes, fenomenoRol, sinUbicacion, sinTramo, recuperadosFrontera] =
    await Promise.all([
      // Los tres cortes de `cobertura_red` van en UNA consulta: la vista son cinco
      // agregaciones sobre 20.345 tramos y pedirla tres veces la calculaba tres
      // veces, además de poner las tres copias a competir por la misma CPU.
      coberturaDeLaRed(12),
      coberturaFuentes(),
      coberturaFenomenoRol(24),
      coberturaEventosSinUbicacion(40),
      coberturaEventosSinTramo(40),
      // El contrapeso de `sin_continuidad_vial` (migración 077): a quién se
      // metió adentro con el radio de frontera, la otra mitad de la misma
      // decisión que la causa de arriba deja afuera.
      eventosRecuperadosPorFrontera(),
    ]);
  const { resumen, peoresRutas, porProvincia } = red;

  if (!resumen || resumen.tramos === 0) {
    return (
      <div className="space-y-3">
        <h1 className="text-lg font-semibold tracking-tight">Cobertura</h1>
        <EstadoVacio detalle="La tabla `red_vial` está vacía: no hay tramos sobre los que medir cobertura." />
      </div>
    );
  }

  const total = resumen.tramos;

  const capas: Capa[] = [
    {
      clave: "geom",
      titulo: "Geometría",
      glosa: "El tramo tiene traza cargada (`red_vial.geom`)",
      cubiertos: resumen.con_geom,
      total,
    },
    {
      clave: "mojones",
      titulo: "Mojones de km",
      glosa: "Hay al menos un mojón georreferenciado dentro del tramo",
      cubiertos: resumen.con_mojones,
      total,
    },
    {
      clave: "clima",
      titulo: "Clima a < 30 km",
      glosa: "Existe una muestra de `weather_samples` a menos de 30 km",
      cubiertos: resumen.con_clima,
      total,
    },
    {
      clave: "tmda",
      titulo: "TMDA",
      glosa: "Tránsito medio diario anual por tramo",
      cubiertos: resumen.con_tmda,
      total,
      // El aviso «sin fuente» valía cuando la vista devolvía `false` para
      // todos los tramos. Desde que hay TMDA cargado (3.399 tramos, año 2025)
      // contradecía al número que tenía debajo, y un rótulo que discute con su
      // propio dato hace dudar de los dos. Se muestra sólo si de verdad no hay
      // nada: la ausencia de fuente es una afirmación sobre los datos, no una
      // constante del código.
      pendiente:
        resumen.con_tmda === 0
          ? "Todavía no hay ninguna fuente de TMDA ingerida: la vista devuelve " +
            "`false` a propósito para todos los tramos. Es un hueco conocido " +
            "del plan, no una falla de cálculo."
          : undefined,
    },
    {
      clave: "senal",
      titulo: "Señal histórica",
      glosa: "El tramo alguna vez tuvo evidencia asociada a una amenaza",
      cubiertos: resumen.con_senal,
      total,
    },
  ];

  const sinProvincia = porProvincia.find((p) => p.provincia === null);
  const conProvincia = porProvincia.filter((p) => p.provincia !== null);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">Cobertura</h1>
        <p className="text-xs text-neutral-500">
          {formatearNumero(total)} tramos ·{" "}
          {formatearNumero(resumen.km_totales, 0)} km declarados ·{" "}
          {formatearNumero(resumen.rutas)} rutas
        </p>
      </div>

      {/* (a) Las cinco capas de la red */}
      <Card className="gap-3 border-neutral-300 bg-white py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">Capas de la red vial</CardTitle>
          <p className="text-[11px] text-neutral-500">
            Porcentaje de los {formatearNumero(total)} tramos de{" "}
            <code className="font-mono">red_vial</code> que tienen cada capa.
            Promedio actual: <strong>{resumen.capas_promedio.toFixed(2)}</strong>{" "}
            de 5 capas por tramo.
          </p>
        </CardHeader>
        <CardContent className="space-y-3 px-4">
          <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
            {capas.map((c) => (
              <TarjetaCapa key={c.clave} capa={c} />
            ))}
          </div>
          <div className="grid gap-3 border-t border-neutral-200 pt-3 text-xs sm:grid-cols-4">
            <Metrica
              titulo="Km oficial declarado"
              valor={`${formatearPorcentaje((resumen.km_oficial / total) * 100)}`}
              detalle={`${formatearNumero(resumen.km_oficial)} tramos`}
            />
            <Metrica
              titulo="Con evento a < 2 km"
              valor={formatearPorcentaje(
                (resumen.con_eventos_cerca / total) * 100,
              )}
              detalle={`${formatearNumero(resumen.con_eventos_cerca)} tramos`}
            />
            <Metrica
              titulo="Con amenaza calculada"
              valor={formatearPorcentaje((resumen.con_amenazas / total) * 100)}
              detalle={`${formatearNumero(resumen.con_amenazas)} tramos`}
            />
            <Metrica
              titulo="Sin ninguna capa"
              valor={formatearPorcentaje(
                (resumen.tramos_sin_ninguna_capa / total) * 100,
              )}
              detalle={`${formatearNumero(resumen.tramos_sin_ninguna_capa)} tramos a ciegas`}
            />
          </div>
        </CardContent>
      </Card>

      {/* (a-bis) Eventos que no caen en ningún tramo, en sus dos mitades: los
          que no tenían dónde caer y los que sí lo tenían y no llegaron. */}
      <TarjetaEventosSinUbicacion datos={sinUbicacion} />
      <TarjetaEventosSinTramo datos={sinTramo} recuperados={recuperadosFrontera} />

      {/* (a-ter) Fenómeno × rol */}
      <TarjetaFenomenoRol filas={fenomenoRol} />

      <div className="grid gap-4 lg:grid-cols-2">
        {/* (b) Peores rutas */}
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-sm">Rutas peor cubiertas</CardTitle>
            <p className="text-[11px] text-neutral-500">
              Ordenadas por capas promedio ascendente. Solo rutas con 20 o más
              tramos: la cola larga de ramales de 2 o 3 tramos daría 1,00 de
              cobertura y coparía el ranking sin decir nada.
            </p>
          </CardHeader>
          <CardContent className="px-4">
            {peoresRutas.length === 0 ? (
              <EstadoVacio detalle="Ninguna ruta llega al piso de tramos." />
            ) : (
              <Table className="text-xs">
                <TableHeader>
                  <TableRow>
                    <TableHead>Ruta</TableHead>
                    <TableHead className="text-right">Tramos</TableHead>
                    <TableHead className="text-right">Km</TableHead>
                    <TableHead className="text-right">Geom</TableHead>
                    <TableHead className="text-right">Mojones</TableHead>
                    <TableHead className="text-right">Clima</TableHead>
                    <TableHead className="text-right">Señal</TableHead>
                    <TableHead className="text-right">Capas</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {peoresRutas.map((r) => (
                    <TableRow key={r.ruta}>
                      <TableCell className="font-medium">{r.ruta}</TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatearNumero(r.tramos)}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatearNumero(r.km, 0)}
                      </TableCell>
                      <CeldaCapa cubiertos={r.con_geom} total={r.tramos} />
                      <CeldaCapa cubiertos={r.con_mojones} total={r.tramos} />
                      <CeldaCapa cubiertos={r.con_clima} total={r.tramos} />
                      <CeldaCapa cubiertos={r.con_senal} total={r.tramos} />
                      <TableCell className="text-right font-medium tabular-nums">
                        {r.capas_promedio.toFixed(2)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>

        {/* (c) Por provincia */}
        <Card className="gap-3 py-4">
          <CardHeader className="px-4">
            <CardTitle className="text-sm">Cobertura por provincia</CardTitle>
            <p className="text-[11px] text-neutral-500">
              La provincia sale de la red vial cargada, no del evento.
            </p>
          </CardHeader>
          <CardContent className="space-y-2 px-4">
            {sinProvincia ? (
              <p className="rounded border border-amber-200 bg-amber-50 px-2 py-1.5 text-[11px] text-amber-900">
                <strong>{formatearNumero(sinProvincia.tramos)}</strong> tramos (
                {formatearPorcentaje((sinProvincia.tramos / total) * 100)}) no
                tienen provincia cargada. No se filtran: ese vacío es en sí
                mismo un hueco de datos.
              </p>
            ) : null}
            {conProvincia.length === 0 ? (
              <EstadoVacio detalle="Ningún tramo tiene provincia cargada." />
            ) : (
              <Table className="text-xs">
                <TableHeader>
                  <TableRow>
                    <TableHead>Provincia</TableHead>
                    <TableHead className="text-right">Tramos</TableHead>
                    <TableHead className="text-right">Geom</TableHead>
                    <TableHead className="text-right">Mojones</TableHead>
                    <TableHead className="text-right">Clima</TableHead>
                    <TableHead className="text-right">Señal</TableHead>
                    <TableHead className="text-right">Capas</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {conProvincia.map((p) => (
                    <TableRow key={p.provincia}>
                      <TableCell className="font-medium">
                        {p.provincia}
                      </TableCell>
                      <TableCell className="text-right tabular-nums">
                        {formatearNumero(p.tramos)}
                      </TableCell>
                      <CeldaCapa cubiertos={p.con_geom} total={p.tramos} />
                      <CeldaCapa cubiertos={p.con_mojones} total={p.tramos} />
                      <CeldaCapa cubiertos={p.con_clima} total={p.tramos} />
                      <CeldaCapa cubiertos={p.con_senal} total={p.tramos} />
                      <TableCell className="text-right font-medium tabular-nums">
                        {p.capas_promedio.toFixed(2)}
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>

      {/* (d) Fuentes contra su propia frecuencia */}
      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">Fuentes: atraso y aterrizaje</CardTitle>
          <p className="text-[11px] text-neutral-500">
            <strong>Atraso</strong> = minutos desde el último dato dividido la
            frecuencia declarada: 1,0 es a tiempo, {CICLOS_ALARMA} son{" "}
            {CICLOS_ALARMA} ciclos perdidos. Se mide desde la última corrida que{" "}
            <strong>trajo datos</strong> y no desde la última que se ejecutó: una
            corrida que termina en error no es un dato, y contarla como tal hacía
            que una fuente rota se viera sana. <strong>Aterrizaje</strong> = qué
            proporción de las observaciones trae geometría y cuánta de esa cae
            sobre un tramo de la red (a menos de 2 km): una fuente puede correr
            perfecto y no aportar nada al mapa.
          </p>
        </CardHeader>
        <CardContent className="px-4">
          {fuentes.length === 0 ? (
            <EstadoVacio detalle="No hay fuentes cargadas en la tabla `sources`." />
          ) : (
            <Table className="text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead>Fuente</TableHead>
                  <TableHead>Categoría</TableHead>
                  <TableHead className="text-right">Frecuencia</TableHead>
                  <TableHead>Último dato</TableHead>
                  <TableHead className="text-right">Atraso</TableHead>
                  <TableHead className="text-right">Corridas</TableHead>
                  <TableHead className="text-right">Fallidas</TableHead>
                  <TableHead className="text-right">Obs.</TableHead>
                  <TableHead className="text-right">Con geom</TableHead>
                  <TableHead className="text-right">En tramo</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {fuentes.map((f) => (
                  <FilaFuente key={f.source_id} f={f} />
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

/** Una capa con su barra. El estado "pendiente" se pinta aparte y en 0 %. */
function TarjetaCapa({ capa }: { capa: Capa }) {
  const porcentaje = capa.total > 0 ? (capa.cubiertos / capa.total) * 100 : 0;
  const pendiente = Boolean(capa.pendiente);

  return (
    <div
      className={
        pendiente
          ? "rounded-md border border-dashed border-amber-300 bg-amber-50 px-3 py-2.5"
          : "rounded-md border border-neutral-200 bg-white px-3 py-2.5"
      }
    >
      <div className="flex items-baseline justify-between gap-2">
        <span className="text-[11px] font-medium text-neutral-600">
          {capa.titulo}
        </span>
        {pendiente ? (
          <Badge
            variant="outline"
            className="border-amber-300 bg-amber-100 text-[10px] text-amber-900"
          >
            sin fuente
          </Badge>
        ) : null}
      </div>
      <p
        className={
          pendiente
            ? "text-2xl font-semibold tabular-nums text-amber-800"
            : "text-2xl font-semibold tabular-nums"
        }
      >
        {formatearPorcentaje(porcentaje)}
      </p>
      <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-neutral-200">
        <div
          className={
            pendiente
              ? "h-full rounded-full bg-amber-400"
              : "h-full rounded-full bg-neutral-800"
          }
          style={{ width: `${Math.min(100, Math.max(0, porcentaje))}%` }}
        />
      </div>
      <p className="mt-1 text-[10px] text-neutral-500">
        {formatearNumero(capa.cubiertos)} de {formatearNumero(capa.total)} ·{" "}
        {capa.glosa}
      </p>
      {capa.pendiente ? (
        <p className="mt-1 text-[10px] text-amber-800">{capa.pendiente}</p>
      ) : null}
    </div>
  );
}

/** Celda "x/y (z %)" comprimida a porcentaje, con 0 % marcado en ámbar. */
function CeldaCapa({
  cubiertos,
  total,
}: {
  cubiertos: number;
  total: number;
}) {
  const porcentaje = total > 0 ? (cubiertos / total) * 100 : 0;
  return (
    <TableCell
      className={
        cubiertos === 0
          ? "text-right tabular-nums text-amber-700"
          : "text-right tabular-nums text-neutral-700"
      }
      title={`${cubiertos} de ${total}`}
    >
      {formatearNumero(porcentaje, 0)} %
    </TableCell>
  );
}

/**
 * Fila de fuente. Tres casos se resaltan porque son distintos entre sí:
 *   - activa y con `corridas = 0` ⇒ nunca corrió; el atraso es NULL, así que
 *     sin este caso especial se vería como la fuente más sana de la tabla.
 *   - activa, corrió y `corridas_ok = 0` ⇒ **corre y nunca funcionó**. Es un
 *     problema distinto del anterior: uno manda a mirar el scheduler, el otro una
 *     credencial o un formato.
 *   - atraso de DATOS alto ⇒ corre, pero hace ciclos que no trae nada.
 * Una fuente inactiva no se resalta: está apagada a propósito.
 *
 * La alarma se decide sobre `atraso_ciclos_ok` y no sobre `atraso_ciclos`
 * (migración 078). Con el segundo, `tomtom` con 12 errores `401` seguidos se veía
 * en 2,02 ciclos —debajo de cualquier umbral— llevando 46 h sin un dato, y
 * `clima` en 0,88 llevando 35 h. Es además el mismo número que usa
 * `probabilidad.fuentes_degradadas`, y los dos tienen que coincidir siempre: una
 * pantalla que dice "sana" sobre lo que el motor marca como ciego es peor que no
 * tener pantalla.
 */
function FilaFuente({ f }: { f: CoberturaFuente }) {
  const nuncaCorrio = f.activa && f.corridas === 0;
  const nuncaOk = f.activa && f.corridas > 0 && f.corridas_ok === 0;
  const ciclos = f.atraso_ciclos_ok;
  const alarma = f.activa && ciclos !== null && ciclos >= CICLOS_ALARMA;
  const atencion =
    f.activa &&
    ciclos !== null &&
    ciclos >= CICLOS_ATENCION &&
    ciclos < CICLOS_ALARMA;

  const clasesFila = nuncaCorrio || nuncaOk || alarma
    ? "bg-red-50"
    : atencion
      ? "bg-amber-50"
      : undefined;

  const pctGeom =
    f.observaciones > 0
      ? (f.observaciones_con_geom / f.observaciones) * 100
      : null;
  const pctTramo =
    f.observaciones > 0
      ? (f.observaciones_en_tramo / f.observaciones) * 100
      : null;

  return (
    <TableRow className={clasesFila}>
      <TableCell>
        <span className="font-medium">{f.nombre}</span>
        <span className="ml-1.5 font-mono text-[10px] text-neutral-500">
          {f.clave}
        </span>
        {!f.activa ? (
          <Badge
            variant="outline"
            className="ml-1.5 border-neutral-300 bg-neutral-100 text-[10px] text-neutral-600"
          >
            inactiva
          </Badge>
        ) : null}
      </TableCell>
      <TableCell className="text-neutral-600">
        {etiqueta(f.categoria_confianza)}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {f.frecuencia_minutos !== null ? `${f.frecuencia_minutos} min` : "—"}
      </TableCell>
      {/* La columna muestra el último DATO, no la última ejecución: es la
          pregunta que le importa al que mira («¿de cuándo es lo que sé?»). La
          última ejecución va abajo en chico cuando difieren, que es justamente el
          caso de una fuente que corre y falla. */}
      <TableCell className="text-neutral-600">
        {f.ultima_corrida_ok ? (
          <>
            {formatearFechaHora(f.ultima_corrida_ok)}
            {f.ultima_corrida &&
            f.ultima_corrida.getTime() !== f.ultima_corrida_ok.getTime() ? (
              <span className="block text-[11px] text-amber-700">
                corrió {formatearFechaHora(f.ultima_corrida)} y falló
              </span>
            ) : null}
          </>
        ) : f.ultima_corrida ? (
          <span className={f.activa ? "text-red-700" : "text-neutral-400"}>
            corrió y nunca trajo datos
          </span>
        ) : (
          <span className={f.activa ? "text-red-700" : "text-neutral-400"}>
            nunca corrió
          </span>
        )}
      </TableCell>
      <TableCell
        className={
          alarma
            ? "text-right font-medium tabular-nums text-red-700"
            : atencion
              ? "text-right font-medium tabular-nums text-amber-700"
              : "text-right tabular-nums text-neutral-700"
        }
        title={
          // Los dos atrasos en el tooltip, porque la columna muestra el de datos
          // y sin el de proceso al lado no se puede distinguir "nadie la llama"
          // de "la llaman y revienta".
          [
            f.atraso_ciclos_ok !== null
              ? `${f.atraso_ciclos_ok.toFixed(2)}× sin traer datos`
              : "nunca trajo datos",
            f.atraso_ciclos !== null
              ? `el proceso corrió hace ${f.atraso_ciclos.toFixed(2)}×`
              : "el proceso nunca corrió",
            f.atraso_min !== null ? `${f.atraso_min} min de reloj` : null,
          ]
            .filter(Boolean)
            .join(" · ")
        }
      >
        {ciclos !== null ? `${ciclos.toFixed(2)}×` : "—"}
      </TableCell>
      <TableCell
        className={
          nuncaCorrio || nuncaOk
            ? "text-right font-medium tabular-nums text-red-700"
            : "text-right tabular-nums"
        }
        title={
          nuncaOk
            ? `corrió ${f.corridas} veces y ninguna trajo datos`
            : `${f.corridas_ok} de ${f.corridas} trajeron datos` +
              (f.corridas_sin_cerrar > 0
                ? ` · ${f.corridas_sin_cerrar} arrancaron y nunca cerraron`
                : "")
        }
      >
        {formatearNumero(f.corridas)}
      </TableCell>
      <TableCell
        className={
          f.corridas_fallidas > 0
            ? "text-right font-medium tabular-nums text-red-700"
            : "text-right tabular-nums text-neutral-500"
        }
        title={`${f.fallidas_24h} en las últimas 24 h`}
      >
        {formatearNumero(f.corridas_fallidas)}
      </TableCell>
      <TableCell className="text-right tabular-nums">
        {formatearNumero(f.observaciones)}
      </TableCell>
      <CeldaPorcentaje valor={pctGeom} />
      <CeldaPorcentaje valor={pctTramo} />
    </TableRow>
  );
}

/** `null` = no hay observaciones, que no es lo mismo que 0 %. */
function CeldaPorcentaje({ valor }: { valor: number | null }) {
  if (valor === null) {
    return <TableCell className="text-right text-neutral-400">—</TableCell>;
  }
  return (
    <TableCell
      className={
        valor === 0
          ? "text-right tabular-nums text-amber-700"
          : "text-right tabular-nums text-neutral-700"
      }
    >
      {formatearNumero(valor, 0)} %
    </TableCell>
  );
}

function Metrica({
  titulo,
  valor,
  detalle,
}: {
  titulo: string;
  valor: string;
  detalle: string;
}) {
  return (
    <div>
      <p className="text-[11px] text-neutral-500">{titulo}</p>
      <p className="text-lg font-semibold tabular-nums">{valor}</p>
      <p className="text-[10px] text-neutral-500">{detalle}</p>
    </div>
  );
}

// --------------------------------------- Eventos sin ubicación utilizable

/**
 * El hueco simétrico al de las capas: no es que falte el dato de la red, es
 * que falta la ubicación del evento. El motor ubica cada evento por geometría
 * (camino principal) o por progresiva (refuerzo); sin `geom` **y** sin
 * `km_desde` no entra a ninguno de los dos índices, así que no llega a ningún
 * tramo y no aporta a ninguna amenaza. Antes de este contador se caía en
 * silencio: la única forma de verlo era restar a mano los eventos matcheados
 * de los activos.
 *
 * El universo son los eventos que **alimentan el motor**: `activo` y también
 * `dudoso` (el lado no oficial de una contradicción, que entra con la
 * confianza ya penalizada). Por eso la tabla muestra el estado: un `dudoso`
 * pesa menos, pero cuando se cae del cálculo se cae igual que cualquiera.
 *
 * La pantalla los nombra, no los ubica. No se les asigna la ruta entera ni el
 * tramo más probable: inventar el kilómetro convertiría un hueco medible en un
 * número falso repartido por toda la red.
 */
function TarjetaEventosSinUbicacion({
  datos,
}: {
  datos: CoberturaEventosSinUbicacion;
}) {
  const { activos, total, sin_ruta: sinRuta, eventos } = datos;
  const porcentaje = activos > 0 ? (total / activos) * 100 : 0;
  const recortados = total - eventos.length;

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-sm">
          Eventos sin ubicación utilizable
        </CardTitle>
        <p className="text-[11px] leading-relaxed text-neutral-500">
          El motor ubica un evento por <strong>geometría</strong> o, en su
          defecto, por <strong>progresiva</strong> (
          <code className="font-mono">km_desde</code> sobre una ruta con km
          oficial). Sin ninguna de las dos no entra a ningún índice: el hecho
          está reportado por una fuente real y no llega a ningún tramo ni aporta
          a ninguna amenaza. Falta una sola de las dos y el evento sigue
          matcheando; hace falta que falten <strong>las dos</strong>. No se les
          imputa ubicación —nunca se infiere el kilómetro—: se los cuenta y se
          los lista para poder ir a mirarlos.
        </p>
      </CardHeader>
      <CardContent className="space-y-3 px-4">
        <div className="grid gap-3 sm:grid-cols-3">
          <Metrica
            titulo="Sin ubicación utilizable"
            valor={formatearNumero(total)}
            detalle={`de ${formatearNumero(activos)} que alimentan el motor`}
          />
          <Metrica
            titulo="Proporción de los que alimentan"
            valor={formatearPorcentaje(porcentaje)}
            detalle="no llega a ningún tramo"
          />
          <Metrica
            titulo="Ni siquiera con ruta"
            valor={formatearNumero(sinRuta)}
            detalle="no hay dónde colgar un km si llegara"
          />
        </div>
        {total === 0 ? (
          <EstadoVacio detalle="Todos los eventos que alimentan el motor tienen geometría o progresiva: ninguno se cae del cálculo." />
        ) : (
          <>
            <Table className="text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead className="text-right">Evento</TableHead>
                  <TableHead>Tipo</TableHead>
                  <TableHead>Estado</TableHead>
                  <TableHead>Ruta</TableHead>
                  <TableHead>Fuentes</TableHead>
                  <TableHead>Resumen</TableHead>
                  <TableHead>Actualizado</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {eventos.map((e) => (
                  <TableRow key={e.id}>
                    <TableCell className="text-right font-mono tabular-nums text-neutral-500">
                      #{e.id}
                    </TableCell>
                    <TableCell className="font-medium">
                      {etiqueta(e.tipo)}
                    </TableCell>
                    <TableCell>
                      <Badge
                        variant="outline"
                        className={`text-[10px] ${clasesEstadoEvento(e.estado)}`}
                        title={
                          e.estado === "dudoso"
                            ? "Contradicho por una fuente oficial: alimenta el motor con la confianza ya penalizada."
                            : undefined
                        }
                      >
                        {etiqueta(e.estado)}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-neutral-600">
                      {e.ruta ?? (
                        <span className="text-amber-700">sin ruta</span>
                      )}
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {e.fuentes.length === 0 ? (
                          <span className="text-neutral-400">—</span>
                        ) : (
                          e.fuentes.map((f) => (
                            <Badge
                              key={f}
                              variant="outline"
                              className="border-neutral-200 bg-neutral-50 text-[10px] text-neutral-600"
                            >
                              {f}
                            </Badge>
                          ))
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="max-w-[28rem] text-neutral-600">
                      <span className="line-clamp-2">{e.resumen ?? "—"}</span>
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-neutral-500">
                      {formatearFechaHora(e.ultima_actualizacion)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {recortados > 0 ? (
              <p className="text-[11px] text-neutral-500">
                Se listan los {formatearNumero(eventos.length)} más recientes;
                quedan {formatearNumero(recortados)} sin mostrar. El conteo de
                arriba es sobre todos.
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ------------ Eventos CON ubicación que tampoco llegan a un tramo (por causa)

/**
 * Qué significa cada causa, en una línea. La definición canónica vive en
 * `core/probabilidad.py` (constantes `CAUSA_*`); esto es el rótulo de pantalla y
 * el mismo texto que imprime `cli.py cobertura`.
 */
const GLOSA_CAUSA: Record<CausaSinTramo, React.ReactNode> = {
  sin_continuidad_vial: (
    <>
      <strong>No es una falla que haya que arreglar: es una abstención
      declarada</strong> (migración 077). El evento es de un paso fronterizo
      que el catálogo <code className="font-mono">paso_continuidad_vial</code>{" "}
      clasificó como cruce por <strong>agua</strong>: no hay ruta que cruce, así
      que no hay tramo al que llegar. Arrastrar un cruce en lancha sobre el
      Paraná hasta la RN12 que pasa a 5 km inventaría un corte de la RN12
      porque no sale una lancha. Su contrapeso —a quién sí se recuperó
      ampliando el radio— está en la tabla de abajo.
    </>
  ),
  geom_lejos: (
    <>
      La geometría está a más de {RADIO_GEOM_M / 1000} km del tramo más cercano.
      La columna «distancia» separa las dos historias: apenas afuera del radio la
      ruta existe y no alcanzó; a decenas de kilómetros no hay ruta ahí, y eso es
      un hueco de la <strong>red</strong>, no del matcheo.
    </>
  ),
  ruta_sin_km_oficial: (
    <>
      La ruta existe en <code className="font-mono">red_vial</code> pero ninguno
      de sus tramos tiene <code className="font-mono">km_oficial</code>, así que
      el matcheo por progresiva está vedado. No es un bug: en la red provincial
      el km de un tramo es un desplazamiento sobre la traza, no una progresiva
      oficial, y aceptarlo pondría «RP13 km 4» en la RP13 de las siete provincias
      que tienen una RP13.
    </>
  ),
  ruta_desconocida: (
    <>
      Ese nombre de ruta no existe en{" "}
      <code className="font-mono">red_vial</code>: o es una ruta que no
      cargamos, o el nombre que publica la fuente no coincide con el nuestro.
    </>
  ),
  km_fuera_de_rango: (
    <>
      La ruta tiene km oficial y el kilómetro del evento cae fuera de todos sus
      tramos.
    </>
  ),
  km_sin_ruta: (
    <>
      Hay <code className="font-mono">km_desde</code> y no hay{" "}
      <code className="font-mono">ruta</code>: no hay ruta sobre la que
      interpretar ese kilómetro.
    </>
  ),
};

/** Metros → texto corto. `null` con geometría = más lejos que el tope de medición. */
function distanciaTexto(metros: number | null, tieneGeom: boolean): string {
  if (!tieneGeom) return "—";
  if (metros === null) return `> ${TOPE_DISTANCIA_M / 1000} km`;
  return metros < 10000
    ? `${(metros / 1000).toFixed(1)} km`
    : `${Math.round(metros / 1000)} km`;
}

/**
 * El otro hueco, el que la tarjeta de arriba no explicaba: la resta no cerraba.
 * Acá el dato de ubicación **sí llegó** —hay geometría, o hay ruta y
 * kilómetro— y el evento igual no cae en ningún tramo.
 *
 * Se muestra desagregado por CAUSA a propósito. El número agregado no es
 * accionable, porque las causas se arreglan en lugares distintos: un nombre de
 * ruta que no coincide es del scraper, una ruta provincial sin km oficial es una
 * contención deliberada del motor, y un punto a 40 km de la red es un hueco de
 * la red. Juntarlas en un solo «no matchea» borra exactamente la información que
 * decide qué hacer.
 *
 * Como en la tarjeta de arriba: se cuenta, no se imputa. No se agranda el
 * radio, no se normalizan nombres de ruta y no se inventa geometría — cada una
 * de esas cosas cambiaría qué eventos entran a la inferencia, y eso se decide,
 * no se cuela para que un número baje.
 */
function TarjetaEventosSinTramo({
  datos,
  recuperados,
}: {
  datos: CoberturaEventosSinTramo;
  recuperados: EventoRecuperadoPorFrontera[];
}) {
  const {
    activos,
    matcheados,
    total,
    por_causa: porCausa,
    eventos,
    procedencia,
  } = datos;
  const porcentaje = activos > 0 ? (total / activos) * 100 : 0;
  const recortados = total - eventos.length;
  const conCausa = CAUSAS_SIN_TRAMO.filter((c) => porCausa[c] > 0);

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-sm">
          Eventos con ubicación que no llegan a ningún tramo
        </CardTitle>
        <p className="text-[11px] leading-relaxed text-neutral-500">
          El hueco de arriba no explicaba toda la diferencia. Estos eventos{" "}
          <strong>sí traen el dato</strong> —geometría, o ruta más kilómetro— y
          el puente hacia <code className="font-mono">red_vial</code> igual
          falla. Con los dos contadores la resta cierra:{" "}
          <strong>{formatearNumero(matcheados)}</strong> llegan a algún tramo y{" "}
          <strong>{formatearNumero(activos - matcheados)}</strong> no, sobre{" "}
          {formatearNumero(activos)} eventos que alimentan el motor. Va
          desagregado por causa porque cada causa se arregla en otro lugar; el
          número solo no dice dónde mirar. Tampoco se arregla acá: no se agranda
          el radio, no se normalizan nombres de ruta, no se inventa geometría.
        </p>
        {/* De dónde sale el match geométrico. Un match persistido y viejo
            mostrado como si fuera de ahora es peor que esperar el cálculo, así
            que la procedencia se declara siempre y el desfasaje se grita. */}
        {procedencia.desactualizado ? (
          <p className="rounded-sm border border-amber-300 bg-amber-50 px-2 py-1.5 text-[11px] leading-relaxed text-amber-900">
            <strong>El match geométrico está desactualizado</strong> (
            <code className="font-mono">{procedencia.motivo}</code>): se construyó
            con radio {formatearNumero(procedencia.radio_m)} m y el motor declara{" "}
            {formatearNumero(RADIO_GEOM_M)} m
            {procedencia.motivo === "red_vial_cambiada"
              ? `, y la traza de la red cambió el ${formatearFechaHora(procedencia.red_vial_tocada_en)}`
              : ""}
            . Los conteos de abajo son los del match viejo hasta que corra{" "}
            <code className="font-mono">amenazas calcular</code>, que lo
            reconstruye.
          </p>
        ) : (
          <p className="text-[11px] leading-relaxed text-neutral-400">
            Match geométrico leído de{" "}
            <code className="font-mono">evento_tramo</code> con radio{" "}
            {formatearNumero(procedencia.radio_m)} m: reconstruido por completo el{" "}
            {formatearFechaHora(procedencia.reconstruido_en)} y mantenido al día
            por trigger desde entonces, en la misma transacción que cambia la
            geometría del evento. No hay ventana de desfasaje.
          </p>
        )}
      </CardHeader>
      <CardContent className="space-y-3 px-4">
        <div className="grid gap-3 sm:grid-cols-3">
          <Metrica
            titulo="Con ubicación y sin tramo"
            valor={formatearNumero(total)}
            detalle={`de ${formatearNumero(activos)} que alimentan el motor`}
          />
          <Metrica
            titulo="Proporción de los activos"
            valor={formatearPorcentaje(porcentaje)}
            detalle="el dato está y no llega"
          />
          <Metrica
            titulo="Causas distintas"
            valor={`${conCausa.length} de ${CAUSAS_SIN_TRAMO.length}`}
            detalle="cada una se arregla en otro lado"
          />
        </div>

        {/* Las seis causas siempre, las que están en cero incluidas: si sólo
            se mostraran las que tienen filas, no se podría ver que una causa
            apareció. */}
        <Table className="text-xs">
          <TableHeader>
            <TableRow>
              <TableHead className="text-right">Eventos</TableHead>
              <TableHead>Causa</TableHead>
              <TableHead>Qué significa</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {CAUSAS_SIN_TRAMO.map((causa) => (
              <TableRow
                key={causa}
                className={porCausa[causa] === 0 ? "text-neutral-400" : undefined}
              >
                <TableCell className="text-right font-mono tabular-nums font-medium">
                  {formatearNumero(porCausa[causa])}
                </TableCell>
                <TableCell className="whitespace-nowrap font-mono text-[11px]">
                  {causa}
                </TableCell>
                <TableCell className="max-w-[42rem] leading-relaxed">
                  {GLOSA_CAUSA[causa]}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>

        {/* El contrapeso obligado, pegado a la tabla de arriba a propósito: la
            migración 077 tomó UNA decisión partida en dos mitades —a quién se
            deja afuera (`sin_continuidad_vial`) y a quién se mete adentro con
            el radio de frontera— y publicar sólo la abstención se leería como
            una mejora sin costo. Si no hay ninguno, se dice explícito en vez
            de no mostrar nada. */}
        <div className="rounded-md border border-neutral-200 bg-neutral-50 px-3 py-2.5">
          <p className="text-[11px] font-medium text-neutral-700">
            Recuperados por el radio de frontera (
            {procedencia.radio_frontera_m !== null
              ? `${formatearNumero(procedencia.radio_frontera_m)} m`
              : "—"}
            , paso terrestre que no matcheó con{" "}
            {procedencia.radio_m !== null
              ? `${formatearNumero(procedencia.radio_m)} m`
              : "—"}
            )
          </p>
          {recuperados.length === 0 ? (
            <p className="mt-1 text-[11px] text-neutral-500">
              Ningún evento entró por el radio de frontera hoy: el recupero de
              la migración 077 no está aportando nada.
            </p>
          ) : (
            <Table className="mt-2 text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead className="text-right">Evento</TableHead>
                  <TableHead>Tipo</TableHead>
                  <TableHead>Localidad</TableHead>
                  <TableHead className="text-right">Tramos</TableHead>
                  <TableHead className="text-right">Radio aplicado</TableHead>
                  <TableHead>Fuentes</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {recuperados.map((r) => (
                  <TableRow key={r.id}>
                    <TableCell className="text-right font-mono tabular-nums text-neutral-500">
                      #{r.id}
                    </TableCell>
                    <TableCell className="font-medium">{etiqueta(r.tipo)}</TableCell>
                    <TableCell className="text-neutral-600">
                      {r.localidad ?? "—"}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatearNumero(r.tramos)}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">
                      {formatearNumero(r.radio_aplicado_m)} m
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {r.fuentes.length === 0 ? (
                          <span className="text-neutral-400">—</span>
                        ) : (
                          r.fuentes.map((f) => (
                            <Badge
                              key={f}
                              variant="outline"
                              className="border-neutral-200 bg-neutral-50 text-[10px] text-neutral-600"
                            >
                              {f}
                            </Badge>
                          ))
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>

        {total === 0 ? (
          <EstadoVacio detalle="Todo evento con geometría o progresiva llega a algún tramo: este hueco está en cero." />
        ) : (
          <>
            <Table className="text-xs">
              <TableHeader>
                <TableRow>
                  <TableHead className="text-right">Evento</TableHead>
                  <TableHead>Causa</TableHead>
                  <TableHead>Tipo</TableHead>
                  <TableHead>Ruta / km</TableHead>
                  <TableHead className="text-right">Distancia</TableHead>
                  <TableHead>Fuentes</TableHead>
                  <TableHead>Resumen</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {eventos.map((e) => (
                  <TableRow key={e.id}>
                    <TableCell className="text-right font-mono tabular-nums text-neutral-500">
                      #{e.id}
                    </TableCell>
                    <TableCell className="whitespace-nowrap font-mono text-[10px] text-neutral-600">
                      {e.causa}
                    </TableCell>
                    <TableCell className="font-medium">
                      {etiqueta(e.tipo)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-neutral-600">
                      {e.ruta ?? <span className="text-amber-700">sin ruta</span>}
                      {e.km_desde !== null ? (
                        <span className="ml-1 font-mono tabular-nums text-neutral-500">
                          km {e.km_desde}
                          {e.km_hasta !== null && e.km_hasta !== e.km_desde
                            ? `–${e.km_hasta}`
                            : ""}
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-right font-mono tabular-nums text-neutral-500">
                      {distanciaTexto(e.distancia_m, e.tiene_geom)}
                    </TableCell>
                    <TableCell>
                      <div className="flex flex-wrap gap-1">
                        {e.fuentes.length === 0 ? (
                          <span className="text-neutral-400">—</span>
                        ) : (
                          e.fuentes.map((f) => (
                            <Badge
                              key={f}
                              variant="outline"
                              className="border-neutral-200 bg-neutral-50 text-[10px] text-neutral-600"
                            >
                              {f}
                            </Badge>
                          ))
                        )}
                      </div>
                    </TableCell>
                    <TableCell className="max-w-[24rem] text-neutral-600">
                      <span className="line-clamp-2">{e.resumen ?? "—"}</span>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {recortados > 0 ? (
              <p className="text-[11px] text-neutral-500">
                Se listan {formatearNumero(eventos.length)}; quedan{" "}
                {formatearNumero(recortados)} sin mostrar. Los conteos por causa
                son sobre todos.
              </p>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

// ------------------------------------------- Fenómeno × rol ("qué ojo tiene")

type CeldaFenomenoRol = {
  filas: number;
  aportan: number;
  fuentes: string[];
};

/**
 * Arma la matriz fenómeno → rol → celda a partir de las filas planas de la
 * consulta. `sin_rol` (prior_crecida, focos tipo antorcha) queda afuera: no
 * es ni pronóstico, ni observación, ni reporte.
 *
 * Las fuentes de una celda son la unión de `fuentes_evento` (las que trae la
 * propia fila, para evidencia `evento_*`) y el mapeo `FUENTE_POR_SENAL` de
 * cada señal presente en la celda.
 */
function armarTablaFenomenoRol(
  filas: FilaCoberturaFenomenoRol[],
): Map<string, Map<string, CeldaFenomenoRol>> {
  const roles: readonly string[] = ROLES_COBERTURA;
  const tabla = new Map<string, Map<string, CeldaFenomenoRol>>();
  for (const f of filas) {
    if (!roles.includes(f.rol)) continue;
    let porRol = tabla.get(f.fenomeno);
    if (!porRol) {
      porRol = new Map();
      tabla.set(f.fenomeno, porRol);
    }
    const fuentesDeSenales = f.senales
      .map((s) => FUENTE_POR_SENAL[s])
      .filter((x): x is string => Boolean(x));
    const fuentes = [...new Set([...f.fuentes_evento, ...fuentesDeSenales])].sort();
    porRol.set(f.rol, { filas: f.filas, aportan: f.aportan, fuentes });
  }
  return tabla;
}

/**
 * Tablero fenómeno × rol: de qué mirada dispone cada fenómeno (pronóstico,
 * observación, reporte en el terreno). Una celda vacía (roja) es el hueco que
 * ordena qué fuente sumar después; corroborar un fenómeno exige que dos
 * columnas del mismo renglón tengan datos, no la misma mirada repetida.
 */
function TarjetaFenomenoRol({ filas }: { filas: FilaCoberturaFenomenoRol[] }) {
  const tabla = armarTablaFenomenoRol(filas);
  const corroborablesHoy = FENOMENOS_COBERTURA.filter((fen) => {
    const porRol = tabla.get(fen);
    if (!porRol) return false;
    let noVacias = 0;
    for (const rol of ROLES_COBERTURA) {
      const celda = porRol.get(rol);
      if (celda && celda.filas > 0) noVacias += 1;
    }
    return noVacias >= 2;
  }).length;

  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-sm">Qué ojo tiene cada fenómeno</CardTitle>
        <p className="text-[11px] leading-relaxed text-neutral-500">
          <strong>Pronóstico</strong>: un modelo estima el fenómeno antes de
          que pase. <strong>Observación</strong>: una estación lo midió.{" "}
          <strong>Reporte</strong>: alguien en el terreno lo contó. Una celda
          en rojo dice que ese fenómeno <strong>no tiene esa mirada</strong> —
          es la métrica que ordena qué fuente conviene sumar después.
          Corroborar un fenómeno exige dos columnas con datos en el mismo
          renglón, no la misma mirada repetida dos veces. (El rol{" "}
          <code className="rounded bg-neutral-100 px-1 font-mono text-[10px]">
            sin_rol
          </code>{" "}
          — frecuencia histórica de crecida, focos tipo antorcha — no entra
          acá porque no es pronóstico, ni observación, ni reporte.)
        </p>
        <p className="text-[11px] text-neutral-600">
          Corroborables hoy:{" "}
          <strong>
            {corroborablesHoy} de {FENOMENOS_COBERTURA.length}
          </strong>{" "}
          fenómenos tienen 2 o más miradas distintas con evidencia vigente.
        </p>
      </CardHeader>
      <CardContent className="px-4">
        <Table className="text-xs">
          <TableHeader>
            <TableRow>
              <TableHead>Fenómeno</TableHead>
              {ROLES_COBERTURA.map((rol) => (
                <TableHead key={rol}>{etiquetaRol(rol)}</TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {FENOMENOS_COBERTURA.map((fen) => (
              <TableRow key={fen}>
                <TableCell className="font-medium">
                  {etiquetaGrupo(fen)}
                </TableCell>
                {ROLES_COBERTURA.map((rol) => (
                  <CeldaFenomenoRolVista
                    key={rol}
                    celda={tabla.get(fen)?.get(rol) ?? null}
                  />
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

/** `filas === 0` es la celda que importa señalar: ese fenómeno no tiene esa mirada. */
function CeldaFenomenoRolVista({ celda }: { celda: CeldaFenomenoRol | null }) {
  if (!celda || celda.filas === 0) {
    return (
      <TableCell className="align-top bg-red-50 font-medium text-red-700">
        sin ojo
      </TableCell>
    );
  }
  const texto =
    celda.aportan < celda.filas
      ? `${formatearNumero(celda.filas)} lecturas, ${formatearNumero(celda.aportan)} confirman`
      : `${formatearNumero(celda.filas)} ${celda.filas === 1 ? "fila" : "filas"}`;
  return (
    <TableCell className="align-top">
      <p className="tabular-nums text-neutral-800">{texto}</p>
      {celda.fuentes.length > 0 ? (
        <div className="mt-1 flex flex-wrap gap-1">
          {celda.fuentes.map((f) => (
            <Badge
              key={f}
              variant="outline"
              className="border-neutral-200 bg-neutral-50 text-[10px] text-neutral-600"
            >
              {f}
            </Badge>
          ))}
        </div>
      ) : null}
    </TableCell>
  );
}
