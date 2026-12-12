"use client";

import { consultarTablero, mensajeFalloAccion, sesionConfirmada } from "@/lib/nucleo/consulta-tablero";
import { useId, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { BookMarked, Check, ChevronDown, ChevronUp } from "lucide-react";
import { conZona, horaArgentina, type Historial } from "@/data/seguimiento";
import { formatearFechaHora } from "@/lib/formato";
import { guardarSeguimiento } from "@/app/(nucleo)/seguimiento/acciones";

interface Props {
  clave: string;
  amenaza?: number | null;
  activo?: boolean;
  enLista?: boolean;
  alGuardar?: () => void;
}

export function Bitacora(props: Props) {
  // Nunca reutilizar la nota, la versión o los errores de otro tramo.
  return <Editor key={props.clave} {...props} />;
}

function Editor({ clave, amenaza, activo, enLista, alGuardar }: Props) {
  const [mostrar, abrir] = useState(false);
  const [historia, ver] = useState<Historial>();
  const [ocupado, ocupar] = useState(false);
  const [error, errorDe] = useState("");
  const [aviso, avisar] = useState("");
  const [cerrar, cambiar] = useState(false);
  const ultima = historia?.cambios[0];
  const abierto = historia ? ultima?.abierto : activo;
  const panel = useId();
  const campo = useRef<HTMLTextAreaElement>(null);

  async function consultar(anteriores = false) {
    ocupar(true);
    errorDe("");
    try {
      const cursor = anteriores ? `?antes=${historia?.cambios.at(-1)?.id}` : "";
      const r = await consultarTablero(`/api/nucleo/seguimiento/${clave}${cursor}`, {
        cache: "no-store", signal: AbortSignal.timeout(15000),
      });
      if (r.status === 401) return errorDe("La sesión venció. Ingresá y actualizá el historial.");
      if (!r.ok) throw Error();
      const lista: Historial = await r.json();
      if (!Array.isArray(lista.cambios)) throw Error();
      if (anteriores && historia) lista.cambios = [...historia.cambios, ...lista.cambios];
      ver(lista);
      if (!lista.cambios[0]?.abierto) cambiar(false);
    } catch {
      errorDe("No se pudo leer el historial de este caso.");
    } finally { ocupar(false); }
  }

  async function guardar(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (ocupado || !historia) return;
    const formulario = new FormData(e.currentTarget);
    const valor = (nombre: string) => String(formulario.get(nombre) || "").trim();
    ocupar(true);
    errorDe("");
    avisar("");
    try {
      const r = await guardarSeguimiento({
        clave, amenaza: amenaza ?? null, anterior: ultima?.id ?? null,
        abierto: !cerrar, nota: valor("nota"), responsable: valor("responsable"),
        revisar: cerrar ? null : conZona(valor("revisar")) ?? null,
      });
      sesionConfirmada();
      if (r.error) { errorDe(r.error); return; }
      avisar(cerrar ? "Seguimiento cerrado." : "Seguimiento guardado.");
      if (campo.current) campo.current.value = "";
      cambiar(false);
      await consultar();
      alGuardar?.();
    } catch {
      errorDe(await mensajeFalloAccion("No se pudo confirmar el cambio. Revisá el historial antes de reintentar."));
    } finally { ocupar(false); }
  }

  return (
    <div className="op-bitacora">
      <div className="op-linea">
        <button type="button" className="vt-boton" aria-expanded={mostrar} aria-controls={panel}
          onClick={() => { abrir(!mostrar); if (!mostrar && !historia) void consultar(); }}>
          <BookMarked size={16} aria-hidden />
          {abierto ? "En seguimiento" : ultima ? "Seguimiento cerrado" : "Seguimiento"}
          {mostrar ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
        {!enLista && !mostrar && <Link href="/seguimiento" prefetch={false} className="op-link">Ver lista</Link>}
      </div>
      <div id={panel} hidden={!mostrar}>
        {(mostrar || historia) && (
          <div className="op-desplegado">
            {aviso && <p role="status" className="op-exito"><Check size={16} /> {aviso}</p>}
            {error && <p role="alert" className="vt-aviso vt-revisar">
              {error} {error.startsWith("La sesión") && <a href="/login" target="_blank" rel="noopener" className="op-link">Ingresar en otra pestaña</a>} <button type="button" disabled={ocupado} className="op-link" onClick={() => consultar()}>Actualizar historial</button>
            </p>}
            {ocupado && !historia && <span role="status">Consultando historial…</span>}
            {historia && (
              <>
                {!!ultima && (
                  <ol className="op-historial">
                    {historia.cambios.map((c) => (
                      <li key={c.id}>
                        <span><b>{c.responsable}</b> · {formatearFechaHora(c.registrado_en)} ART</span>
                        <p>{c.nota}</p>
                        {c.amenaza_id && <Link className="op-link" prefetch={false} href={`/amenazas/${c.amenaza_id}`}>
                          Cálculo #{c.amenaza_id}</Link>}
                        <small>{!c.abierto ? "Cerrado" : c.revisar_en ?
                          `Próxima revisión · ${formatearFechaHora(c.revisar_en)} ART` : "Abierto sin plazo"}</small>
                      </li>
                    ))}
                    {historia.anteriores && <li><button type="button" disabled={ocupado} className="op-link"
                      onClick={() => consultar(true)}>Ver anteriores</button></li>}
                  </ol>
                )}
                <form className="op-form" onSubmit={guardar}>
                  <p>{amenaza ? "Se sigue este tramo y horizonte aunque cambie el cálculo." :
                    "Se sigue este parte aunque se retire del mapa."} La nota es interna.</p>
                  <label>Responsable
                    <input disabled={ocupado} name="responsable" maxLength={160} required autoComplete="off" placeholder="Tu nombre o turno" />
                  </label>
                  <label>{cerrar ? "Motivo del cierre" : "Nota para el equipo"}
                    <textarea disabled={ocupado} ref={campo} name="nota" required rows={2} maxLength={4000} />
                  </label>
                  {abierto && <label className="op-check">
                    <input disabled={ocupado} type="checkbox" checked={cerrar} onChange={(e) => cambiar(e.target.checked)} />
                    Cerrar el seguimiento
                  </label>}
                  {!cerrar && (
                    <label>Próxima revisión en Argentina (opcional)
                      <input disabled={ocupado} type="datetime-local" name="revisar" key={ultima?.id}
                        defaultValue={horaArgentina(ultima?.revisar_en ?? null)} />
                    </label>
                  )}
                  <div className="op-linea">
                    <button className="vt-boton vt-primario" disabled={ocupado}>
                      {ocupado ? "Actualizando…" : cerrar ? "Registrar cierre" :
                        abierto ? "Agregar nota" : ultima ? "Reabrir seguimiento" : "Iniciar seguimiento"}
                    </button>
                    {!enLista && <Link href="/seguimiento" prefetch={false} className="op-link">Ver lista</Link>}
                  </div>
                </form>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
