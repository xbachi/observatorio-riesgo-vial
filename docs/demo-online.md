# Demo online del Observatorio

## Dónde alojarla

| Uso | Alojamiento | Coste publicado al 6 de diciembre de 2026 |
| --- | --- | --- |
| Una prueba puntual con fecha y hora | PC existente y Cloudflare Quick Tunnel con acceso por correo | 0 € de hosting adicional. La máquina tiene que quedar encendida y la URL cambia al reiniciar el túnel. [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) |
| Demo continua con presupuesto cero | Oracle Cloud Always Free A1 en la región principal | 0 € dentro de la cuota, hasta 2 OCPU ARM, 12 GB de RAM y 200 GB de disco total. Depende de la capacidad de la región y Oracle puede recuperar máquinas ociosas. [Cuotas de Oracle](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) |
| Demo continua para compartir con testers | OVHcloud VPS-1 con Ubuntu o Debian, 2 vCPU, 4 GB de RAM y 40 GB NVMe | Desde 4,61 €/mes con IVA español. Incluye la copia de las últimas 24 horas. Confirmar precio, región y condiciones al contratar. Dominio aparte si hace falta. [Precios de OVHcloud España](https://www.ovhcloud.com/es-es/vps/) |

Para compartir un enlace fijo durante varias semanas elegiría **VPS-1 y un subdominio existente**. En una sola máquina caben la web de Next.js, PostgreSQL 17 con PostGIS y un proxy HTTPS. El tráfico de la demo puede limitarse a correos invitados con Cloudflare Access. Para una sesión guiada usaría el túnel temporal. [Cloudflare Access](https://www.cloudflare.com/sase/products/access/)

El proyecto tiene páginas renderizadas en el servidor, rutas API y consultas PostGIS. El modo `mock` existente sustituye el repositorio del cliente, pero la portada, cobertura y métricas siguen consultando PostgreSQL. Supabase Free tiene 500 MB y Render Free elimina su Postgres tras el periodo de gracia de una instancia que vence a los 30 días. Separar web y base añade otro servicio que mantener. [Supabase](https://supabase.com/pricing) · [Render](https://render.com/docs/free)

## Qué cargar

La muestra de `ops/demo.sql` usa dos tramos ficticios, tres eventos, un documento y seis amenazas. Deja probar filtros, mapa, fichas, fuentes, cobertura, métricas y carga manual. El aviso `OBSERVATORIO_DEMO=1` identifica la muestra en el tablero. La base migrada y poblada medía **22 MB** y el dump personalizado **597 KiB** antes de las pruebas de escritura. Se restauró conservando los tres eventos, los dos tramos y las seis filas de estado vigente.

La base de demo es independiente, con las fuentes externas desactivadas, el scheduler apagado y sin claves externas. Las teselas base del mapa se consultan desde el navegador. Las capas que requieren KMZ de CIPET, series hidrológicas o un token de Cesium Ion pueden quedar vacías con esta muestra. Las cargas y decisiones que hagan los testers se guardan en la base de demo.

Para una prueba posterior con datos reales, definir de antemano qué fuentes tienen permiso de redistribución, qué corredores probar y qué intervalo mostrar. Una selección inicial de 14 días sirve para dimensionar eventos, revisiones y observaciones asociadas. Mantener el histórico completo, crudos y series meteorológicas en la base interna permite conservar la auditoría y el backtest. Los datos protegidos de SINAME y los KMZ de CIPET requieren autorización de sus titulares antes de compartirlos. La auditoría de datos también marca pendiente la licencia de `vialidad_mendoza`. [Inventario interno de licencias](licencias_fuentes.md)

## Desplegar la demo

1. Instalar Node 22, pnpm 10, Python 3.12 con `uv`, PostgreSQL 17 y PostGIS. Configurar PostgreSQL con `listen_addresses = '127.0.0.1'`, `ssl = on` y autenticación con contraseña por TLS para los roles que se conectan por TCP. Mantener su puerto cerrado en el firewall. El instalador anterior de Oracle usa Node 20 y configura PostgreSQL para 24 GB de RAM. [Fin de soporte de Node 20](https://nodejs.org/en/about/eol)
2. Crear `observatorio_demo`. Ejecutar las migraciones con una cuenta de administración de Postgres y reservar otra cuenta para la web. `DATABASE_URL_ADMIN` debe apuntar a `observatorio_demo` con usuario, contraseña y `sslmode=require` para el Postgres de la misma máquina. Con una base remota, usar `verify-full` y un certificado de confianza. Guardar credenciales en variables del servicio, fuera del repositorio.

   ```sh
   sudo -u postgres createdb -p 5433 observatorio_demo
   cd ingest
   uv sync --locked --no-dev
   ENTORNO=produccion DATABASE_URL="$DATABASE_URL_ADMIN" uv run --locked --no-dev python cli.py db migrate
   ENTORNO=produccion DATABASE_URL="$DATABASE_URL_ADMIN" uv run --locked --no-dev python cli.py corredores sync
   cd ..
   psql "$DATABASE_URL_ADMIN" -X -f ops/demo.sql
   ```

3. Crear el rol de la web. La contraseña se define desde `psql` con `\password obs_web`. Los permisos contemplan las cargas y revisiones en la base aislada.

   ```sql
   CREATE ROLE obs_web LOGIN;
   REVOKE CONNECT ON DATABASE observatorio_demo FROM PUBLIC;
   GRANT CONNECT ON DATABASE observatorio_demo TO obs_web;
   GRANT USAGE ON SCHEMA public TO obs_web;
   GRANT SELECT ON ALL TABLES IN SCHEMA public TO obs_web;
   GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO obs_web;
   GRANT INSERT ON raw_documents, alerta_respuestas TO obs_web;
   GRANT INSERT, UPDATE ON events, observations, event_revisiones, impactos TO obs_web;
   GRANT INSERT, UPDATE, DELETE ON capas_usuario, evento_tramo, evento_match, observacion_match TO obs_web;
   ```

4. Exportar `DASHBOARD_PASSWORD` con una clave nueva, `ENTORNO=produccion`, `OBSERVATORIO_DEMO=1` y `DATABASE_URL` con el rol `obs_web`, la base `observatorio_demo` y `sslmode=require`. Compilar en la misma arquitectura que la VM. Configurar `systemd` para lanzar el proceso Node con esas variables y reiniciarlo si falla.

   ```sh
   cd web
   pnpm install --frozen-lockfile
   pnpm build:standalone
   HOSTNAME=127.0.0.1 PORT=3000 node .next/standalone/server.js
   ```

5. Publicar HTTPS delante de `127.0.0.1:3000` con un túnel o Caddy bajo un subdominio. Una vez conocida la URL externa, definir `DASHBOARD_ORIGIN` con ese origen HTTPS y reiniciar Node para que las redirecciones de login conserven el dominio y puerto públicos. Limitar el acceso a los testers. El dashboard usa una contraseña compartida y la anterior figura en el historial Git. Mantener el Postgres y el puerto de Node inaccesibles desde internet. [Next.js en servidor propio](https://nextjs.org/docs/pages/guides/self-hosting) · [HTTPS automático en Caddy](https://caddyserver.com/docs/automatic-https)
6. Desde la URL externa, verificar que una visita sin sesión lleve al login en el mismo dominio. Probar mapa, ficha de evento, alta manual y revisión. Si interesa conservar lo que escriban los testers, guardar un `pg_dump -Fc` fuera de la VM y ensayar la restauración en otra base con `pg_restore --exit-on-error`.

## Si más adelante se necesita ingesta continua

La documentación de agosto registra una base de **13 GB** y un dump de **956 MiB**. En diciembre se localizó el clúster PostgreSQL de Windows de unos **68 GiB** con la base `observatorio`. Falta medir esa base por separado antes de elegir servidor. [Ubicaciones y comprobaciones en Windows](migracion_windows_espana.md)

El recorte de `reducir-crecimiento` estima pasar de unos **300 MB diarios** a **80–100 MB diarios** en `amenazas`, alrededor de **2,4–3 GB al mes** para esa tabla. Faltan mediciones con la base operativa. LZ4 se aplica a filas nuevas y el histórico conserva sus datos.

Antes de dimensionar un VPS para el sistema en vivo, medir siete días de disco, RAM y tiempos de respuesta. Las consultas de pantalla que necesitan el último estado ya usan `amenaza_vigente`, y el histórico sigue disponible para métricas y consultas de detalle. Verificar los conectores con las credenciales del despliegue y revisar las cuotas y términos de sus proveedores. Las funciones de ingesta con Claude dependen de la sesión de la CLI o de una API de pago, según `LLM_MOTOR`.

```sql
SELECT pg_size_pretty(pg_database_size(current_database())) AS base_total;
SELECT relname, pg_size_pretty(pg_total_relation_size(relid)) AS total
FROM pg_stat_user_tables
ORDER BY pg_total_relation_size(relid) DESC
LIMIT 15;
```

## Resultados de la auditoría local

- PostgreSQL 17 y PostGIS aplicaron las 139 migraciones desde cero. El paquete web autónomo ocupó aproximadamente 85 MB en Linux x86-64, incluidos los recursos de MapLibre y Cesium.
- Las 17 pantallas con datos de muestra respondieron por HTTPS detrás de Caddy. En Chromium se verificaron el login, el mapa, el visor 3D y la ficha de evento. Con el rol `obs_web` se probó la carga manual, la confirmación de un reporte y el ciclo de una capa KML. La capa de emergencias devuelve 404 cuando faltan los KMZ de CIPET.
- El minificador de Next emitía un archivo JavaScript inválido para Cesium con `@spz-loader/core` 0.3.1. Se fijó esa dependencia transitiva en 0.3.0 y el build verifica la sintaxis de los archivos que sirve al navegador. [Incidencia de Cesium](https://github.com/CesiumGS/cesium/issues/13379)
- Las auditorías de dependencias web de producción y del entorno Python quedaron sin avisos conocidos tras actualizar las versiones fijadas. ESLint pasó con nueve advertencias existentes.
- La suite Python sobre la muestra dio 2.560 pruebas correctas, 33 omitidas y 6 fallidas en comprobaciones de la red vial real. La auditoría de datos operativos quedó pendiente por falta de la base original. Los ensayos de ingesta de Vialidad Nacional y SMN CAP terminaron en `ok` sin escritura ni coste de LLM. Vialidad produjo 13 observaciones. SMN CAP no devolvió avisos nuevos en esa corrida.
- En una prueba sintética de 150.000 filas históricas para dos tramos, la tabla de estado vigente devolvió los mismos IDs que la búsqueda en el histórico, incluida la vuelta a INFO. El plan para la consulta de amenazas de la API pasó de unos 13 ms a menos de 1 ms. Falta medir con la distribución y concurrencia reales.
