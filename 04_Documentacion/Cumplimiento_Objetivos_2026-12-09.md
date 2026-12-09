# Cumplimiento de los objetivos del trabajo de grado

**Corte de seguimiento: 9 de diciembre de 2026 | Ingeniería Mecatrónica, Uniagustiniana**

La presente matriz documenta el avance frente a la propuesta de objetivos ajustada el 8 de diciembre, todavía pendiente de aprobación formal. No sustituye la redacción que apruebe la universidad. Los estados son valoraciones técnicas del avance respaldado por la evidencia disponible, no calificaciones académicas ni porcentajes arbitrarios de cumplimiento.

## Objetivo general propuesto

Desarrollar y evaluar un sistema de monitoreo de condición y detección de desviaciones temporales, orientado al diagnóstico de desincronización en una banda transportadora de clasificación de materiales, mediante una sombra digital actualizada automáticamente a partir de la información del prototipo físico.

**Estado: desarrollo funcional demostrado parcialmente; evaluación independiente pendiente.** La arquitectura unidireccional, el monitoreo, el modelo nominal y la detección por reglas y residuales están implementados. El alcance técnico vigente comprende F01–F04; no se acredita diagnóstico específico de desincronización mecánica del desviador. La redacción formal deberá conciliarse con ese alcance.

## Matriz de trazabilidad

| Objetivo | Estado técnico | Producto principal | Evidencia / condición de cierre |
|---|---|---|---|
| OE1. Caracterización | Cumplido en el alcance instrumental previsto | Prototipo caracterizado, control PI, visión HSV, calibración ArUco y datos nominales | Calibración y nueve ensayos de construcción; sin afirmar caracterización dinámica exhaustiva |
| OE2. Representación digital | Implementado y probado inicialmente; cierre pendiente | SCADA y CoppeliaSim receptor pasivo | Verificación inicial de conexión y movimiento virtual; falta prueba física de estabilidad tras correcciones |
| OE3. Detección de desviaciones | Implementado y con evidencia física parcial; cierre pendiente | Modelo congelado, B1, B2 y combinación | Dos recorridos con los cuatro cruces y residuales; falta comprobar continuidad y desempeño independiente |
| OE4. Evaluación | En desarrollo | Diseño experimental y datos preliminares | Campaña independiente prevista de 150 ensayos, sin resultados definitivos publicados |

## OE1. Caracterizar el funcionamiento de la banda transportadora mediante la adquisición de información de sensores, percepción visual y actuación mecánica

**Estado: cumplido en el alcance de caracterización requerido para construir el modelo y diseñar el monitoreo.**

Se documentaron la geometría mecánica, la instrumentación, el control PI del motor con realimentación del encoder, la clasificación HSV y las órdenes del desviador. La cámara Camo con ArUco permite seguimiento métrico de las fichas; se establecieron seis referencias y cuatro barreras longitudinales. La calibración histórica registró 357/360 cuadros válidos (99,17 %), RMS de reproyección 1,306 px y mediciones de una referencia de 200 mm de 202,36 y 202,40 mm. Se obtuvieron nueve recorridos físicos de construcción a 70 RPM, con 401 observaciones utilizadas para el ajuste.

**Productos y evidencia:** [CAD histórico](../01_CAD/), [informe técnico, secciones 2, 3 y 6](Avance_Sombra_Digital_2026-12-09.md), [seguimiento visual](../04_Vision_Artificial/iPhone_14_Pro/seguimiento.py), [gráfica de RPM](../05_Sombra_Digital/modelo/graficas/rpm.svg), [trayectorias](../05_Sombra_Digital/modelo/graficas/posicion_tiempo.svg).

**Límite:** no se acredita una medición independiente del ángulo real del servo, una calibración métrica del encoder ni una caracterización completa del par y la fricción. Los 16 casos históricos de simulación no se contabilizan como ensayos físicos.

## OE2. Implementar una representación digital funcional del sistema, actualizada automáticamente mediante eventos y variables adquiridas del prototipo físico

**Estado: implementación realizada, funcionamiento inicial comprobado, validación de continuidad pendiente.**

Se integraron cámaras, ESP32, Python, SCADA Tkinter y CoppeliaSim mediante ZeroMQ. La representación recibe información del prototipo sin emitir órdenes de control. El operador confirmó movimiento de rodillos virtuales y seguimiento de posiciones en pruebas iniciales; se implementaron modos observado, nominal y comparativo. La interfaz conserva tres pestañas: Monitoreo, Análisis experimental y Configuración.

**Productos y evidencia:** [visualización SCADA](../05_Sombra_Digital/README.md), [captura real](../05_Sombra_Digital/evidencias/scada/SCADA_Analisis_20261208.jpg), [puente disponible](../06_Integracion/puente_coppelia_v2.py), [informe de reproducción e integración](../05_Sombra_Digital/evidencias/INFORME_CIERRE_B2_COPPELIA_20261209.md), [registro de reproducción](../05_Sombra_Digital/evidencias/prueba_coppelia_reproduccion.json).

