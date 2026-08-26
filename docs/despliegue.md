# Actualización en producción — Windows

Procedimiento recurrente para llevar cambios del repositorio a la PC de producción.
Se asume que la instalación base ya está hecha (ver `docs/migracion_windows_espana.md`).

---

## Flujo general

```powershell
cd C:\observatorio\observatorio-riesgo-vial
.\ops\actualizar-produccion.ps1
```

El script ejecuta en orden y **aborta al primer error**:
- Descarga cambios (`git pull`)
- Actualiza dependencias (`uv sync`)
- Aplica migraciones de BD (`cli.py db migrate`)
- Instala y compila el front (`pnpm install`, `pnpm build`)
- Reinicia los servicios (`nssm restart`)
- Verifica que respondan (`/login` 200, `/` 307)

---

## Lo que hace cada paso

| Paso | Qué hace | Falla si… |
|------|----------|----------|
| `git pull` | Descarga cambios del repo (public, sin credenciales) | hay cambios locales sin commitear |
| `uv sync` | Actualiza dependencias Python en `ingest/` | falta `pyproject.toml` o hay conflicto de versión |
| `cli.py db migrate` | Aplica migraciones SQL contra el Postgres de `5432` | hay SQL roto o la BD no responde |
| Verificación migraciones | Chequea que `schema_migrations` no tenga pendientes | una migración se escribió pero no se aplicó |
| `pnpm install` + `pnpm build` | Instala `node_modules` y compila Next.js | falta Node 20 en `C:\observatorio\tools\node20` o hay TypeScript roto |
| `nssm restart` (×2) | Para y reinicia los dos servicios Windows | los servicios no estaban creados (ver instalación base) |
| `curl` (verificación) | Prueba que `/login` responda 200 y `/` pida login (307) | hay algo que no levantó, o hay puerto ocupado |

---

## Reglas que NO se pueden quebrar

⚠️ **Después de tocar cualquier `ingest/config/*.yaml`**, reinicia el scheduler o seguirá calculando con reglas viejas:
```powershell
nssm restart ObservatorioScheduler
```
Sin esto, un cambio en `reglas_probabilidad.yaml` afecta a las amenazas nuevas pero **no a las que el scheduler ya está calculando en paralelo**.

⚠️ **Una migración nunca se renumera ni se reusa.** Si tocaste `db/migrations/NNN_*.sql`, el siguiente número sigue siendo `NNN+1`, incluso si la que escribiste quedó vacía o se desechó.

⚠️ **El `statement_timeout` de 30 s vive a nivel de base de datos** (`ALTER DATABASE observatorio SET statement_timeout = '30s'`), **no en el dump**. Si restaurás la base desde un dump viejo sin esa línea, el primer script largo reviente. Queda como un paso de la instalación.

---

## Si algo falla

El script detiene en el primer error y muestra la causa. Los casos más comunes:

| Síntoma | Causa | Solución |
|---------|-------|----------|
| `git pull` falla con "Your local changes…" | Hay cambios sin commitear en el Mac | Commitea en el Mac y vuelve a empujar, o `git stash` en la PC |
| `cli.py db migrate` falla con error SQL | Hay una migración rota o BD desconectada | Chequea que Postgres esté corriendo en `5432` y que el `.env` sea correcto |
| `pnpm build` falla con TypeScript | Hay código roto en `web/` | Lee el error de TypeScript y arreglalo en el Mac |
| `nssm restart` no levanta | El servicio no estaba creado en `nssm` | Necesitas la instalación base; ver `docs/migracion_windows_espana.md` §4 |
| `curl` falla con conexión rechazada | Puertos 3100 o 5432 ocupados, o servicios no levantaron | Espera 5 s, prueba `nssm status ObservatorioWeb`, o reinicia la PC |

---

## Verificación post-despliegue

Una vez que el script termina con OK:

```powershell
cd C:\observatorio\observatorio-riesgo-vial\ingest

# Prueba que la BD esté intacta
uv run cli.py stats --desde 2026-08-15

# Chequea que el scheduler esté ingiriendo (deben haber filas nuevas)
uv run cli.py sources list

# Después de ~5 minutos
uv run cli.py paridad
```

Si `sources list` muestra una fuente pausada que antes estaba activa, el cortacircuito la frenó:
```powershell
uv run cli.py sources reanudar --clave NOMBRE_DE_FUENTE
```

---

## Carga de datos estática (rara)

**Esto NO lo hace el script** porque ocurre sólo cuando hay datos nuevos:

```powershell
cd C:\observatorio\observatorio-riesgo-vial\ingest

# Traza de rutas (si cambió el mapa base)
uv run cli.py red-vial cargar

# Catálogos estáticos (volcanes, presas, departamentos, etc.)
uv run cli.py volcanes cargar
uv run cli.py presas cargar
# etc. — ver cli.py --help
```

Después, reinicia el scheduler:
```powershell
nssm restart ObservatorioScheduler
```
