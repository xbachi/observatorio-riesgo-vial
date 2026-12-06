# Mudar el observatorio a la PC de Windows (24/7)

## Retomar desde Windows · 6 de diciembre de 2026

- El disco **Disco Compartido** contiene `Downloads\_Ordenado\Datos y copias\observatorio-2026-08-26.dump`. Pesa 956 MiB y el encabezado corresponde a un dump de PostgreSQL en formato personalizado. Es el respaldo de agosto.
- En **Disco Win** está `C:\Program Files\PostgreSQL\17\data`. El catálogo del clúster incluye la base `observatorio`. Todo el directorio ocupa unos 68 GiB y el archivo de control registra actividad hasta el 27 de octubre. La última fecha de ingesta se comprueba con la base en ejecución.
- La tarea de Windows `ObservatorioBackup` apuntaba a `C:\observatorio\backup-observatorio.cmd`. Conviene revisar su destino para identificar un respaldo posterior al de agosto.

Para el piloto con datos reales, consultar primero PostgreSQL 17 en Windows. Si abre la base, sacar un dump nuevo con `pg_dump.exe -Fc`, verificar su catálogo con `pg_restore.exe --list` y conservarlo fuera del repositorio. Antes de dimensionar un VPS, medir la base `observatorio` por separado y comprobar la fecha de las últimas corridas.

```sql
SELECT pg_size_pretty(pg_database_size(current_database())) AS tamano;
SELECT max(iniciada_en) AS ultima_ingesta
FROM ingestion_runs
WHERE NOT dry_run;
```

---

Objetivo: que el sistema corra **entero** en una máquina que está prendida siempre,
con una **URL fija** para que alguien de afuera pueda probarlo. El Mac queda sólo
para desarrollo.

**Por qué mudar todo y no sólo la base.** Si el scheduler se queda en el Mac y la
base se va a España, cada ingesta cruza el Atlántico y —peor— se sigue perdiendo
`tiepre` cada hora que el Mac no corra: publica un archivo que se borra al día
siguiente y **no tiene backfill posible**. El 24/7 es el punto de todo esto.

---

## 0. Lo que la PC tiene que tener

Medido contra la instalación actual el 2026-08-26:

| Requisito | Versión de acá | Nota |
|---|---|---|
| PostgreSQL | **17.11** | 17.x sirve; 16 o menos no, hay sintaxis que lo requiere |
| PostGIS | **3.6.4** | Se instala con StackBuilder, no viene solo |
| Extensiones | `postgis`, `btree_gist`, `pgcrypto`, `plpgsql` | Las tres primeras las crean las migraciones |
| Python | **3.12** | Más `uv` |
| Node | **20** | Más `pnpm`. **No uses Node 22**: acá está roto por `libsimdjson` |
| Claude Code | la última | El LLM va por la suscripción, no por API: `claude` instalado **y logueado** (ver §4) |
| Disco | **~30 GB** libres | 13 GB de datos + índices + margen de crecimiento |

La base tiene **93 tablas** y **137 migraciones** aplicadas.

⚠️ El proyecto crece rápido: sólo `amenazas` sumó entre 112.914 y 235.841 filas por
día durante los primeros 10 días. Contá el disco con eso en mente.

---

## 1. Instalar la base

1. PostgreSQL 17 desde el instalador de EnterpriseDB. Anotá la contraseña de
   `postgres`; **elegí una fuerte**, esta vez la base va a estar en una máquina que
   además publica una web.
2. Al terminar, el instalador ofrece **Stack Builder**. Abrilo y marcá
   `Spatial Extensions → PostGIS`. Sin esto nada del proyecto arranca: toda la
   geometría es PostGIS.
3. Crear la base:

```bat
"C:\Program Files\PostgreSQL\17\bin\psql" -U postgres -c "CREATE DATABASE observatorio;"
```

> **El puerto.** Acá la base corre en **5433** porque el 5432 lo ocupaba otro
> Postgres. En la PC nueva lo normal es que quede en **5432**: no lo fuerces a
> 5433, simplemente poné el puerto real en `DATABASE_URL`.

---

## 2. Traer los datos

Del Mac sale un dump comprimido (formato `custom`, que restaura en paralelo):

