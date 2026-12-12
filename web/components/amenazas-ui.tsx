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

export function AvisoAmenazas({ meta }: { meta: MetaAmenazas }) {
  return (
    <p className="op-referencia">
      Las estimaciones combinan las señales disponibles con <strong>umbrales sin calibrar</strong>.
      {" "}Los cierres informados por autoridades se muestran aparte.{" "}
      {meta.corridas === 1 ? "Una evaluación registrada. " : meta.corridas > 1 &&
        <>Historial · {formatearNumero(meta.corridas,0)} evaluaciones en {formatearNumero(meta.dias_historia, 2)} días. </>}
      <Link href="/feed" className="op-link" prefetch={false}>Consultar partes</Link>
    </p>
  );
}

/** Advertencia específica de las señales hidrológicas. Se muestra solo si aplican. */
export function AvisoHidrico() {
  return (
    <div
      className="card-app space-y-1 border-l-4 p-4"
      style={{ borderColor: `var(--cat-hidrologia)` }}
    >
      <p className="text-xs font-semibold text-foreground">
        Sobre la señal de caudal
      </p>
      <p className="text-[11px] leading-relaxed text-muted-foreground">
        {ADVERTENCIA_HIDRICA}
      </p>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Selector de ventana
// ---------------------------------------------------------------------------

export function SelectorVentana({ ventana, alertas, consulta }: {
  ventana: number; alertas?: "historico" | "pendientes"; consulta?: string;
}) {
  return (
    <nav className="op-pestanas" aria-label="Horizonte del motor">
      {VENTANAS_AMENAZA.map((v) => (
        <Link key={v} prefetch={false} aria-current={v === ventana ? "page" : undefined}
          href={`/amenazas?ventana=${v}${alertas ? `&alertas=${alertas}` : ""}${consulta ? `&${consulta}#informativas` : ""}`}>
          {formatearVentana(v)}
        </Link>
      ))}
    </nav>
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
    <div className="op-cobertura">
      <strong>Orden de prioridad.</strong> El riesgo combina la probabilidad, la exposición
      al tránsito y la vulnerabilidad. Se usa el percentil del tránsito medio diario anual
      de la DNV{cobertura.anio ? ` (${cobertura.anio})` : ""}. Hay datos para{" "}
      {formatearNumero(cobertura.con_tmda, 0)} de {formatearNumero(cobertura.tramos, 0)} tramos
      {cobertura.tramos > 0 && ` (${formatearNumero(pct, 1)} %)`}.
      {sinExposicion > 0 && <> <strong>{sinExposicion} de {total} grupos</strong>{" "}
        se muestran aparte por falta de aforo. Su prioridad queda sin calcular.</>}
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
          ? "border-(--salud-atencion) bg-(--salud-atencion-suave) text-foreground"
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
  if (!cobertura?.fuentes_evaluadas.length) {
    return <p className="op-referencia">No hay una evaluación de cobertura de fuentes guardada para este cálculo.</p>;
  }
  return <div className={cobertura.degradada ? "vt-aviso" : "op-referencia"}>
    <strong>{cobertura.degradada ? "Cobertura parcial" : "Sin faltantes detectados en el alcance evaluado"}</strong>
    {" · "}Fuentes evaluadas · {cobertura.fuentes_evaluadas.join(", ")}.
    {cobertura.fuentes.length > 0 && (
      <ul className="mt-1.5 space-y-1">
        {cobertura.fuentes.map((f) => (
          <li key={f.clave}>
            <strong>{f.clave}</strong> · {fraseFuenteCiega(f)}
            {f.fenomenos.length > 0 && ` · ${f.fenomenos.map(etiquetaGrupo).join(", ")}`}
            {f.senales.length > 0 && ` (${f.senales.map(etiquetaSenal).join(", ")})`}
          </li>
        ))}
      </ul>
    )}
    {cobertura.tope_ciclos != null && <> Límite de atraso · {formatearNumero(cobertura.tope_ciclos,0)} ciclos por fuente.</>}
    {" "}<Link prefetch={false} href="/fuentes" className="op-link">Comprobar fuentes</Link>
  </div>;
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
      detalle: "estimación por debajo de Atención",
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
    <div className="op-cobertura">
      <strong>Cómo se calcula.</strong> Para cada fenómeno se toma la señal de mayor peso
      y se ajusta por la evidencia independiente disponible. Entre fenómenos se combinan las
      probabilidades con <em>noisy-OR</em>. {notaPeso()}
      <p className="mt-1">
        Atención desde {formatearProbabilidadAmenaza(UMBRALES_AMENAZA.watch)} ·{" "}
        Alerta desde {formatearProbabilidadAmenaza(UMBRALES_AMENAZA.warning)} ·{" "}
        Crítico desde {formatearProbabilidadAmenaza(UMBRALES_AMENAZA.critical)}.
      </p>
      <p className="mt-1">
        Ventana de {formatearVentana(ventana)} · reglas {meta.version_reglas ?? "—"} ·
        último cálculo {formatearFechaHora(meta.ultima)} ·{" "}
        {formatearNumero(conteo.total, 0)} tramos con señal vigente
        {meta.evaluados != null && <> · {formatearNumero(meta.evaluados, 0)} evaluados en la última corrida</>}.
        La falta de señales no acredita que una ruta esté despejada.
      </p>
    </div>
  );
}
