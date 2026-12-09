# Plan inicial de documentación estadística

## Objetivo

Documentar el comportamiento del sistema, comparar B1 y B2, cuantificar aciertos y errores y sustentar el análisis académico. Este archivo establece una estructura metodológica; no contiene resultados de campaña inventados.

## Diseño propuesto

| Condición | Ensayos propuestos |
|---|---:|
| Nominal S0 | 30 |
| F01 | 30 |
| F02 | 30 |
| F03 | 30 |
| F04 | 30 |
| **Total** | **150** |

Si el tiempo disponible no permite completar los 150, se informará el tamaño real y sus límites. Los nueve ensayos de construcción del modelo quedan fuera de la evaluación independiente.

## Variables mínimas por ensayo

| Campo | Registro |
|---|---|
| Identificación | ID de ensayo, fecha/hora, UUID |
| Condición | Color esperado/observado, condición física inducida |
| Geometría observada | Entrada y salida geométrica, recorrido completado |
| Diagnóstico | B1 y subtipo, B2, B1+B2 |
| Clasificación | Color de cámara original y evidencia disponible |
| Calidad | Elegibilidad, fuentes/calibración, observaciones del operador |
| Exclusión | Sí/no y motivo explícito |

Conservar procedencia temporal y distinguir observado, estimado, ausente e inválido. No convertir falta de datos en cero.

## Indicadores a reportar

Para S0: porcentaje de recorridos completados, distribución de tránsito y residuales, proporción normal/anómala/inconclusa. Para B1, B2 y B1+B2, sobre los mismos ensayos elegibles: matriz de confusión, sensibilidad/recall, especificidad, precisión, exactitud, F1, falsos positivos, falsos negativos e inconclusos. Informar denominadores e intervalos de incertidumbre apropiados; separar ensayos de construcción y evaluación.

## Estructura sugerida para el informe

1. Diseño y ejecución de campaña.
2. Criterios de elegibilidad.
3. Descriptivos nominales.
4. Resultados por familia de falla.
5. Comparación B1, B2 y B1+B2.
6. Limitaciones experimentales.
7. Discusión técnica.

Los resultados se completarán solo a partir de ensayos válidos y evidencia registrada. El plan de muestra es una propuesta pendiente de conciliación académica.

## Criterios de análisis y comparabilidad

- Unidad experimental: un ensayo físico independiente, no cada fotograma. Separar los nueve recorridos de construcción y los pilotos de la evaluación.
- En S0 se prevén diez recorridos por color; en F02, diez por cada subtipo. Registrar la condición real mediante evidencia independiente de las predicciones del sistema. No exigir salida longitudinal para ensayos de falla que impiden completar el recorrido.
- Comparar B1, B2 y B1+B2 mediante una matriz binaria normal/anomalía sobre los mismos ensayos. B2 no predice una familia de falla, por lo que no se le atribuye una matriz multiclase F01–F04. Para B1, reportar adicionalmente resultados por familia y, cuando corresponda, subtipo.
- Conservar todos los ensayos realizados en el registro. Informar inconclusos, fallos de adquisición y exclusiones justificadas por separado; no descartarlos para elevar artificialmente el desempeño. Para cada método, indicar cobertura (resultados concluyentes / ensayos realizados), métricas sobre resultados evaluables y sus denominadores. No cambiar el modelo ni los umbrales usando resultados de evaluación.

| Indicador binario | Cálculo |
|---|---|
| Sensibilidad | VP / (VP + FN) |
| Especificidad | VN / (VN + FP) |
| Precisión | VP / (VP + FP) |
| Exactitud | (VP + VN) / (VP + VN + FP + FN) |
| F1 | 2 VP / (2 VP + FP + FN) |
| Tasa de falsos positivos | FP / (FP + VN) |
| Tasa de falsos negativos | FN / (FN + VP) |

Si el denominador es cero, la métrica no es calculable. Para tiempos y residuales, reportar unidades, número de ensayos con datos, media, desviación estándar, mediana y rango intercuartílico según corresponda. Los resultados de la campaña todavía no se han incorporado.
