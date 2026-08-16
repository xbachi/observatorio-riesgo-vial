-- Correlacion entre señales: `fenomeno` y `rol` en la evidencia de cada amenaza.
--
-- POR QUE EXISTE ESTA MIGRACION
-- Hasta ahora `amenaza_evidencia` decia QUE señal aporto y CUANTO, pero no de
-- que hablaba ni desde donde lo miraba. Sin esos dos ejes no habia forma de ver
-- —ni en la pantalla ni en SQL— que `clima_nieve` y `alerta_smn` eran el MISMO
-- fenomeno visto dos veces, que es justo lo que hacia que el motor los sumara
-- como evidencia independiente e inflara la probabilidad (tramo 13165, RP431
-- CALINGASTA: 0,607 donde la evidencia sostenia 0,550).
--
-- Desde `reglas_probabilidad.yaml` v3 el motor combina por MAXIMO dentro de un
-- fenomeno y por noisy-OR entre fenomenos, y aplica un factor segun cuantos
-- ROLES independientes lo corroboran. Estas dos columnas son ese calculo hecho
-- consultable: "cuantas amenazas WATCH+ estan sostenidas por mas de un rol" es
-- la pregunta que separa una alerta creible de una que se ignora, y hasta ahora
-- habia que reconstruirla a mano desde el jsonb.
--
-- POR QUE `text` Y NO UN ENUM. El resto del esquema usa enums de Postgres para
-- los vocabularios cerrados (tipo_evento, severidad, estado_evento...), y esos
-- son del DOMINIO. Estos dos no: salen del bloque `correlacion` de
-- `reglas_probabilidad.yaml`, que es configuracion editable a mano y parte del
-- modelo, no del mundo. Congelarlos en un enum obligaria a una migracion cada
-- vez que alguien agrega un fenomeno al YAML —y el YAML esta pensado para que
-- se lo toque— y peor: un valor nuevo haria fallar la INSERCION de la corrida
-- entera en vez de aparecer como un valor nuevo en una consulta.
--
-- NULL es un valor con significado y no un hueco: quiere decir "este aporte no
-- describe ningun fenomeno". La tasa base historica del tramo, un cierre
-- confirmado por autoridad y una alerta de temperatura extrema no son lecturas
-- de un fenomeno vial, y por eso el motor los sigue tratando como evidencia
-- independiente. Ponerles un fenomeno inventado seria afirmar una correlacion
-- que nadie sostiene.
--
-- Las filas viejas quedan en NULL a proposito: se calcularon con la v2, que no
-- tenia estos ejes. Rellenarlas con el mapeo de hoy seria reescribir la
-- historia de una regla que en ese momento no existia, y `amenazas` es la serie
-- de predicciones con la que despues hay que backtestear.

ALTER TABLE amenaza_evidencia
    ADD COLUMN IF NOT EXISTS fenomeno text,
    ADD COLUMN IF NOT EXISTS rol      text;

COMMENT ON COLUMN amenaza_evidencia.fenomeno IS
    'De que habla el aporte: lluvia | viento | nieve | visibilidad | crecida | '
    'bloqueo | conflicto. NULL = no describe ningun fenomeno (tasa base, cierre '
    'confirmado, alerta de temperatura extrema) y por eso se combina como '
    'evidencia independiente. Dentro de un mismo fenomeno el motor toma el '
    'MAXIMO, no noisy-OR: dos señales del mismo fenomeno son la misma cosa '
    'medida dos veces. El mapeo vive en `correlacion` de '
    'ingest/config/reglas_probabilidad.yaml.';

COMMENT ON COLUMN amenaza_evidencia.rol IS
    'Desde donde se mira el fenomeno: `pronostico` (va a pasar), `observacion` '
    '(un instrumento lo esta midiendo) o `reporte` (alguien en el terreno dice '
    'que esta pasando). Dos roles distintos sobre el mismo fenomeno lo '
    'CORROBORAN y el motor sube su aporte; un pronostico solo, ya en curso y '
    'sin respaldo de ningun otro rol, lo baja. NULL en las filas anteriores a '
    'la v3 de las reglas, que no tenia este eje.';

-- Consulta objetivo: "de las amenazas de esta corrida, cuales estan sostenidas
-- por mas de un rol". Se filtra por rol no nulo para no recorrer la historia
-- v2, que es la mayor parte de la tabla y no puede responder la pregunta.
CREATE INDEX IF NOT EXISTS ix_amenaza_evidencia_fenomeno_rol
    ON amenaza_evidencia (fenomeno, rol)
    WHERE fenomeno IS NOT NULL;
