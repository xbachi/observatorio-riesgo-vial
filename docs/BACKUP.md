# Backup y restore de la base `observatorio`

## Por qué existe

La base no es reconstruible. `raw_documents` guarda la **única copia** de fuentes
que no tienen backfill posible:

- `tiepre` del SMN borra su archivo al día siguiente;
- los focos de VIIRS tienen retención de 7 días en el origen.

Perder la base es perder historia que no se puede volver a bajar de ninguna parte.
Todo lo demás (`observations`, `events`, probabilidades) se recalcula desde
`raw_documents` con `reprocess`; los crudos, no.

## Los tres scripts

Viven en `ops/` y no dependen de nada que no esté ya instalado: bash, los
binarios de PostgreSQL 17 y `shasum`.

| Script | Qué hace |
| --- | --- |
| `ops/backup-observatorio.sh` | Crea un backup nuevo en `$BACKUP_ROOT/<timestamp UTC>/`. |
| `ops/verify-backup.sh <dir>` | Valida manifiesto, hashes y legibilidad del dump. No toca el servidor. |
| `ops/restore-backup.sh` | Restaura a una base **nueva** con prefijo `restore_`. `--dry-run` por defecto. |

### Backup

```bash
cd /Users/sebpelella/logisticaapp
bash ops/backup-observatorio.sh
```

Deja tres archivos en `$BACKUP_ROOT/<timestamp>/`:

- `observatorio.dump` — `pg_dump --format=custom --no-owner --no-privileges`.
- `README.txt` — metadatos del momento del dump: versión del servidor, tamaño de
  la base, conteos de `raw_documents` / `events` / `observations`, entradas del
  TOC, duración. Sirve para comparar contra lo restaurado.
- `SHA256SUMS` — hashes de los dos anteriores.

Cómo trabaja, y por qué así:

1. **Escribe a un temporal, verifica, y recién ahí mueve al destino final.** Un
   backup a medio escribir que parece completo es peor que no tener backup. El
   directorio con nombre de timestamp sólo aparece cuando el contenido ya pasó
   la verificación.
2. **Verifica el archivo recién creado** con `ops/validar-dump.sh`.
   Primero comprueba que `pg_restore --list` termine correctamente y tenga
   entradas. Después extrae los datos con `pg_restore --exit-on-error --file=/dev/null`.
   El SQL se descarta sin ejecutarlo. La extracción completa también se realiza
   al validar una copia existente y antes de restaurar.
3. **`trap` de limpieza**: si el proceso se corta, el temporal no sobrevive.
4. **Chequea que la major de `pg_dump` coincida con la del servidor.** En esta
   máquina el `pg_dump` del `PATH` es el de `libpq` (18) y el servidor es 17: un
   dump hecho con 18 no se restaura en 17. Por eso los scripts usan
   `/opt/homebrew/opt/postgresql@17/bin` salvo que se exporte otro `PG_BIN`.
