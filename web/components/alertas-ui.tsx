import Link from "next/link";
import { ChevronRight, Clock3 } from "lucide-react";
import { etiquetaConsecuencia } from "@/app/(nucleo)/revision/consecuencias";
import { etiquetaDecision, LEYENDA_ALERTAS } from "@/components/alertas-decisiones";
import { PeriodoParte } from "@/components/seguimiento/periodo";
import { Respuesta } from "@/components/seguimiento/respuesta";
import { etiquetaGrupo, etiquetaRol } from "@/lib/amenazas";
import type { FilaAlerta, MetaAmenazas, RendimientoAlertas } from "@/lib/consultas";
import {
  etiquetaEstadoAmenaza, formatearFechaHora, formatearKm, formatearNumero, formatearProbabilidadAmenaza,
} from "@/lib/formato";

const VIGENCIA: Record<string, string> = {
  parcial: "Vigencia parcial", sustituida: "Sustituida", expirada: "Vencida",
  desactualizada: "Desactualizada", retirada: "Retirada", vigente: "Vigente", sin_vencimiento: "Sin vencimiento calculado",
};
const MOTIVO: Record<string, string> = {
  primera_vez: "Primera señal", ascenso: "Subió el nivel", corroboracion: "Corroboración",
  confirmacion: "Confirmación", nueva_evidencia: "Nueva evidencia",
};

export function LeyendaAlertas({ tramos, meta }: { tramos: number; meta: MetaAmenazas }) {
  const vence = meta.vigente_hasta;
  const caduca = vence && new Date(vence).getTime() <= Date.now();
  return <div className="op-cobertura">
    <strong>{LEYENDA_ALERTAS}</strong>{" "}
    {meta.evaluados == null || !tramos ? "Sin alcance medido para la última evaluación." : <>
      La última evaluación abarcó {formatearNumero(meta.evaluados,0)} de {formatearNumero(tramos,0)} tramos.
      {meta.sin_resultado != null && <> {formatearNumero(meta.sin_resultado,0)} sin resultado.</>}
    </>}
    {vence && <span className={caduca ? "op-alerta" : ""}>
      {" "}{caduca ? "Evaluación vencida" : "Reevaluar antes de"} · {formatearFechaHora(vence)} ART.
    </span>} <Link href="/cobertura" prefetch={false} className="op-link">Ver cobertura</Link>
  </div>;
}

export function MarcadorAlertas({ r }: { r: RendimientoAlertas }) {
  return (
    <details className="op-desglose">
      <summary>Historial de todos los horizontes · {formatearNumero(r.respondidas,0)} de {formatearNumero(r.emitidas,0)} alertas respondidas</summary>
      <p>Con observación de campo <b>{formatearNumero(r.con_verdad_de_campo,0)}</b> ·
        Registros manuales <b>{formatearNumero(r.impactos_manuales,0)}</b> ·
        Entregadas <b>{formatearNumero(r.entregadas,0)}</b> ·
        Sin canal <b>{formatearNumero(r.sin_canal,0)}</b> ·
        Fallidas <b>{formatearNumero(r.fallidas,0)}</b>.</p>
      <p>La cantidad de respuestas mide el uso del tablero. Los aciertos se evalúan con evidencia independiente.</p>
    </details>
  );
}

