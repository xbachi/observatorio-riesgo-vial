import type { FuenteNucleo } from "@/data";
import { formatearFechaHora, formatearNumero } from "@/lib/formato";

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
  const lote = d?.descarga;
  const parcial = f.estado_datos === "incompleta";
  const faltanIndices = lote?.indices_esperados != null && lote.indices_leidos < lote.indices_esperados;
  return (
    <section className="op-alcance" aria-label="Calidad de la entrega">
      <h2>Última entrega finalizada · {estadoDeDatos(f)}</h2>
      <dl>
        {lote?.indices_esperados != null && <div>
          <dt>Índices leídos</dt><dd>{numero(lote.indices_leidos)} de {numero(lote.indices_esperados)}</dd>
        </div>}
        <div>
          <dt>Documentos recibidos</dt>
          <dd>{numero(f.documentos_recibidos)}{lote?.previstos != null && ` de ${numero(lote.previstos)}`}</dd>
        </div>
        <div><dt>Registros útiles</dt><dd>{numero(f.registros_utiles)}</dd></div>
        {lote && <>
          {lote.ya_vistos > 0 && <div><dt>Ya guardados</dt><dd>{numero(lote.ya_vistos)}</dd></div>}
          {lote.duplicados > 0 && <div><dt>Enlaces repetidos</dt><dd>{numero(lote.duplicados)}</dd></div>}
          {lote.fallidos > 0 && <div><dt>Descargas fallidas</dt><dd>{numero(lote.fallidos)}</dd></div>}
          {lote.sin_datos > 0 && <div><dt>Sin lecturas</dt><dd>{numero(lote.sin_datos)}</dd></div>}
          {lote.pendientes != null && lote.pendientes > 0 && <div>
            <dt>Por descargar</dt><dd>{numero(lote.pendientes)}</dd>
          </div>}
          {lote.ilegibles > 0 && <div><dt>Elementos ilegibles</dt><dd>{numero(lote.ilegibles)}</dd></div>}
        </>}
        {f.lotes_esperados != null && <div>
          <dt>Lotes recibidos</dt><dd>{numero(d?.lotes_recibidos)} de {numero(f.lotes_esperados)}</dd>
        </div>}
        {d && <>
          {d.documentos_incompletos > 0 && <div>
            <dt>Documentos incompletos</dt><dd>{numero(d.documentos_incompletos)}</dd>
          </div>}
          {d.fallos_pendientes > 0 && <div>
            <dt>Fallos de extracción</dt><dd>{numero(d.fallos_pendientes)}</dd>
          </div>}
          {d.serie && <>
            <div><dt>Mediciones repetidas</dt><dd>{numero(d.mediciones_repetidas)}</dd></div>
            <div><dt>Horas incompletas por celda</dt><dd>{numero(d.horas_celda_incompletas)}</dd></div>
          </>}
        </>}
      </dl>
      {faltanIndices && <p className="op-alerta">
        Faltan índices. El total de documentos solo incluye los que se pudieron identificar.
      </p>}
      {d?.interrumpida ? <p className="op-alerta">
        La descarga se interrumpió. Revisá la cobertura antes de usar estos datos.
      </p> : d?.clase_fallo === "RATE_LIMIT" || d?.pausa_hasta ? <p className="op-alerta">
        {d?.clase_fallo === "RATE_LIMIT" ? "El proveedor limitó la descarga (429)." : "El proveedor pidió una pausa."}
        {d.pausa_hasta && <> Solicitó esperar hasta el <time dateTime={d.pausa_hasta}>
          {formatearFechaHora(d.pausa_hasta)} ART</time>.</>}
      </p> : lote?.cuota_agotada ? <p className="op-alerta">
        Se agotó la cuota de consultas antes de terminar el lote.
      </p> : parcial && <p className="op-alerta">Verificá qué zonas u horas quedaron sin datos.</p>}
    </section>
  );
}
