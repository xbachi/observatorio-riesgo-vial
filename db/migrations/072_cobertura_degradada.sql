-- 072_cobertura_degradada.sql
--
-- "SIN DATO" DEJA DE SER INVISIBLE PARA LA INFERENCIA.
--
-- ===========================================================================
-- EL PROBLEMA
-- ===========================================================================
-- `cobertura_fuentes.atraso_ciclos` existe desde la migración 039 y se ve en
-- `cli.py cobertura` y en `/cobertura`: dice cuántos ciclos de su propia
-- frecuencia lleva una fuente sin correr. Nadie lo leía del lado del cálculo.
-- Un tramo cuya única fuente vial lleva diez ciclos sin publicar se calculaba
-- exactamente igual que uno al día: el motor no distinguía **"no pasa nada"**
-- de **"no estamos mirando"**, que es el modo de falla clásico de cualquier
-- observatorio (silent source failure).
--
-- La doctrina del proyecto ya rechaza eso para las alertas —"una ausencia de
-- alerta no autoriza el despacho"— pero hasta hoy no se aplicaba a la
-- cobertura de la amenaza misma.
--
-- ===========================================================================
-- QUÉ HACE Y, SOBRE TODO, QUÉ NO HACE
-- ===========================================================================
-- ⚠️ LA COBERTURA DEGRADADA **DECLARA, NO DECIDE**. Una amenaza marcada tiene
-- EXACTAMENTE el mismo `estado` y la misma `probabilidad` que tendría sin la
-- marca. No hay estado nuevo en `estado_amenaza`, no hay penalidad, no hay
-- bloqueo. Lo único que cambia es que ahora se sabe que ese número se calculó
-- con un ojo cerrado.
--
-- Es el mismo patrón de ABSTENCIÓN DECLARADA que el proyecto ya usa en tres
-- lugares: el `aplicado = false` de los moduladores, `sin_umbral`/`sin_fenomeno`
-- en `core/probabilidad.py`, y `eventos_sin_ubicacion` (commit c1d213a). En
-- todos, el hueco se cuenta en vez de esconderse y ningún número se inventa
-- para taparlo.
--
-- POR QUÉ UNA COLUMNA Y NO UN ESTADO NUEVO: agregar un valor al enum
-- `estado_amenaza` obligaría a tocar `alertas.yaml`, el `orden_estado` de
-- `core/alertas.py`, los umbrales del YAML y todo consumidor que compare
-- estados. Y sería mentira: la amenaza no es "más" ni "menos" que antes, es
-- la MISMA amenaza calculada con menos evidencia disponible. Son dos ejes.
--
-- POR QUÉ NULLABLE Y SIN DEFAULT `false`: `NULL` significa **no evaluado**
-- (toda fila anterior a esta migración), y eso no es lo mismo que "la cobertura
-- estaba sana". Un `NOT NULL DEFAULT false` afirmaría retroactivamente que
-- 47.000 amenazas viejas se calcularon con todas sus fuentes al día, que es
-- justamente el tipo de afirmación que esta migración viene a impedir. Mismo
-- criterio que `composicion` en la 061 y que `exposicion` en la 056.
--
-- POR QUÉ EL DETALLE VA EN `procedencia` Y NO EN UNA TABLA NUEVA: `procedencia`
-- (migración 061) ya es el lugar donde la amenaza dice de qué está hecha. Qué
-- fuentes están atrasadas y cuánto es exactamente eso — un atributo de esta
-- corrida sobre esta amenaza, no una entidad con vida propia. Una tabla nueva
-- agregaría una FK, un índice y un ciclo de vida para guardar entre cero y tres
-- claves de texto por fila.

ALTER TABLE amenazas
    ADD COLUMN IF NOT EXISTS cobertura_degradada boolean;

COMMENT ON COLUMN amenazas.cobertura_degradada IS
    'true = al menos una de las fuentes que alimentan las señales de esta '
    'amenaza lleva más de `cobertura.atraso_maximo_ciclos` ciclos de su propia '
    'frecuencia sin correr (o nunca corrió). NO cambia el estado ni la '
    'probabilidad: la amenaza es la misma, calculada con menos evidencia '
    'disponible. NULL = no evaluado (filas anteriores a la migración 072), que '
    'NO significa "cobertura sana". El detalle —qué fuentes, cuánto atraso, qué '
    'señales y fenómenos alimentan— va en `procedencia->cobertura`.';

-- Índice parcial: la pregunta que se hace siempre es "¿cuáles están marcadas?",
-- nunca "¿cuáles no?". Con la cobertura sana el índice pesa casi nada.
CREATE INDEX IF NOT EXISTS ix_amenazas_cobertura_degradada
    ON amenazas (calculado_en DESC)
 WHERE cobertura_degradada;

-- ---------------------------------------------------------------------------
-- LA MÉTRICA: cuánto de lo que afirmamos se afirmó a ciegas
-- ---------------------------------------------------------------------------
-- Vista y no consulta suelta por la misma razón que `amenazas_por_composicion`
-- (061): es una métrica de madurez del observatorio y tiene que poder mirarse
-- siempre igual. `sin_evaluar` son las anteriores a la 072.
--
-- Se hace JOIN contra `amenazas` en vez de tocar `amenazas_vigentes`: esa vista
-- enumera sus columnas una por una y ya la reescribieron tres migraciones
-- (030, 056, 059). El JOIN por `id` da lo mismo y no la toca.
CREATE OR REPLACE VIEW amenazas_por_cobertura AS
SELECT v.ventana_horas,
       CASE WHEN a.cobertura_degradada IS NULL THEN 'sin_evaluar'
            WHEN a.cobertura_degradada       THEN 'degradada'
            ELSE 'completa'
       END                                                 AS cobertura,
       count(*)                                            AS amenazas,
       count(*) FILTER (WHERE v.estado <> 'INFO')          AS watch_o_peor,
       round(avg(v.probabilidad), 3)                       AS probabilidad_media,
       max(v.probabilidad)                                 AS probabilidad_maxima
  FROM amenazas_vigentes v
  JOIN amenazas a ON a.id = v.id
 GROUP BY 1, 2;

COMMENT ON VIEW amenazas_por_cobertura IS
    'Cuántas amenazas vigentes se calcularon con alguna fuente atrasada, por '
    'ventana. `degradada` NO es un estado peor: es la misma amenaza calculada '
    'con menos evidencia. `sin_evaluar` son las anteriores a la migración 072.';
