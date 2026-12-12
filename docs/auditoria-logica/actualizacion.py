"""Ensayo destructible y local de la transición desde el esquema anterior.

Desde ingest, con DATABASE_URL apuntando a observatorio_actualizacion recién
creada: PYTHONPATH=. .venv/bin/python ../docs/auditoria-logica/actualizacion.py
"""
from unittest.mock import patch

from core import db


def version_anterior():
    with db.obtener_conexion() as c:
        if c.info.host not in ("localhost", "127.0.0.1", "::1") or c.info.dbname != "observatorio_actualizacion":
            raise RuntimeError("Solo se admite observatorio_actualizacion en localhost")
        if c.execute("SELECT to_regclass('schema_migrations') IS NOT NULL AS existe").fetchone()["existe"]:
            raise RuntimeError("Se necesita una base nueva")
    antiguos = [p for p in db.migraciones_disponibles() if int(p.name.split("_")[0]) <= 145]
    with patch.object(db, "migraciones_disponibles", return_value=antiguos):
        aplicadas = db.aplicar_migraciones()
        assert len(aplicadas) == 139 and aplicadas[-1].startswith("145_")
    print("Esquema 145, 139 migraciones")


def poblar():
    with db.obtener_conexion() as c:
        if c.info.host not in ("localhost", "127.0.0.1", "::1") or c.info.dbname != "observatorio_actualizacion":
            raise RuntimeError("Solo se admite observatorio_actualizacion en localhost")
        assert len(db.migraciones_aplicadas(c)) == 139
        assert not c.execute("SELECT 1 FROM red_vial LIMIT 1").fetchone()
        c.execute("""
            INSERT INTO red_vial(ruta,km_desde,km_hasta,jurisdiccion,provincia,origen,geom,km_oficial)
            VALUES ('RN9',330,340,'nacional','Santa Fe','prueba',
                    'SRID=4326;LINESTRING(-60.66 -32.93,-60.76 -32.91)',true);
            INSERT INTO amenazas(tramo_id,ventana_horas,calculado_en,desde,hasta,probabilidad,
                                 estado,version_reglas)
            SELECT id,h,now()-interval '2 hours',now()-interval '2 hours',
                   now()-interval '2 hours'+make_interval(hours=>h),0.72,'WARNING','previa'
              FROM red_vial CROSS JOIN unnest(ARRAY[12,24]) h;
            INSERT INTO alertas(clave,calculado_en,ventana_horas,estado,motivo,ruta,km_desde,
                km_hasta,tramos,tramo_id,amenaza_id,probabilidad_max,desde,hasta,expira_en,
                version_reglas,cuerpo)
            SELECT 'prueba-'||id,calculado_en,ventana_horas,estado,'ascenso','RN9',330,340,1,
                   tramo_id,id,probabilidad,desde,hasta,hasta,'previa','{}' FROM amenazas;
            INSERT INTO alerta_amenaza(alerta_id,amenaza_id,tramo_id)
            SELECT id,amenaza_id,tramo_id FROM alertas;
            -- En la versión vieja, la web guardaba un JSON serializado como
            -- texto. La segunda fila reproduce un testimonio manual sin vínculo.
            INSERT INTO impactos(tramo_id,desde,hasta,origen,fenomeno,consecuencia,detalle)
            SELECT a.tramo_id,now()-n*interval '1 minute',now(),'manual','lluvia','corte_total',
                   to_jsonb(jsonb_build_object('alerta_id',a.id,'evidencia','control previo')::text)
              FROM alertas a CROSS JOIN generate_series(1,2) n WHERE a.ventana_horas=24;
            INSERT INTO alerta_respuestas(alerta_id,respondido_por,decision,que_paso,nota,impacto_id)
            SELECT id,'Turno previo','demora','corte_total','Parte guardado',(SELECT min(id) FROM impactos)
              FROM alertas WHERE ventana_horas=24;
            -- Reclasificación de avisos reconocibles, con controles de tipo
            -- vial, revisión humana y texto insuficiente.
            INSERT INTO events(tipo,clave_estable,estado,naturaleza_ventana,revisado_por_humano,
                               primera_vez_visto,ultima_actualizacion,publicado_en)
            SELECT 'agua_sobre_calzada',clave,'vencido',nat::naturaleza_ventana,humano,
                   '2026-07-01 08:00Z','2026-07-01 08:00Z','2026-07-01 09:00Z'
              FROM (VALUES
                ('smn_cap:tormenta','pronosticada',false),
                ('smn_alertas:10:37:2026-07-01','pronosticada',false),
                ('shn:crecida','pronosticada',false),
                ('smn_cap:humano','pronosticada',true),
                ('smn_cap:ambiguo','pronosticada',false),
                ('vialidad_nacional:vial','observada',false)
              ) t(clave,nat,humano);
            INSERT INTO observations(source_id,event_id,tipo,causa,descripcion_original,id_externo,
                        extraido_por,naturaleza_ventana,ocurrido_desde,publicado_en,creado_en)
            SELECT s.id,e.id,e.tipo,
                   CASE WHEN e.clave_estable<>'smn_cap:ambiguo' THEN 'Tormentas' END,
                   'Testigo de la migración',substr(e.clave_estable,length(s.clave)+2),
                   'regla',e.naturaleza_ventana,'2026-07-01 11:00Z',e.publicado_en,e.primera_vez_visto
              FROM events e JOIN sources s ON starts_with(e.clave_estable,s.clave||':');
            -- El tramo está en el hueco, lejos del borde del área externa.
            -- El CAP de prueba repite el primer punto de ambos anillos y
            -- dibuja por error un segmento entre los dos.
            INSERT INTO zonas_smn(id_smn,nombre,geom) VALUES
              (80101,'Área de ensayo',ST_Multi(ST_GeomFromText(
               'POLYGON((-62 -34,-59 -34,-59 -32,-62 -32,-62 -34),(-61 -33.2,-61 -32.5,-60.4 -32.5,-60.4 -33.2,-61 -33.2))',4326)));
            UPDATE events SET geom='SRID=4326;POLYGON((-62 -34,-59 -34,-59 -32,-62 -32,-62 -34,
                -61 -33.2,-61 -32.5,-60.4 -32.5,-60.4 -33.2,-61 -33.2,-62 -34))'
             WHERE clave_estable IN ('smn_cap:tormenta','smn_cap:humano');
            UPDATE observations o SET geom=e.geom FROM events e WHERE e.id=o.event_id AND e.geom IS NOT NULL;
        """)
        return c.execute("SELECT id,alerta_id,impacto_id FROM alerta_respuestas").fetchone()