**Condición de cierre:** verificar la última revisión del puente, continuidad de publicación, selección correcta por UUID y vistas experimentales con datos físicos. Se registró una interrupción del puente durante el piloto; las correcciones reportadas después tienen pruebas offline, pero no confirmación de nueva validación física. No se afirma que la vista 3D esté incrustada en SCADA ni que la escena actual completa esté publicada.

## OE3. Implementar un método de detección de desviaciones temporales mediante la comparación del comportamiento nominal y observado del sistema, como apoyo al diagnóstico de posibles condiciones de desincronización

**Estado: método implementado, con evidencia física inicial; validación diagnóstica pendiente.**

Se construyó y congeló el modelo lineal a 70 RPM:

$$
x_{nom}(t)=50+109.74518403026438t
$$

El tránsito esperado entre X=50 y X=460 mm es 3,735927 s. Los residuales espaciales y temporales se calculan por UUID, con condiciones de validez y umbrales candidatos derivados exclusivamente de construcción. El MAE medio por ensayo fue 14,4773 mm, RMSE medio 19,4133 mm y R² medio 0,89117; son indicadores de ajuste, no métricas de detección independiente.

B1 aplica reglas para atascamiento, pérdida de confinamiento, caída de velocidad y pérdida de imagen original. B2 detecta desviaciones respecto al modelo; no asigna automáticamente una familia de falla. B1+B2 conserva ambas evidencias. En la sesión integral reportada, dos UUID tuvieron los cuatro cruces geométricos y residuales calculados; en uno se registró una anomalía temporal candidata B2 con B1 normal en esa muestra. No se ha establecido si esa anomalía es un verdadero positivo o una falsa alarma.

**Productos y evidencia:** [modelo nominal y ecuaciones](../05_Sombra_Digital/modelo/README_modelo_nominal.md), [modelo JSON](../05_Sombra_Digital/modelo/modelo_nominal.json), [umbrales](../05_Sombra_Digital/modelo/umbrales_residuales_candidatos.json), [método de detección](../05_Sombra_Digital/diagnostico/README_deteccion_fallas.md), [código de residuales](../06_Integracion/residuales_nominal.py), [informe técnico, sección 7](Avance_Sombra_Digital_2026-12-09.md).

**Condición de cierre:** comprobar la entrada geométrica y el cierre de recorridos, verificar el cálculo durante el movimiento y evaluar los tres métodos sobre ensayos independientes. Cuatro recorridos del piloto carecieron de entrada geométrica B2; no se inventarán cruces ni se ajustarán los umbrales para mejorar los resultados. No se acredita detección específica de desincronización mecánica del desviador.

## OE4. Evaluar el funcionamiento mediante ensayos nominales y variaciones controladas de operación

*Síntesis operativa del objetivo propuesto: cuantificar tiempos de tránsito, desviaciones temporales y capacidad de detección; no se presenta como transcripción literal de la versión institucional.*

**Estado: iniciado en su preparación metodológica y pilotos; evaluación independiente pendiente.**

Se dispone de un modelo de referencia construido con nueve ensayos físicos, una sesión piloto integral y un plan de evaluación de 150 ensayos independientes (30 S0, 30 F01, 30 F02, 30 F03, 30 F04). Los datos de construcción y los pilotos se mantienen separados de la evaluación. El protocolo establece registro de condición física independiente, resultados B1/B2/B1+B2, información insuficiente, tiempos de tránsito, residuales, métricas binarias y resultados por familia para B1.

**Productos y evidencia:** [plan de documentación estadística](../05_Sombra_Digital/estadistica/PLAN_DOCUMENTACION_ESTADISTICA.md), [informe técnico, secciones 7–10](Avance_Sombra_Digital_2026-12-09.md).

**Condición de cierre:** ejecutar ensayos con trazabilidad, documentar el tamaño real alcanzado, generar estadísticas descriptivas, matrices de confusión, sensibilidad, especificidad, precisión, F1, exactitud y cobertura. No se reportan resultados ni porcentajes de desempeño de una campaña todavía no acreditada. La comparación binaria es común a los tres métodos; la evaluación multiclase corresponde a B1, no a B2.

## Conclusión de seguimiento

El objetivo de caracterización cuenta con evidencia suficiente para su alcance instrumental. Los objetivos de representación digital y detección de desviaciones cuentan con productos implementados y pruebas preliminares, pero conservan condiciones explícitas de cierre. La evaluación experimental y estadística es el hito principal pendiente para sustentar el objetivo general. Las evidencias no sustituyen la aprobación formal de los objetivos ni permiten afirmar que todos los objetivos se han cumplido.
