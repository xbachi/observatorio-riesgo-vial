import Link from "next/link";
import { notFound } from "next/navigation";
import {
  AvisoHidrico,
  BadgeEstadoAmenaza,
  BarraProbabilidad,
  EtiquetasSenales,
  Probabilidad,
} from "@/components/amenazas-ui";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  amenazasDelTramo,
  historialAmenaza,
  listarEvidenciaDeAmenaza,
  metaAmenazas,
  obtenerAmenaza,
  type FilaEvidencia,
} from "@/lib/consultas";
import {
  UMBRALES_AMENAZA,
  clasesEstadoEvento,
  esSenalHidrica,
  etiqueta,
  etiquetaEstadoAmenaza,
  etiquetaSenal,
  formatearAporte,
  formatearConfianza,
  formatearFechaHora,
  formatearHace,
  formatearKm,
  formatearNumero,
  formatearProbabilidadAmenaza,
  formatearVentana,
  glosaEstadoAmenaza,
  glosaSenal,
} from "@/lib/formato";
import { cn } from "@/lib/utils";

export const dynamic = "force-dynamic";

/**
 * Detalle de UNA amenaza: la cadena completa de "¿de dónde salió esto?".
 *
 * amenaza → señales con su aporte → filas de `amenaza_evidencia` → evento y
 * observación que las originaron → documento crudo. Sin abrir psql.
 *
 * Un detalle que hay que mirar de frente: las FK de `amenaza_evidencia` son
 * `ON DELETE SET NULL` (migración 035), así que después de un `reprocess` el
 * enlace al evento puede estar roto. Esta pantalla NO lo esconde: muestra el id
 * que la corrida anotó, dice que ese evento ya no existe y conserva el desglose
 * numérico, que es lo que sostiene el aporte. Fingir la cadena completa sería
 * peor que admitir el hueco.
 */
