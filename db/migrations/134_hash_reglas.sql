-- 134_hash_reglas.sql
--
-- RASTREO DE REGLAS SIN DEPENDER DE UN NUMERO MANUAL.
--
-- EL PROBLEMA MEDIDO
-- El campo `version_reglas` guardaba un numero que venia del YAML:
-- `config/reglas_probabilidad.yaml:version: "4"`. Si el contenido del YAML
-- cambiaba (pesos, umbrales, cualquier regla) pero nadie subía el numero,
-- la base quedaba sin forma de distinguir qué amenazas se calcularon con qué
-- reglas. Medido: el 2026-08-22 una corrida de 20 h llevó 135.825 amenazas
-- con `version_reglas = "4"` antes y después de un cambio (commit 4f0164c)
-- que alteraba 220 cierres forzados. La base no puede decir qué versión del
-- contenido tenia cada una.
--
-- QUE NO SE HACE: confiar en que alguien se acuerde de incrementar un numero
-- a mano cada vez que toca el YAML. Las dos veces que se olvidó (2026-08-18,
-- 2026-08-22) fue silencioso.
--
-- QUE SE HACE: calcular un HASH corto y estable del contenido efectivo del
-- YAML parseado (no del crudo) y persistirlo junto a `version_reglas`. Dos
-- corridas con el mismo `version: "4"` pero contenido distinto quedan
-- distinguibles para siempre. El hash es determinista (JSON con claves
-- ordenadas, igual patrón que DocumentoCrudo.hash() en el proyecto) y
-- corresponde a la REALIDAD operativa (qué pesos leyó el motor), no a un
-- numero que alguien olvide escribir.

BEGIN;

ALTER TABLE amenazas
    ADD COLUMN IF NOT EXISTS hash_reglas text;

COMMENT ON COLUMN amenazas.hash_reglas IS
    'Hash SHA256 (primeros 16 caracteres hex) del contenido parseado de '
    'reglas_probabilidad.yaml en el momento de la corrida. Junto con '
    'version_reglas (el numero manual del YAML), permite distinguir dos '
    'corridas cuyo YAML tenia el mismo version pero contenido distinto. '
    'Sin esto, un cambio de regla sin incrementar version es silencioso.';

-- Los índices existentes siguen siendo suficientes para consultas de
-- `version_reglas`. El hash es secundario y se consulta siempre junto a
-- `version_reglas`, nunca por ID propio, asi que no merece indice separado.

COMMIT;
