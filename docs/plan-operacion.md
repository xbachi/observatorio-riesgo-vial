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
