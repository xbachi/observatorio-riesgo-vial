import Link from "next/link";
import { notFound } from "next/navigation";
import {
  AvisoHidrico,
  BadgeEstadoAmenaza,
  BarraProbabilidad,
  CalibracionGrupo,
  CoberturaAmenazaBloque,
  ComposicionAmenaza,
  Corroboracion,
  EtiquetasFenomenos,
  Probabilidad,
} from "@/components/amenazas-ui";
import {
  esGrupoHidrico,
  etiquetaGrupo,
  etiquetaRol,
  formatearExposicion,
  formatearRiesgo,
  formatearTmda,
  fraseModulador,
  glosaGrupo,
  leerCobertura,
  leerDesglose,
  type GrupoSenal,
} from "@/lib/amenazas";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  amenazasDelTramo,
  historialAmenaza,
  listarEvidenciaDeAmenaza,
  metaAmenazas,
  obtenerAmenaza,
  verificacionesDeTramo,
  type AmenazaDetalle,
  type FilaEvidencia,
  type VerificacionHumana,
} from "@/lib/consultas";
import {
  UMBRALES_AMENAZA,
  clasesEstadoEvento,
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

  const [evidencia, hermanas, historial, meta, verificaciones] =
    await Promise.all([
      listarEvidenciaDeAmenaza(amenazaId),
      amenazasDelTramo(amenaza.tramo_id),
      historialAmenaza(amenaza.tramo_id, amenaza.ventana_horas),
      metaAmenazas(amenaza.ventana_horas),
      // Firmas humanas sobre ESTE tramo desde que arrancó la ventana. No entran
      // al cálculo ni lo confirman: `impactos` no toca el motor. Contestan otra
      // pregunta —"¿alguien ya miró qué pasó acá?"— y por eso van en su propio
      // bloque, lejos de la evidencia.
      verificacionesDeTramo(amenaza.tramo_id, new Date(amenaza.desde)),
    ]);

  // El desglose viene indexado por FENÓMENO (reglas v3). Cada fila de
  // evidencia se cuelga de su fenómeno; las filas viejas, anteriores a la v3,
  // no lo traen y caen bajo su nombre de señal, que es lo que eran.
  const desglose = leerDesglose(amenaza.senales_detalle);
  // Con qué ojos se miró: vive en `procedencia->cobertura` (migración 072).
  // `null` es un tercer estado real —"nadie lo evaluó"— y el bloque lo dice.
  const cobertura = leerCobertura(amenaza.procedencia);
  const claveDeEvidencia = (e: FilaEvidencia) => {
    const f = (e.detalle ?? {}) as Record<string, unknown>;
    return typeof f.fenomeno === "string" ? f.fenomeno : e.senal;
  };
  const grupos = [
    ...new Set([...Object.keys(desglose), ...evidencia.map(claveDeEvidencia)]),
  ].sort((a, b) => (desglose[b]?.aporte ?? 0) - (desglose[a]?.aporte ?? 0));

  // Una amenaza INFO vieja puede tener los NOMBRES de sus señales y el jsonb
  // explicativo vacío: desde la migración 141 ese párrafo se purga a los 14 días
  // (`retencion.dias_senales_info`) porque eran 2,36 GB explicando tramos donde
  // no pasaba nada. No es lo mismo que "no hubo señales", y la pantalla no puede
  // decir las dos cosas igual.
  const explicacionPurgada =
    grupos.length === 0 && (amenaza.senales?.length ?? 0) > 0;

  const hayHidrologia = grupos.some(esGrupoHidrico);
  const corroborados = grupos.filter((g) => desglose[g]?.corroborada);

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

      {/* ------------------------------------------------------------ Riesgo */}
      <BloqueRiesgo amenaza={amenaza} />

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

      {/* -------------------------------------------------------- Fenómenos */}
      <Card className="gap-3 py-4">
        <CardHeader className="px-4">
          <CardTitle className="text-sm">
            De dónde salió este número ({grupos.length}{" "}
            {grupos.length === 1 ? "fenómeno" : "fenómenos"}
            {corroborados.length > 0
              ? `, ${corroborados.length} corroborado${corroborados.length === 1 ? "" : "s"}`
              : ""}
            )
          </CardTitle>
          <p className="text-[11px] leading-relaxed text-neutral-500">
            Las lecturas que hablan del <strong>mismo fenómeno</strong> no se
            suman entre sí: se toma la más alta. El alerta de nieve del SMN y
            nuestra clasificación de su propio pronóstico son la misma nevada, y
            sumarlas como si fueran evidencia independiente inflaba el número.
            Lo que sí cambia el peso es que <strong>miradas independientes</strong>{" "}
            confirmen el fenómeno —un pronóstico y una observación, un pronóstico
            y el parte de una vialidad—; y a la inversa, un pronóstico que ya
            debería estar ocurriendo y que nadie confirma pesa menos. Recién{" "}
            <strong>entre fenómenos distintos</strong> se combina con noisy-OR,
            así que los aportes <strong>no suman</strong> la probabilidad final.
            Umbrales: Atención ≥ {UMBRALES_AMENAZA.watch} · Alerta ≥{" "}
            {UMBRALES_AMENAZA.warning} · Crítico ≥ {UMBRALES_AMENAZA.critical}.
          </p>
        </CardHeader>
        <CardContent className="space-y-3 px-4">
          {/* De qué está hecho el número, antes del desglose y después del
              número grande de arriba: es contexto, no advertencia. */}
          <ComposicionAmenaza desglose={desglose} />
          {/* Y con qué ojos se miró. Va junto a la composición porque las dos
              responden por la CALIDAD de la afirmación, no por su magnitud: una
              dice de qué está hecho el número, la otra qué no se pudo ver
              mientras se lo calculaba. Ninguna de las dos cambia el estado. */}
          <CoberturaAmenazaBloque cobertura={cobertura} />
          {explicacionPurgada ? (
            <p className="text-xs leading-relaxed text-neutral-500">
              El desglose de esta amenaza se <strong>purgó</strong>. Sostenida
              por{" "}
              {amenaza.senales.map((s) => etiquetaSenal(s)).join(" · ")}, pero el
              detalle de cada aporte ya no está: la explicación de una amenaza
              que quedó en INFO se purga por retención. La predicción en sí
              —probabilidad, estado y ventana— queda entera, y es la que lee el
              backtest.
              {/* El plazo NO se escribe acá: vive en
                  `retencion.dias_senales_info` del YAML y repetirlo en el JSX
                  daría dos fuentes de verdad que se desincronizan --- el mismo
                  problema que ya tuvo el «82,7 %» hardcodeado. */}
            </p>
          ) : grupos.length === 0 ? (
            <p className="text-xs text-neutral-500">
              La amenaza no registró señales. No debería pasar: el motor solo
              persiste tramos con al menos una.
            </p>
          ) : (
            grupos.map((clave) => (
              <BloqueFenomeno
                key={clave}
                clave={clave}
                grupo={desglose[clave] ?? null}
                evidencia={evidencia.filter((e) => claveDeEvidencia(e) === clave)}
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
                  <EtiquetasFenomenos claves={h.senales} max={2} />
                </span>
              </Link>
            ))}
          </div>
        </CardContent>
      </Card>

      {/* --------------------------------------------- Verificado por analista */}
      <BloqueVerificacion verificaciones={verificaciones} />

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
// Verificado por analista
// ---------------------------------------------------------------------------

/**
 * Las firmas humanas sobre el tramo (`impactos.verificado_por/verificado_en`).
 *
 * Va DESPUÉS de la evidencia y aparte a propósito: no es lo que el motor usó
 * para inferir, y leerlo como corroboración de la amenaza sería calibrar el
 * modelo contra su propia salida. Es la otra mitad —qué pasó de verdad— y es la
 * única de las tres capas que mira hacia atrás.
 *
 * Sin firmas se dice "sin verificación humana", no se oculta el bloque: una
 * sección ausente se lee como "no aplica", y acá lo que corresponde leer es que
 * nadie revisó todavía.
 */
function BloqueVerificacion({
  verificaciones,
}: {
  verificaciones: VerificacionHumana[];
}) {
  return (
    <Card className="gap-3 py-4">
      <CardHeader className="px-4">
        <CardTitle className="text-sm">
          Verificado por analista ({verificaciones.length})
        </CardTitle>
        <p className="text-[11px] leading-relaxed text-neutral-500">
          Qué consecuencia firmó un humano sobre este tramo desde el inicio de la
          ventana. No entra al cálculo de la amenaza ni la confirma: es la capa
          de lo que pasó, no la de lo que inferimos.
        </p>
      </CardHeader>
      <CardContent className="px-4">
        {verificaciones.length === 0 ? (
          <p className="text-xs text-neutral-500">
            Sin verificación humana en esta ventana: nadie firmó qué pasó en el
            tramo.
          </p>
        ) : (
          <ul className="flex flex-col gap-2">
            {verificaciones.map((v) => (
              <li
                key={v.id}
                className="rounded-md border border-neutral-200 bg-white p-2.5 text-xs"
              >
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className="rounded-full bg-neutral-100 px-2 py-0.5 font-medium">
                    {etiqueta(v.consecuencia)}
                  </span>
                  <span>{etiqueta(v.fenomeno)}</span>
                  <span className="text-neutral-500">
                    {v.ruta ?? "—"} {formatearKm(v.km_desde, v.km_hasta)}
                  </span>
                  <span className="text-neutral-500 tabular-nums">
                    {v.verificado_por} · {formatearFechaHora(v.verificado_en)}
                  </span>
                </div>
                {v.nota ? (
                  <p className="mt-1 whitespace-pre-wrap text-neutral-600">
                    {v.nota}
                  </p>
                ) : null}
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

// ---------------------------------------------------------------------------
// Fenómenos
// ---------------------------------------------------------------------------

/**
 * Un fenómeno con todo lo que lo sostiene.
 *
 * Arriba, lo que afirma y con qué respaldo: el aporte final, la frase de
 * corroboración y —cuando el factor no es 1— la cuenta a la vista
 * («0,55 × 0,80 = 0,44»). Abajo, cada lectura con su cadena hasta el documento
 * crudo. La cuenta se muestra porque sin ella la corroboración sería un
 * adjetivo: con ella es una afirmación auditable.
 */
/**
 * Riesgo = Amenaza × Exposición × Vulnerabilidad, con las tres partes A LA
 * VISTA y por separado.
 *
 * El bloque existe para que nadie tenga que confiar en el número: se muestran
 * los tres factores, de dónde sale cada uno y qué motivos levantaron la
 * vulnerabilidad por encima de su base. Y cuando no hay dato de tránsito lo
 * dice con todas las letras en vez de mostrar un cero, porque «no medimos
 * cuánto pasa por acá» y «no pasa nadie» son afirmaciones opuestas.
 */
function BloqueRiesgo({ amenaza }: { amenaza: AmenazaDetalle }) {
  const detalle = amenaza.riesgo_detalle ?? {};
  const motivos = Array.isArray(detalle.motivos)
    ? (detalle.motivos as Array<Record<string, unknown>>)
    : [];
  const base = typeof detalle.base === "number" ? detalle.base : 1;

  return (
    <div className="rounded-md border border-neutral-300 bg-white p-3">
      <p className="text-xs font-medium text-neutral-900">
        Cuánto importa este tramo
      </p>
      <p className="mt-0.5 text-[11px] leading-relaxed text-neutral-600">
        <strong>Riesgo = probabilidad × exposición × vulnerabilidad</strong>{" "}
        (doctrina OMM, WMO-No. 1150). El estado de arriba{" "}
        <strong>no sale de acá</strong>: sale sólo de la probabilidad, que es la
        única de las tres magnitudes que algún día se va a poder verificar
        contra lo que efectivamente pasó.
      </p>

      {amenaza.riesgo === null ? (
        <p className="mt-2 rounded border border-neutral-200 bg-neutral-50 p-2 text-[11px] leading-relaxed text-neutral-700">
          <strong>Este tramo no tiene riesgo calculado.</strong> No hay estación
          de conteo de la DNV que lo cubra, así que no sabemos cuánto transita
          por acá. <strong>Eso no es cero</strong>: un cero mandaría el tramo al
          fondo de cualquier ranking afirmando que no pasa nadie, que es
          justamente lo que no sabemos. El tramo se prioriza por probabilidad y
          la lista lo dice.
        </p>
      ) : (
        <div className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 text-xs md:grid-cols-4">
          <Campo titulo="Probabilidad">
            {formatearProbabilidadAmenaza(amenaza.probabilidad)}
            <span className="block text-[10px] text-neutral-500">
              P(tramo no transitable)
            </span>
          </Campo>
          <Campo titulo="Exposición">
            {formatearExposicion(amenaza.exposicion)}
            <span className="block text-[10px] text-neutral-500">
              {formatearTmda(amenaza.tmda)}
              {amenaza.tmda_anio ? ` · TMDA ${amenaza.tmda_anio} (DNV)` : ""}
            </span>
          </Campo>
          <Campo titulo="Vulnerabilidad">
            {(amenaza.vulnerabilidad ?? base).toFixed(2)}
            <span className="block text-[10px] text-neutral-500">
              {motivos.length === 0
                ? `base ${base.toFixed(2)}: no sabemos nada malo de este tramo`
                : `base ${base.toFixed(2)} + ${motivos.length} motivo${
                    motivos.length === 1 ? "" : "s"
                  }`}
            </span>
          </Campo>
          <Campo titulo="Riesgo">
            <strong>{formatearRiesgo(amenaza.riesgo)}</strong>
            <span className="block text-[10px] text-neutral-500">
              índice de prioridad, no una probabilidad
            </span>
          </Campo>
        </div>
      )}

      {motivos.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {motivos.map((m, i) => (
            <li key={i} className="text-[11px] text-neutral-700">
              <span className="rounded bg-neutral-100 px-1 tabular-nums">
                +{formatearNumero(Number(m.incremento ?? 0), 2)}
              </span>{" "}
              <strong>{String(m.motivo ?? "")}</strong> —{" "}
              {String(m.glosa ?? "")}
            </li>
          ))}
        </ul>
      ) : null}

      <p className="mt-2 text-[10px] leading-relaxed text-neutral-500">
        La exposición es el percentil de TMDA dentro de la distribución de los
        tramos que <em>sí</em> tienen aforo publicado, que son casi todos de la
        red nacional troncal: un percentil 50 quiere decir «la mitad de los
        tramos nacionales medidos transita menos que este», no «la mitad de la
        red argentina». Ni la exposición ni la vulnerabilidad están calibradas
        contra impacto real.
      </p>
    </div>
  );
}

function BloqueFenomeno({
  clave,
  grupo,
  evidencia,
  estado,
}: {
  clave: string;
  grupo: GrupoSenal | null;
  evidencia: FilaEvidencia[];
  estado: string;
}) {
  const esCierre = clave === "cierre_confirmado";
  const aporte = grupo?.aporte ?? null;
  return (
    <div
      className={cn(
        "rounded-md border p-3",
        esCierre
          ? "border-red-300 bg-red-50"
          : esGrupoHidrico(clave)
            ? "border-sky-200 bg-sky-50"
            : grupo?.corroborada
              ? "border-emerald-200 bg-emerald-50"
              : "border-neutral-200 bg-neutral-50",
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm font-medium text-neutral-900">
          {etiquetaGrupo(clave)}
        </span>
        {grupo?.nivel ? (
          <span className="rounded border border-neutral-300 bg-white px-1 py-0.5 text-[10px] text-neutral-700">
            nivel {grupo.nivel}
          </span>
        ) : null}
        {/* El sello va PEGADO al fenómeno y antes del aporte: es una propiedad
            de la lectura, no del número. Al lado de la probabilidad competiría
            con ella. */}
        {grupo ? <CalibracionGrupo grupo={grupo} /> : null}
        {aporte !== null ? (
          <span className="inline-flex items-center gap-1.5">
            <span className="text-xs tabular-nums text-neutral-700">
              aporta {formatearAporte(aporte)}
            </span>
            <BarraProbabilidad valor={aporte} estado={estado} ancho={56} />
          </span>
        ) : null}
      </div>
      {grupo ? (
        <div className="mt-1.5">
          <Corroboracion grupo={grupo} />
        </div>
      ) : null}
      <p className="mt-1.5 text-[11px] leading-relaxed text-neutral-600">
        {glosaGrupo(clave)}
      </p>
      {grupo && grupo.senales.length > 0 ? (
        <p className="mt-1 text-[11px] text-neutral-500">
          Señales que lo sostienen:{" "}
          {grupo.senales.map((s) => etiquetaSenal(s)).join(" · ")}
        </p>
      ) : null}

      {grupo && grupo.moduladores.length > 0 ? (
        <p className="mt-1.5 rounded border border-neutral-200 bg-white px-2 py-1 text-[11px] leading-relaxed text-neutral-700">
          <strong>Moduladores:</strong>{" "}
          {grupo.moduladores.map(fraseModulador).join(" · ")}
          {grupo.aporte_sin_modular !== null ? (
            <span className="ml-1 tabular-nums text-neutral-500">
              ({formatearAporte(grupo.aporte_sin_modular)} →{" "}
              {formatearAporte(grupo.aporte)})
            </span>
          ) : null}
          {grupo.topeado_por_modulacion ? (
            <span className="ml-1 rounded border border-amber-300 bg-amber-50 px-1 py-0.5 text-[10px] text-amber-900">
              tope de modulación aplicado
            </span>
          ) : null}
        </p>
      ) : null}

      {grupo?.observacion_negativa ? (
        <p className="mt-1.5 rounded border border-sky-200 bg-sky-50 px-2 py-1 text-[11px] leading-relaxed text-sky-900">
          <strong>Observación que no confirma:</strong> estación{" "}
          {grupo.observacion_negativa.estacion} a{" "}
          {formatearNumero(grupo.observacion_negativa.distancia_km, 0)} km
          midió
          {grupo.observacion_negativa.magnitud !== null
            ? ` ${formatearNumero(grupo.observacion_negativa.magnitud, 1)}`
            : ""}{" "}
          (nivel {grupo.observacion_negativa.nivel}) hace{" "}
          {formatearNumero(grupo.observacion_negativa.horas_desde_medicion, 0)}{" "}
          h
        </p>
      ) : null}

      <div className="mt-2 space-y-2">
        {evidencia.length === 0 ? (
          <p className="text-[11px] text-neutral-500">
            Sin filas en `amenaza_evidencia` para este fenómeno.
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
 *
 * Y en los casos (a) y (b), DOS MOMENTOS que no se mezclan: «al calcular» es
 * la versión del evento que el motor usó (`event_revisiones` vía
 * `event_revision_id`, migración 054) y «hoy» es lo que le pasó al hecho
 * después. Hasta el 2026-08-19 la fila mostraba el evento de hoy sin decirlo,
 * que es exactamente la fuga de información futura que la 054 cierra.
 */
function FilaDeEvidencia({ e }: { e: FilaEvidencia }) {
  const detalle = (e.detalle ?? {}) as Record<string, unknown>;
  const rol = typeof detalle.rol === "string" ? detalle.rol : null;
  const idAnotado = e.event_id_declarado;
  const eventoVive = e.evento_id !== null;
  const enlaceRoto = idAnotado !== null && !eventoVive;

  // LO QUE EL MOTOR TUVO ENFRENTE. `events` se actualiza en su lugar, así que
  // el JOIN por `event_id` devuelve el evento de HOY: juzgar la inferencia con
  // eso es mirar información que en el momento de inferir no existía. La
  // versión usada viene de `event_revisiones` vía `event_revision_id`
  // (migración 054); si la fila es anterior a esa migración no hay versión y
  // se cae al evento vivo, dicho como tal.
  const hayRevision = e.revision_id !== null;
  const usado = {
    tipo: e.revision_tipo ?? e.evento_tipo,
    estado: e.revision_estado ?? e.evento_estado,
    ruta: e.revision_ruta ?? e.evento_ruta,
    km_desde: e.revision_km_desde ?? e.evento_km_desde,
    km_hasta: e.revision_km_hasta ?? e.evento_km_hasta,
    confianza: e.revision_confianza ?? e.evento_confianza,
  };
  const hayEvento = hayRevision || eventoVive;
  const idEvento = e.evento_id ?? idAnotado;
  // Qué se movió DESPUÉS de que el motor mirara. Sin revisión no hay con qué
  // comparar, y no comparar no es lo mismo que "no cambió".
  const cambios = hayRevision && eventoVive
    ? [
        e.evento_tipo !== e.revision_tipo
          ? `tipo → ${etiqueta(e.evento_tipo)}`
          : null,
        e.evento_estado !== e.revision_estado
          ? `estado → ${etiqueta(e.evento_estado)}`
          : null,
        e.evento_confianza !== null &&
        e.revision_confianza !== null &&
        Math.abs(e.evento_confianza - e.revision_confianza) >= 0.005
          ? `confianza → ${formatearConfianza(e.evento_confianza)}`
          : null,
      ].filter((c): c is string => c !== null)
    : [];

  return (
    <div className="rounded border border-neutral-200 bg-white p-2">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        {e.aporte !== null ? (
          <span className="text-[11px] tabular-nums text-neutral-600">
            {formatearAporte(e.aporte)}
          </span>
        ) : null}

        {/* El ROL es lo que decide si esta lectura corrobora o repite. */}
        <span
          className="rounded border border-neutral-200 bg-neutral-50 px-1 py-0.5 text-[10px] text-neutral-600"
          title="Desde dónde se mira el fenómeno. Dos roles distintos sobre el mismo fenómeno lo corroboran; dos lecturas del mismo rol son la misma mirada repetida."
        >
          {etiquetaSenal(e.senal)}
          {rol ? ` · ${etiquetaRol(rol)}` : ""}
        </span>

        {hayEvento ? (
          <>
            <span
              className="rounded border border-neutral-300 bg-white px-1 py-0.5 text-[10px] text-neutral-600"
              title={
                hayRevision
                  ? "La versión del evento que el motor tuvo enfrente al calcular esta amenaza (event_revisiones, migración 054). No es el evento de hoy."
                  : "Esta fila de evidencia es anterior a la migración 054: no quedó anotada qué versión del evento se usó, así que lo que se muestra es el evento de HOY."
              }
            >
              {hayRevision ? "al calcular" : "sin versión anotada · hoy"}
            </span>
            <span className="text-xs font-medium text-neutral-900">
              {etiqueta(usado.tipo)}
            </span>
            {usado.estado ? (
              <span
                className={cn(
                  "rounded border px-1 py-0.5 text-[10px]",
                  clasesEstadoEvento(usado.estado),
                )}
                title={
                  usado.estado === "dudoso"
                    ? "Dudoso: una fuente oficial lo contradice. Sigue alimentando el motor, con la confianza ya penalizada (−0,30): pesa poco, pero no desaparece."
                    : undefined
                }
              >
                {etiqueta(usado.estado)}
              </span>
            ) : null}
            <span className="text-[11px] text-neutral-500">
              evento #{idEvento} · {usado.ruta ?? "sin ruta"}{" "}
              {formatearKm(usado.km_desde, usado.km_hasta)}
            </span>
            {usado.confianza !== null ? (
              <span className="text-[11px] text-neutral-500">
                confianza {formatearConfianza(usado.confianza)}
              </span>
            ) : null}
            {e.revision_motivo === "backfill" ? (
              <span
                className="rounded border border-violet-300 bg-violet-50 px-1 py-0.5 text-[10px] text-violet-900"
                title="La revisión apuntada la reconstruyó la migración 053 con los valores de entonces: el enlace es correcto, el contenido NO es un estado observado."
              >
                versión reconstruida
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

      {/* HOY, aparte y rotulado. Que el hecho haya cambiado después no es un
          error de la inferencia: es lo que hay que ver para juzgarla. */}
      {hayRevision && !eventoVive ? (
        <p className="mt-1 text-[11px] text-amber-800">
          hoy: el evento #{idEvento} ya no existe (se reprocesó el documento);
          queda la versión que se usó.
        </p>
      ) : hayRevision && cambios.length > 0 ? (
        <p className="mt-1 text-[11px] text-neutral-600">
          <span className="text-neutral-400">hoy:</span> {cambios.join(" · ")}
          {e.evento_visto ? ` · visto ${formatearHace(e.evento_visto)}` : ""}
        </p>
      ) : eventoVive ? (
        <p className="mt-1 text-[11px] text-neutral-400">
          {hayRevision ? "hoy: sin cambios" : "estado de hoy"}
          {e.evento_visto ? ` · visto ${formatearHace(e.evento_visto)}` : ""}
        </p>
      ) : null}

      {eventoVive && e.evento_resumen ? (
        <p className="mt-1 text-[11px] leading-relaxed text-neutral-700">
          {e.evento_resumen}
          {/* `event_revisiones` no guarda el texto del resumen: la versión
              usada tiene tipo, estado, ruta y confianza, no la redacción. Se
              dice de qué momento es el texto en vez de dejarlo ambiguo. */}
          {hayRevision ? (
            <span className="text-neutral-400"> (resumen de hoy)</span>
          ) : null}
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
const CAMPOS_OCULTOS = new Set([
  "resumen",
  "aporte",
  "event_id",
  // Ya se muestran arriba: el fenómeno es el título del bloque y el rol va en
  // la etiqueta de la fila.
  "fenomeno",
  "rol",
  "senal",
]);

const ETIQUETAS_CAMPO: Record<string, string> = {
  ruta: "ruta del evento",
  tipo: "tipo",
  fuentes: "fuentes",
  metodo_match: "cómo se asoció al tramo",
  // `contradicha` dice que hubo desacuerdo; esto dice de qué lado quedó el
  // evento CUANDO SE CALCULÓ. `dudoso` = el lado no oficial de una
  // contradicción contra una autoridad vial: sigue alimentando el motor, con
  // la confianza ya penalizada. Se muestra congelado y no se lee del evento
  // vivo a propósito: la pregunta es con qué se calculó, no cómo está hoy.
  estado_evento: "estado del evento al calcular",
  puente_sin_confirmacion: "atenuado por la trampa del puente",
  escalado_por_tope_puente: "escalado por el tope del puente",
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
  observada: "observado",
  aporta: "aporta",
  viento_kmh: "viento (km/h)",
  precipitacion_mm: "precipitación (mm)",
  umbral_aplicado_kmh: "umbral aplicado (km/h)",
  escala_sostenido_kmh: "escala de viento sostenido (km/h)",
  variable: "variable medida",
  moduladores: "moduladores",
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
