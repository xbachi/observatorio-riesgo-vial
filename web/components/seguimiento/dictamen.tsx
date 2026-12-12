"use client";

import { mensajeFalloAccion, sesionConfirmada } from "@/lib/nucleo/consulta-tablero";
import { useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { guardarConsecuencia, guardarVeredicto, type Veredicto } from "@/app/(nucleo)/revision/acciones";
import { CONSECUENCIAS, ETIQUETA_CONSECUENCIA, type Consecuencia } from "@/app/(nucleo)/revision/consecuencias";
import { useAvisos } from "@/components/ui/avisos";

const MOTIVOS: Record<string, string> = {
  reaparicion: "Reapareció una versión anterior",
  nuevo_tras_desmentido: "Llegó otro parte después del descarte",
  edicion: "Datos editados, falta revisar el respaldo",
  conflicto: "Hay versiones incompatibles",
  confianza: "Hace falta contrastar los datos",
  dudoso: "Parte dudoso",
};
const ACCIONES: Record<Veredicto, string> = {
  correcto: "La lectura del parte es correcta",
  reabrir: "Reabrir con el nuevo parte",
  incorrecto: "Descartar por datos incorrectos",
  no_es_vial: "Descartar porque no corresponde a la red vial",
};

type Props = {
  id: number;
  version: string;
  guardarEnFicha?: () => Promise<void>;
} & ({ clase: "parte"; motivo: string; documento?: number | null } |
     { clase: "impacto"; tramo: number });

export function Dictamen(props: Props) {
  const { id, version, clase } = props;
  const { avisar } = useAvisos();
  const router = useRouter();
  const [obsoleto, actualizar] = useState(false);
  const [ocupado, ocupar] = useState(false);
  const [error, indicar] = useState("");
  const [versionInicial, recordar] = useState<string | null>(null);
  const cambio = versionInicial !== null && versionInicial !== version;
  const reabrir = props.clase === "parte" && props.motivo === "nuevo_tras_desmentido";
  const opciones = [reabrir ? "reabrir" : "correcto", "incorrecto", "no_es_vial"] as Veredicto[];

  async function guardar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado || cambio || obsoleto) return;
    indicar("");
    ocupar(true);
    const datos = new FormData(e.currentTarget);
    const valor = (campo: string) => String(datos.get(campo) || "").trim();
    const actor = valor("actor"), nota = valor("nota"), resultado = valor("resultado");
    try {
      const r = props.clase === "parte" ?
        await guardarVeredicto(id,version,resultado as Veredicto,actor,nota) :
        await guardarConsecuencia(id,props.tramo,version,resultado as Consecuencia,actor,nota);
      sesionConfirmada();
      if (r.error) {
        actualizar("obsoleto" in r && r.obsoleto === true);
        return indicar(r.error);
      }
      avisar({
        estado: "INFO", clave: `dictamen-${id}-${version}`,
        titulo: props.clase === "parte" ? `Revisión del parte #${id} guardada` :
          `Verificación del tramo #${props.tramo} guardada`,
      });
      if (props.guardarEnFicha) {
        try { await props.guardarEnFicha(); } catch { indicar("Revisión guardada. Volvé a cargar la ficha para ver el resultado."); }
      }
    } catch {
      indicar(await mensajeFalloAccion("No se pudo confirmar la operación. Revisá el historial antes de reintentar."));
    } finally { ocupar(false); }
  }

  return <form className="op-form op-dictamen" onSubmit={guardar}
    onChange={() => recordar((actual) => actual ?? version)}>
    {props.clase === "parte" && (
      <div>
        <strong>{MOTIVOS[props.motivo] ?? "Revisión de parte"}</strong>
        {props.documento && <> · <Link className="op-link" prefetch={false} href={`/documentos/${props.documento}`}>Consultar documento</Link></>}
        <p>{reabrir ? "Contrastá el nuevo documento con la evidencia del descarte." :
          "El veredicto revisa la lectura del documento. Los conflictos entre fuentes siguen visibles."}</p>
      </div>
    )}
    <div className="op-par">
      <label>Responsable
        <input disabled={ocupado} required name="actor" placeholder="Tu nombre o turno" maxLength={160} autoComplete="off"/>
      </label>
      <label>{clase === "parte" ? "Veredicto" : "Consecuencia observada"}
        <select disabled={ocupado} required name="resultado" defaultValue="">
          <option value="" disabled>Elegí una opción</option>
          {clase === "parte" ? opciones.map((k) =>
            <option key={k} value={k}>{ACCIONES[k]}</option>) :
            CONSECUENCIAS.map((k) => <option key={k} value={k}>{ETIQUETA_CONSECUENCIA[k]}</option>)}
        </select>
      </label>
    </div>
    <label>{clase === "parte" ? "Motivo y fuente de la revisión" : "Cómo se comprobó en este tramo"}
      <textarea disabled={ocupado} required name="nota" rows={2} maxLength={4000}/>
    </label>
    {cambio && <div role="alert" className="op-alerta">
      El parte cambió mientras escribías. Revisá la evidencia actual antes de aplicar tu nota.
      <button type="button" className="op-link" onClick={() => { recordar(version); actualizar(false); indicar(""); }}>
        Revisé los cambios, conservar borrador
      </button>
    </div>}
    {error && !cambio && <p role="alert" className="op-alerta">{error}{" "}
      {obsoleto && <button className="op-link" type="button" onClick={() => {
        if (props.guardarEnFicha) {
          props.guardarEnFicha().catch(() => indicar("No se pudo actualizar la ficha. Reintentá."));
        } else {
          router.refresh();
        }
      }}>Actualizar versión</button>}
      {error.startsWith("La sesión") && <a href="/login" target="_blank" rel="noopener" className="op-link">Ingresar en otra pestaña</a>}</p>}
    <div className="op-linea">
      <button className="vt-boton vt-primario" type="submit" disabled={ocupado || cambio || obsoleto}>
        {ocupado ? "Guardando…" : clase === "parte" ? "Guardar veredicto" : "Verificar este tramo"}
      </button>
    </div>
  </form>;
}
