'use client';

import { useEffect, useRef, useState } from 'react';

import { anunciar } from '@/components/nucleo/cascara/anunciador';
import type { RefMapaNucleo } from '@/components/nucleo/mapa';
import { repositorio, TAXONOMIA_POR_TIPO, useInstantanea } from '@/data';
import type { CargaManual, Posicion, ResultadoCarga as ResultadoCargaTipo } from '@/data';

import { FormularioCarga } from './formulario-carga';
import { MapaCarga } from './mapa-carga';
import { ResultadoCarga } from './resultado-carga';
import { ResumenPrevio } from './resumen-previo';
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
    ocurrido_desde: borrador.ocurrido_desde ? new Date(borrador.ocurrido_desde).toISOString() : null,
    ocurrido_hasta: borrador.ocurrido_hasta ? new Date(borrador.ocurrido_hasta).toISOString() : null,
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
  const [cargadoPorInicial] = useState(leerCargadoPorGuardado);
  const [carga, setCarga] = useState<BorradorCarga>(() => borradorVacio(cargadoPorInicial));
  const [modoUbicacion, setModoUbicacion] = useState<ModoUbicacion>('pin');
  const [verticesDibujo, setVerticesDibujo] = useState<VerticesDibujo>(VERTICES_DIBUJO_VACIO);
  const [enviando, setEnviando] = useState(false);
  const [errores, setErrores] = useState<Record<string, string>>({});
  const [resultado, setResultado] = useState<ResultadoCargaTipo | null>(null);

  const mapaRef = useRef<RefMapaNucleo>(null);
  const resultadoRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (resultado) resultadoRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }, [resultado]);

  function actualizarCarga(cambios: Partial<BorradorCarga>) {
    setCarga((actual) => ({ ...actual, ...cambios }));
  }

  function cambiarUbicacion(ubicacion: BorradorCarga['ubicacion']) {
    setCarga((actual) => ({ ...actual, ubicacion }));
  }

  function cambiarModoUbicacion(modo: ModoUbicacion) {
    setModoUbicacion(modo);
    if (modo === 'pin' || modo === 'linea' || modo === 'poligono') {
      setCarga((actual) => ({ ...actual, ubicacion: ubicacionDesdeVertices(modo, verticesDibujo[modo]) }));
    }
    // 'coordenadas' | 'ruta_km' | 'localidad': `SelectorUbicacion` empuja el valor activo en el mismo evento de cambio de pestaña.
  }

  function cambiarVerticesDibujo(modo: 'pin' | 'linea' | 'poligono', coordenadas: Posicion[]) {
    setVerticesDibujo((actual) => ({ ...actual, [modo]: coordenadas }));
    setCarga((actual) => ({ ...actual, ubicacion: ubicacionDesdeVertices(modo, coordenadas) }));
  }

  async function manejarEnviar() {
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
    try {
      const cargaCompleta = convertirParaEnvio(carga);
      const creado = await repositorio.crearCargaManual(cargaCompleta);
      setResultado(creado);
      guardarCargadoPor(carga.cargado_por.trim());
      const parteEvento = creado.evento ? ` · evento #${creado.evento.id}` : '';
      anunciar(`Creado: observación #${creado.observacion.id}${parteEvento} · documento #${creado.documento.id}`);
    } finally {
      setEnviando(false);
    }
  }

  function manejarCargarOtra() {
    setResultado(null);
    setErrores({});
    setModoUbicacion('pin');
    setVerticesDibujo(VERTICES_DIBUJO_VACIO);
    setCarga((actual) => ({ ...borradorVacio(actual.cargado_por), origen: actual.origen }));
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto grid max-w-[1600px] grid-cols-1 gap-5 p-5 xl:grid-cols-[minmax(0,1fr)_480px]">
        <div className="animar-aparecer flex flex-col gap-1 xl:col-span-2">
          <h1 className="text-[22px] font-semibold text-foreground">Carga manual</h1>
          <p className="text-[13px] text-muted-foreground">Crea una observación con la misma forma que las automáticas; queda persistida en esta sesión (fixtures).</p>
        </div>

        <div className="flex flex-col gap-5">
          <FormularioCarga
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
          />

          {resultado && (
            <div ref={resultadoRef}>
              <ResultadoCarga resultado={resultado} onOtra={manejarCargarOtra} />
            </div>
          )}
        </div>

        <div className="animar-escalonado flex flex-col gap-5 xl:sticky xl:top-5 xl:self-start">
          <MapaCarga ubicacion={carga.ubicacion} modo={modoUbicacion} verticesDibujo={verticesDibujo} onCambioDibujo={cambiarVerticesDibujo} refMapa={mapaRef} />
          <ResumenPrevio borrador={carga} ahora={instantanea.ahora} />
        </div>
      </div>
    </div>
  );
}
