"use client";

import { useEffect, useImperativeHandle, useMemo, type Ref } from "react";
import {
  ChevronDown, Focus, Info, Layers, LocateFixed, Maximize2, Minimize2, Minus, Plus, RefreshCw, X,
} from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import type { Area, DatoDeCapa } from "@/data/territorio";
import { FORMATO_DIA, cantidad, n, provinciaCorta } from "./formatos";
import { Cartografia, Nombres, useBase } from "./base";
import { Simbolo } from "./bandeja";
import { INFO_CAPA, diaDe, nivelDia, type ManejoCapas } from "./capas";
import { MarcaCaso, MarcaMedicion, type Medicion } from "./marcas";
import {
  MAX_ALTO, MIN_ALTO, PAIS, agrupar, encuadrar, limitesDe, posicionDato, traza, type XY,
} from "./proyeccion";
import { useGestos } from "./use-gestos";

export interface ControlMapa {
  localizar: (lon: number, lat: number, acercar?: boolean) => void;
}
interface Props extends ManejoCapas {
  control: Ref<ControlMapa>;
  enfasis?: string;
  resaltar: (id?: string) => void;
  abrir: (id: string) => void;
  dia: number;
  ampliarMapa: () => void;
  ampliado: boolean;
}

function Leyenda() {
  return (
    <Popover>
      <PopoverTrigger className="vt-boton-mapa" aria-label="Leer la leyenda">
        <Info size={16} aria-hidden /> Leyenda <ChevronDown size={13} aria-hidden/>
      </PopoverTrigger>
      <PopoverContent side="top" align="start" className="vt-leyenda">
        <strong>Cómo leer el mapa</strong>
        <span><Simbolo caso={{ clase: "oficial", nivel: "critico", pendiente: false }}/>Cierre oficial</span>
        <span><Simbolo caso={{ clase: "parte", nivel: "atencion", pendiente: false }}/>Parte o anuncio</span>
        <span><Simbolo caso={{ clase: "parte", nivel: "alto", pendiente: true, fuente_cap: 1,
          naturaleza: "pronosticada", motivo_pendiente: "confianza" }}/>Pronóstico SMN</span>
        <span><Simbolo caso={{ clase: "estimacion", nivel: "alto", pendiente: false }}/>Estimación desde Atención</span>
        <span><Simbolo caso={{ clase: "parte", nivel: "revisar", pendiente: true }}/>Revisión de un parte o respaldo</span>
        <p>El número indica cuántos casos hay juntos. El símbolo y su color corresponden al caso de mayor prioridad. Un pronóstico también puede requerir revisión.</p>
        <div className="vt-escala-niveles">
          <span data-nivel="critico">Crítico</span><span data-nivel="alto">Alto</span>
          <span data-nivel="atencion">Atención</span><span data-nivel="informativo">Informativo</span>
        </div>
        <p>Seleccioná una provincia para filtrar. Usá las flechas para moverte, + y − para ajustar el zoom e Inicio para volver al encuadre.</p>
        <p>Fondo de referencia de <a href="https://www.naturalearthdata.com/" className="underline">Natural Earth</a>.
          Usá la capa Red vial para ver los tramos del análisis.</p>
      </PopoverContent>
    </Popover>
  );
}

function evitarCaso(m: XY, casos: XY[], ancho: number, alto: number) {
  function libre(x: number, y: number) {
    return casos.every((c) => Math.abs(c.x - x) >= 56 || Math.abs(c.y - y) >= 32);
  }
  if (libre(m.x, m.y)) return;
  for (const [x, y] of [[0, -42], [64, 0], [0, 42], [-64, 0], [44, -44], [-44, 44]]) {
    if (m.x + x > 36 && m.x + x < ancho - 36 && m.y + y > 18 && m.y + y < alto - 18 && libre(m.x + x, m.y + y)) {
      return { x, y };
    }
  }
  return { x: 0, y: m.y < alto / 2 ? 40 : -40 };
}

