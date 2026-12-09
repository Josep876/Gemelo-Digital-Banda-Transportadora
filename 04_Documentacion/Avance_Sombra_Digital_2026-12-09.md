# Informe de avance técnico: sombra digital

Corte: 9 de diciembre de 2026. Trabajo de grado de Ingeniería Mecatrónica, Uniagustiniana. Este documento distingue implementación, pruebas preliminares y evaluación pendiente. No constituye certificación de desempeño industrial.

## 1. Objetivo y alcance

Desarrollar y evaluar un sistema de monitoreo de condición y detección de desviaciones temporales en una banda transportadora de clasificación, mediante una sombra digital actualizada automáticamente desde el prototipo físico. El diagnóstico es una finalidad del análisis, no una afirmación de identificación causal universal. Se mantienen cuatro actividades: caracterización, representación digital, comparación nominal-observada y evaluación experimental. La denominación formal del trabajo está sujeta a aprobación académica.

## 2. Desarrollo mecánico, electrónico y de control

El CAD V2.1 en Inventor 2025.3 contiene banda, bastidor, rodillos, apoyos, motorreductor y desviador. La etapa histórica incluyó 16 escenarios simulados; sus resultados sintéticos no son ensayos físicos de la sombra digital. El prototipo utiliza motorreductor de 12 V, L298N, ESP32, encoder de dos canales y servo MG945.

| Parámetro | Valor de trabajo |
|---|---|
| ESP32, serial | COM4, 115200 bit/s |
| L298N | ENA 25, IN1 33, IN2 32 |
| PWM motor | 3 kHz, 10 bits, mínimo 220 |
| Encoder | A GPIO35, B GPIO34; RPM, no desplazamiento calibrado |
| Control PI | KP=4, KI=6; referencia experimental 70 RPM |
| Servo | GPIO26, 50 Hz, 10 bits |
| Destinos ordenados | Amarillo +20°, verde 0°, rojo −20° |
| Heartbeat | 500 ms; tiempo límite de firmware 1500 ms según documentación de trabajo |

El ángulo del desviador es una orden, no una medición independiente. No se ha instrumentado corriente o tensión para diagnosticar causas eléctricas. El movimiento permanece bajo control del operador.

## 3. Percepción y calibración

La cámara USB original trabaja con HSV y conserva la autoridad de clasificación; la cámara iPhone 14 Pro mediante Camo (MSMF, objetivo 1280×720 a 30 FPS, lente 1×) supervisa posiciones, trayectorias y barreras. No se usa YOLO en el alcance vigente.

Superficie útil 500×100 mm; X positivo en dirección de transporte, Y lateral ±50 mm. Marcadores DICT_4X4_50, cuadros negros de 39 mm y tarjetas de 53 mm.

| ID | X (mm) | Y (mm) | Orientación |
|---|---:|---:|---:|
| 0 | 16 | -98 | 180° |
| 1 | 16 | 98 | 0° |
| 2 | 382 | -89 | 180° |
| 3 | 382 | 89 | 0° |
| 4 | 480 | -98 | 180° |
| 5 | 480 | 98 | 0° |

Barreras virtuales X=50, 195, 355 y 460 mm; oclusión física aproximada X=210–345 mm. La calibración histórica registró 357/360 cuadros válidos (99,17 %), RMS de reproyección 1,306 px y dos mediciones de una referencia de 200 mm de 202,36 y 202,40 mm. Es una comprobación de calibración, no una garantía para todas las sesiones.

## 4. Integración y representación

Python integra adquisición, fusión, diagnóstico y registro JSONL. SCADA Tkinter/ttk tiene Monitoreo, Análisis experimental y Configuración. CoppeliaSim Edu 4.10.0 recibe estados por ZeroMQ; puede representar posición observada, nominal y comparación. El puente es un proceso pasivo separado. El operador confirmó movimiento de rodillos virtuales y posiciones de fichas en la integración inicial. La escena 3D se visualiza en ventana nativa; no se acredita incrustación en el SCADA.

## 5. Métodos de detección

| Familia B1 | Regla de trabajo |
|---|---|
| F01 | Ausencia de avance significativo: 5 mm, persistencia configurada 2 s. |
| F02 | Invasión lateral: margen 5 mm y 1 s; salida completa: 3 observaciones válidas; desaparición inesperada: 5 s con exclusiones de oclusión, parada, fuente inválida y salida confirmada. |
| F03 | Caída de velocidad: diferencia 20 RPM durante 3 s, excluyendo transitorios y telemetría vencida. |
| F04 | Pérdida de imagen original: 1,5 s; casos explícitos de desconexión/invalidez según implementación. |

