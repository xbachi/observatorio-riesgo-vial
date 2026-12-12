import { redirect } from "next/navigation";
import { PortadaTerritorial } from "@/components/territorio/portada";
import { catalogoTerritorial, situacionTerritorial } from "@/lib/territorio/consulta";
import { FiltroInvalido, leerFiltros } from "@/lib/territorio/filtros";
import { FILTROS_INICIALES } from "@/data/territorio";
import "@/components/territorio/territorio.css";

export const dynamic = "force-dynamic";
export const metadata = { title: "Situación vial · Observatorio de Riesgo Vial" };

const ANTERIORES = ["evento", "corredor", "ruta", "tipo", "naturaleza", "severidad", "estado",
  "desde", "hasta", "confianza", "futuros"];

export default async function SituacionVial({
  searchParams,
}: { searchParams: Promise<Record<string, string | string[] | undefined>> }) {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(await searchParams)) {
    if (typeof v === "string") params.set(k, v);
    else v?.forEach((valor) => params.append(k, valor));
  }
  // Conservar los marcadores del listado anterior, incluidas las fechas y
  // su ficha en profundidad. Provincia es común a ambos, se abre en el mapa.
  if (ANTERIORES.some((k) => params.has(k))) redirect(`/feed?${params}`);

  let filtros = FILTROS_INICIALES;
  try {
    filtros = leerFiltros(params);
  } catch (error) {
    if (!(error instanceof FiltroInvalido)) throw error;
    // El cliente muestra el error concreto. Nunca sustituir un filtro inválido
    // por el país entero sin avisar.
  }
  const [situacion, catalogo] = await Promise.allSettled([
    situacionTerritorial(filtros), catalogoTerritorial(),
  ]);
  return (
    <PortadaTerritorial inicial={situacion.status === "fulfilled" ? situacion.value : null}
      filtrosIniciales={filtros} catalogo={catalogo.status === "fulfilled" ? catalogo.value : null} />
  );
}
