# ¿Para qué se sigue usando la credencial de SINAME?

Auditoría pedida el 2026-08-26. Todo medido contra el código y la base, no supuesto.

**Respuesta corta: sí se usa, pero para bastante menos de lo que parece.** Los dos
consumidores más grandes ya están cubiertos por fuentes públicas. Lo que de verdad
depende de la credencial hoy son **dos** fuentes.

---

## 0. Antes que nada: la credencial nunca salió de esta máquina

| Dónde se buscó | Resultado |
|---|---|
| Toda la historia de git, todas las ramas (`git log --all -S <valor>`) | **0 commits** |
| Árbol de trabajo, incluidos ignorados y no trackeados | sólo `.env` |
| Logs del scheduler | 0 archivos |

`.env` y `web/.env` están cubiertos por `.gitignore:1` y **nunca estuvieron
trackeados**. El clon de España usa el mismo `.gitignore`. Se buscó el **valor**,
cargado con `dotenv`, sin imprimirlo en ningún momento.

---

## 1. Qué fuentes instancian el cliente en tiempo de corrida

No alcanza con que un archivo importe el módulo: lo que cuenta es quién hace
`ClienteSiname()` cuando corre.

| Fuente | Observaciones | ¿Hay sustituto público? | ¿Necesita la credencial? |
|---|---:|---|---|
| `smn_alertas` | **10.974** | **Sí, `smn_cap`** | **NO** |
| `pasos_gna` | 1.664 | Parcial (`pasos_ar`, `pasos_cl`) | **SÍ** |
| `snmf` | 1.552 | No conocido | **SÍ** |
| `rutas_ra` | 54 | Parcial (vialidades provinciales) | parcial |
| `siname_eventos` | 15 | No | sí, marginal |
| `pna` | 0 (escribe en `alturas_pna`) | **Sí, `pna_web`** | **NO** |
| `aparcaderos` | 0 | No | catálogo estático |
| `orsep` | 0 | No | carga manual, no scheduler |
| `fwi` | 0 | — | **NO** (ver §4) |
| `smn_acp` | 71 | ya migrada a `smn_cap` | **retirada** |

Aparte hay cuatro cargas **estáticas** que la usan y no corren con el scheduler:
`red_vial/carga.py`, `smn/zonas.py`, `siname/descubrir.py`,
`siname_eventos/impactos.py`.

---

## 2. `smn_alertas` — la más grande, y ya no hace falta

`cli.py smn comparar`, corrido el 2026-08-26:

```
solo_portal  ambos  solo_publico   total_portal  total_publico
     0        4331       561           4331          4892
forma de la diferencia: portal_es_subconjunto_de_la_publica
```

**El feed público marca todo lo del portal y 561 tramos más.** Migrar no perdería
un solo tramo de cobertura; ganaría 561.

⚠️ Una foto no decide. Eso dice qué tramos marca cada uno, **no cuál acierta** —
esa es una pregunta de precisión y necesita verdad de campo, que hoy no hay
(1 fila `sin_impacto` sobre 38.006 impactos). Conviene correr la comparación
varios días antes de retirar la fuente.

---

## 3. `pna` — el 2 % del dato, con el 100 % del riesgo

`alturas_pna` por camino de entrada:

| Fuente | Filas | Rango |
|---|---:|---|
| **`pna_web`** (sitio público, sin credencial) | **64.462** | 2025-08-20 → 2026-08-26 |
| `siname` (con credencial) | 1.466 | 2026-08-16 → 2026-08-26 |

`pna_web` sostiene el **97,8 %** de la tabla y **un año** de historia contra diez
días. El camino con credencial no aporta nada que el público no traiga.

---

## 4. `fwi` — ya intenta sin credencial

`sources/fwi/fuente.py` consulta primero con un cliente **anónimo** y sólo cae a la
credencial si el portal rechaza la consulta sin token. Mientras el portal siga
contestando anónimo, no la usa.

---

## 5. Lo que SÍ depende de la credencial

### `pasos_gna` — irreemplazable hoy

| Fuente | Observaciones | Pasos distintos |
|---|---:|---:|
| `pasos_ar` | 4.501 | 48 |
| **`pasos_gna`** | 1.664 | **79** |
| `pasos_cl` | 78 | 17 |

**67 pasos fronterizos que sólo trae Gendarmería** y que no aparecen en las otras
dos fuentes. Es la cobertura más amplia y no tiene sustituto.

### `snmf` — incendios