5. **Nunca imprime credenciales.** La conexión sale de las variables `PG*`
   estándar (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`/`~/.pgpass`). Los
   scripts no leen `.env`, no aceptan una URL de conexión por argumento y no
   usan `set -x`.

Variables de entorno: `BACKUP_ROOT` (default `$HOME/backups/observatorio`),
`PGHOST` (`localhost`), `PGPORT` (`5433`), `DB_ORIGEN` (`observatorio`),
`PG_BIN`.

> Si `DATABASE_URL` del `.env` apunta a otro host o puerto, los scripts **no** se
> enteran: hay que exportar `PGHOST`/`PGPORT`/`DB_ORIGEN` acorde.

### Verificar

```bash
bash ops/verify-backup.sh ~/backups/observatorio/<timestamp>
```

`SHA256SUMS` es un manifiesto de restore, así que se valida **antes** de comparar
hashes. Rechaza rutas absolutas, rutas con `..`, entradas que son symlink,
duplicados y nombres de archivo inesperados. El propio manifiesto debe ser un
archivo regular dentro de la copia. Después de comparar los hashes, se leen el
índice y los datos. Esta prueba detecta, por ejemplo, una copia truncada en los
últimos 14 bytes aunque el índice se pueda leer y los hashes coincidan.

Si falla el índice, revisar `pg_restore --version` y la versión de `pg_dump` en
`README.txt`. En el ensayo del 12/12/2026, el cliente 16 no pudo abrir el
formato 1.16 de la copia creada con PostgreSQL 17. El cliente 17 la leyó y
restauró. Para seleccionar las herramientas usar `PG_BIN=/ruta/al/binario`
apuntando al **directorio** que contiene los programas. Una extracción local
correcta aún requiere ensayar el restore en otra base y comparar los datos.

### Restore

```bash
# 1. Plan, sin tocar nada (modo por defecto)
bash ops/restore-backup.sh --backup-dir ~/backups/observatorio/<timestamp> \
  --target-db restore_prueba

# 2. Ejecutar de verdad
bash ops/restore-backup.sh --backup-dir ~/backups/observatorio/<timestamp> \
  --target-db restore_prueba --confirm

# 3. Comparar contra el original y limpiar
psql -h localhost -p 5433 -d restore_prueba -c "select count(*) from raw_documents;"
dropdb -h localhost -p 5433 restore_prueba   # a mano, y sólo esta base
```

Las guardas, en orden:

- **`observatorio` es un destino imposible.** El chequeo corre antes de cualquier
  contacto con el servidor, y `--confirm` no lo saltea.
- **Sólo bases con el prefijo reservado `restore_`.** Esto bloquea también
  cualquier otro nombre que alguien esté usando en serio.
- **Nunca elimina bases** y no usa las banderas de `pg_restore` que vacían el
  destino. Si la base destino ya existe, aborta en vez de pisarla.
- **`--dry-run` es el default**; sin `--confirm` no se contacta al servidor.
- Antes de restaurar, corre el verificador completo sobre el backup.

Borrar la base de prueba es un paso manual y deliberado: el script no la elimina
porque un script de restore que puede borrar bases es la misma bomba que se
intenta evitar.

## Qué garantiza

- Que existe una copia consistente de **toda** la base `observatorio`
  (`pg_dump` toma un snapshot transaccional; no hace falta parar el scheduler).
- Que esa copia se leyó entera al menos una vez, en el momento de crearla y en
  cada verificación.
- Que la integridad de los archivos es comprobable después (`SHA256SUMS`).
- Que el camino de restore está probado y no puede tocar la base de producción.

## Qué NO garantiza

Estos límites son reales y hoy no están cubiertos por nada:

- **No hay retención automática.** Nadie borra backups viejos. El disco se llena
  solo; hay que mirarlo y borrar a mano (~44 MB por backup, ver más abajo).
- **No hay programación automática.** El scheduler de launchd corre la ingesta,
  no el backup. Hoy el backup se ejecuta cuando alguien lo ejecuta.
- **No hay cifrado.** El dump queda en claro en el disco, con los permisos que le
  ponga el sistema de archivos. Contiene todo el contenido crudo ingerido.
- **No hay copia fuera de la máquina.** Todo vive en el mismo disco que la base.
  Un disco muerto, un borrado accidental de `$HOME` o un robo de la máquina se
  llevan la base **y** los backups juntos. Esta es la limitación más grave.
- **No hay RPO ni RTO definidos.** No hay compromiso de cuántos datos se pueden
  perder ni de en cuánto tiempo se vuelve a estar en pie. Lo único medido es
  cuánto tardó una corrida concreta (abajo).
- **No hay WAL archiving ni point-in-time recovery.** Se restaura al instante del
  dump, nada intermedio.
- **No hay monitoreo ni alerta.** Si el backup falla, nadie se entera salvo que
  mire la salida.
- **No hay verificación periódica de backups viejos.** Sólo se verifica el que se
  acaba de crear, o el que alguien verifique a mano.
- El verificador **no** revisa si el directorio de backup tiene archivos de más
  que no estén en el manifiesto (un `.DS_Store` no lo hace fallar). Sí rechaza
  que el manifiesto los referencie.

## Números medidos (2026-08-16)

Sobre la base real, no sobre un fixture:

| | |
| --- | --- |
| Tamaño de `observatorio` | 716 MB |
| Dump resultante | 43.657.696 bytes (42 MB) |
| Duración del backup | 14 s |
| Entradas en el TOC | 502 |
| Duración del restore completo | 29 s |

Conteos comparados entre `observatorio` y la copia restaurada
(`restore_prueba_20260816`, ya eliminada): `raw_documents` 3023, `observations`
2215, `events` 469, `ingestion_runs` 242, `weather_samples` 141312, `red_vial`
20345, `schema_migrations` 55, `events` con `geom` 396. Además coincide el
`md5` del `string_agg` de todos los `contenido_hash` de `raw_documents`
(`fcdb44a2…`), o sea que el contenido llegó, no sólo la cantidad de filas.
Las extensiones (`postgis 3.6.4`, `pgcrypto`, `btree_gist`) se recrearon solas.

La copia pesa 637 MB contra 716 MB del original: la diferencia es bloat de la
base viva, no datos faltantes.

## Tests

`ingest/tests/test_backup.py` (21 pruebas) corre `bash` sobre los scripts reales
con `subprocess`, contra backups sintéticos en un directorio temporal. No
necesita servidor. Cubre: manifiesto relativo válido, ruta absoluta, traversal,
symlink en el manifiesto, archivo inesperado, dump alterado, dump ilegible con
hash coherente, dry-run no destructivo, rechazo de `observatorio` con
`--confirm`, rechazo de destinos sin prefijo reservado, validación previa al
plan, ausencia de operaciones destructivas en el script y ausencia de
credenciales en los logs. También prueba errores parciales del índice, datos
truncados y el enlace simbólico del manifiesto. La muestra está en formato de
PostgreSQL 17.

```bash
cd ingest && uv run pytest tests/test_backup.py -q
```
