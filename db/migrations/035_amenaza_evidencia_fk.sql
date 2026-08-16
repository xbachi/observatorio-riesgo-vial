-- 035: arregla las FK de amenaza_evidencia, que rompian `cli.py reprocess`.
--
-- `runner.reprocesar_raw_document` borra las observations del documento y las
-- vuelve a crear a partir del crudo. Con las FK de la migracion 030 sin accion
-- de borrado, ese DELETE fallaba con ForeignKeyViolation y `reprocess` quedo
-- roto para todo el repo.
--
-- Se elige SET NULL y no CASCADE a proposito. Una amenaza es el registro
-- historico de una inferencia: "en el momento T infererimos esto a partir de
-- estas senales". Borrar la fila de evidencia haria que una amenaza vieja
-- pareciera haberse apoyado en menos senales de las que realmente uso, que es
-- justo lo que arruinaria la calibracion y el backtest. Con SET NULL la fila
-- sobrevive con su `senal`, su `aporte` y el desglose de `detalle`, y el enlace
-- roto dice la verdad: esa observacion puntual ya no existe. La evidencia de
-- fondo sigue intacta en `raw_documents`, que es inmutable.

alter table amenaza_evidencia
    drop constraint amenaza_evidencia_observation_id_fkey,
    add constraint amenaza_evidencia_observation_id_fkey
        foreign key (observation_id) references observations(id) on delete set null;

alter table amenaza_evidencia
    drop constraint amenaza_evidencia_event_id_fkey,
    add constraint amenaza_evidencia_event_id_fkey
        foreign key (event_id) references events(id) on delete set null;

comment on column amenaza_evidencia.observation_id is
    'Observacion que origino la senal. Queda en NULL si esa observacion se borro '
    'despues (reprocess); el desglose de `detalle` conserva lo que aporto.';

comment on column amenaza_evidencia.event_id is
    'Evento que origino la senal. Queda en NULL si el evento se borro despues '
    '(evento huerfano de reprocess); el desglose de `detalle` conserva lo que aporto.';
