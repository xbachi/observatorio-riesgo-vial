-- 065_fuente_dnv_obras.sql
--
-- Alta de `dnv_obras`: obras en ejecucion de la Direccion Nacional de
-- Vialidad, capa WFS 2.0 publica `dnv:Obras_en_ejecución` del GeoServer del
-- SIG Vial (el mismo servidor del que salen las anclas de la migracion 062).
--
-- ===========================================================================
-- QUE TAPA
-- ===========================================================================
-- Hasta hoy el fenomeno `bloqueo` solo entraba cuando el corte YA estaba
-- pasando (TomTom, estado de rutas de la DNV, medios). Una obra en ejecucion
-- es un bloqueo parcial de larga duracion que la autoridad vial publica con
-- traza y progresivas: es la primera entrada de `bloqueo` que no depende de
-- que alguien reporte un corte. Entra como evento `tipo = obra` (peso 0,10 en
-- reglas_probabilidad.yaml: casi toda obra deja un carril).
--
-- Verificado el 2026-08-16: 82 features MultiLineString 3D, 33 codigos de
-- ruta, 19 distritos. Campos: id_registro (PK), distrito, ruta, id_sigo, pki,
-- pkf, obra, areas, tramo, seccion, km, tipo_obra, tareas_ejec (NULL en las
-- 82), bbox, color_hex.
--
-- ===========================================================================
-- LA CAPA NO TRAE FECHAS: `observada` CON LOS EJES EN NULL
-- ===========================================================================
-- `DescribeFeatureType` no tiene ningun campo de fecha (ni inicio ni fin
-- previsto ni ultima edicion). ocurrido_desde/hasta, publicado_en y
-- vigencia_* van en NULL y no se inventan. Lo que la capa SI afirma, en su
-- nombre y en su titulo ("Obras en ejecucion 2026"), es que la obra esta en
-- curso: por eso `naturaleza_ventana = observada` y no `desconocida` (que
-- diria que no sabemos si es anuncio o hecho) ni `anunciada` (que afirmaria
-- un futuro que la capa no publica).
--
-- Consecuencia honesta: esta fuente NO llena la celda bloqueo x pronostico
-- del tablero fenomeno x rol. En este GeoServer no hay capa de obras
-- proyectadas/licitadas con fecha de inicio (19 capas, ninguna futura).
--
-- ===========================================================================
-- IDENTIDAD
-- ===========================================================================
-- `id_externo = id_registro` => `clave_estable = dnv_obras:<id_registro>`.
-- Es la PK de la capa (el gml:id es Obras_en_ejecución.<id_registro>). El
-- `id_sigo` (id de la obra en el SIGO de la DNV) NO es unico: 44 valores para
-- 82 features, porque una obra SIGO se publica partida en tramos/secciones.
--
-- ===========================================================================
-- CICLO DE VIDA: SNAPSHOT + LATIDO, Y POR QUE 240 MIN Y NO DIARIA
-- ===========================================================================
-- El runner dedupea documentos por `contenido_hash` y la capa cambia poco: un
-- snapshot identico no genera observaciones, y sin observaciones nuevas
-- `marcar_vencidos` cierra el evento a las 6 h (vigencia_hasta NULL y sin
-- reporte). Una obra que dura meses no puede depender de que la capa cambie.
-- La fuente emite por corrida (a) el snapshot, ordenado por id_registro y sin
-- los campos volatiles de GeoServer (`timeStamp`...) para que el hash solo
-- cambie con las obras, y (b) un documento de LATIDO de ~3 KB con la hora y
-- las claves vigentes, cuyo `persistir_extra` refresca `ultima_actualizacion`
-- de los eventos que siguen en la capa, reabre los `vencido` que siguen en la
-- capa (scheduler caido) y cierra los activos que desaparecieron (salvo capa
-- vacia: se asume falla del servidor). La cadencia es de 240 min porque la
-- regla de silencio es de 6 h y no se toca por una fuente: 4 h deja una
-- corrida fallida de margen. Son 6 GET de 1,2 MB por dia.
--
-- NO crea tabla ni indice: hecho reportado por el pipeline normal
-- (`observations` -> `events`), y el cierre por ausencia consulta
-- `events.clave_estable LIKE 'dnv_obras:%'` con `estado = 'activo'` sobre una
-- columna ya UNIQUE (migracion 038).
--
-- Ver ingest/sources/dnv_obras/FUENTE.md.

INSERT INTO sources (clave, nombre, tipo, categoria_confianza, url_base,
                     corredores, frecuencia_minutos, activa, notas)
VALUES
    ('dnv_obras',
     'DNV - Obras en ejecucion (SIG Vial, WFS)',
     'api', 'oficial',
     'https://sigvial.vialidad.gob.ar/geoserver/dnv/ows',
     '{}', 240, true,
     'Capa WFS 2.0 publica dnv:Obras_en_ejecución del GeoServer de la DNV. '
     'Eventos tipo obra con traza (linea 3D, se guarda 2D) y progresivas '
     'pki/pkf; ruta con el mismo parser que las anclas de la migracion 062. '
     'La capa NO trae fechas: ocurrido_*, publicado_en y vigencia_* quedan '
     'NULL; naturaleza_ventana = observada porque la capa afirma que la obra '
     'esta en curso. Identidad: id_registro (PK de la capa; id_sigo no es '
     'unico). Emite un documento de latido por corrida para que un snapshot '
     'identico no deje vencer las obras por silencio; cadencia 240 min por la '
     'regla de 6 h. Ver ingest/sources/dnv_obras/FUENTE.md.')
ON CONFLICT (clave) DO NOTHING;
