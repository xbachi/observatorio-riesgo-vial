# Números de migración sin archivo

Un hueco en la secuencia (`…067, 069…`) es ambiguo por sí solo: puede ser un
número que se saltó y no pasa nada, o una migración que alguien borró del árbol
después de aplicarla en una base. Las dos cosas se ven igual desde afuera, y la
segunda rompe cualquier base nueva sin avisar.

Por eso `cli.py db migrate --check` **falla ante un hueco que no esté declarado
acá**, y esta tabla es la declaración. Una línea por número, con el motivo.

Los seis de abajo se verificaron antes de declararlos, y los seis dan lo mismo:
`git log --all --name-only` no registra **ningún** archivo con esos prefijos en
toda la historia del repo, y `schema_migrations` no tiene ninguna fila con esos
nombres. O sea: números salteados al numerar, no migraciones borradas.

| Número | Motivo |
|---|---|
| 028 | Se saltó al numerar. Nunca existió un archivo con ese prefijo. |
| 032 | Se saltó al numerar. Nunca existió un archivo con ese prefijo. |
| 033 | Se saltó al numerar. Nunca existió un archivo con ese prefijo. |
| 044 | Se saltó al numerar. Nunca existió un archivo con ese prefijo. |
| 068 | Se saltó al numerar. Nunca existió un archivo con ese prefijo. |
| 092 | Reservado durante la Fase 1 del plan A→B para una migración que terminó no haciendo falta: `incidentes_drift` (084) resolvió el caso como vista y el número quedó libre. **Ojo:** el docstring de `sources/siname_eventos/impactos.py` afirmó durante un tiempo que el 092 estaba reservado para agregar `parte_oficial` al enum `origen_impacto` — dos documentos diciendo cosas distintas del mismo número. Eso se hizo en la **133** (2026-08-22) y el docstring se corrigió. El 092 sigue libre, y si alguien lo va a usar tiene que ser para algo nuevo. |

## Cómo agregar uno

Sólo si de verdad hace falta saltear un número (por ejemplo, dos ramas en
paralelo que se reparten el rango de antemano). El caso normal es **no saltear**:
tomar el siguiente número libre. Si el hueco aparece por accidente, se declara
acá con esa palabra —"se saltó al numerar"— y no se inventa una razón que suene
mejor.