def verificar(previa):
    aplicadas = db.aplicar_migraciones()
    assert [nombre[:3] for nombre in aplicadas[:11]] == [str(i) for i in range(146,157)]
    assert not db.aplicar_migraciones() and not db.revisar_migraciones()
    with db.obtener_conexion() as c:
        assert c.execute("SELECT id,alerta_id,impacto_id FROM alerta_respuestas").fetchone() == previa
        informes = c.execute("""
            SELECT e.clave_estable,e.tipo,o.tipo AS observacion,e.ultima_actualizacion=o.creado_en AS igual
            FROM events e JOIN observations o ON o.event_id=e.id
        """).fetchall()
        assert {r["clave_estable"]: r["tipo"] for r in informes} == {
            "smn_cap:tormenta": "tormenta", "smn_alertas:10:37:2026-07-01": "lluvia",
            "shn:crecida": "crecida", "smn_cap:humano": "agua_sobre_calzada",
            "smn_cap:ambiguo": "agua_sobre_calzada", "vialidad_nacional:vial": "agua_sobre_calzada",
        }
        areas = c.execute("""
            SELECT e.clave_estable, o.zona_recuperada_smn, ST_IsValid(e.geom::geometry,0) AS valida,
                   ST_IsValid(o.contorno_cap_original::geometry,0) AS original,
                   ST_AsBinary(e.geom)=ST_AsBinary(o.geom) AS iguales
            FROM events e JOIN observations o ON o.event_id=e.id
            WHERE e.clave_estable IN ('smn_cap:tormenta','smn_cap:humano') ORDER BY 1
        """).fetchall()
        humano, automatico = areas
        assert humano["iguales"] and humano["original"] is None and not humano["valida"]
        assert automatico["valida"] and automatico["iguales"] and automatico["original"] is False
        assert automatico["zona_recuperada_smn"] == 80101
        assert not c.execute("""SELECT 1 FROM evento_tramo m JOIN events e ON e.id=m.event_id
                                 WHERE e.clave_estable='smn_cap:tormenta'""").fetchone()
        assert all(r["observacion"] == r["tipo"] and r["igual"] for r in informes)
        assert c.execute("SELECT count(*) AS n FROM event_revisiones WHERE motivo='reproceso'").fetchone()["n"] == 3
        assert c.execute("SELECT clave_estable FROM hechos_viales_evaluables").fetchall() == [
            {"clave_estable": "vialidad_nacional:vial"}
        ]
        assert not c.execute("SELECT 1 FROM primera_ventana_informada").fetchone()
        assert not c.execute("SELECT 1 FROM amenazas_vigentes").fetchone()
        assert c.execute("SELECT count(*) AS n FROM amenazas").fetchone()["n"] == 2
        assert c.execute("SELECT count(*) AS n FROM alertas_con_respuesta").fetchone()["n"] == 2
        q = c.execute("SELECT alerta_id,detalle,observado_desde,inicio_confirmado FROM impactos WHERE id=%s",
                      (previa["impacto_id"],)).fetchone()
        assert q["alerta_id"] == previa["alerta_id"] and q["detalle"]["evidencia"] == "control previo"
        assert not q["inicio_confirmado"] and q["observado_desde"] is None
        assert c.execute("SELECT count(*) AS n FROM testimonios_a_revisar WHERE posible_duplicado").fetchone()["n"] == 2
        assert c.execute("SELECT count(*) AS n FROM impactos WHERE alerta_id IS NULL").fetchone()["n"] == 1
        respuesta = c.execute("""SELECT * FROM registrar_respuesta_alerta(%s,'demora','Turno nuevo',
                              'corte_parcial','Se amplió el parte')""", (previa["alerta_id"],)).fetchone()
        assert respuesta["impacto_id"] == previa["impacto_id"]
        assert c.execute("SELECT count(*) AS n FROM impactos").fetchone()["n"] == 2
        c.rollback()
    print("Actualización y repetición correctas. Historial conservado y posibles duplicados separados.")


if __name__ == "__main__":
    version_anterior()
    verificar(poblar())
