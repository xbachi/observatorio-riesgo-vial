"use client";

import { BotonMultiEstado } from "@/components/ui/boton-multiestado";

/**
 * Un set CERRADO de respuestas posibles, como fila de botones.
 *
 * POR QUÉ EXISTE
 * ==============
 * El sistema tiene dos bandejas donde una persona le contesta algo al
 * observatorio —`/amenazas` (respondé la alerta) y `/revision` (dictá el
 * veredicto del evento)— y las dos escriben verdad de campo, que es el insumo
 * más escaso del proyecto: `impactos` tiene 268 mil filas y sólo un puñado las
 * firmó un humano.
 *
 * Las dos tarjetas MUESTRAN cosas distintas (una, las señales de la amenaza;
 * la otra, las observaciones del evento) pero PREGUNTAN igual: elegí una opción
 * de una lista cerrada, cada una con su color y su ayuda, con la ya elegida
 * marcada. Eso es lo que se comparte acá.
 *
 * QUÉ **NO** ES
 * =============
 * No es "la tarjeta unificada". Fusionar las dos tarjetas en un componente con
 * un flag de modo cambiaría duplicación por acoplamiento: los encabezados y la
 * evidencia son genuinamente distintos y no tienen por qué converger. Se
 * comparte el MECANISMO de preguntar; cada tarjeta sigue mostrando lo suyo.
 *
 * Genérico sobre `T` para no perder el tipado de `Decision` / `Consecuencia` /
 * `Veredicto`: si esto tomara `string`, un typo en una opción compilaría igual
 * y el botón guardaría un valor que el enum de Postgres rechaza recién en
 * runtime, con la respuesta del operador ya perdida.
 */
export function GrupoRespuesta<T extends string>({
  opciones,
  etiquetas,
  ayudas,
  clases,
  elegida,
  deshabilitado = false,
  tituloSiDeshabilitado,
  clasesBase = "border bg-white",
  onElegir,
}: {
  opciones: readonly T[];
  etiquetas: Record<T, string>;
  /** El `title` de cada botón: qué significa esa opción. */
  ayudas: Record<T, string>;
  /** Clases del estado `listo` de cada opción (su color). */
  clases: Record<T, string>;
  /** La opción ya registrada, que se marca con un anillo. `null` = ninguna. */
  elegida: T | null;
  deshabilitado?: boolean;
  /** Qué decir en el `title` cuando está deshabilitado, en vez de la ayuda. */
  tituloSiDeshabilitado?: string;
  /**
   * Base sobre la que se apilan las clases de cada opción. Las dos bandejas no
   * pintan igual y no se las fuerza a hacerlo: `/amenazas` usa botones de
   * contorno sobre blanco y `/revision` usa fondo sólido por severidad. Lo que
   * se comparte es la mecánica de preguntar, no la paleta.
   */
  clasesBase?: string;
  /**
   * Tiene que RECHAZAR si el guardado falló. `BotonMultiEstado` decide entre
   * "Guardado" y "No se guardó" según se resuelva o no esta promesa, así que
   * tragarse el error acá haría que el botón diga que guardó algo que se
   * perdió.
   */
  onElegir: (opcion: T) => Promise<unknown> | unknown;
}) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {opciones.map((o) => (
        <BotonMultiEstado
          key={o}
          tamano="sm"
          deshabilitado={deshabilitado}
          etiqueta={etiquetas[o]}
          titulo={deshabilitado ? (tituloSiDeshabilitado ?? ayudas[o]) : ayudas[o]}
          etiquetaCargando="Guardando…"
          etiquetaHecho="Guardado"
          etiquetaError="No se guardó"
          clasesListo={`${clasesBase} ${clases[o]} ${
            elegida === o ? "ring-1 ring-neutral-500" : ""
          }`}
          onAccion={() => onElegir(o)}
        />
      ))}
    </div>
  );
}
