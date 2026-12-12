# Del parte al seguimiento en el mapa

Partimos de `reducir-crecimiento` en f66e74b. Cada cambio está apilado sobre el anterior para poder revisar la serie en orden sin publicar un despliegue. Las migraciones se aplican antes del código que las usa. La [auditoría inicial](auditoria-logica/README.md) documenta el estado de partida y sus escenarios.

El [Instituto Geográfico Nacional](https://www.ign.gob.ar/odc-14-Portillo) describe la consulta de capas y el seguimiento de eventos de SINAME. Tomamos esas tareas como referencia para una operación centrada en la red vial, con el dato de origen, los cambios y la incertidumbre a la vista. Los datos del visor dependen de los conectores configurados en este proyecto.

| PR | Alcance | Comprobación para pasar al siguiente |
|---|---|---|
| 01 | Evidencia oficial, jurisdicción, discrepancias y recepción de partes | Una edición humana, un documento antiguo o dos partes incompatibles no certifican un cierre |
| 02 | Calidad de fuentes, clima, visibilidad e hidrología | Lluvia ausente y cero son distintos. Los pronósticos muestran su cobertura. Una señal de Prefectura entra por sí sola |
| 03 | Estado operativo compartido y evidencia vigente | Distinguir última evaluación, último cambio y pérdida de cobertura sin multiplicar el histórico |
| 04 | Episodios y alertas | Separar cortes distantes, corroborar por fenómeno, permitir novedades y retirar avisos superados |
| 05 | Resultado humano, evaluación y alcance temporal | Un testimonio por caso entre canales. Ningún anticipo fabricado. Los horarios de consulta se respetan |
| 06 | Consulta territorial y capas | Mismo corte temporal para mapa y lista, evidencia consultable, cobertura y límites explícitos |
| 07 | Portada y navegación | Mapa nacional y bandeja sincronizados por tiempo y zona, selección, filtros y actualización verificables |
| 08 | Ficha y seguimiento | Distinguir parte, cálculo y revisión. Registrar decisiones y evidencia con contexto, recuperar los pendientes |
| 09 | Pruebas de sistema y transición | Migración limpia y de actualización, pruebas del motor, web y navegación con datos controlados. Documentar los límites del piloto |

## Condiciones de operación

Se mantienen los conectores y la autenticación existentes. La demo y las pruebas trabajan sobre bases aisladas. Sin publicación automática de partes, despacho de viajes ni cambios en la base operativa. Una prueba sintética valida una regla o una transición. La frecuencia de errores y el rendimiento predictivo requieren observaciones reales verificadas.

### PR 02 · Cómo interpretar la cobertura

- `ingestion_runs` distingue documentos recibidos, lotes esperados, registros útiles y repeticiones. `fuentes_nucleo` separa la salud del proceso del estado de los datos. El último dato nuevo de una serie se mide por el fin de la corrida que insertó registros. Las corridas anteriores a la migración 147 conservan su información original.
- En clima, TIEPRE, PNA, PNA web, ANA, INA, pronóstico del INA, caudales y FWI se exige una medición. En una fuente de eventos, una respuesta sin novedades puede ser válida. En la grilla de clima se controla también cada hora futura solicitada. Una respuesta con menos bloques de los pedidos se retiene para revisión para evitar asignar la lluvia a la celda equivocada.
- La vista larga combina fuentes con alcances distintos. Ver las horas válidas de cada variable en `procedencia.cobertura.clima`. La cobertura parcial se informa aunque un acumulado alcance el umbral. El punto de inicio es la hora de evaluación. A la mitad de una hora, una serie de 48 horas que incluye la hora en curso deja 47 marcas futuras.
- La antigüedad para la frecuencia histórica comienza con el primer antecedente vencido y admisible de cada tramo. Es tiempo transcurrido. Las interrupciones del proveedor dentro de ese plazo no se pueden reconstruir por tramo con los registros anteriores.
- Para un cálculo en vivo se descartan mediciones futuras, reanálisis de la grilla y emisiones o capturas posteriores al corte. Las fuentes que actualizan una misma clave en sitio pueden haber sobrescrito versiones anteriores. Una reconstrucción histórica completa exige conservar los crudos y sus versiones.
