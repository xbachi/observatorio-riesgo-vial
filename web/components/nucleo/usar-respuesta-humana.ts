"use client";

import { useState } from "react";
import { useAvisos } from "@/components/ui/avisos";

/**
 * La plomería compartida de las dos bandejas donde un humano contesta.
 *
 * `/amenazas` (respondé la alerta) y `/revision` (dictá el veredicto) tenían
 * cada una su copia de lo mismo: el estado de la nota, el estado del error, el
 * aviso de éxito, el aviso de fallo y el relanzado. Acá vive una sola vez.
 *
 * ⛔ POR QUÉ `registrar` RELANZA EL ERROR
 * =====================================
 * Parece un descuido y es lo contrario. `BotonMultiEstado` elige entre mostrar
 * "Guardado" y "No se guardó" según esta promesa se resuelva o rechace. Si el
 * error se tragara acá, un fallo de escritura se le mostraría al operador como
 * un guardado exitoso: el sistema mintiendo sobre su propia verdad de campo,
 * que es justo lo que `impactos` no tolera —es la única tabla del proyecto que
 * no se puede reconstruir—. El operador se iría creyendo que atestiguó algo que
 * nunca se escribió.
 *
 * Por eso `registrar` hace las tres cosas y DESPUÉS relanza: deja el mensaje en
 * la tarjeta, lo manda al panel de avisos, y le devuelve el rechazo al botón.
 */
export function useRespuestaHumana() {
  const [notas, setNotas] = useState("");
  const [error, setError] = useState<string | null>(null);
  const { avisar } = useAvisos();

  async function registrar(
    accion: () => Promise<unknown>,
    textos: {
      /** Título del aviso cuando salió bien. */
      exito: string;
      /** Qué quedó registrado. Va en el detalle del aviso. */
      detalle?: string;
      /** Título del aviso cuando falló. */
      fallo: string;
      /** Para no avisar dos veces por el mismo hecho (id de alerta o evento). */
      clave: string;
    },
  ) {
    setError(null);
    try {
      await accion();
      avisar({
        estado: "INFO",
        clave: `${textos.clave}-ok`,
        titulo: textos.exito,
        detalle: textos.detalle,
      });
    } catch (e) {
      const mensaje = e instanceof Error ? e.message : "No se pudo guardar";
      setError(mensaje);
      avisar({
        estado: "WARNING",
        clave: `${textos.clave}-error`,
        titulo: textos.fallo,
        detalle: mensaje,
      });
      throw e;
    }
  }

  return { notas, setNotas, error, registrar };
}
