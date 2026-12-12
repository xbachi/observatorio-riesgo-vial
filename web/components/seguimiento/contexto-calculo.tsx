import Link from "next/link";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { volverAlMapa } from "@/data/seguimiento";
import type { AmenazaDetalle, FilaEvidencia } from "@/lib/consultas";
import { etiquetaEstadoAmenaza, formatearFechaHora, formatearKm, formatearProbabilidadAmenaza, formatearVentana } from "@/lib/formato";
import { nombreRuta } from "@/components/territorio/formatos";
import { Bitacora } from "./bitacora";
import { PeriodoParte } from "./periodo";

const VIGENCIA: Record<AmenazaDetalle["vigencia"], string> = {
  vigente: "Vigente", desactualizada: "Evaluación vencida", retirada: "Señal retirada",
  reemplazada: "Reemplazada por otra evaluación", sin_senal: "Sin señal en la última evaluación",
  evidencia_superada: "El respaldo cambió o requiere revisión", futura: "Fecha del cálculo en el futuro",
};
const OMISION: Record<string,string> = {
  sin_corroborar: "Faltó corroborar la señal", silencio: "Dentro del período de silencio",
  tope: "Se alcanzó el límite de avisos", superada: "Otra señal la reemplazó",
  sin_cambio: "Sin cambios respecto del aviso anterior",
};
const VARIABLES = { lluvia: "Lluvia", nieve: "Nieve", rafaga: "Ráfagas", temperatura: "Temperatura" };
type Clima = {
  horas_solicitadas: number;
  horas_validas: Record<string,number>;
  emision?: string;
  captura?: string;
  ultima_hora?: string;
  celda_id?: number;
};

function AlcanceClima({ a }: { a: AmenazaDetalle }) {
  const datos = a.procedencia?.cobertura as { clima?: Clima } | undefined;
  const c = datos?.clima;
  if (!c?.horas_validas || !Number.isInteger(c.horas_solicitadas) || c.horas_solicitadas < 1) return null;
  return (
    <section className="op-clima" aria-label="Cobertura del pronóstico">
      <h2>Cobertura del pronóstico <span>· horas con datos de cada variable</span></h2>
      <dl>
        {Object.entries(VARIABLES).map(([v,nombre]) => {
          const valor = c.horas_validas[v];
          const valido = Number.isFinite(valor) && valor >= 0;
          return <div key={v}>
            <dt>{nombre}</dt>
            <dd data-faltan={!valido || valor < c.horas_solicitadas}>
              {valido ? <>{valor} de {c.horas_solicitadas} h</> : "Sin registro"}
              {valido && <meter min={0} max={c.horas_solicitadas} value={valor} aria-label={nombre} />}
            </dd>
          </div>;
        })}
      </dl>
      <p className="op-referencia">
        {c.celda_id ? `Celda #${c.celda_id} · ` : ""}Emisión {formatearFechaHora(c.emision)} ·
        Captura {formatearFechaHora(c.captura)} · Última hora disponible {formatearFechaHora(c.ultima_hora)} ART
      </p>
    </section>
  );
}

export function ContextoCalculo({ a, evidencia, volver, vueltaFicha, vueltaLista }: {
  a: AmenazaDetalle;
  evidencia: FilaEvidencia[];
  volver?: string;
  vueltaFicha?: string;
  vueltaLista?: string;
}) {
  const hoy = a.vigencia === "vigente";
  const partes = evidencia.filter((e) => e.senal === "cierre_confirmado" && (e.aporte ?? 0) > 0 && !e.en_sombra);
  const alerta = a.alerta;
  const base = `/amenazas?ventana=${a.ventana_horas}`;
  return <>
    <header className="op-cabecera">
      <div>
        <Link prefetch={false} href={vueltaFicha ?? (volver ? volverAlMapa(volver) : vueltaLista ?? base)} className="op-link">
          <ArrowLeft size={15} className="inline" aria-hidden/> {vueltaFicha ? "Volver al parte" : volver ? "Volver al mapa" : vueltaLista ? "Volver a informativos" : "Volver a amenazas"}
        </Link>
        <h1>{nombreRuta(a.ruta)} · {a.km_oficial === false && "≈ "}{formatearKm(a.km_desde,a.km_hasta)}</h1>
        <p>{a.provincia || "Provincia sin asignar"} · Tramo #{a.tramo_id} · Horizonte de {formatearVentana(a.ventana_horas)}</p>
      </div>
      <Bitacora clave={`t-${a.ventana_horas}-${a.tramo_id}`} amenaza={a.id}/>
    </header>
    <section className="op-situacion" data-actual={hoy} data-parte={a.forzada_por_cierre} aria-label="Estado del cálculo">
      <div className="op-linea">
        <h2>{a.forzada_por_cierre ? "Cierre informado por autoridad vial" :
          `Estimación sin calibrar · ${etiquetaEstadoAmenaza(a.estado)} · ${formatearProbabilidadAmenaza(a.probabilidad)}`}</h2>
        <strong className={hoy ? "op-exito" : "op-alerta"}>{VIGENCIA[a.vigencia]}</strong>
        {a.cobertura_degradada && <strong className="op-alerta">Cobertura parcial</strong>}
      </div>
      {!hoy && <p className="op-alerta">Registro histórico. Consultá la situación actual antes de decidir.{" "}
        <Link className="op-link" prefetch={false}
          href={`/?ventana=${a.ventana_horas}&buscar=${encodeURIComponent(a.ruta)}`}>Ver ruta en el mapa</Link></p>}
      {a.forzada_por_cierre ? partes.length ? partes.map((e) =>
        <PeriodoParte key={e.id} id={e.evento_id} desde={e.parte_desde} hasta={e.parte_hasta}
          naturaleza={e.parte_naturaleza} actual={hoy}/>) :
        <p className="op-alerta">No se encontró el horario respaldado. Verificá el documento oficial.</p> :
        <p>Resultado de las reglas del motor. El valor se redondea a intervalos de cinco puntos.
          Para confirmar un cierre, verificá el parte de la autoridad vial.</p>}
      <p className="op-referencia">Evaluación {formatearFechaHora(a.evaluado_en)} ART · Último cambio {formatearFechaHora(a.calculado_en)} ART
        {a.vigente_hasta && <> · Límite de vigencia {formatearFechaHora(a.vigente_hasta)} ART</>}</p>
      {alerta ? <div className="op-linea">
        <Link className="op-link" prefetch={false} href={`${base}&aviso=${alerta.id}`}>
          Alerta #{alerta.id} · {alerta.vigencia.replaceAll("_"," ")} · {alerta.respondida ? "Ver respuesta" : "Responder"}
          {" "}<ArrowRight size={14} className="inline" aria-hidden/>
        </Link>
      </div> : <p className="op-referencia">Sin aviso asociado a este cálculo{a.omision ?
        ` · ${OMISION[a.omision] ?? "Revisar motivo de omisión"}` : ""}.</p>}
    </section>
    <AlcanceClima a={a} />
  </>;
}