function Registro({ a }: { a: FilaAlerta }) {
  const d = a.detalle;
  if (!a.respondida || !d) return null;
  const o = d.dato;
  const tramo = o?.tramo_confirmado && d.tramos.find((t) => t.tramo_id === o.tramo_id);
  return (
    <div className="op-registro">
      <p><b>{etiquetaDecision(a.decision)}</b> · {a.respondido_por} · {formatearFechaHora(a.respondida_en)} ART</p>
      {a.respuesta_nota && <p className="op-nota">{a.respuesta_nota}</p>}
      {a.que_paso ? <>
        <p><b>Observación · {etiquetaConsecuencia(a.que_paso)}</b> · {tramo ?
          formatearKm(tramo.km_desde, tramo.km_hasta) : "Sin tramo precisado"} · {o?.observado_desde ?
          <>{o.inicio_confirmado ? "Inicio verificado" : "Observada"} {formatearFechaHora(o.observado_desde)}
            {o.observado_hasta && o.observado_hasta !== o.observado_desde ? ` a ${formatearFechaHora(o.observado_hasta)}` : ""} ART</> :
          "Hora desconocida"}</p>
        {o?.evidencia && <p>Fuente · {o.evidencia}</p>}
      </> : <p>Falta conocer el resultado en la ruta.</p>}
      {!!d.historial.length && <details className="op-desglose"><summary>Historial de respuestas</summary>
        <ol className="op-historial">
          {d.historial.map((h) => <li key={h.id}>
            <span>{h.responsable} · {formatearFechaHora(h.registrada_en)} ART</span>
            <p>{etiquetaDecision(h.decision)} · {h.que_paso ? etiquetaConsecuencia(h.que_paso) : "Observación pendiente"}</p>
            {h.tramo && <p>Tramo #{h.tramo}{h.desde && ` · ${formatearFechaHora(h.desde)} ART`}</p>}
            {h.nota && <p>{h.nota}</p>}
            {h.evidencia && <p>Fuente · {h.evidencia}</p>}
          </li>)}
        </ol>
        {d.historial.length === 20 && <p>Se muestran los 20 cambios más recientes.</p>}
      </details>}
    </div>
  );
}

export function TarjetaAlerta({ a }: { a: FilaAlerta }) {
  const vigente = ["parcial","vigente","sin_vencimiento"].includes(a.vigencia);
  const origen = a.forzada_por_cierre ? "Parte oficial" : "Estimación";
  return (
    <article id={`alerta-${a.id}`} aria-label={`Alerta ${a.id} · ${a.ruta}`} className="op-aviso" data-actual={vigente}>
      <div className="op-aviso-datos">
        <div className="op-linea">
          <h3>{a.ruta} · {formatearKm(a.km_desde, a.km_hasta)}</h3>
          <span>{a.provincias.join(" · ")}</span>
          <span className={a.vigencia === "vigente" ? "op-exito" : "op-alerta"}>
            {VIGENCIA[a.vigencia]}{a.vigencia === "parcial" ? ` · ${a.tramos_vigentes} de ${a.tramos} tramos` : ""}
          </span>
        </div>
        <p><b>{origen}</b> · {a.forzada_por_cierre ? "Cierre informado" : etiquetaEstadoAmenaza(a.estado)}
          {a.fenomenos.filter(Boolean).length > 0 && ` · ${a.fenomenos.filter(Boolean).map(etiquetaGrupo).join(", ")}`}
          {a.corroborada && " · Corroborada"}</p>
        {a.detalle?.partes.map((p) => <PeriodoParte key={`${p.evento_id}-${p.desde}`}
          id={p.evento_id} desde={p.desde} hasta={p.hasta} naturaleza={p.naturaleza} actual={vigente}/>)}
        <p className="op-referencia">#{a.id} · {a.ventana_horas} h · Emitida {formatearFechaHora(a.emitida_en)} ART</p>
        <p className="op-referencia">Ventana original · {formatearFechaHora(a.desde)} a {formatearFechaHora(a.hasta)} ART</p>
        {a.vigencia === "parcial" && <p className="op-alerta">Revisá los tramos vigentes antes de usar este aviso.</p>}
        {!vigente && <p className="op-alerta">Aviso histórico. Consultá la situación actual para tomar decisiones.</p>}
        <details className="op-desglose" open={a.vigencia === "parcial"}>
          <summary>Tramos y evidencia al emitir</summary>
          <div className="op-datos-aviso">
            {a.detalle?.tramos.map((t) => <div key={t.tramo_id} className="op-linea">
              <Link prefetch={false} className="op-link" href={`/amenazas/${t.amenaza_id}`}>
                {t.km_oficial === false ? "≈ " : ""}{formatearKm(t.km_desde, t.km_hasta)}
                <ChevronRight className="inline" size={14} aria-hidden />
              </Link>
              <span>{VIGENCIA[t.situacion] ?? t.situacion}</span>
              {t.actual_id && t.actual_id !== t.amenaza_id &&
                <Link prefetch={false} className="op-link" href={`/amenazas/${t.actual_id}`}>Último cálculo</Link>}
            </div>)}
            <p>{MOTIVO[a.motivo] ?? a.motivo.replaceAll("_"," ")}{a.estado_previo && ` · antes ${etiquetaEstadoAmenaza(a.estado_previo)}`}
              {!a.forzada_por_cierre && ` · estimación máxima sin calibrar ${formatearProbabilidadAmenaza(a.probabilidad_max)}`}</p>
            <p>Entrega · {a.entrega.replaceAll("_", " ")}{a.expira_en && ` · vencimiento administrativo ${formatearFechaHora(a.expira_en)} ART`}</p>
            {!!a.roles.filter(Boolean).length && <p>Roles de las fuentes · {a.roles.filter(Boolean).map(etiquetaRol).join(", ")}</p>}
            {a.senales.length ? a.senales.map((s, i) => <p key={i}>
              <b>{etiquetaGrupo(s.fenomeno ?? s.senal ?? "Señal")}</b>
              {s.antiguedad_horas != null && <span> · <Clock3 size={13} className="inline" aria-hidden/> {formatearNumero(s.antiguedad_horas,1)} h al emitir</span>}
              {s.resumen && ` · ${s.resumen}`} {s.event_id &&
                <Link className="op-link" prefetch={false} href={`/eventos/${s.event_id}`}>Parte #{s.event_id}</Link>}
            </p>) : <p>Sin desglose guardado.</p>}
          </div>
        </details>
        <Registro a={a} />
      </div>
      <Respuesta a={a} />
    </article>
  );
}