```bash
pg_dump -Fc -Z6 -h localhost -p 5433 -d observatorio -f observatorio.dump
```

**Ya está hecho**: `~/Downloads/observatorio-2026-08-26.dump`, **956 MB**
(comprime 13 GB a razón de 14:1) con 1.217 objetos. Verificado legible con
`pg_restore -l`. Se transfiere por Drive o WeTransfer sin drama.

⚠️ Ese dump es una **foto del 26/08 a las 12:40**. Mientras el scheduler del Mac
siga corriendo, la base de acá se sigue moviendo: si la mudanza tarda unos días,
volvé a sacarlo justo antes de restaurar, o vas a arrancar en España con un
agujero de datos igual a lo que tardaste.

Pasalo a la PC y después:

```bat
"C:\Program Files\PostgreSQL\17\bin\pg_restore" -U postgres -d observatorio ^
  --no-owner --no-privileges -j 4 observatorio.dump
```

`-j 4` restaura con 4 procesos: sobre 13 GB la diferencia es grande.
`--no-owner` evita que falle por un usuario `sebpelella` que en Windows no existe.

**Verificar antes de seguir** (tiene que dar 137 y 93):

```bat
psql -U postgres -d observatorio -c "SELECT count(*) FROM schema_migrations;"
psql -U postgres -d observatorio -c "SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE';"
```

---

## 3. El código

El repositorio es público, así que no hay que copiar nada a mano:

```bat
git clone https://github.com/xbachi/observatorio-riesgo-vial.git
cd observatorio-riesgo-vial
```

Después hay que crear **dos** archivos de configuración, que NO están en el repo
(y no tienen que estar):

- `.env` en la raíz — lo lee el scheduler de Python.
- `web\.env` — lo lee Next.js, que **no** lee el de la raíz.

Copiá `.env.example` como base. Los valores los tenés en el Mac; el único que
conviene **cambiar** es `DASHBOARD_PASSWORD`: el valor viejo quedó en el historial
de un repositorio que ahora es público, y esta vez la web va a estar en internet.

`DATABASE_URL` cambia sí o sí, porque cambia el puerto y la contraseña:

```
DATABASE_URL=postgresql://postgres:LA_QUE_PUSISTE@localhost:5432/observatorio
```

**`ANTHROPIC_API_KEY` ya no hace falta.** Desde el 2026-10-15 el LLM corre por
la suscripción Claude Max (`LLM_MOTOR=suscripcion`, el default; ver
`ingest/core/llm_suscripcion.py`). Dejala vacía: la API paga sólo se usa con
`LLM_MOTOR=api`.

---

## 4. Scheduler y web

```bat
cd ingest
uv sync
uv run cli.py db migrate          :: debe decir que no hay nada pendiente
uv run cli.py sources list        :: prueba de que lee la base

cd ..\web
pnpm install
pnpm build
```

**El LLM: Claude Code logueado en la PC.** El scheduler llama a `claude -p` y
esa CLI usa el login de la suscripción, que se guarda en el perfil del usuario
de Windows que lo hizo. Instalá el **instalador nativo** (deja `claude.exe`; el
paquete de npm deja un `claude.cmd` que pasa los argumentos por `cmd.exe` y le
rompe las comillas al esquema JSON):

```bat
powershell -c "irm https://claude.ai/install.ps1 | iex"
claude            :: una vez, interactivo: /login con la cuenta Max, y salir
where claude      :: tiene que dar ...\.local\bin\claude.exe
```

Prueba de que anda sin API (desde `ingest`, con el `.env` ya puesto):

```bat
uv run python -c "from core import llm_suscripcion as s; print(s.llamar_json('Devolve ok en true', 'hola', esquema={'type':'object','properties':{'ok':{'type':'boolean'}}}, modelo='claude-haiku-4-5').texto)"
```

Para que el scheduler corra **siempre**, en Windows el equivalente del `launchd`
del Mac es un servicio con **NSSM** (`choco install nssm`):

```bat
nssm install ObservatorioScheduler "C:\Users\TU_USUARIO\.local\bin\uv.exe" "run scheduler.py"
nssm set ObservatorioScheduler AppDirectory C:\ruta\al\repo\ingest
nssm set ObservatorioScheduler AppStdout    C:\ruta\al\repo\logs\scheduler.log
nssm set ObservatorioScheduler AppStderr    C:\ruta\al\repo\logs\scheduler.log
nssm set ObservatorioScheduler ObjectName   .\TU_USUARIO TU_CONTRASEÑA_DE_WINDOWS
nssm start ObservatorioScheduler
```

