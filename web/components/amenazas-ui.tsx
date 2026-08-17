import Link from "next/link";
import type { CoberturaExposicion, MetaAmenazas } from "@/lib/consultas";
import type {
  CoberturaAmenaza,
  ConteoAmenazas,
  GrupoSenal,
} from "@/lib/amenazas";
import {
  composicionDeGrupos,
  esGrupoHidrico,
  etiquetaGrupo,
  fichaCalibracion,
  fichaComposicion,
  formatearExposicion,
  formatearRiesgo,
  formatearTmda,
  fraseCorroboracion,
  fraseFuenteCiega,
  frasePlural,
  glosaGrupo,
  notaPeso,
} from "@/lib/amenazas";
import {
  ADVERTENCIA_HIDRICA,
  CLASES_CIERRE_CONFIRMADO,
  UMBRALES_AMENAZA,
  VENTANAS_AMENAZA,
  clasesEstadoAmenaza,
  colorEstadoAmenaza,
  esSenalHidrica,
  etiquetaEstadoAmenaza,
  etiquetaSenal,
  formatearAporte,
  formatearFechaHora,
  formatearNumero,
  formatearProbabilidadAmenaza,
  formatearVentana,
  glosaEstadoAmenaza,
  glosaSenal,
} from "@/lib/formato";
import { cn } from "@/lib/utils";

// ---------------------------------------------------------------------------
// Aviso permanente: qué es esta pantalla y qué NO es
// ---------------------------------------------------------------------------

/**
 * El cartel que separa esta pantalla del feed de eventos. No es decoración ni
 * un descargo legal: es la única defensa contra el malentendido que arruinaría
 * la métrica de anticipación del proyecto. Un evento es un hecho que alguien
 * reportó; una amenaza es una conclusión nuestra. Si el lector confunde una con
 * otra, todo lo demás da igual.
 *
 * Va arriba de todo y sin poder cerrarse, y repite los tres límites reales:
 * los umbrales no están calibrados, no hay verdad de campo, y la historia se
 * mide en horas.
 */
export function AvisoAmenazas({ meta }: { meta: MetaAmenazas }) {
  return (
    <div className="rounded-md border border-violet-300 bg-violet-50 p-3">
      <p className="text-xs font-semibold text-violet-950">
        Esto no son hechos reportados: son inferencias nuestras
      </p>
      <p className="mt-1 text-[11px] leading-relaxed text-violet-950">
        Cada fila de esta pantalla es una <strong>conclusión del modelo</strong>{" "}
        sobre un tramo de 10 km, derivada de eventos, alertas meteorológicas e
        hidrología. <strong>Ninguna autoridad afirmó nada de esto</strong>. Los
        hechos reportados —&laquo;RN9 cortada, Vialidad Nacional, hace 4
        minutos&raquo;— viven en el{" "}
        <Link href="/" className="underline">
          feed de eventos
        </Link>{" "}
        y no se mezclan acá. La única excepción está marcada como tal: los{" "}
        <strong>cierres confirmados por una autoridad vial</strong>, que son
        hechos y se muestran aparte, sin probabilidad.
      </p>
      <p className="mt-1.5 text-[11px] leading-relaxed text-violet-900">
        <strong>Los umbrales no están calibrados.</strong> Los pesos del motor se
        eligieron por criterio operativo y nunca se ajustaron contra datos: no
        hay verdad de campo (nadie salió a verificar si el tramo estaba
        realmente cortado) y la historia acumulada es de{" "}
        {formatearNumero(meta.dias_historia, 2)} días en{" "}
        {formatearNumero(meta.corridas)}{" "}
        {meta.corridas === 1 ? "corrida" : "corridas"}. Por eso las
        probabilidades se muestran redondeadas a múltiplos de 5 puntos: escribir
        &laquo;68,4 %&raquo; fingiría una precisión que el número no tiene.
      </p>
    </div>
  );
}

