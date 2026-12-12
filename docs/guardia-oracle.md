# Trasladar una guardia a Oracle Cloud

El tablero, PostgreSQL 17 con PostGIS 3.5 y el programador corren en la misma máquina virtual. Después de la transferencia, la PC puede permanecer apagada. La copia representa la situación a la hora del último respaldo. Antes de entregar el enlace, revisar las ocho fuentes automáticas y confirmar que el motor completó una evaluación nueva.

## Capacidad y costo

En la región principal buscar una instancia Linux Ampere `VM.Standard.A1.Flex` marcada **Always Free**. Para una cuenta libre de otros consumos, la configuración prevista es 2 OCPU, 12 GB de RAM y 150 GB de arranque. Revisar el uso total de la cuenta y las [cuotas de Oracle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) antes de crearla. El límite publicado es 1.500 horas OCPU y 9.000 GB-hora al mes, con 200 GB de volúmenes en total. Con 31 días, esta VM consume 1.488 horas OCPU y 8.928 GB-hora.

Si falta capacidad, si la consola propone pasar a pago, si se necesitan créditos de prueba o si la configuración excede la cuota gratuita, detener la creación. El [plan gratuito](https://www.oracle.com/cloud/free/faq/) carece de garantía de disponibilidad y Oracle puede recuperar máquinas ociosas. Para la guardia, mantener un procedimiento alternativo y una copia verificada fuera del servidor.

## Preparación

1. Crear la instancia con Ubuntu 24.04 ARM y una clave pública SSH exclusiva. Conservar la clave privada fuera de la VM. Usar una subred con salida a Internet y una IP pública. Limitar SSH a la red del administrador. Permitir TCP 80 y 443 para la validación del certificado y el tablero. PostgreSQL y el puerto interno de Next.js permanecen dentro de Docker. Revisar las reglas de Oracle y del sistema operativo.
2. En la VM comprobar que el volumen está montado con el espacio previsto. Instalar Docker Engine, Compose v2, Python 3, OpenSSL y Bash. Usar una cuenta de administración de confianza con acceso a Docker. Comprobar `docker compose version` y `df -h /`.
3. Detener la publicación y las escrituras en el origen. Generar y verificar una copia final según la [guía de guardia](guardia-online.md). Conservar el original y la copia en el origen. El traslado admite el perfil de la migración 160 con los documentos guardados en la base. Si existen documentos binarios externos, el script se detiene para evitar una apertura incompleta.
4. Generar el paquete desde la revisión elegida. Por SSH con el anfitrión verificado, transferir por separado el paquete y el directorio de respaldo completo a rutas privadas de la VM. Verificar los hashes en destino. El dump permite ejecutar SQL como administrador. Usar exclusivamente una copia propia de origen conocido.

```bash
umask 077
git archive --format=tar.gz -o "$HOME/guardia.tar.gz" HEAD -- \
  .dockerignore db/migrations web ingest/{adapters,config,core,prompts,sources} \
  ingest/{cli.py,pyproject.toml,scheduler.py,uv.lock} ops/oracle ops/guardia/permisos.sql \
  ops/{validar-dump,verify-backup,backup-observatorio}.sh \
  ':(exclude)ingest/sources/**/muestras/**'
sha256sum "$HOME/guardia.tar.gz"
```

## Arranque en la VM

En un directorio nuevo, definir `HOST_PUBLICO` con la IPv4 pública asignada o un dominio propio que ya apunte a ella. Definir `COPIA` con la ruta absoluta de la copia transferida. Verificar que se está operando en el Docker de la VM. Mantener el proyecto Compose `guardia` para usos posteriores.

```bash
set -euo pipefail
umask 077
mkdir "$HOME/observatorio"
tar -xzf "$HOME/guardia.tar.gz" -C "$HOME/observatorio"
cd "$HOME/observatorio/ops/oracle"
./preparar.sh "${HOST_PUBLICO:?}"
docker compose --profile operacion config --quiet
COMPOSE_PARALLEL_LIMIT=1 docker compose --profile operacion build
./restaurar.sh "${COPIA:?}"
./probar.sh
./copia.sh
```

El control interno prueba los permisos del motor, la autenticación y las consultas sin abrir puertos. La restauración sólo admite un servidor nuevo, compara los conteos de una copia de origen detenido y restablece los permisos. Si falla después de crear la base, conservar el volumen para diagnóstico. No repetir la creación de claves ni vaciar el volumen para reintentar.

## Activación y comprobación

```bash
docker compose --profile operacion up -d --no-build --wait
docker compose --profile operacion ps
docker compose logs --tail 40 datos https
```

Caddy solicita a [Let's Encrypt](https://letsencrypt.org/2026/01/15/6day-and-ip-general-availability) un certificado de corta duración que admite una IPv4, con renovación automática. Comprobar el certificado en un navegador externo y usar la [prueba HTTPS](../ops/guardia/comprobar.py) con `DASHBOARD_ORIGIN` y `DASHBOARD_PASSWORD` del destino. Verificar la marca de actividad, una corrida reciente en las cinco ventanas, los retrasos de las fuentes y la consulta de una ficha. Si hay una interrupción, comunicar el intervalo sin observación al especialista.

Entregar por canal privado únicamente la clave del tablero que figura en `privado/web.env`. Ese archivo también contiene la conexión a la base. Para cambiar el acceso, modificar sólo `DASHBOARD_PASSWORD` y ejecutar `docker compose up -d --no-deps --force-recreate web`. Si cambia la IP o el dominio, ajustar `.env` y recrear web y https.

## Operación y respaldo

Programar `copia.sh` en la VM. En una VM configurada en UTC, esta entrada de cron del administrador corresponde a las 03:35 de Argentina.

```cron
35 6 * * * cd "$HOME/observatorio/ops/oracle" && ./copia.sh >>privado/copias.log 2>&1
```

Los respaldos en `privado/copias` sólo incluyen la base. Para el perfil inicial todo el contenido se guarda allí. Si se activan proveedores con archivos, incluir además el volumen de crudos. Revisar periódicamente el espacio, la hora del último respaldo correcto, el certificado y una restauración en otra máquina. Los respaldos se acumulan sin borrado automático. Mantener una copia cifrada en un segundo destino autorizado.

Para suspender la guardia, ejecutar `docker compose --profile operacion stop https web datos`, generar la última copia y luego `docker compose stop db`. Conservar los volúmenes, el último respaldo y los accesos privados. Registrar cualquier actividad del turno antes de restaurar otra versión.
