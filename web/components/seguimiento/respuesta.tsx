"use client";

import { mensajeFalloAccion, sesionConfirmada } from "@/lib/nucleo/consulta-tablero";
import { useId, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Check, PencilLine } from "lucide-react";
import { responderAlerta } from "@/app/(nucleo)/amenazas/acciones";
import { CONSECUENCIAS, ETIQUETA_CONSECUENCIA, type Consecuencia } from "@/app/(nucleo)/revision/consecuencias";
import { DECISIONES, ETIQUETA_DECISION, type Decision } from "@/components/alertas-decisiones";
import type { FilaAlerta, ObservacionDeAlerta } from "@/lib/consultas";
import { conZona, horaArgentina } from "@/data/seguimiento";
import { formatearKm } from "@/lib/formato";
import { etiquetaGrupo } from "@/lib/amenazas";

const OBSERVABLES = new Set(["lluvia","viento","nieve","visibilidad","crecida","fuego","bloqueo","conflicto"]);

export function Respuesta({ a }: { a: FilaAlerta }) {
  const panel = useId();
  const router = useRouter();
  const [mostrar, abrir] = useState(false);
  const [consecuencia, poner] = useState<Consecuencia | "">("");
  const [ocupado, ocupar] = useState(false);
  const [error, indicar] = useState("");
  const [aviso, avisar] = useState("");
  const [conHora, hora] = useState(!!a.detalle?.dato?.observado_desde);
  // null es una versión válida (sin contestar). Mantener la clave del
  // formulario aunque otra guardia guarde mientras se escribe.
  const [borrador, recordar] = useState<{ base: number | null; revisada: number | null } | null>(null);
  const d = a.detalle;
  if (!d) return null;
  const anterior = d.dato;
  const fenomenos = Array.from(new Set(a.fenomenos.filter((f) => OBSERVABLES.has(f))));
  const observado = anterior?.fenomeno === "rafaga" ? "viento" : anterior?.fenomeno;
  const version = d.historial[0]?.id ?? null;
  const cambio = borrador && borrador.revisada !== version;
  const etiqueta = !a.respondida ? "Responder" : a.que_paso ? "Corregir respuesta" : "Completar respuesta";

  async function guardar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado || cambio) return;
    indicar("");
    avisar("");
    const datos = new FormData(e.currentTarget);
    const valor = (campo: string) => String(datos.get(campo) || "").trim();
    const obs: ObservacionDeAlerta = {};
    if (consecuencia) {
      obs.evidencia = valor("evidencia");
      if (!obs.evidencia) return indicar("Indicá cómo se verificó la observación.");
      if (valor("tramo") !== "desconocido") obs.tramo_id = Number(valor("tramo"));
      obs.fenomeno = valor("fenomeno");
      if (conHora) {
        const fecha = (nombre: string, previo?: string | null) => previo &&
          horaArgentina(previo) === valor(nombre) ? previo : conZona(valor(nombre));
        obs.desde = fecha("desde", anterior?.observado_desde);
        obs.hasta = fecha("hasta", anterior?.observado_hasta);
        obs.inicio_confirmado = datos.has("inicio");
        if (!obs.desde || (obs.hasta && Date.parse(obs.hasta) < Date.parse(obs.desde))) {
          return indicar("La hora final debe ser igual o posterior al inicio registrado.");
        }
        if (Date.parse(obs.hasta ?? obs.desde) > Date.now()) {
          return indicar("La observación debe haber ocurrido. Revisá la hora de Argentina.");
        }
      } else {
        obs.hora_desconocida = true;
      }
    }
    ocupar(true);
    try {
      const resultado = await responderAlerta(a.id, valor("decision") as Decision, consecuencia || null,
        valor("nota"), valor("responsable"), obs, version);
      sesionConfirmada();
      if (resultado.error) return indicar(resultado.error);
      avisar(consecuencia ? "Decisión y observación guardadas." : "Decisión guardada.");
      recordar(null);
      abrir(false);
      poner("");
      hora(!!obs.desde || (!consecuencia && !!anterior?.observado_desde));
      window.dispatchEvent(new Event("respuesta-alerta"));
    } catch {
      indicar(await mensajeFalloAccion("No se pudo confirmar la respuesta. Actualizá la ficha antes de reintentar."));
    } finally { ocupar(false); }
  }

  return (
    <div className="op-respuesta">
      <div className="op-linea">
        <button className={a.respondida ? "vt-boton" : "vt-boton vt-primario"}
          disabled={ocupado} aria-expanded={mostrar} aria-controls={panel}
          onClick={() => { abrir(!mostrar); avisar(""); }}>
          <PencilLine size={15} aria-hidden /> {mostrar ? "Ocultar formulario" : etiqueta}
        </button>
        {aviso && <p role="status" className="op-exito"><Check size={16}/> {aviso}</p>}
      </div>
      <div hidden={!mostrar} id={panel}>
        <form className="op-form" onSubmit={guardar} key={borrador ? borrador.base : version}
          onChange={() => recordar((previo) => previo ?? { base: version, revisada: version })}>
          <div className="op-par">
            <label>Responsable
              <input disabled={ocupado} name="responsable" placeholder="Tu nombre o turno" required maxLength={160} autoComplete="off"/>
            </label>
            <label>Decisión ante el aviso
              <select disabled={ocupado} name="decision" required defaultValue={a.decision ?? ""}>
                <option value="" disabled>Elegí la decisión</option>
                {DECISIONES.map((k) => <option key={k} value={k}>{ETIQUETA_DECISION[k]}</option>)}
              </select>
            </label>
          </div>
          <label>Nota de la decisión (opcional)
            <textarea disabled={ocupado} name="nota" rows={2} maxLength={4000} defaultValue={a.respuesta_nota ?? ""}/>
          </label>
          <fieldset>
            <legend>Observación en la ruta</legend>
            <label>¿Qué pasó en la calzada?
              <select disabled={ocupado} name="consecuencia" value={consecuencia} onChange={(e) => poner(e.target.value as Consecuencia | "")}>
                <option value="">{a.que_paso ? "Conservar la observación guardada" : "Todavía no se sabe"}</option>
                {CONSECUENCIAS.map((k) => <option key={k} value={k}>{ETIQUETA_CONSECUENCIA[k]}</option>)}
              </select>
            </label>
            {consecuencia ? <>
              <div className="op-par">
                <label>Tramo observado
                  <select disabled={ocupado} name="tramo" required defaultValue={anterior?.tramo_confirmado ? anterior.tramo_id :
                    a.tramos === 1 ? a.tramo_id : ""}>
                    <option value="" disabled>Elegí el tramo</option>
                    {d.tramos.map((t) => <option value={t.tramo_id} key={t.tramo_id}>
                      {a.ruta} · {t.km_oficial === false && "≈ "}{formatearKm(t.km_desde,t.km_hasta)}
                    </option>)}
                    {!anterior?.tramo_confirmado && a.tramos > 1 && <option value="desconocido">Sin precisar</option>}
                  </select>
                </label>
                <label>Fenómeno observado
                  <select disabled={ocupado} name="fenomeno" required defaultValue={observado || (fenomenos.length ? "" : "reporte_vial")}>
                    <option value="" disabled>Elegí el fenómeno</option>
                    {fenomenos.map((v) => <option key={v} value={v}>{etiquetaGrupo(v)}</option>)}
                    <option value="reporte_vial">Sin causa comprobada</option>
                  </select>
                </label>
              </div>
              <label>Fuente de la observación
                <input disabled={ocupado} name="evidencia" required maxLength={4000} defaultValue={anterior?.evidencia ?? ""}
                  placeholder="Puesto de control, registro del viaje o parte"/>
              </label>
              <label className="op-check">
                <input disabled={ocupado} type="checkbox" checked={conHora} onChange={(e) => hora(e.target.checked)}/>
                Conozco la hora de la observación
              </label>
              {conHora && <>
                <div className="op-par">
                  <label>Desde (Argentina)
                    <input disabled={ocupado} type="datetime-local" required name="desde"
                      defaultValue={horaArgentina(anterior?.observado_desde ?? null)}/>
                  </label>
                  <label>Hasta (opcional, Argentina)
                    <input disabled={ocupado} type="datetime-local" name="hasta" defaultValue={horaArgentina(
                      anterior?.observado_hasta === anterior?.observado_desde ? null : anterior?.observado_hasta ?? null)}/>
                  </label>
                </div>
                {consecuencia !== "sin_impacto" && <label className="op-check">
                  <input disabled={ocupado} name="inicio" type="checkbox" defaultChecked={anterior?.inicio_confirmado}/>
                  Verifiqué que el impacto comenzó a esa hora
                </label>}
              </>}
              <p>Para medir anticipación se necesita el tramo exacto y el inicio verificado del impacto.</p>
            </> : <p>Podés registrar la decisión ahora y completar la observación cuando tengas evidencia.</p>}
          </fieldset>
          {cambio && <div role="alert" className="vt-aviso vt-revisar">
            Otra guardia modificó la respuesta. Compará los datos del aviso con tu borrador antes de guardar.
            <button type="button" className="op-link" onClick={() => {
              recordar({ ...borrador, revisada: version });
              indicar("");
            }}>Revisé los cambios, conservar borrador</button>
          </div>}
          {error && !cambio && <div role="alert" className="vt-aviso vt-revisar">
            {error} {error.startsWith("La sesión") ? <a href="/login" target="_blank" rel="noopener" className="op-link">Ingresar en otra pestaña</a> :
              <button type="button" className="op-link" onClick={() => router.refresh()}>Actualizar ficha</button>}
          </div>}
          <div className="op-linea">
            <button type="submit" className="vt-boton vt-primario" disabled={ocupado || !!cambio}>
              {ocupado ? "Guardando…" : consecuencia ? "Guardar decisión y observación" : "Guardar decisión"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
