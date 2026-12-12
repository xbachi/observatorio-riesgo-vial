FROM postgres:17-trixie
# El dump de guardia incluye postgis_tiger_geocoder. Usamos PostGIS 3.5
# de Debian en las dos arquitecturas, también en las VM Ampere de Oracle.
RUN apt-get update && apt-get install -y --no-install-recommends \
    postgresql-17-postgis-3/trixie postgresql-17-postgis-3-scripts/trixie openssl \
    && test -f /usr/share/postgresql/17/extension/postgis_tiger_geocoder.control \
    && apt-get clean
COPY ops/oracle/iniciar-pg.sh /docker-entrypoint-initdb.d/10-tls.sh
RUN chmod 755 /docker-entrypoint-initdb.d/10-tls.sh
