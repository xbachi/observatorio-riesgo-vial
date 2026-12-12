import type { FuenteNucleo } from "@/data";
import { formatearNumero } from "@/lib/formato";

const DATOS: Record<NonNullable<FuenteNucleo["estado_datos"]>,string> = {
  sin_corridas: "Sin ejecuciones", sin_finalizar: "Sin entrega finalizada", error: "Error de ingesta",
  incompleta: "Entrega parcial", sin_detalle: "Sin detalle", atrasada: "Datos atrasados",
  sin_novedades: "Sin novedades", al_dia: "Al día",
};

export function estadoDeDatos(f: FuenteNucleo) {
  return f.estado_datos ? DATOS[f.estado_datos] : "Sin detalle";
}

function numero(n?: number | null) {
  return typeof n === "number" && Number.isFinite(n) ? formatearNumero(n,0) : "Sin registro";
}

export function AlcanceFuente({ fuente: f }: { fuente: FuenteNucleo }) {
  const d = f.detalle_cobertura;
  return (
    <section className="op-alcance" aria-label="Calidad de la entrega">
      <h2>Última entrega finalizada · {estadoDeDatos(f)}</h2>
      <dl>
        <div><dt>Documentos recibidos</dt><dd>{numero(f.documentos_recibidos)}</dd></div>
        <div><dt>Registros útiles</dt><dd>{numero(f.registros_utiles)}</dd></div>
        {f.lotes_esperados != null && <div>
          <dt>Lotes recibidos</dt><dd>{numero(d?.lotes_recibidos)} de {numero(f.lotes_esperados)}</dd>
        </div>}
        {d && <>
          <div><dt>Documentos incompletos</dt><dd>{numero(d.documentos_incompletos)}</dd></div>
          <div><dt>Fallos pendientes</dt><dd>{numero(d.fallos_pendientes)}</dd></div>
          {d.serie && <>
            <div><dt>Mediciones repetidas</dt><dd>{numero(d.mediciones_repetidas)}</dd></div>
            <div><dt>Horas incompletas por celda</dt><dd>{numero(d.horas_celda_incompletas)}</dd></div>
          </>}
        </>}
      </dl>
      {f.estado_datos==="incompleta" && <p className="op-alerta">Verificá qué zonas u horas quedaron sin datos.</p>}
    </section>
  );
}
