'use client';

import { useEffect, useRef, useState } from 'react';

import { conZona } from '@/data/seguimiento';
import { anunciar } from '@/components/nucleo/cascara/anunciador';
import type { RefMapaNucleo } from '@/components/nucleo/mapa';
import { repositorio, TAXONOMIA_POR_TIPO, useInstantanea } from '@/data';
import type { CargaManual, Posicion, ResultadoCarga as ResultadoCargaTipo } from '@/data';

import { FormularioCarga } from './formulario-carga';
import { ResultadoCarga } from './resultado-carga';
import { borradorVacio, ubicacionDesdeVertices, VERTICES_DIBUJO_VACIO, type BorradorCarga, type ModoUbicacion, type VerticesDibujo } from './tipos-carga';
import { validarCarga } from './validar-carga';

const CLAVE_CARGADO_POR = 'nucleo:cargado_por';

function leerCargadoPorGuardado(): string {
  if (typeof window === 'undefined') return '';
  try {
    return window.localStorage.getItem(CLAVE_CARGADO_POR) ?? '';
  } catch {
    return '';
  }
}

function guardarCargadoPor(valor: string): void {
  try {
    window.localStorage.setItem(CLAVE_CARGADO_POR, valor);
  } catch {
    // localStorage puede fallar (modo privado, cuota); no bloquea la carga.
  }
}

const ORDEN_ERRORES = ['clase', 'tipo', 'descripcion', 'ubicacion', 'ocurrido_desde', 'ocurrido_hasta', 'origen_tipo', 'origen_nombre', 'cargado_por'] as const;

const ID_POR_ERROR: Record<(typeof ORDEN_ERRORES)[number], string> = {
  clase: 'carga-clase-observacion',
  tipo: 'carga-tipo',
  descripcion: 'carga-descripcion',
  ubicacion: 'carga-ubicacion-tabs',
  ocurrido_desde: 'carga-ocurrido-desde',
  ocurrido_hasta: 'carga-ocurrido-hasta',
  origen_tipo: 'carga-origen-organismo',
  origen_nombre: 'carga-origen-nombre',
  cargado_por: 'carga-cargado-por',
};

/** El borrador vale por sí mismo mientras se completa; recién acá se arma el `CargaManual` real que espera el repositorio. */
function convertirParaEnvio(borrador: BorradorCarga): CargaManual {
  const taxonomia = TAXONOMIA_POR_TIPO[borrador.tipo!];
  return {
    clase: borrador.clase!,
    tipo: borrador.tipo!,
    categoria: taxonomia.categoria,
    subcategoria: taxonomia.subcategoria,
    ubicacion: borrador.ubicacion!,
    ocurrido_desde: borrador.ocurrido_desde ? new Date(conZona(borrador.ocurrido_desde)!).toISOString() : null,
    ocurrido_hasta: borrador.ocurrido_hasta ? new Date(conZona(borrador.ocurrido_hasta)!).toISOString() : null,
    severidad: borrador.severidad,
    descripcion: borrador.descripcion.trim(),
    causa: borrador.causa?.trim() || null,
    evidencia: borrador.evidencia,
    origen: { tipo: borrador.origen.tipo!, nombre: borrador.origen.nombre.trim(), url: borrador.origen.url?.trim() || null },
    cargado_por: borrador.cargado_por.trim(),
  };
}