export default async function PaginaAmenaza({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const amenazaId = Number(id);
  if (!Number.isInteger(amenazaId) || amenazaId <= 0) notFound();

  const amenaza = await obtenerAmenaza(amenazaId);
  if (!amenaza) notFound();

  const [evidencia, hermanas, historial, meta] = await Promise.all([
    listarEvidenciaDeAmenaza(amenazaId),
    amenazasDelTramo(amenaza.tramo_id),
    historialAmenaza(amenaza.tramo_id, amenaza.ventana_horas),
    metaAmenazas(amenaza.ventana_horas),
  ]);

  const desglose = leerSenales(amenaza.senales_detalle);
  const senales = [...new Set([...Object.keys(desglose), ...evidencia.map((e) => e.senal)])]
    .sort((a, b) => (desglose[b]?.aporte ?? 0) - (desglose[a]?.aporte ?? 0));

  const hayHidrologia = senales.some(esSenalHidrica);

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-lg font-semibold tracking-tight">
          {amenaza.ruta} {formatearKm(amenaza.km_desde, amenaza.km_hasta)}
        </h1>
        <Link
          href={`/amenazas?ventana=${amenaza.ventana_horas}`}
          className="text-xs text-blue-700 underline"
        >
          ← Volver a amenazas
        </Link>
      </div>

      {/* Qué clase de afirmación es esto. Va antes que el número. */}
      <div
        className={cn(
          "rounded-md border p-3",
          amenaza.forzada_por_cierre
            ? "border-red-300 bg-red-50"
            : "border-violet-300 bg-violet-50",
        )}
      >
        <div className="flex flex-wrap items-center gap-2">
          <BadgeEstadoAmenaza
            estado={amenaza.estado}
            forzada={amenaza.forzada_por_cierre}
          />
          <Probabilidad
            valor={amenaza.probabilidad}
            forzada={amenaza.forzada_por_cierre}
            estado={amenaza.estado}
          />
          <span className="text-xs text-neutral-700">
            en la ventana de {formatearVentana(amenaza.ventana_horas)}
          </span>
        </div>
        <p
          className={cn(
            "mt-1.5 text-[11px] leading-relaxed",
            amenaza.forzada_por_cierre ? "text-red-950" : "text-violet-950",
          )}
        >
          {amenaza.forzada_por_cierre ? (
            <>
              <strong>Es un hecho, no una inferencia.</strong> Una autoridad
              vial reportó este tramo cerrado y el motor fuerza el estado
              crítico sin pasar por el cálculo, con probabilidad 1,00 fija. No
              hay estimación que interpretar acá: la evidencia de abajo es el
              parte que lo dice.
            </>
          ) : (
            <>
              <strong>Es una inferencia nuestra, no un hecho reportado.</strong>{" "}
              Nadie afirmó que este tramo esté cortado. El número sale de
              combinar las señales de abajo con reglas explícitas{" "}
              <strong>sin calibrar</strong>: no hay verdad de campo contra la
              cual ajustarlas y la historia acumulada es de{" "}
              {formatearNumero(meta.dias_historia, 2)} días. Se muestra
              redondeado a múltiplos de 5 puntos por eso mismo.
            </>
          )}
        </p>
      </div>

      {hayHidrologia ? <AvisoHidrico /> : null}

      {/* ---------------------------------------------------- Ficha del tramo */}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 rounded-md border border-neutral-200 bg-white p-3 text-xs md:grid-cols-4">
        <Campo titulo="Tramo de red vial">
          #{amenaza.tramo_id} · {amenaza.jurisdiccion ?? "—"}
        </Campo>
        <Campo titulo="Provincia">{amenaza.provincia ?? "sin asignar"}</Campo>
        <Campo titulo="Ventana evaluada">
          {formatearFechaHora(amenaza.desde)} → {formatearFechaHora(amenaza.hasta)}
        </Campo>
        <Campo titulo="Calculado">
          {formatearFechaHora(amenaza.calculado_en)}{" "}
          <span className="text-neutral-500">
            ({formatearHace(amenaza.calculado_en)})
          </span>
        </Campo>
        <Campo titulo="En este estado desde">
          {formatearFechaHora(amenaza.estado_desde)}{" "}
          <span className="text-neutral-500">
            ({formatearHace(amenaza.estado_desde)})
          </span>
        </Campo>
        <Campo titulo="Estado">
          {etiquetaEstadoAmenaza(amenaza.estado)} —{" "}
          <span className="text-neutral-500">
            {glosaEstadoAmenaza(amenaza.estado, amenaza.forzada_por_cierre)}
          </span>
        </Campo>
        <Campo titulo="Versión de reglas">{amenaza.version_reglas}</Campo>
        <Campo titulo="Corridas registradas">
          {formatearNumero(meta.corridas)} para esta ventana
        </Campo>
      </dl>

      {/* --------------------------------------------------------- Señales */}
      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            De dónde salió este número ({senales.length}{" "}
            {senales.length === 1 ? "señal" : "señales"})
          </CardTitle>
          <p className="text-[11px] leading-relaxed text-neutral-500">
            Cada señal aporta por separado y se combinan con noisy-OR, así que
            los aportes <strong>no suman</strong> la probabilidad final: la
            empujan hacia arriba con rendimientos decrecientes. Los umbrales de
            estado son Atención ≥ {UMBRALES_AMENAZA.watch} · Alerta ≥{" "}
            {UMBRALES_AMENAZA.warning} · Crítico ≥ {UMBRALES_AMENAZA.critical}.
          </p>
        </CardHeader>
        <CardContent className="space-y-3 px-4">
          {senales.length === 0 ? (
            <p className="text-xs text-neutral-500">
              La amenaza no registró señales. No debería pasar: el motor solo
              persiste tramos con al menos una.
            </p>
          ) : (
            senales.map((senal) => (
              <BloqueSenal
                key={senal}
                senal={senal}
                aporte={desglose[senal]?.aporte ?? null}
                veces={desglose[senal]?.veces ?? null}
                evidencia={evidencia.filter((e) => e.senal === senal)}
                estado={amenaza.estado}
              />
            ))
          )}
        </CardContent>
      </Card>

      {/* ------------------------------------------ El tramo en otras ventanas */}
      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            El mismo tramo en las otras ventanas
          </CardTitle>
          <p className="text-[11px] text-neutral-500">
            La misma evidencia leída a otro plazo. Un evento que termina en dos
            horas pesa menos a 7 días que a 6 h, y la hidrología recién aparece
            en las ventanas largas.
          </p>
        </CardHeader>
        <CardContent className="px-4">
          <div className="flex flex-wrap gap-2">
            {hermanas.map((h) => (
              <Link
                key={h.id}
                href={`/amenazas/${h.id}`}
                className={cn(
                  "rounded-md border px-2.5 py-1.5",
                  h.id === amenaza.id
                    ? "border-neutral-900 bg-neutral-50"
                    : "border-neutral-200 bg-white hover:bg-neutral-50",
                )}
              >
                <span className="block text-[11px] text-neutral-500">
                  {formatearVentana(h.ventana_horas)}
                </span>
                <span className="mt-0.5 flex items-center gap-1.5">
                  <BadgeEstadoAmenaza
                    estado={h.estado}
                    forzada={h.forzada_por_cierre}
                  />
                  {!h.forzada_por_cierre ? (
                    <span className="text-xs tabular-nums text-neutral-800">
                      {formatearProbabilidadAmenaza(h.probabilidad)}
                    </span>
                  ) : null}
                </span>
                <span className="mt-1 block">
                  <EtiquetasSenales senales={h.senales} max={2} />
                </span>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* ------------------------------------------------------- Historial */}
      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            Historial de la inferencia ({historial.length})
          </CardTitle>
          <p className="text-[11px] leading-relaxed text-neutral-500">
            `amenazas` es un registro de cambios: solo se inserta cuando el
            estado o la probabilidad se mueven, más un latido cada 12 h. Este
            historial es lo único que permitirá backtestear la regla cuando haya
            meses de datos.
            {historial.length <= 1
              ? " Hoy hay una sola corrida: no hay evolución que mostrar todavía."
              : ""}
          </p>
        </CardHeader>
        <CardContent className="px-4">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-neutral-200 text-left text-neutral-500">
                <th className="py-1 font-medium">Calculado</th>
                <th className="py-1 font-medium">Estado</th>
                <th className="py-1 font-medium">Probabilidad</th>
              </tr>
            </thead>
            <tbody>
              {historial.map((h) => (
                <tr key={h.id} className="border-b border-neutral-100">
                  <td className="py-1 whitespace-nowrap">
                    {formatearFechaHora(h.calculado_en)}
                  </td>
                  <td className="py-1">
                    <BadgeEstadoAmenaza
                      estado={h.estado}
                      forzada={h.forzada_por_cierre}
                    />
                  </td>
                  <td className="py-1">
                    {h.forzada_por_cierre ? (
                      <span className="text-neutral-500">
                        cierre confirmado
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5 tabular-nums">
                        {formatearProbabilidadAmenaza(h.probabilidad)}
                        <BarraProbabilidad
                          valor={h.probabilidad}
                          estado={h.estado}
                          ancho={56}
                        />
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </CardContent>
      </Card>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Señales
// ---------------------------------------------------------------------------

type DesgloseSenal = { aporte: number | null; veces: number | null };

/** Lee `amenazas.senales` sin confiar en su forma: es jsonb libre. */
function leerSenales(crudo: unknown): Record<string, DesgloseSenal> {
  const salida: Record<string, DesgloseSenal> = {};
  if (typeof crudo !== "object" || crudo === null) return salida;
  for (const [clave, valor] of Object.entries(crudo as Record<string, unknown>)) {
    const obj = typeof valor === "object" && valor !== null ? (valor as Record<string, unknown>) : {};
    salida[clave] = {
      aporte: typeof obj.aporte === "number" ? obj.aporte : null,
      veces: typeof obj.veces === "number" ? obj.veces : null,
    };
  }
  return salida;
}

function BloqueSenal({
  senal,
  aporte,
  veces,
  evidencia,
  estado,
}: {
  senal: string;
  aporte: number | null;
  veces: number | null;
  evidencia: FilaEvidencia[];
  estado: string;
}) {
  const esCierre = senal === "cierre_confirmado";
  return (
    <div
      className={cn(
        "rounded-md border p-3",
        esCierre
          ? "border-red-300 bg-red-50"
          : esSenalHidrica(senal)
            ? "border-sky-200 bg-sky-50"
            : "border-neutral-200 bg-neutral-50",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-neutral-900">
          {etiquetaSenal(senal)}
        </span>
        {aporte !== null ? (
          <span className="inline-flex items-center gap-1.5">
            <span className="text-xs tabular-nums text-neutral-700">
              aporta {formatearAporte(aporte)}
            </span>
            <BarraProbabilidad valor={aporte} estado={estado} ancho={56} />
          </span>
        ) : null}
        {veces !== null ? (
          <span className="text-[11px] text-neutral-500">
            {veces} {veces === 1 ? "coincidencia" : "coincidencias"}
          </span>
        ) : null}
      </div>
      <p className="mt-1 text-[11px] leading-relaxed text-neutral-600">
        {glosaSenal(senal)}
      </p>

      <div className="mt-2 space-y-2">
        {evidencia.length === 0 ? (
          <p className="text-[11px] text-neutral-500">
            Sin filas en `amenaza_evidencia` para esta señal.
          </p>
        ) : (
          evidencia.map((e) => <FilaDeEvidencia key={e.id} e={e} />)
        )}
      </div>
    </div>
  );
}

/**
 * Una fila de evidencia: el eslabón de la cadena.
 *
 * Tres casos posibles y los tres se dicen tal cual son:
 *   a) el evento vive → se muestra y se enlaza al documento crudo;
 *   b) la corrida anotó un evento que ya no existe (reprocess) → se dice, con
 *      el id y el resumen que quedó congelado en `detalle`;
 *   c) la señal nunca nació de un reporte (clima, río, caudal, tasa base) → no
 *      hay evento que mostrar y el desglose numérico es toda la evidencia.
 */
function FilaDeEvidencia({ e }: { e: FilaEvidencia }) {
  const detalle = (e.detalle ?? {}) as Record<string, unknown>;
  const idAnotado = e.event_id_declarado;
  const eventoVive = e.evento_id !== null;
  const enlaceRoto = idAnotado !== null && !eventoVive;

  return (
    <div className="rounded border border-neutral-200 bg-white p-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {e.aporte !== null ? (
          <span className="text-[11px] tabular-nums text-neutral-600">
            {formatearAporte(e.aporte)}
          </span>
        ) : null}

        {eventoVive ? (
          <>
            <span className="text-xs font-medium text-neutral-900">
              {etiqueta(e.evento_tipo)}
            </span>
            {e.evento_estado ? (
              <span
                className={cn(
                  "rounded border px-1 py-0.5 text-[10px]",
                  clasesEstadoEvento(e.evento_estado),
                )}
              >
                {etiqueta(e.evento_estado)}
              </span>
            ) : null}
            <span className="text-[11px] text-neutral-500">
              evento #{e.evento_id} · {e.evento_ruta ?? "sin ruta"}{" "}
              {formatearKm(e.evento_km_desde, e.evento_km_hasta)}
            </span>
            {e.evento_confianza !== null ? (
              <span className="text-[11px] text-neutral-500">
                confianza {formatearConfianza(e.evento_confianza)}
              </span>
            ) : null}
            {e.evento_visto ? (
              <span className="text-[11px] text-neutral-500">
                visto {formatearHace(e.evento_visto)}
              </span>
            ) : null}
          </>
        ) : enlaceRoto ? (
          <span className="rounded border border-amber-300 bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-900">
            el evento #{idAnotado} que originó esta señal ya no existe (se
            reprocesó el documento) — queda el aporte y el desglose
          </span>
        ) : (
          <span className="text-[11px] text-neutral-500">
            señal de medición: no nace de un reporte, no hay evento al que
            apuntar
          </span>
        )}
      </div>

      {eventoVive && e.evento_resumen ? (
        <p className="mt-1 text-[11px] leading-relaxed text-neutral-700">
          {e.evento_resumen}
        </p>
      ) : typeof detalle.resumen === "string" ? (
        <p className="mt-1 text-[11px] leading-relaxed text-neutral-700">
          {detalle.resumen}{" "}
          <span className="text-neutral-400">(texto congelado en el desglose)</span>
        </p>
      ) : null}

      <dl className="mt-1.5 flex flex-wrap gap-x-4 gap-y-0.5">
        {Object.entries(detalle)
          .filter(([k]) => !CAMPOS_OCULTOS.has(k))
          .map(([k, v]) => (
            <div key={k} className="text-[11px]">
              <dt className="inline text-neutral-500">{etiquetaCampo(k)}: </dt>
              <dd className="inline tabular-nums text-neutral-800">
                {formatearValor(v)}
              </dd>
            </div>
          ))}
      </dl>

      <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px]">
        {e.fuente_nombre ? (
          <span className="text-neutral-600">
            Fuente: {e.fuente_nombre}
            {e.fuente_clave ? ` (${e.fuente_clave})` : ""}
          </span>
        ) : null}
        {e.raw_document_id !== null ? (
          <Link
            href={`/raw/${e.raw_document_id}`}
            className="text-blue-700 underline"
          >
            ver documento crudo #{e.raw_document_id}
          </Link>
        ) : e.observation_id_declarado !== null ? (
          <span className="text-neutral-500">
            la observación #{e.observation_id_declarado} ya no existe: el
            documento crudo sigue en `raw_documents`, que es inmutable, pero se
            perdió el puntero
          </span>
        ) : null}
      </div>

      {e.descripcion_original ? (
        <details className="mt-1">
          <summary className="cursor-pointer text-[11px] text-neutral-500">
            texto original de la observación
          </summary>
          <p className="mt-1 whitespace-pre-wrap rounded bg-neutral-50 p-2 text-[11px] text-neutral-700">
            {e.descripcion_original}
          </p>
        </details>
      ) : null}
    </div>
  );
}

/** Ya se muestran arriba con su propio formato: no se repiten en la lista. */
const CAMPOS_OCULTOS = new Set(["resumen", "aporte", "event_id"]);

const ETIQUETAS_CAMPO: Record<string, string> = {
  ruta: "ruta del evento",
  tipo: "tipo",
  fuentes: "fuentes",
  metodo_match: "cómo se asoció al tramo",
  observation_ids: "observaciones",
  solape: "solape con la ventana",
  frescura: "frescura del parte",
  confianza: "confianza del evento",
  peso_tipo: "peso del tipo",
  naturaleza: "naturaleza de la ventana",
  factor_ruta: "factor por ruta incompatible",
  probabilidad_ocurrencia: "probabilidad informada por la fuente",
  rio: "río",
  punto: "punto pronosticado",
  nombre_punto: "punto",
  razon: "razón caudal futuro / caudal de hoy",
  dispersion: "dispersión del ensamble",
  factor_dispersion: "factor por dispersión",
  emitido_en: "emisión del pronóstico",
  fecha_pico: "fecha del pico",
  caudal_hoy_m3s: "caudal hoy (m³/s)",
  caudal_max_m3s: "caudal máximo en la ventana (m³/s)",
  subida_cm: "subida (cm)",
  estacion: "estación",
  mm: "lluvia (mm)",
  kmh: "ráfaga (km/h)",
  cm: "nieve (cm)",
  dias: "días de historia",
  eventos: "eventos históricos",
};

function etiquetaCampo(clave: string) {
  return ETIQUETAS_CAMPO[clave] ?? clave.replace(/_/g, " ");
}

function formatearValor(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (Array.isArray(v)) return v.length === 0 ? "—" : v.map(formatearValor).join(", ");
  // Los decimales se eligen por magnitud, no por si el número es entero. Los
  // aportes, razones y factores son todos < 100 y ahí los 3 decimales son la
  // resolución real. Un caudal es de miles de m³/s: mostrarlo como "7.429,200"
  // finge una precisión que el modelo no tiene y, peor, a simple vista se lee
  // como siete millones. Es el mismo criterio con el que la probabilidad se
  // redondea a múltiplos de 5 puntos.
  if (typeof v === "number") {
    if (Number.isInteger(v)) return formatearNumero(v, 0);
    return formatearNumero(v, Math.abs(v) >= 100 ? 0 : 3);
  }
  if (typeof v === "boolean") return v ? "sí" : "no";
  if (typeof v === "object") return JSON.stringify(v);
  const texto = String(v);
  // Las fechas ISO se leen mejor en horario de Argentina.
  if (/^\d{4}-\d{2}-\d{2}T/.test(texto)) return formatearFechaHora(texto);
  return texto;
}

function Campo({
  titulo,
  children,
}: {
  titulo: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <dt className="text-[11px] text-neutral-500">{titulo}</dt>
      <dd className="mt-0.5 text-neutral-900">{children}</dd>
    </div>
  );
}