export function MapaTerritorial({
  consulta, lecturas, panel, mostrar, dia, enfasis, resaltar, abrir, control, ampliado, ampliarMapa,
}: Props) {
  const { datos: d, filtros, catalogo, capas, filtrar } = consulta;
  const { base, error, reintentar } = useBase();
  const zona = catalogo?.zonas.find((z) => z.id === filtros.zona);
  const provincia = catalogo?.provincias.find((pr) => pr.nombre === filtros.provincia);
  const area: Area = filtros.area ?? zona?.limites ?? provincia?.limites ?? PAIS;
  const { p, mover, localizar, tamano, agarrado, eventos } = useGestos(area);

  useImperativeHandle(control, () => ({ localizar }), [localizar]);
  const puntos = d?.puntos;
  const grupos = useMemo(() => {
    const lista = puntos ?? [];
    const caso = lista.find((punto) => punto.id === filtros.caso);
    const elegido = caso ? [caso, ...lista.filter((m) => m !== caso)] : lista;
    return agrupar(elegido, p, p.ancho < 540 ? 35 : 38);
  }, [puntos, filtros.caso, p]);
  const casos = useMemo(() => new Map(d?.casos.map((c) => [c.id, c])), [d]);
  const seleccionado = consulta.caso;
  const destacado = (enfasis && casos.get(enfasis)) || seleccionado;
  const enMapa = grupos.reduce((suma, g) => suma + g.miembros.length, 0);

  const centrarEnCaso = seleccionado?.id;
  useEffect(() => {
    if (seleccionado?.lon != null && seleccionado.lat != null) localizar(seleccionado.lon, seleccionado.lat);
    // Mover una sola vez. Después la persona decide qué vista necesita.
  }, [centrarEnCaso]); // eslint-disable-line react-hooks/exhaustive-deps

  const vectores = useMemo(() => {
    const rutas: string[] = [];
    const zonas: { dato: DatoDeCapa; forma: string; nivel: number }[] = [];
    const puntos: Medicion[] = [];
    for (const [k, r] of Object.entries(lecturas)) {
      if (r?.estado !== "lista") continue;
      const capa = r.capa.capa;
      for (const dato of r.capa.datos) {
        if (!dato.geom) continue;
        if (k === "smn") {
          const nivel = capas.includes(capa) ?
            nivelDia(dato.avisos ?? [], diaDe(r.capa.corte, dia)) : -1;
          zonas.push({ dato, forma: traza(dato.geom), nivel });
        } else if (k === "rutas") {
          rutas.push(traza(dato.geom));
        } else {
          const xy = posicionDato(dato);
          if (xy) puntos.push({ dato, lon: xy[0], lat: xy[1], capa });
        }
      }
    }
    return { rutas: rutas.join(""), zonas, puntos };
  }, [lecturas, dia, capas]);
  const mediciones = useMemo(() => agrupar(vectores.puntos, p, 68), [vectores, p]);
  const destacada = panel?.capa && panel.id ? `${panel.capa}:${panel.id}` : undefined;
  const rutaSeleccionada = panel?.capa === "rutas" && lecturas.rutas?.estado === "lista" ?
    lecturas.rutas.capa.datos.find((f) => f.id === panel.id) : null;
  const fueraDeVista = (puntos?.length ?? 0) - enMapa;
  const ocultos = d ? d.total - d.sin_ubicacion - (puntos?.length ?? 0) : 0;
  const reducido = p.ancho < 550 || p.alto < 460;
  const errores = capas.filter((c) => lecturas[c]?.estado === "fallo").length;
  const cargando = capas.some((c) => lecturas[c]?.estado === "cargando");
  const titulo = filtros.area ? "Área seleccionada" : zona ? `Zona ${zona.id}` :
    provinciaCorta(filtros.provincia) || "Argentina";

  function ampliar(items: { lon: number; lat: number }[]) {
    const v = encuadrar(limitesDe(items), tamano);
    mover({ ...v, alto: Math.max(MIN_ALTO, Math.min(v.alto, p.vista.alto / 2)) });
  }
  function elegir(nombre: string) {
    if (!catalogo?.provincias.some((pr) => pr.nombre === nombre)) return;
    filtrar({ provincia: provincia?.nombre === nombre ? undefined : nombre, area: undefined, zona: undefined });
  }

  return (
    <div {...eventos} role="region" tabIndex={0} aria-label="Mapa de casos" className="vt-mapa"
      data-arrastre={agarrado} data-reducido={reducido}>
      {base && (
        <svg className="vt-geografia" width={p.ancho} height={p.alto} aria-hidden>
          <Cartografia base={base} p={p} provincia={provincia?.nombre} area={filtros.area} elegir={elegir} />
          <g transform={p.transformar} className="vt-geocapas" fillRule="evenodd">
            {vectores.zonas.map(({ forma, nivel, dato }) => (
              <path d={forma} key={dato.id} className="vt-poligono" data-alerta={nivel}
                data-zona={zona?.id === Number(dato.id) || panel?.capa === "smn" && panel.id === dato.id}
                data-activa={capas.includes("smn")} onClick={() => mostrar({ capa: "smn", id: dato.id })}>
                <title>{dato.nombre} · Zona {dato.id}</title>
              </path>
            ))}
            {vectores.rutas && <path d={vectores.rutas} className="vt-red" />}
            {rutaSeleccionada && <path d={traza(rutaSeleccionada.geom)} className="vt-red vt-tramo" />}
            {destacado?.area_aviso && <path d={traza(destacado.area_aviso)} data-nivel={destacado.nivel}
              className="vt-area-aviso" data-aviso={destacado.id} />}
          </g>
          <Nombres base={base} p={p} marcas={grupos} />
        </svg>
      )}
      {!base && (
        <div className="vt-falta-base" role="status">
          {error ? <>No se pudo cargar el mapa. <button className="vt-boton" onClick={reintentar}>
            <RefreshCw size={15}/> Reintentar</button></> : "Cargando cartografía…"}
        </div>
      )}
      {base && grupos.map((g) => (
        <MarcaCaso key={g.miembros[0].id} grupo={g} casos={casos} corte={d!.corte} resaltar={resaltar}
          abrir={abrir} ampliar={ampliar} compacto={reducido || g.miembros[0].posicion > 3} foco={enfasis} seleccion={seleccionado?.id}
          lado={g.x < p.ancho * .48 ? (g.x < 154 ? "der" : "izq") : (g.x > p.ancho - 154 ? "izq" : "der")} />
      ))}
      {base && mediciones.map((g) => (
        <MarcaMedicion key={`${g.miembros[0].capa}:${g.miembros[0].dato.id}`} grupo={g}
          elegir={(m) => mostrar({ capa: m.capa, id: m.dato.id })} ampliar={ampliar}
          activa={destacada} desplazar={evitarCaso(g, grupos, p.ancho, p.alto)} />
      ))}

      <div className="vt-mapa-arriba">
        <button className="vt-boton-mapa" aria-label="Capas del mapa" aria-pressed={!!panel}
          onClick={() => mostrar(panel ? null : {})}>
          <Layers size={17} aria-hidden/>Capas {capas.length > 0 && <b>{capas.length}</b>}
          {errores > 0 && <span className="vt-error-capa">Error</span>}
          {!errores && cargando && <span aria-label="cargando">…</span>}
        </button>
        {filtros.area ?
          <button className="vt-boton-mapa" onClick={() => filtrar({ area: undefined })}>Quitar área <X size={15}/></button> :
          <button className="vt-boton-mapa" title="Acotar casos y capas al rectángulo visible"
            onClick={() => filtrar({ area: p.limites })} aria-label="Filtrar por vista">
            <Focus size={17} aria-hidden/><span className="vt-etiqueta-ocultable">Filtrar por vista</span></button>}
        <button className="vt-boton-mapa vt-ampliar" onClick={ampliarMapa}
          aria-label={ampliado ? "Mostrar bandeja" : "Ampliar mapa"} title={ampliado ? "Mostrar bandeja" : "Ampliar mapa"}>
          {ampliado ? <Minimize2 size={17}/> : <Maximize2 size={17}/>}
        </button>
      </div>
      {capas.length > 0 && (
        <div className="vt-activas" data-control>
          {capas.map((k) => {
            const lectura = lecturas[k];
            const texto = k === "smn" && d ? `SMN · ${FORMATO_DIA.format(diaDe(d.corte, dia))}` : INFO_CAPA[k].nombre;
            return (
              <span key={k}>
                <button onClick={() => mostrar({ capa: k })}>
                  {texto}{lectura?.estado === "lista" ? ` · ${n(lectura.capa.total)}` : lectura?.estado === "fallo" ? " · Error" : "…"}
                </button>
                <button onClick={() => { consulta.alternar(k); if (panel?.capa === k) mostrar({}); }}
                  aria-label={`Ocultar ${INFO_CAPA[k].nombre}`}><X size={14}/></button>
              </span>
            );
          })}
        </div>
      )}
      <div className="vt-mapa-zoom">
        <button aria-label="Acercar" title="Acercar" disabled={p.vista.alto <= MIN_ALTO} onClick={() => mover(p.acercar(1.7))}><Plus size={19}/></button>
        <button aria-label="Alejar" title="Alejar" disabled={p.vista.alto >= MAX_ALTO} onClick={() => mover(p.acercar(1 / 1.7))}><Minus size={19}/></button>
        <button aria-label="Restablecer encuadre" title="Restablecer encuadre" onClick={() => mover(undefined)}><LocateFixed size={18}/></button>
      </div>
      <div className="vt-mapa-abajo">
        <Leyenda />
        <span className="vt-regla" style={{ width: p.escala.px }}>{p.escala.texto}</span>
      </div>
      {base && fueraDeVista > 0 && puntos && (
        <button className="vt-boton-mapa vt-ver-todos" aria-label="Encuadrar todos los resultados"
          onClick={() => mover(encuadrar(limitesDe(puntos), tamano))}>
          <LocateFixed size={15} aria-hidden />{n(fueraDeVista)} fuera de vista
        </button>
      )}
      <div className="vt-pie-mapa">
        <span>{titulo}</span>
        {d && <span>{base ? cantidad(enMapa, "caso visible", "casos visibles") : "Mapa no disponible"}</span>}
        {!!d?.sin_ubicacion && <span>{n(d.sin_ubicacion)} sin ubicación</span>}
        {ocultos > 0 && <span>{n(ocultos)} fuera del límite del mapa</span>}
        <a href="https://www.naturalearthdata.com/" target="_blank" rel="noopener noreferrer">Natural Earth</a>
      </div>
    </div>
  );
}