1.552 observaciones y ningún camino público identificado. `focos_viirs` (NASA,
público) trae **focos de calor**, que es otra cosa: un foco es un píxel caliente,
un incendio del SNMF es un hecho reportado por el organismo.

---

## 6. Una corrección: `tiepre` NO usa SINAME

Se reportó desde producción que `tiepre` estaba entre las 8 fuentes pausadas por
credencial rechazada, y que urgía por su falta de backfill.

**`tiepre` no toca SINAME.** Su `url_base` es
`https://ssl.smn.gob.ar/dpd/descarga_opendata.php?file=observaciones...` —el open
data público del SMN— y no hay ninguna referencia a `ClienteSiname` ni a
`gis.minseg.gob.ar` en su código.

Sigue siendo cierto que su archivo se borra al día siguiente y no tiene backfill.
Pero **si está pausada, la causa es otra**, y agregar las credenciales de SINAME no
la va a destrabar. Hay que mirar su `pausada_motivo` real.

---

## 7. Qué se puede hacer con esto

| Acción | Efecto |
|---|---|
| Retirar `smn_alertas` en favor de `smn_cap` | −0 tramos, +561. Correr la comparación unos días primero |
| Retirar el camino `pna` de SINAME | Pierde el 2,2 % de `alturas_pna`, que `pna_web` ya cubre |
| Mantener `pasos_gna` y `snmf` | **Son la razón real de seguir pagando la credencial** |

Si se retiraran `smn_alertas` y `pna`, la credencial quedaría sosteniendo
**dos fuentes vivas** en vez de ocho — y eso también cambia la conversación de
licencia: hoy 12 fuentes están en `requiere_autorizacion`, y varias de ellas son
justamente éstas.

---

## 8. El piso irreducible, revisado hoy

`docs/independencia_siname.md` §5 ya había establecido este piso el 2026-08-17. Se
volvió a medir hoy porque desde entonces se agregaron **cinco fuentes viales
provinciales** (Córdoba, Neuquén, Santa Cruz, San Juan, Mendoza) y podían haber
cambiado el cuadro. **No lo cambiaron.** Lista definitiva:

| Fuente | Por qué no tiene sustituto | Medido hoy |
|---|---|---:|
| **`pasos_gna`** | Es el estado operativo que publica Gendarmería. `pasos_ar` y `pasos_cl` dan la geografía y el estado del otro lado, no el suyo | **67 pasos** que no ve nadie más (eran 49 en agosto) |
| **`snmf`** | Incendios REPORTADOS por el organismo. `focos_viirs` detecta anomalías térmicas desde satélite: necesita que el fuego esté ardiendo en la pasada | sólo **11,4 %** de los incendios tienen un foco VIIRS a ≤20 km |
| **`siname_eventos`** | Sale del *Formulario de Eventos SINAME v2*. **El upstream son ellos**: no hay a quién pedírselo | 15 obs |
| **`rutas_ra`** | Se revisó hoy esperando poder retirarla, porque hoy sólo produce rutas nacionales (54 de 54) y `vialidad_nacional` es pública. Pero **sostiene 23 eventos que ningún otro sostiene** y ve RN144, RN146 y RN234, que `vialidad_nacional` no ve | 54 obs · 12 rutas |
| **`orsep`** | `argentina.gob.ar/orsep` no publica el dato | lote congelado |
| **`aparcaderos`** | Sin canal público identificado | catálogo estático |

**Contra esto la respuesta no es técnica.** Es la decisión **D1** de `FALTANTES.md`:
autorización de reuso comercial. Mientras tanto esas fuentes están marcadas
`reuso_comercial = 'requiere_autorizacion'`, que es lo correcto.

## 9. Lo que sí se puede retirar, y por qué no lo hice todavía

`smn_alertas` y `pna` tienen sustituto público medido (§2 y §3). Retirarlas es una
decisión, no un trámite:

- **`smn_alertas` es la fuente de observaciones más grande del sistema** (10.974).
  Una foto dice qué tramos marca cada camino, **no cuál acierta**. El propio
  `cli.py smn comparar` lo advierte y pide correrlo varios días.
- Y la pregunta de fondo —cuál de los dos tiene razón cuando difieren— es de
  precisión y necesita verdad de campo, que hoy no hay: **1 fila `sin_impacto`
  sobre 38.006 impactos**.

Lo accionable y sin riesgo es **acumular la evidencia**: dejar corriendo la
comparación todos los días y decidir con una serie en vez de con una foto.
