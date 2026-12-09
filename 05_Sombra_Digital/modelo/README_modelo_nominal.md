# Modelo nominal de referencia

## Propósito

El modelo representa la posición longitudinal esperada para contrastarla con observaciones de cada UUID. Alimenta B2 como evidencia complementaria y no sustituye las reglas B1.

## Datos de construcción

Se construyó con nueve ensayos físicos: R11, R12 y R15; A01, A02 y A03; V01, V02 y V03. Son datos de construcción y no una evaluación independiente. Los originales y su trazabilidad se conservan en `06_Integracion/Resultados_Experimentales/Modelo_Nominal` y `12_Respaldos/MODELO_NOMINAL_LINEAL_1_CONGELADO`.

## Modelo aceptado

Versión `nominal_lineal_1`, consigna 70 RPM:

$
x_{nom}(t)=50+109.74518403026438\,t\quad[\mathrm{mm}],
$

donde `t` está en segundos desde el cruce geométrico observado de entrada. El dominio espacial es X=50–460 mm y el tránsito nominal es 3.735927 s.

| Barrera | Tiempo esperado desde entrada |
|---|---:|
| entrada | 0 s, referencia |
| pre_soporte | 1.321242 s |
| post_soporte | 2.779165 s |
| salida | 3.735927 s |

## Residuales y cruces

`r_x = x_nom - x_obs`; `r_t = t_cruce_observado - t_esperado`. El cruce geométrico requiere dos posiciones observadas válidas que encierren la barrera, en dirección +X, separadas como máximo 0,4 s. El instante de publicación no es el instante del cruce. No se extrapolan posiciones observadas a través de la oclusión; allí el residual espacial queda desconocido.

## Umbrales candidatos B2

| Parámetro | Valor |
|---|---:|
| Espacial | ±131.837123 mm |
| Persistencia espacial | 0.5 s |
| Temporal pre_soporte | 0.638021 s |
| Temporal post_soporte | 0.401961 s |
| Temporal salida | 0.731938 s |

Estos valores proceden solo de construcción. R11 influye considerablemente en los límites; no se excluyó. No hay validación estadística independiente. El modelo lineal se conserva por simplicidad y trazabilidad; no se adoptó un modelo oficial por color ni por tramos.

## Artefactos

Los archivos de referencia están en `06_Integracion/Resultados_Experimentales/Modelo_Nominal/Modelo_Ajustado/`: `modelo_nominal.json`, `umbrales_residuales_candidatos.json`, `rpm.svg`, `posicion_tiempo.svg`, `nominal_observada.svg` y `transitos.svg`. Las gráficas describen construcción, no desempeño independiente.

### Archivos disponibles en GitHub

Los directorios mencionados arriba corresponden al entorno local de trabajo. Las copias de consulta disponibles en este repositorio son:

- [Modelo nominal JSON](modelo_nominal.json)
- [Umbrales candidatos JSON](umbrales_residuales_candidatos.json)
- [RPM](graficas/rpm.svg), [posición frente al tiempo](graficas/posicion_tiempo.svg), [nominal frente a observado](graficas/nominal_observada.svg) y [tránsitos](graficas/transitos.svg).
- [Implementación del ajuste](../../06_Integracion/modelo_nominal.py) y [monitor de residuales](../../06_Integracion/residuales_nominal.py), correspondientes a las copias de desarrollo publicadas.