/** Advertencia específica de las señales hidrológicas. Se muestra solo si aplican. */
export function AvisoHidrico() {
  return (
    <div className="rounded-md border border-sky-300 bg-sky-50 p-2.5">
      <p className="text-[11px] font-medium text-sky-950">
        Sobre la señal de caudal
      </p>
      <p className="mt-0.5 text-[11px] leading-relaxed text-sky-900">
        {ADVERTENCIA_HIDRICA}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Selector de ventana
// ---------------------------------------------------------------------------

/**
 * La misma evidencia leída a distintos plazos. La ventana de 7 días no está
 * escondida a propósito: es la única donde hoy entra la señal hidrológica,
 * porque la onda de una crecida tarda días en llegar y con 24 h de horizonte
 * ninguna estación califica.
 */
export function SelectorVentana({ ventana }: { ventana: number }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="text-xs text-neutral-500">Ventana:</span>
      {VENTANAS_AMENAZA.map((v) => (
        <Link
          key={v}
          href={`/amenazas?ventana=${v}`}
          className={cn(
            "rounded border px-2 py-0.5 text-xs transition-colors",
            v === ventana
              ? "border-neutral-900 bg-neutral-900 text-white"
              : "border-neutral-300 bg-white text-neutral-700 hover:bg-neutral-100",
          )}
        >
          {formatearVentana(v)}
        </Link>
      ))}
      <span className="ml-1 text-[11px] text-neutral-500">
        · a 7 días es donde entra la hidrología (la crecida tarda días en llegar)
      </span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Piezas chicas reutilizadas por la lista y por el detalle
// ---------------------------------------------------------------------------

export function BadgeEstadoAmenaza({
  estado,
  forzada = false,
}: {
  estado: string;
  forzada?: boolean;
}) {
  if (forzada) {
    return (
      <span
        className={cn(
          "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold tracking-wide uppercase",
          CLASES_CIERRE_CONFIRMADO,
        )}
        title={glosaEstadoAmenaza(estado, true)}
      >
        Cierre confirmado
      </span>
    );
  }
  return (
    <span
      className={cn(
        "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium",
        clasesEstadoAmenaza(estado),
      )}
      title={glosaEstadoAmenaza(estado)}
    >
      {etiquetaEstadoAmenaza(estado)}
    </span>
  );
}

/**
 * La probabilidad, siempre con su naturaleza al lado.
 *
 * Si la amenaza está forzada por un cierre confirmado NO se muestra número: el
 * 1,00 de la base no es una estimación sino un atajo del motor, y mostrarlo
 * como &laquo;100 %&raquo; lo disfrazaría de cálculo. Se dice lo que es.
 */
export function Probabilidad({
  valor,
  forzada,
  estado,
}: {
  valor: number;
  forzada: boolean;
  estado: string;
}) {
  if (forzada) {
    return (
      <span className="text-xs font-medium text-red-700">
        cerrada por autoridad
      </span>
    );
  }
  return (
    <span
      className="inline-flex items-center gap-1.5 tabular-nums"
      title={`Probabilidad estimada de que el tramo no sea transitable en la ventana. Umbrales: Atención ≥ ${UMBRALES_AMENAZA.watch} · Alerta ≥ ${UMBRALES_AMENAZA.warning} · Crítico ≥ ${UMBRALES_AMENAZA.critical}. Sin calibrar.`}
    >
      <span className="w-16 text-right text-xs text-neutral-800">
        {formatearProbabilidadAmenaza(valor)}
      </span>
      <BarraProbabilidad valor={valor} estado={estado} />
    </span>
  );
}

// ---------------------------------------------------------------------------
// RIESGO — columna propia, nunca la misma que la probabilidad
// ---------------------------------------------------------------------------

/**
 * `Riesgo = Amenaza × Exposición × Vulnerabilidad` (doctrina OMM, WMO-No. 1150).
 *
 * Va en su PROPIA columna, al lado de la probabilidad y nunca en lugar de ella,
 * y no se formatea como porcentaje: un riesgo de 0,927 no significa «92,7 % de
 * chances» de nada. Es un índice de prioridad.
 *
 * Cuando no hay dato de tránsito el componente NO dibuja un cero: dice que no
 * se sabe. Es la diferencia entre «por acá no pasa nadie» y «no sabemos cuánto
 * pasa por acá», y confundirlas mandaría al fondo de la lista a los 16.946
 * tramos sin aforo publicado —toda la red provincial—.
 */
export function Riesgo({
  valor,
  exposicion,
  vulnerabilidad,
  tmda,
}: {
  valor: number | null;
  exposicion: number | null;
  vulnerabilidad?: number | null;
  tmda?: number | null;
}) {
  if (valor === null || exposicion === null) {
    return (
      <span
        className="text-[11px] text-neutral-400"
        title="No hay estación de conteo de la DNV que cubra este tramo, así que no sabemos cuánto transita por acá. NO es «no pasa nadie»: es «no lo medimos». Por eso el tramo no se ordena por riesgo sino por probabilidad."
      >
        sin dato de tránsito
      </span>
    );
  }
  const partes = [
    `Riesgo = probabilidad × exposición × vulnerabilidad`,
    `exposición ${formatearExposicion(exposicion)}${
      tmda != null ? ` (${formatearTmda(tmda)})` : ""
    }`,
    vulnerabilidad != null ? `vulnerabilidad ${vulnerabilidad.toFixed(2)}` : null,
    "Índice de PRIORIDAD, no una probabilidad. El estado sale de la probabilidad, no de acá.",
  ].filter(Boolean);
  return (
    <span
      className="inline-flex items-center gap-1.5 tabular-nums"
      title={partes.join(" · ")}
    >
      <span className="w-12 text-right text-xs font-medium text-neutral-900">
        {formatearRiesgo(valor)}
      </span>
      <BarraExposicion valor={exposicion} />
    </span>
  );
}

/**
 * El percentil de tránsito como barra chiquita, sin umbrales dibujados: la
 * exposición no tiene umbrales operativos: no hay un «percentil de alerta».
 */
export function BarraExposicion({
  valor,
  ancho = 40,
}: {
  valor: number;
  ancho?: number;
}) {
  const v = Math.max(0, Math.min(1, valor));
  const alto = 10;
  return (
    <svg
      width={ancho}
      height={alto}
      viewBox={`0 0 ${ancho} ${alto}`}
      className="shrink-0"
      role="img"
      aria-label={`Exposición: ${formatearExposicion(v)}`}
    >
      <rect x={0} y={3} width={ancho} height={4} rx={2} fill="#e5e5e5" />
      <rect
        x={0}
        y={3}
        width={Math.max(v * ancho, 1)}
        height={4}
        rx={2}
        fill="#525252"
      />
    </svg>
  );
}

/**
 * El cartel que explica por qué hay dos criterios de orden en la misma página.
 * Va arriba de las listas y dice la cobertura real, porque un ranking por
 * riesgo que sólo cubre el 16,7 % de la red no es un ranking de la red.
 */
export function AvisoRiesgo({
  priorizados,
  sinExposicion,
  cobertura,
}: {
  priorizados: number;
  sinExposicion: number;
  cobertura: CoberturaExposicion;
}) {
  const total = priorizados + sinExposicion;
  const pct =
    cobertura.tramos > 0
      ? (100 * cobertura.con_tmda) / cobertura.tramos
      : 0;
  return (
    <div className="rounded-md border border-neutral-300 bg-neutral-50 p-3 text-[11px] leading-relaxed text-neutral-700">
      <p className="text-xs font-medium text-neutral-900">
        Dos preguntas distintas: qué tan probable es, y cuánto importa
      </p>
      <p className="mt-1">
        El <strong>estado</strong> (Informativo/Atención/Alerta/Crítico) sale{" "}
        <strong>sólo de la probabilidad</strong>, que es lo único que algún día
        se va a poder verificar contra la realidad. El <strong>orden</strong>{" "}
        sale del <strong>riesgo</strong> ={" "}
        <em>probabilidad × exposición × vulnerabilidad</em> (doctrina OMM,
        WMO-No. 1150): un corte confirmado sobre un tramo por el que pasan 7.800
        camiones por día y uno sobre un tramo por el que pasan 50 tienen la
        misma probabilidad y no son el mismo problema.
      </p>
      <p className="mt-1">
        La exposición es el <strong>percentil de TMDA</strong> (tránsito medio
        diario anual{cobertura.anio ? ` ${cobertura.anio}` : ""}) de la DNV. Hoy
        cubre{" "}
        <strong>
          {formatearNumero(cobertura.con_tmda)} de los{" "}
          {formatearNumero(cobertura.tramos)} tramos
        </strong>{" "}
        de la red ({formatearNumero(pct, 1)} %). El techo estructural son los{" "}
        {formatearNumero(cobertura.km_oficial)} tramos con progresiva oficial:
        el aforo se mapea por kilómetro y la red provincial no tiene progresiva
        contra la cual mapearlo.
      </p>
      <p className="mt-1">
        {total === 0 ? (
          <>
            En esta ventana no hay ningún grupo por encima de Informativo que
            ordenar.
          </>
        ) : sinExposicion === 0 ? (
          <>
            Los <strong>{priorizados}</strong>{" "}
            {priorizados === 1 ? "grupo" : "grupos"} de esta ventana tienen dato
            de tránsito y van ordenados por riesgo.
          </>
        ) : (
          <>
            <strong>
              {sinExposicion} de {total}
            </strong>{" "}
            {sinExposicion === 1 ? "grupo va" : "grupos van"} en una lista
            aparte, ordenada por probabilidad:{" "}
            <strong>
              sin dato de tránsito no hay prioridad que calcular, y eso no es
              prioridad cero
            </strong>
            .
          </>
        )}
      </p>
    </div>
  );
}

/**
 * Barra con los tres umbrales dibujados encima (SVG a mano, sin librería).
 * Sin las marcas, el largo de la barra no dice nada: con ellas se ve de un
 * vistazo cuánto le falta a un tramo para pasar de Informativo a Atención.
 */
export function BarraProbabilidad({
  valor,
  estado,
  ancho = 72,
}: {
  valor: number;
  estado: string;
  ancho?: number;
}) {
  const v = Math.max(0, Math.min(1, valor));
  const alto = 10;
  return (
    <svg
      width={ancho}
      height={alto}
      viewBox={`0 0 ${ancho} ${alto}`}
      className="shrink-0"
      role="img"
      aria-label={`Probabilidad ${formatearProbabilidadAmenaza(v)}`}
    >
      <rect x={0} y={3} width={ancho} height={4} rx={2} fill="#e5e5e5" />
      <rect
        x={0}
        y={3}
        width={Math.max(v * ancho, v > 0 ? 1 : 0)}
        height={4}
        rx={2}
        fill={colorEstadoAmenaza(estado)}
      />
      {Object.values(UMBRALES_AMENAZA).map((u) => (
        <line
          key={u}
          x1={u * ancho}
          x2={u * ancho}
          y1={0}
          y2={alto}
          stroke="#a3a3a3"
          strokeWidth={0.75}
        />
      ))}
    </svg>
  );
}

/**
 * Las señales que aportaron, como etiquetas. La hidrológica va marcada.
 *
 * Se sigue usando para las filas de `amenaza_evidencia`, que siguen guardando
 * el nombre de la SEÑAL. Para lo que la amenaza afirma —el fenómeno— está
 * `EtiquetasFenomenos`.
 */
export function EtiquetasSenales({
  senales,
  max = 4,
}: {
  senales: string[];
  max?: number;
}) {
  const visibles = senales.slice(0, max);
  const resto = senales.length - visibles.length;
  return (
    <span className="flex flex-wrap items-center gap-1">
      {visibles.map((s) => (
        <span
          key={s}
          title={glosaSenal(s)}
          className={cn(
            "rounded border px-1 py-0.5 text-[10px]",
            s === "cierre_confirmado"
              ? "border-red-300 bg-red-50 text-red-800"
              : esSenalHidrica(s)
                ? "border-sky-300 bg-sky-50 text-sky-800"
                : "border-neutral-200 bg-neutral-50 text-neutral-600",
          )}
        >
          {etiquetaSenal(s)}
        </span>
      ))}
      {resto > 0 ? (
        <span className="text-[10px] text-neutral-500">+{resto}</span>
      ) : null}
    </span>
  );
}

/**
 * Los FENÓMENOS que sostienen la amenaza, no las señales sueltas.
 *
 * Es la diferencia entre decir «Nieve pronosticada · Alerta del SMN» —que suena
 * a dos evidencias y es una sola nevada informada dos veces— y decir «Nieve».
 * Las señales que la componen se ven en el detalle.
 */
export function EtiquetasFenomenos({
  claves,
  max = 4,
}: {
  claves: string[];
  max?: number;
}) {
  const visibles = claves.slice(0, max);
  const resto = claves.length - visibles.length;
  return (
    <span className="flex flex-wrap items-center gap-1">
      {visibles.map((c) => (
        <span
          key={c}
          title={glosaGrupo(c)}
          className={cn(
            "rounded border px-1 py-0.5 text-[10px]",
            c === "cierre_confirmado"
              ? "border-red-300 bg-red-50 text-red-800"
              : esGrupoHidrico(c)
                ? "border-sky-300 bg-sky-50 text-sky-800"
                : "border-neutral-200 bg-neutral-50 text-neutral-600",
          )}
        >
          {etiquetaGrupo(c)}
        </span>
      ))}
      {resto > 0 ? (
        <span className="text-[10px] text-neutral-500">+{resto}</span>
      ) : null}
    </span>
  );
}

/**
 * La corroboración de un fenómeno, dicha en una frase.
 *
 * «Corroborada por pronóstico y observación» es la diferencia entre una alerta
 * que un transportista cree y una que ignora. Y su reverso —«el fenómeno ya
 * debería estar ocurriendo y nadie lo confirma»— también hay que decirlo: es la
 * razón por la que el motor le bajó el peso, y esconderla dejaría un número sin
 * explicación.
 */
export function Corroboracion({ grupo }: { grupo: GrupoSenal }) {
  const factor = grupo.factor_corroboracion;
  const detalle =
    factor !== null && factor !== 1 && grupo.base !== null
      ? `${formatearAporte(grupo.base)} × ${formatearNumero(factor, 2)} = ${formatearAporte(grupo.aporte ?? 0)}`
      : null;

  return (
    <span className="flex flex-wrap items-center gap-1.5">
      <span
        className={cn(
          "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium",
          grupo.corroborada
            ? "border-emerald-300 bg-emerald-50 text-emerald-900"
            : grupo.motivo === "pronostico_en_curso_sin_respaldo"
              ? "border-amber-300 bg-amber-50 text-amber-900"
              : "border-neutral-200 bg-neutral-50 text-neutral-600",
        )}
      >
        {fraseCorroboracion(grupo)}
      </span>
      {detalle ? (
        <span className="text-[10px] tabular-nums text-neutral-500">{detalle}</span>
      ) : null}
      {frasePlural(grupo) ? (
        <span className="text-[10px] text-neutral-500">{frasePlural(grupo)}</span>
      ) : null}
    </span>
  );
}

// ---------------------------------------------------------------------------
// PROCEDENCIA EN PANTALLA
// ---------------------------------------------------------------------------
//
// La regla de diseño acá es una sola y manda sobre todo lo demás: **el estado
// de calibración importa, pero no puede tapar el número**. Quien mira una
// alerta pregunta primero cuánto y dónde; de qué está hecha es la segunda
// pregunta, y tiene que estar exactamente ahí cuando se la hace, no antes.
//
// Por eso: sello chico y de una línea al lado del FENÓMENO (nunca al lado de la
// probabilidad), la explicación en el `title`, y el segundo eje —que el peso
// siempre es nuestro y sin calibrar— una sola vez al pie en vez de repetido en
// cada chip.

/** Sello de calibración de un fenómeno. Chico, una línea, sin ícono. */
export function SelloCalibracion({
  clase,
  className,
}: {
  clase: string;
  className?: string;
}) {
  const ficha = fichaCalibracion(clase);
  return (
    <span
      title={ficha.glosa}
      className={cn(
        "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium",
        ficha.clases,
        className,
      )}
    >
      {ficha.sello}
    </span>
  );
}

/**
 * Los sellos de un grupo. Muestra el del aporte DOMINANTE —el que sostiene el
 * número— y, sólo si hay más de una clase, las otras atenuadas.
 *
 * Que un fenómeno tenga clases distintas no es raro ni un borde: `crecida` mide
 * contra el nivel de alerta oficial del INA y también con una rampa nuestra
 * sobre el caudal de GloFAS. El número final puede venir de cualquiera de los
 * dos, así que decir sólo el dominante escondería la mitad.
 */
export function CalibracionGrupo({ grupo }: { grupo: GrupoSenal }) {
  const { dominante, clases } = grupo.procedencia;
  const otras = clases.filter((c) => c !== dominante);
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <SelloCalibracion clase={dominante} />
      {otras.map((c) => (
        <SelloCalibracion key={c} clase={c} className="opacity-60" />
      ))}
    </span>
  );
}

/**
 * De qué está hecha la amenaza entera. Una línea, debajo del número, nunca
 * encima: es contexto del número, no una advertencia que compita con él.
 */
export function ComposicionAmenaza({
  desglose,
}: {
  desglose: Record<string, GrupoSenal>;
}) {
  const { composicion, clases } = composicionDeGrupos(desglose);
  const ficha = fichaComposicion(composicion);
  const alarma =
    composicion === "con_senal_sin_declarar" || composicion === "solo_juicio_propio";
  return (
    <div
      className={cn(
        "rounded-md border p-2.5 text-[11px] leading-relaxed",
        alarma
          ? "border-amber-200 bg-amber-50/60 text-amber-900"
          : "border-neutral-200 bg-neutral-50 text-neutral-700",
      )}
    >
      <p className="font-medium">De qué está hecho este número: {ficha.titulo.toLowerCase()}</p>
      <p className="mt-1">{ficha.glosa}</p>
      <p className="mt-1.5 flex flex-wrap items-center gap-1">
        {clases.map((c) => (
          <SelloCalibracion key={c} clase={c} />
        ))}
      </p>
      <p className="mt-1.5 text-neutral-600">{notaPeso()}</p>
    </div>
  );
}

/**
 * CON QUÉ OJOS SE MIRÓ (migración 072).
 *
 * Misma voz que la observación negativa y el modulador no aplicado: dice lo que
 * NO se pudo ver, sin competir con el número. La distinción que sostiene el
 * bloque entero está en el texto y no es decorativa: el motor **no cambió nada**
 * por esto. El estado y la probabilidad de arriba son los mismos que si todas
 * las fuentes estuvieran al día; lo único que cambia es que ahora se sabe que
 * una de ellas no estaba publicando cuando se hizo la cuenta.
 *
 * Cuando la cobertura está sana también se dice, en una línea gris: "las 5
 * fuentes al día". Sin esa línea, la ausencia del bloque sería ambigua —¿estaba
 * todo bien, o esta amenaza es anterior a la 072 y nadie lo evaluó?—, y esa
 * ambigüedad es justo la que la migración vino a cerrar.
 */
export function CoberturaAmenazaBloque({
  cobertura,
}: {
  cobertura: CoberturaAmenaza | null;
}) {
  if (cobertura === null) {
    return (
      <p className="text-[11px] leading-relaxed text-neutral-500">
        Cobertura de las fuentes: <strong>no evaluada</strong>. Esta amenaza se
        calculó antes de que el motor mirara el atraso de sus fuentes, así que no
        se puede afirmar que estuvieran al día — y eso no es lo mismo que decir
        que lo estaban.
      </p>
    );
  }
  if (!cobertura.degradada) {
    return (
      <p className="text-[11px] leading-relaxed text-neutral-500">
        Cobertura de las fuentes:{" "}
        <strong>
          {cobertura.fuentes_evaluadas.length}{" "}
          {cobertura.fuentes_evaluadas.length === 1 ? "fuente" : "fuentes"} al día
        </strong>
        . Ninguna de las que sostienen estas señales superaba los{" "}
        {formatearNumero(cobertura.tope_ciclos, 0)} ciclos de atraso cuando se
        hizo la cuenta.
      </p>
    );
  }
  return (
    <div className="rounded-md border border-slate-300 bg-slate-50 p-2.5 text-[11px] leading-relaxed text-slate-800">
      <p className="font-medium">
        Se calculó a ciegas: {cobertura.fuentes.length} de{" "}
        {cobertura.fuentes_evaluadas.length}{" "}
        {cobertura.fuentes_evaluadas.length === 1 ? "fuente" : "fuentes"} sin
        publicar
      </p>
      <ul className="mt-1.5 space-y-1">
        {cobertura.fuentes.map((f) => (
          <li key={f.clave}>
            <span className="font-medium">{f.clave}</span>: {fraseFuenteCiega(f)}
            {f.fenomenos.length > 0 ? (
              <span className="text-slate-600">
                {" "}
                — alimenta {f.fenomenos.map(etiquetaGrupo).join(", ")}
              </span>
            ) : null}
            {f.senales.length > 0 ? (
              <span className="text-slate-500">
                {" "}
                ({f.senales.map(etiquetaSenal).join(", ")})
              </span>
            ) : null}
          </li>
        ))}
      </ul>
      <p className="mt-1.5 text-slate-600">
        <strong>El estado no cambió por esto.</strong> El motor declara el hueco,
        no lo castiga: la probabilidad de arriba es la misma que sería con todas
        las fuentes al día. Lo que no se puede saber es qué habrían dicho estas
        fuentes si hubieran corrido — y su silencio se lee igual que “no pasa
        nada”. Umbral: más de {formatearNumero(cobertura.tope_ciclos, 0)} ciclos
        de su propia frecuencia.
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Resumen de la ventana
// ---------------------------------------------------------------------------

/**
 * Los contadores de arriba. El primero NO es un estado del modelo: son los
 * cierres confirmados, que se cuentan aparte de los CRITICAL calculados aunque
 * la base los guarde con el mismo enum. Hoy los 135 críticos son todos cierres
 * confirmados y ninguno salió del cálculo: mezclarlos diría que el modelo
 * detectó 135 cosas cuando en realidad copió 135 partes oficiales.
 */
export function ContadoresAmenazas({
  conteo,
  ventana,
}: {
  conteo: ConteoAmenazas;
  ventana: number;
}) {
  const celdas = [
    {
      titulo: "Cierres confirmados",
      valor: conteo.forzadas,
      detalle: "hecho reportado por una autoridad vial",
      clases: "border-red-300 bg-red-50 text-red-900",
    },
    {
      titulo: "Crítico (calculado)",
      valor: conteo.critical_calculadas,
      detalle: `probabilidad ≥ ${UMBRALES_AMENAZA.critical}`,
      clases: "border-fuchsia-300 bg-fuchsia-50 text-fuchsia-900",
    },
    {
      titulo: "Alerta",
      valor: conteo.warning,
      detalle: `probabilidad ≥ ${UMBRALES_AMENAZA.warning}`,
      clases: "border-purple-300 bg-purple-50 text-purple-900",
    },
    {
      titulo: "Atención",
      valor: conteo.watch,
      detalle: `probabilidad ≥ ${UMBRALES_AMENAZA.watch}`,
      clases: "border-amber-300 bg-amber-50 text-amber-900",
    },
    {
      titulo: "Informativo",
      valor: conteo.info,
      detalle: "hay algo cerca, sin impacto previsto",
      clases: "border-neutral-200 bg-white text-neutral-500",
    },
  ];

  return (
    <div className="grid gap-2 sm:grid-cols-3 lg:grid-cols-5">
      {celdas.map((c) => (
        <div key={c.titulo} className={cn("rounded-md border p-2.5", c.clases)}>
          <p className="text-[11px] font-medium">{c.titulo}</p>
          <p className="text-xl font-semibold tabular-nums">
            {formatearNumero(c.valor)}
          </p>
          <p className="text-[10px] leading-tight opacity-80">{c.detalle}</p>
        </div>
      ))}
      <p className="sr-only">
        Tramos evaluados en la ventana de {formatearVentana(ventana)}:{" "}
        {conteo.total}
      </p>
    </div>
  );
}

/** Nota metodológica al pie: de dónde salen los umbrales y con qué reglas. */
export function NotaMetodologica({
  meta,
  ventana,
  conteo,
}: {
  meta: MetaAmenazas;
  ventana: number;
  conteo: ConteoAmenazas;
}) {
  return (
    <div className="rounded-md border border-neutral-200 bg-white p-3 text-[11px] leading-relaxed text-neutral-600">
      <p className="font-medium text-neutral-800">Cómo se calcula</p>
      <p className="mt-1">
        Cada señal aporta una probabilidad, pero <strong>no todas son
        independientes</strong>. Las que hablan del <strong>mismo fenómeno</strong>{" "}
        —el alerta de nieve del SMN y nuestra clasificación del pronóstico contra
        los umbrales del propio SMN son la misma nevada mirada dos veces— se
        combinan tomando <strong>la más alta</strong>, no sumándolas, y después
        se ajustan según cuántas <em>miradas independientes</em> las confirman:
        un pronóstico que una observación corrobora pesa más; un pronóstico que
        ya debería estar ocurriendo y que nadie confirma pesa menos. Recién{" "}
        <strong>entre fenómenos distintos</strong> se combina con <em>noisy-OR</em>{" "}
        (nada de sumar), con techo 0,99: la certeza queda reservada al cierre
        confirmado por autoridad. El estado sale de los umbrales{" "}
        <strong>Atención ≥ {UMBRALES_AMENAZA.watch}</strong> ·{" "}
        <strong>Alerta ≥ {UMBRALES_AMENAZA.warning}</strong> ·{" "}
        <strong>Crítico ≥ {UMBRALES_AMENAZA.critical}</strong>, definidos en{" "}
        <code className="rounded bg-neutral-100 px-1">
          ingest/config/reglas_probabilidad.yaml
        </code>
        .
      </p>
      <p className="mt-1">
        <strong>De qué está hecho cada número.</strong> No todas las señales
        valen lo mismo como afirmación, y eso viaja con el dato: cada fenómeno
        lleva un sello que dice si el corte que decidió su nivel lo publicó un
        organismo y con qué base. Un naranja del NEA sale de un{" "}
        <em>percentil climatológico</em> («llovió más que casi nunca») y uno de
        Chubut de un umbral <em>calibrado contra impacto real</em> («hubo
        consecuencias»): el SMN sólo calibró contra impacto en la Patagonia. Se
        ve en cada amenaza, al lado del fenómeno. {notaPeso()}
      </p>
      <p className="mt-1">
        Ventana de {formatearVentana(ventana)} · reglas versión{" "}
        {meta.version_reglas ?? "—"} · último cálculo{" "}
        {formatearFechaHora(meta.ultima)} ·{" "}
        {formatearNumero(conteo.total)} tramos con al menos una señal sobre los
        20.345 de la red. Un tramo sin ninguna evidencia no genera fila: la
        ausencia acá significa &laquo;no sabemos nada de ese tramo&raquo;, no
        &laquo;está despejado&raquo;.
      </p>
    </div>
  );
}