⚠️ El `ObjectName` **no es opcional**: por defecto NSSM corre el servicio como
`LocalSystem`, que no tiene el login de `claude` (ni el `PATH` del usuario), y
todas las fuentes con LLM se saltearían con "LLM no disponible". Tiene que ser
el mismo usuario que hizo el `/login`. Si aun así el log dice "sin la CLI
`claude` en el PATH", poné la ruta completa en el `.env`:
`LLM_CLAUDE_CLI=C:\Users\TU_USUARIO\.local\bin\claude.exe`.

Si la suscripción topa su límite de uso (ventana de 5 h o semanal), las fuentes
con LLM cierran `parcial` con `RATE_LIMIT` y la corrida siguiente reintenta: no
hay que hacer nada, salvo que pase todos los días (ahí conviene bajar la
frecuencia de las fuentes con LLM: `medios`, `vialidad_nacional`, `dvba`).

Lo mismo para la web (`pnpm start`, puerto 3100).

⚠️ **Regla que se muda con el sistema:** después de tocar cualquier
`ingest\config\*.yaml` hay que reiniciar el scheduler
(`nssm restart ObservatorioScheduler`), o queda calculando con reglas viejas
mientras un comando a mano usa las nuevas. En el Mac eso es
`launchctl kickstart`; varios mensajes del código todavía dicen la versión de
macOS y hay que leerlos traducidos.

---

## 5. La URL fija

Dos caminos, los dos gratis salvo donde se aclara:

### a) Tailscale Funnel — sin dominio propio

```bat
tailscale funnel --bg 3100
```

Da una URL **fija** del tipo `https://LA-PC.tailXXXX.ts.net`, sobrevive a
reinicios y no hay que abrir ningún puerto del router. Es lo más rápido.

### b) Cloudflare Tunnel con nombre — con dominio propio (~10 USD/año)

Da la URL linda (`https://observatorio.tudominio.com`) y no depende de Tailscale:

```bat
cloudflared tunnel login
cloudflared tunnel create observatorio
cloudflared tunnel route dns observatorio observatorio.tudominio.com
cloudflared tunnel run --url http://localhost:3100 observatorio
cloudflared service install     :: para que arranque solo
```

> **Lo que NO sirve** es `cloudflared tunnel --url ...` a secas, que es lo que
> está corriendo hoy en el Mac: da una URL `trycloudflare.com` **que cambia cada
> vez que el proceso se reinicia**. Sirve para una prueba, no para dejarla.
>
> **Y Vercel tampoco resuelve esto.** Aloja el front, pero el dashboard hace SQL
> directo desde Server Components: Vercel tendría que llegar al Postgres de tu
> casa por internet (puerto abierto, DDNS, TLS propio) y cada página cruzaría el
> Atlántico varias veces. Para tener `.vercel.app` habría que construir la capa
> API que el proyecto deliberadamente no tiene.

---

## 6. Verificación final

```bat
curl -o NUL -w "%%{http_code}\n" http://localhost:3100/login      :: 200
curl -o NUL -w "%%{http_code}\n" http://localhost:3100/           :: 307 = pide login
```

Y contra la base, que es lo que prueba que la mudanza sirvió:

```bat
cd ingest
uv run cli.py stats --desde 2026-08-15
uv run cli.py cobertura
uv run cli.py paridad
```

Después de **una hora** de scheduler corriendo, `sources list` no debería mostrar
fuentes pausadas nuevas, y `raw_documents` tiene que haber crecido.

---

## 7. Lo que queda pendiente y no hay que olvidar

- **Apagar el scheduler del Mac** cuando el de España ande, o los dos van a
  escribir en bases distintas y vas a tener dos historias divergentes.
- El backup (`ops/backup-observatorio.sh`) es un script de shell con `launchd`:
  hay que rehacerlo para Windows. **Sin backup, 13 GB dependen de un solo disco.**
- Los mensajes del código que dicen `launchctl kickstart` siguen diciendo eso.
