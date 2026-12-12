# Guardia supervisada en línea

## Inicio del turno

1. Abrí el enlace HTTPS de la guardia. Usá la contraseña que te entregó el responsable por un canal privado. La sesión dura 12 horas. Al terminar el turno, usá **Cerrar sesión**.
2. En **Fuentes**, comprobá la hora del último dato útil, los informes incompletos y las pausas de los proveedores. En **Cobertura**, verificá qué se conoce de la zona. Un tramo sin información requiere otra consulta.
3. En **Situación**, seleccioná **Ahora** o el horizonte a revisar y elegí una provincia o zona. El mapa y la bandeja comparten filtros. Puede haber partes sin coordenadas que sólo aparecen en la lista.
4. Abrí la ficha y contrastá la ruta, el kilómetro, la fecha de emisión y la vigencia con el documento oficial. Una estimación del motor requiere verificación. Si el proveedor publicó un horario incoherente, verificá el parte directamente.
5. Usá **Seguimiento** para dejar tu nombre, la decisión, su motivo y la próxima revisión. El horario operativo es el de Argentina. Antes de pasar el turno, abrí la lista de pendientes. Ante una caída del tablero, mantené la consulta directa de fuentes y el registro de guardia por el procedimiento del equipo.

**Alcance.** Piloto interno con una clave para un especialista. El responsable firma por nombre declarado. No hay cuentas individuales ni una certificación de la capacidad predictiva. No se despachan viajes ni se envían mensajes. Un indicador de «sin canal» es esperable. La ausencia de avisos nunca acredita que una ruta esté habilitada.

## Qué se actualiza

El [perfil inicial](../ops/guardia/fuentes.sql) activa ocho entradas de datos y la carga manual. Los intervalos son objetivos del programador. La disponibilidad y las pausas de cada organismo afectan a la frecuencia efectiva.

| Frecuencia | Datos |
|---|---|
| 15 min | CAP del Servicio Meteorológico Nacional e INPRES |
| 30 min | Estado de rutas de Vialidad Nacional, pasos internacionales de Argentina y crecidas del Servicio de Hidrografía Naval |
| 60 min | Observaciones de estaciones del SMN |
| 180 min | Niveles del INA |
| 240 min | Obras de Vialidad Nacional |

El motor revisa los horizontes de 6, 12, 24, 72 y 168 horas cada 30 minutos. El programador deja una señal de actividad cada cinco minutos. Las mediciones horarias de estaciones y los avisos CAP tienen coberturas distintas. Este perfil excluye los proveedores con credenciales, la grilla de pronóstico de Open-Meteo, el procesamiento por modelos de lenguaje, el histórico ERA5 y los envíos externos. El estado de rutas se procesa por sus campos estructurados y reglas de texto. La cartografía y los catálogos de apoyo corresponden a su última importación. Revisar la fecha de cada edición y las [condiciones de los datos](licencias_fuentes.md) antes de ampliar el acceso.

## Administración en el equipo anfitrión

La instalación reside en `~/.local/share/obs-guardia`, con los secretos fuera del repositorio en `secrets/` y las copias del software en `deploy/`. El código en ejecución es una compilación separada. Cambiar de rama, compilar el proyecto o integrar un PR no cambia automáticamente el servicio. El equipo debe seguir encendido, conectado y sin suspensión. El túnel de [Tailscale Funnel](https://tailscale.com/docs/reference/tailscale-cli/funnel) publica el ingreso por HTTPS en el puerto 443. La aplicación y Postgres se publican sólo en el bucle local. Hay un único anfitrión y un único enlace a Internet.

```bash
systemctl --user status obs-guardia-web obs-guardia-datos
systemctl --user list-timers obs-guardia-copia.timer
docker ps --filter name=obs-guardia-pg17
tailscale funnel status
journalctl --user -u obs-guardia-datos -n 40
```

Para verificar el ingreso con Chromium y Playwright, desde la raíz de la revisión publicada, ejecutá el siguiente control de sólo lectura. Revisa el inicio de sesión, 14 páginas, 5 API, el mapa, el filtro en pantalla pequeña y la salida. Si no hay casos, deja constancia de la falta de una ficha para abrir.

```bash
(
  set -e
  set -a
  source "$HOME/.local/share/obs-guardia/secrets/obs_web.env"
  set +a
  unset DATABASE_URL
  python3 ops/guardia/comprobar.py
)
```

**Revocar acceso.** Para cortar sólo este enlace público, usá `tailscale funnel --https=443 off`. Verificá el resultado con `tailscale funnel status`. Para cambiar la contraseña, reemplazá `DASHBOARD_PASSWORD` en `secrets/obs_web.env` con una clave aleatoria de al menos 24 caracteres generada en un gestor. Conservá el archivo con permisos 600. Reiniciá `systemctl --user restart obs-guardia-web` y repetí la comprobación. La rotación invalida todas las sesiones anteriores. Actualizá la copia privada de acceso antes de entregarla al nuevo especialista. El botón de salida borra la sesión del navegador actual.

**Datos y copias.** El contenedor `obs-guardia-pg17` usa PostgreSQL 17 con PostGIS en un volumen persistente. El acceso web, la ingesta y la lectura para copias tienen [roles distintos](../ops/guardia/permisos.sql). El temporizador genera una copia completa diaria a las 03:35 de Argentina en `/mnt/datos/backups/obs-guardia`. Si el volumen no está montado, el servicio falla. La copia permanece en el mismo equipo y no incluye contraseñas. No se borran copias automáticamente. Revisá el espacio y el último resultado antes de cada semana de uso.

```bash
systemctl --user start obs-guardia-copia.service
journalctl --user -u obs-guardia-copia.service -n 15
df -h / /mnt/datos
```

Para un ensayo de restauración, usá un PostgreSQL 17 aislado y una base vacía creada desde `template0`. La imagen PostGIS ya inicializa extensiones en su base predeterminada. Restaurar sobre ella puede producir un error por esquemas preexistentes. Seguí la [guía de recuperación](BACKUP.md) y restablecé los permisos por separado. Mantené apagados los recolectores de la copia.

**Actualización.** Antes de instalar cambios, respaldá la base y probá la migración sobre una restauración. Esta versión requiere la migración 160 y las reglas 14. Aplicá las migraciones antes de cambiar de versión de la web y de la ingesta. Revisá los permisos y el origen HTTPS. No vuelvas a ejecutar `fuentes.sql` sobre una base con configuración propia, pues reemplaza la selección de fuentes. Probá las cinco ventanas y el tablero antes de reabrir el acceso. El control completo `OBSERVATORIO_GUARDIA=1 bash ops/release-check.sh` se ejecuta en una **copia aislada**, con la configuración del perfil y las herramientas cliente de PostgreSQL 17. El conjunto ejecuta pruebas de escritura y recompila la web.

La [guía para Oracle Cloud](guardia-oracle.md) cubre el traslado a una máquina independiente, el ensayo de restauración y la entrega del nuevo acceso.
