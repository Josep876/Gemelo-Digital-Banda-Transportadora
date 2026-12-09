# Detección de fallas en la sombra digital

## B1 — Reglas vigentes

- **F01 · Atascamiento:** evalúa falta de avance longitudinal significativo (tolerancia inicial de 5 mm y persistencia configurable) con motor en marcha y fuentes válidas. Parada, oclusión y pérdida de observación no prueban atasco.
- **F02 · Pérdida de confinamiento:** (1) invasión lateral observada con margen y persistencia configurables; (2) salida lateral completa confirmada por tres observaciones válidas consecutivas; (3) desaparición inesperada de una ficha supervisada durante 5 s configurables, sin salida longitudinal confirmada y con motor, Camo y ArUco vigentes. Se excluyen oclusión normal, parada y pérdida de imagen Camo. El evento del ID 19 de la primera sesión integral ocurrió con motor STOPPED; no basta para validar un diagnóstico físico.
- **F03 · Caída de velocidad:** compara RPM solicitadas y observadas; umbral inicial de 20 RPM durante 3 s, con exclusión de arranque, parada y telemetría inválida.
- **F04 · Pérdida de imagen original:** vigila la disponibilidad de la cámara original; persistencia inicial 1.5 s.

Los valores se describen como parámetros configurados o iniciales, no como umbrales validados para todas las condiciones.

## B2 — Comparación nominal

B2 usa `nominal_lineal_1` y calcula por UUID los residuales espaciales y temporales cuando hay entrada geométrica, observaciones y fuentes válidas. La ausencia de entrada, una asociación incierta, la oclusión o una interrupción puede dejar la comparación como evidencia insuficiente. Un residual no asigna automáticamente F01–F04.

## B1+B2

La combinación conserva B1 y B2 por separado. Una alarma B1 mantiene su clase; una desviación B2 aislada expresa anomalía sin clase específica. Se busca comparar los métodos sobre los mismos ensayos independientes, sin afirmar que la combinación ya mejore el diagnóstico.

## Estado y límites

B1/B2 están implementados y tienen pruebas offline y reproducción histórica. La integración física ofrece evidencia parcial. Falta evaluación independiente para cuantificar sensibilidad, especificidad, exactitud y falsos positivos/negativos. No se afirma validación diagnóstica completa.

## Referencias de implementación

- [Configuración de diagnóstico](../configuracion/Configuracion_Diagnostico.json)
- [Código de diagnóstico B1](../../06_Integracion/diagnostico_v1.py)
- [Seguimiento de recorridos](../../06_Integracion/diagnostico_recorrido.py) y [confinamiento](../../06_Integracion/diagnostico_desviacion.py)
- [Monitor B2](../../06_Integracion/residuales_nominal.py) y [modelo nominal](../modelo/README_modelo_nominal.md)

La lógica combinada se evaluará como detección binaria de anomalía: una alarma válida de cualquiera de los métodos determina anomalía; la normalidad requiere evidencia suficiente de ambos. Si no hay alarma y falta evidencia, el resultado es inconcluso. Las clases de B1 se reportan separadamente.
