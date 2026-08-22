-- 133_origen_impacto_parte_oficial.sql
--
-- UN PARTE DE UN ORGANISMO NO ES UNA FILA QUE FIRMO ALGUIEN DE ACA.
--
-- EL PROBLEMA MEDIDO (2026-08-22)
-- `impactos` es el catalogo que ata magnitud con consecuencia y el unico insumo
-- del proyecto que no se puede reconstruir. Tiene 268.676 filas y su reparto es
-- el problema entero de la calibracion:
--
--     automatico   268.534   derivadas de nuestros propios `events`
--     corroborado      140   un lote unico importado el 2026-08-19
--     manual             2   lo unico que firmo una persona
--
-- El backtest ya mide la consecuencia: de 4.843 "aciertos", 4.636 (95,7 %) son
-- CIRCULARES -- el pipeline dandose la razon a si mismo. Las unicas etiquetas
-- que no son circulares son las 142 que no dicen `automatico`, y hoy las 140 de
-- organismo y las 2 humanas viven mezcladas bajo el mismo valor.
--
-- POR QUE SEPARARLAS, Y NO ES PROLIJIDAD
-- Son dos poblaciones con propiedades distintas para calibrar:
--   * `corroborado` significa (y siempre significo) "un humano DEL OBSERVATORIO
--     reviso una fila automatica y la firmo". Es nuestra revision, con nuestro
--     criterio y nuestro sesgo.
--   * un parte del formulario SINAME -- Defensa Civil, GNA, Bomberos cargando a
--     mano un evento cerrado -- lo atestigua un TERCERO. No lo corroboro nadie
--     de aca, pero tampoco es una derivacion automatica de una medicion nuestra.
-- Mezclarlas impide medir por separado cuanto vale cada testimonio, que es
-- exactamente la pregunta que una calibracion tiene que poder contestar.
--
-- Esto estaba pendiente desde el importador (`sources/siname_eventos/impactos.py`,
-- marcado ⚑) con la instruccion explicita de implementarlo con `corroborado` por
-- ahora. Se resuelve ahora, con la decision del usuario del 2026-08-22.
--
-- SOBRE EL NUMERO DE ESTA MIGRACION
-- El docstring del importador decia que esto estaba "reservado como migracion
-- 092". `NUMEROS_RESERVADOS.md` decia lo contrario: el 092 se habia reservado
-- para `incidentes_drift`, eso se resolvio como vista en la 084 y el numero
-- quedo LIBRE. Los dos documentos se contradecian. Ademas
-- `core/db.py:migraciones_disponibles()` aplica por ORDEN DE NOMBRE: un archivo
-- `092_*` creado hoy correria despues de la 132 en esta base y antes de la 093
-- en una reconstruccion desde cero, o sea dos secuencias distintas para el mismo
-- esquema. Por eso va al 133 y el 092 sigue libre. El docstring se corrigio.
--
-- QUE **NO** HACE: no reclasifica las 140 filas que ya existen. Quedan como
-- `corroborado` hasta que se decida moverlas, y esa decision necesita ver
-- cuantas son de organismo, que es un numero que todavia no esta medido. Una
-- migracion que reescribe verdad de campo "porque tiene sentido" es justo lo que
-- esta tabla no tolera.

ALTER TYPE origen_impacto ADD VALUE IF NOT EXISTS 'parte_oficial';

-- La firma pasa a ser obligatoria TAMBIEN para `parte_oficial`: el sentido del
-- valor nuevo es saber QUIEN atestiguo y CUANDO, asi que una fila sin
-- `verificado_en` seria un parte de nadie. El CHECK viejo sólo cubria
-- `corroborado` y por lo tanto el valor nuevo habria entrado sin ninguna regla
-- de firma -- se verifico contra el esquema antes de escribir esto, no se supuso.
--
-- Se compara por `::text` y no con el literal del enum a proposito: Postgres
-- prohibe usar un valor de enum recien agregado en la MISMA transaccion que lo
-- agrego ("unsafe use of new value of enum type"), y el runner corre cada
-- migracion en una transaccion propia (`core/db.py:aplicar_migraciones`). El
-- cast a texto evita el literal y deja las dos cosas en un solo archivo.
ALTER TABLE impactos DROP CONSTRAINT IF EXISTS impactos_corroborado_firmado;
ALTER TABLE impactos ADD CONSTRAINT impactos_corroborado_firmado
    CHECK (
        origen::text NOT IN ('corroborado', 'parte_oficial')
        OR verificado_en IS NOT NULL
    );

COMMENT ON CONSTRAINT impactos_corroborado_firmado ON impactos IS
    'Toda fila atestiguada -- por un humano del observatorio (`corroborado`) o '
    'por un organismo externo (`parte_oficial`) -- tiene que decir cuando. Una '
    'etiqueta no circular sin firma no se puede auditar despues.';
