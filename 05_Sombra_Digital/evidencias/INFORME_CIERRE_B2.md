# Cierre funcional offline de residuales B2 · 9 de diciembre de 2026

**Alcance.** Se conservaron `nominal_lineal_1` y los umbrales candidatos originales. B2 es evidencia complementaria; B1 mantiene sus reglas. B1+B2 marca anomalía si B1 presenta alarma válida o B2 una desviación confirmada. Una B2 aislada queda **sin clase específica**. Los tres resultados y sus primeras marcas temporales se registran por UUID.

**Correcciones.** La persistencia espacial se cancela por interrupción de fuentes, motor detenido, consigna distinta de 70 RPM, ArUco inválido, identidad incierta, oclusión, falta de observación, hueco >0,4 s o cambio de signo. Muestras duplicadas/desordenadas no la aumentan; no se interpola a través de un hueco. La parada autorizada congela tiempo operativo. La salida longitudinal observada cierra la vigilancia B2 de ese UUID; el historial permanece. Hay cierre explícito para recorrido anómalo o inconcluso, que solo debe usarse con evidencia terminal justificada.

**Flujo.** El SCADA entrega a B2 cada observación Camo aceptada por fusión, incluidas las intermedias de un ciclo Tk; cambios de motor, consigna y vigencia se procesan sin cuadro nuevo. La comparación usa UUID persistente, pista admitida y unicidad, sin exigir asociación multicámara confirmada. `residual_nominal` guarda validez, modelo, umbrales, resultados B1/B2/B1+B2 y procedencia; `desviacion_nominal_evento` registra cambios y cruces nuevos una vez. Gráficas separadas por UUID usan marcas monotónicas del PC y rompen la línea en observaciones ausentes.

**Pruebas offline.** Aprobaron 54 pruebas de residuales, modelo, fusión y adquisición, incluidas interrupción de persistencia, duplicados, desorden, cuadros intermedios, ausencia de cuadro, parada/rearranque, oclusión, llegada tardía, cierre, simultaneidad de UUID y combinación B1/B2. La reproducción de R11, R12, R15, A01–A03 y V01–V03 procesó respectivamente 94, 132, 100, 131, 106, 91, 101, 85 y 94 actualizaciones registrables. Los cruces geométricos válidos fueron 3 en R11 y 4 en cada uno de los demás. Ningún cruce faltante se completó por publicación o extrapolación.

**Límites.** No se abrió el SCADA ni se ensayó hardware en esta intervención. La comparación B1/B2/B1+B2 requiere evaluación independiente sobre los mismos ensayos. El cierre anómalo/inconcluso automático no se activa sin una señal terminal inequívoca: la memoria actual permite reaparición y reclasificación. No se afirma capacidad diagnóstica validada.

**Respaldo.** `06_Integracion/Respaldos_Configuracion/pre_cierre_residuales_b2_20261209`, con manifiesto SHA-256. El HITO_01 permanece intacto.

