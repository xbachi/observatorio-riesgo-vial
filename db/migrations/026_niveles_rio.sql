-- niveles_rio: telemetria de nivel/caudal/lluvia de estaciones hidrologicas
-- aguas arriba del tramo argentino.
--
-- POR QUE EXISTE
-- Las cabeceras del Parana, el Uruguay y el Paraguay estan en Brasil. Cuando la
-- crecida llega a territorio argentino ya entro: el INA la mide cuando ya esta
-- adentro. ANA (Agencia Nacional de Aguas, Brasil) la mide DIAS antes de que
-- cruce. Una lectura de Iraí sobre el Uruguay anticipa 2-3 dias lo que va a
-- pasar en la RN14; una de Porto Murtinho sobre el Paraguay anticipa ~7 dias lo
-- que va a pasar en la RN11. Todo lo demas que ingerimos anticipa horas; esto
-- anticipa dias.
--
-- QUE **NO** ES
-- Estas filas NO son eventos ni observaciones, igual que `weather_samples`: son
-- mediciones de una serie temporal. Nadie "reporto" que la RN14 esta cortada;
-- un limnimetro dice que el rio esta a 700 cm. Convertir eso en un hecho vial
-- es trabajo del motor de probabilidad (otra etapa), que va a LEER esta tabla.
-- Por eso no hay `event_id`, ni `tipo_evento`, ni vigencia: no hay hecho
-- reportado que consolidar ni contra el cual deduplicar.
--
-- ORIGEN
-- Servicio legacy SOAP/XML de ANA sobre HTTP GET:
--   https://telemetriaws1.ana.gov.br/ServiceANA.asmx/DadosHidrometeorologicos
-- Cadencia 15 min, latencia observada ~30 min. Ver ingest/sources/ana/FUENTE.md
-- para el contrato, la baja anunciada del servicio y el tramite pendiente.

CREATE TABLE IF NOT EXISTS niveles_rio (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    codigo_estacion  text NOT NULL,
    nombre_estacion  text,
    rio              text,
    pais             text NOT NULL DEFAULT 'BR',
    nivel_cm         numeric(10, 2),
    caudal_m3s       numeric(12, 2),
    lluvia_mm        numeric(8, 2),
    medido_en        timestamptz NOT NULL,
    capturado_en     timestamptz NOT NULL DEFAULT now(),
    geom             geography(POINT, 4326),
    UNIQUE (codigo_estacion, medido_en)
);

-- La consulta natural es "ultimas N horas de la estacion X" para ver tendencia:
-- la serie ordenada descendente por estacion es el unico acceso que importa.
CREATE INDEX IF NOT EXISTS ix_niveles_rio_estacion_medido_en
    ON niveles_rio (codigo_estacion, medido_en DESC);

-- Para barrer "que estaciones se movieron en las ultimas 24 h" sin recorrer
-- toda la serie historica de cada una.
CREATE INDEX IF NOT EXISTS ix_niveles_rio_medido_en
    ON niveles_rio (medido_en DESC);

COMMENT ON TABLE niveles_rio IS
    'Telemetria hidrologica de estaciones aguas arriba (hoy ANA Brasil). Son '
    'MEDICIONES de una serie temporal, no hechos reportados: no generan '
    'observations ni events. Las lee el motor de probabilidad de crecida. '
    'Ver ingest/sources/ana/FUENTE.md y ingest/config/estaciones_hidro.yaml.';

COMMENT ON COLUMN niveles_rio.codigo_estacion IS
    'Codigo de la estacion en el catalogo del operador (ANA usa 8 digitos, '
    'ej. 77150000 = Uruguaiana). Es la identidad estable de la serie.';
COMMENT ON COLUMN niveles_rio.nombre_estacion IS
    'Nombre legible, copiado del YAML de configuracion. Redundante a proposito: '
    'evita un join para leer la serie y sobrevive si la estacion se da de baja.';
COMMENT ON COLUMN niveles_rio.rio IS
    'Rio sobre el que mide (RIO URUGUAI, RIO PARAGUAI, ...). Metadato: la '
    'relacion estacion -> rutas argentinas afectadas vive en el YAML.';
COMMENT ON COLUMN niveles_rio.pais IS
    'Pais donde esta la estacion (ISO-2). Hoy siempre BR: el valor de esta '
    'tabla es justamente que la medicion sea de AGUAS ARRIBA, fuera del pais.';
COMMENT ON COLUMN niveles_rio.nivel_cm IS
    'Nivel del rio en cm sobre el cero de la regla de ESA estacion. OJO: el '
    'cero es local y arbitrario, asi que el valor absoluto no es comparable '
    'entre estaciones. Lo que informa es la TENDENCIA de la propia serie.';
COMMENT ON COLUMN niveles_rio.caudal_m3s IS
    'Caudal en m3/s si la estacion lo publica. En ANA suele venir derivado de '
    'la curva de descarga, no medido: nivel_cm es el dato mas confiable.';
COMMENT ON COLUMN niveles_rio.lluvia_mm IS
    'Lluvia acumulada en el intervalo que informa la estacion (mm).';
COMMENT ON COLUMN niveles_rio.medido_en IS
    'Instante de la medicion, no de la captura. El servicio legacy de ANA '
    'devuelve la hora SIN zona: se interpreta como hora de Brasilia (UTC-3) y '
    'se guarda en UTC. Ver ingest/sources/ana/FUENTE.md, seccion Zona horaria.';
COMMENT ON COLUMN niveles_rio.capturado_en IS
    'Cuando la bajamos nosotros. medido_en - capturado_en es la latencia real '
    'de la fuente, que es una de las metricas del observatorio.';
COMMENT ON COLUMN niveles_rio.geom IS
    'Punto de la estacion (lat/lon del catalogo del operador). Nullable: si el '
    'catalogo no trae coordenadas la serie sigue siendo util.';

-- Alta de la fuente. Idempotente: en una base nueva ya la siembra
-- 010_seed_sources.sql y aca no hace nada (mismo patron que 016/017).
INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('ana', 'ANA Brasil - Telemetria hidrologica (nivel de rio)', 'api', 'oficial',
     'https://telemetriaws1.ana.gov.br/ServiceANA.asmx',
     -- Sin corredores: las rutas que anticipa (RN11, RN12, RN14) estan fuera de
     -- c1/c2/c3. No itera corredores, corre una vez por ciclo.
     -- 60 min: la estacion mide cada 15 min, pero cada corrida pide una ventana
     -- de dias y hace upsert, asi que bajar mas seguido no agrega informacion.
     '{}', 60, true,
     'Estaciones aguas arriba en Brasil. Escribe en niveles_rio (mediciones, no '
     'eventos): no genera observations ni events. Servicio legacy con baja '
     'anunciada. Ver ingest/sources/ana/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
