import Link from "next/link";
import type { MetaAmenazas } from "@/lib/consultas";
import type { ConteoAmenazas, GrupoSenal } from "@/lib/amenazas";
import {
  esGrupoHidrico,
  etiquetaGrupo,
  fraseCorroboracion,
  frasePlural,
  glosaGrupo,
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
