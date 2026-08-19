interface TituloBloqueProps {
  children: React.ReactNode;
}

/** Título de bloque: la jerarquía la da el tamaño y el aire, no una línea divisoria
 * (mismo patrón que `nucleo/ficha/titulo-bloque.tsx`, duplicado a propósito para no cruzar el límite de scope entre pantallas). */
export function TituloBloque({ children }: TituloBloqueProps) {
  return <h2 className="text-[14px] font-semibold text-foreground">{children}</h2>;
}