/** Pantalla D: carga manual. Crea observaciones/eventos con la misma forma que las automáticas. */
export function PantallaCarga() {
  const instantanea = useInstantanea();
  const [carga, setCarga] = useState<BorradorCarga>(() => borradorVacio(''));

  // El nombre recordado se lee DESPUÉS de montar, no en el `useState` inicial.
  // `localStorage` no existe en el servidor, así que leerlo durante el primer
  // render daba dos árboles distintos —el servidor sin nombre y el cliente con
  // el guardado— y React abortaba la hidratación de la pantalla entera con
  // "server rendered HTML didn't match the client".
  useEffect(() => {
    const guardado = leerCargadoPorGuardado();
    if (guardado) setCarga((actual) => (actual.cargado_por ? actual : { ...actual, cargado_por: guardado }));
  }, []);
  const [modoUbicacion, setModoUbicacion] = useState<ModoUbicacion>('pin');
  const [verticesDibujo, setVerticesDibujo] = useState<VerticesDibujo>(VERTICES_DIBUJO_VACIO);
  const [enviando, setEnviando] = useState(false);
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [resultado, setResultado] = useState<ResultadoCargaTipo | null>(null);
  const [errorEnvio, setErrorEnvio] = useState<string | null>(null);

  const mapaRef = useRef<RefMapaNucleo>(null);
  const resultadoRef = useRef<HTMLDivElement>(null);
  const falloRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (errorEnvio) falloRef.current?.focus();
  }, [errorEnvio]);

  useEffect(() => {
    if (resultado) resultadoRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [resultado]);

  function actualizarCarga(cambios: Partial<BorradorCarga>) {
    setCarga((actual) => ({ ...actual, ...cambios }));
    setErrorEnvio(null);
    setErrores((actuales) => {
      const siguientes = { ...actuales };
      for (const campo of Object.keys(cambios)) {
        delete siguientes[campo];
        if (campo === 'origen') {
          if (cambios.origen?.nombre.trim()) delete siguientes.origen_nombre;
          if (cambios.origen?.tipo) delete siguientes.origen_tipo;
        }
      }
      return siguientes;
    });
  }

  function cambiarUbicacion(ubicacion: BorradorCarga['ubicacion']) {
    actualizarCarga({ ubicacion });
  }

  function cambiarModoUbicacion(modo: ModoUbicacion) {
    setModoUbicacion(modo);
    if (modo === 'pin' || modo === 'linea' || modo === 'poligono') {
      setCarga((actual) => ({ ...actual, ubicacion: ubicacionDesdeVertices(modo, verticesDibujo[modo]) }));
    }
    // 'coordenadas' | 'ruta_km' | 'localidad': `SelectorUbicacion` empuja el valor activo en el mismo evento de cambio de pestaña.
  }

  function cambiarVerticesDibujo(modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]) {
    if (enviando) return;
    setVerticesDibujo((actual) => ({ ...actual, [modo]: coordenadas }));
    actualizarCarga({ ubicacion: ubicacionDesdeVertices(modo, coordenadas) });
  }

  async function manejarEnviar() {
    if (enviando || resultado) return;
    const erroresValidacion = validarCarga(carga, instantanea.ahora);
    setErrores(erroresValidacion);
    const cantidad = Object.keys(erroresValidacion).length;
    if (cantidad > 0) {
      const primerCampo = ORDEN_ERRORES.find((campo) => erroresValidacion[campo]);
      if (primerCampo) document.getElementById(ID_POR_ERROR[primerCampo])?.focus();
      anunciar(`El formulario tiene ${cantidad} error${cantidad === 1 ? '' : 'es'}`);
      return;
    }

    setEnviando(true);
    setErrorEnvio(null);
    try {
      const cargaCompleta = convertirParaEnvio(carga);
      const creado = await repositorio.crearCargaManual(cargaCompleta);
      setResultado(creado);
      guardarCargadoPor(carga.cargado_por.trim());
      const parteEvento = creado.evento ? ` · evento #${creado.evento.id}` : '';
      anunciar(`Creado: observación #${creado.observacion.id}${parteEvento} · documento #${creado.documento.id}`);
    } catch (error) {
      // Sin este `catch` el fallo del servidor sólo aparecía en la consola: el
      // formulario quedaba lleno y aparentemente listo, y quien cargó el parte
      // se iba creyendo que lo había guardado. Lo peor que puede hacer esta
      // pantalla es perder un dato en silencio.
      const mensaje = error instanceof Error ? error.message : 'error desconocido';
      setErrorEnvio(mensaje);
      anunciar(`No se pudo guardar la carga: ${mensaje}`);
    } finally {
      setEnviando(false);
    }
  }

  function manejarCargarOtra() {
    setResultado(null);
    setErrores({});
    setErrorEnvio(null);
    setModoUbicacion('pin');
    setVerticesDibujo(VERTICES_DIBUJO_VACIO);
    setCarga((actual) => ({ ...borradorVacio(actual.cargado_por), origen: actual.origen }));
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-[1600px] flex-col gap-5 p-3 sm:p-5">
        <div className="animar-aparecer flex flex-col gap-1 xl:col-span-2">
          <h1 className="text-[22px] font-semibold text-foreground">Carga manual</h1>
          <p className="text-[13px] text-muted-foreground">
            Crea una observación con la misma forma que las automáticas y la guarda en la base, bajo la fuente <span className="dato-mono">manual</span>. Podés adjuntar enlaces, notas y referencias de archivos locales.
          </p>
        </div>

        <div className="flex flex-col gap-5">
          {!resultado && <FormularioCarga
            ahora={instantanea.ahora}
            borrador={carga}
            onCambiar={actualizarCarga}
            onEnviar={manejarEnviar}
            enviando={enviando}
            errores={errores}
            modoUbicacion={modoUbicacion}
            onCambiarModoUbicacion={cambiarModoUbicacion}
            verticesDibujo={verticesDibujo}
            onCambiarVerticesDibujo={cambiarVerticesDibujo}
            onCambiarUbicacion={cambiarUbicacion}
            refMapa={mapaRef}
          />}

          {errorEnvio !== null && (
            <div ref={falloRef} tabIndex={-1} role="alert" className="card-app flex flex-col gap-1 border-(--salud-error) p-4">
              <p className="text-[13px] font-medium text-(--salud-error)">No se pudo guardar la carga</p>
              <p className="dato-mono text-[12px] break-words text-muted-foreground">{errorEnvio}</p>
              {errorEnvio.startsWith('La sesión') && (
                <a className="op-link" target="_blank" rel="noopener" href="/login">Ingresar en otra pestaña</a>
              )}
              <p className="text-[12px] text-muted-foreground">Conservamos los datos en esta pestaña para que puedas reintentar.</p>
            </div>
          )}

          {resultado && (
            <div ref={resultadoRef}>
              <ResultadoCarga resultado={resultado} onOtra={manejarCargarOtra} />
            </div>
          )}
        </div>

      </div>
    </div>
  );
}