B2 compara el modelo congelado con observaciones válidas por UUID. No estima cruces retrospectivos ni convierte datos desconocidos en ceros. B1+B2 detecta anomalía cuando existe alarma válida de alguno; normalidad exige evidencia de ambos. La evaluación debe tratar explícitamente información insuficiente. B2 no es un clasificador multiclase.

## 6. Modelo nominal y resultados de construcción

Nueve ensayos físicos a referencia 70 RPM (tres por color): R11, R12, R15, A01, A02, A03, V01, V02, V03. Ajuste lineal con origen en entrada geométrica: x_nom=50+109,74518403026438 t (mm). El parámetro se obtiene como promedio de pendientes restringidas por ensayo. No se utilizan cuadros como réplicas experimentales independientes.

| Indicador | Resultado de construcción |
|---|---:|
| Observaciones usadas en ajuste | 401 |
| Velocidad nominal | 109,745184 mm/s |
| Tránsito nominal (410 mm) | 3,735927 s |
| MAE medio por ensayo | 14,4773 mm |
| RMSE medio por ensayo | 19,4133 mm |
| R² medio por ensayo | 0,89117 |

Tiempos esperados desde entrada: pre-soporte 1,321242 s, post-soporte 2,779165 s, salida 3,735927 s. Residual espacial e_x=x_nom−x_obs; residual temporal e_t=t_obs−t_nom. Umbral espacial candidato ±131,837123 mm, persistencia 0,5 s; umbrales temporales absolutos: pre 0,638021 s, post 0,401961 s, salida 0,731938 s. R11 domina varios límites; no se elimina ni se reajusta después de observar resultados independientes.

## 7. Prueba integral preliminar

Fuente: diagnóstico reportado de sesión física 20261209_092450_862380; el JSONL bruto permanece en el equipo local. Dos UUID presentaron los cuatro cruces geométricos y cálculo de residuales. Rangos espaciales −59,20 a 12,61 mm y −45,18 a 17,01 mm. Un recorrido registró una anomalía temporal candidata B2 con B1 normal en esa muestra; el otro produjo comparaciones normales. Cuatro recorridos llegaron a salida sin entrada geométrica B2; tres UUID permanecieron pendientes. No se presume que estos grupos sean una partición de todos los ensayos.

Una alarma lateral ID Camo 19 se registró con motor STOPPED y sin ID original asociado. La evidencia no prueba salida física durante transporte. Se registraron órdenes SORT y aceptaciones para dos recorridos rojos, pero no medición independiente de actuación del servo.

El puente alcanzó secuencia 90249 y posteriormente quedó desactualizado. Se identificaron errores de reemplazo del archivo de salud y acumulación de clientes ZeroMQ durante recuperación. También se detectaron gráficas incompletas, mezcla de UUID y registros repetitivos.

## 8. Correcciones recientes: estado reportado

Codex informó haber guardado cambios en puente, cierre por UUID y seis vistas experimentales, con respaldos y pruebas dirigidas offline aprobadas. En un patrón de 1000 ciclos sin cuadro nuevo, registros B2 pasaron de 116 a 5 y procesamiento de 31,42 a 23,41 ms. Estas cifras corresponden únicamente a esa reproducción offline; no constituyen una mejora medida de FPS físico. La recarga del puente y del SCADA quedó sin confirmación al finalizar la disponibilidad de Codex. Las últimas versiones corregidas aún deben incorporarse desde el equipo local.

## 9. Evaluación independiente prevista

150 ensayos: 30 S0 nominales (10 por color), 30 F01, 30 F02 (10 por subtipo), 30 F03, 30 F04. Los nueve ensayos de ajuste y las pruebas piloto quedan separados. La etiqueta física del operador es independiente de la predicción; se registrarán condiciones, resultados por método, latencias cuando sean observables, falsos positivos, falsos negativos e inconclusos. Las pruebas de falla deberán ser seguras y no requerir completar el tránsito. Si no se alcanza el tamaño previsto, se reportará el tamaño real y sus limitaciones.

## 10. Limitaciones y pendientes

- Validación de la última revisión física, vigencia sostenida del puente, adquisición geométrica y cierre de UUID.
- Verificación de las seis vistas con datos reales y conservación de huecos por oclusión.
- Precisión cuantitativa de correspondencia CAD–ArUco, rendimiento integrado y actuación mecánica del desviador.
- Módulo de evaluación independiente y campaña, análisis estadístico y documento definitivo.
- No se afirma diagnóstico de desincronización mecánica, caída de tensión, ni precisión diagnóstica final. La arquitectura es una sombra digital unidireccional, no un gemelo bidireccional.
