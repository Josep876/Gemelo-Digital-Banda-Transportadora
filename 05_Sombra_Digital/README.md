# Sombra digital y SCADA

La sombra digital recibe observaciones del prototipo y telemetría en Python y las envía en una sola dirección a CoppeliaSim, que actúa como receptor pasivo. La cámara original es la autoridad de clasificación; Camo/iPhone supervisa posición y desplazamiento. La interfaz SCADA está implementada en Python con Tkinter/ttk y OpenCV.

![SCADA: interfaz principal de monitoreo](evidencias/scada/SCADA_Monitoreo_20261209.webp)

*Figura 1. Interfaz principal del SCADA, captura del 9 de diciembre de 2026. El motor está detenido; se muestran dos recorridos completados, ningún pendiente ni anómalo y CoppeliaSim sin conexión verificada. Estos contadores corresponden a la captura, no a la campaña independiente.*

## Visualización SCADA

La interfaz existente organiza la operación en **Monitoreo**, **Análisis experimental** y **Configuración**.

### Monitoreo

Presenta la cámara original para clasificación HSV y la imagen Camo/iPhone para supervisión, junto con el estado de conexión de las cámaras, ArUco, ESP32 y CoppeliaSim. Muestra RPM solicitadas y observadas, su diferencia, y los controles Arrancar, PARAR y Aplicar RPM. RESTABLECER FALLAS y REINICIAR CONTADORES son controles separados. El panel presenta las cuatro familias de diagnóstico vigentes y los recorridos admitidos, completados, pendientes, anómalos y por color confirmado.

### Análisis experimental

![Interfaz previa de adquisición del modelo nominal](evidencias/scada/SCADA_Analisis_20261208.jpg)

*Figura 2. Interfaz utilizada para la adquisición de datos de construcción del modelo nominal, 8 de diciembre de 2026. Se conserva como evidencia histórica, diferenciada de la visualización principal.*

La vista contiene series para RPM solicitadas/observadas, posición longitudinal-tiempo, nominal-observado, desviaciones temporales, tiempos de tránsito e historial de fallas. La figura 2 corresponde a una versión previa de adquisición. En la primera sesión física integral se comprobó adquisición parcial, pero también se observaron entradas geométricas faltantes, recorridos pendientes, datos virtuales que podían aparecer desconocidos y pérdida de vigencia del puente. Algunas vistas están implementadas y probadas offline; su presentación y actualización continua requieren estabilización y comprobación tras recargar la interfaz.

### Configuración

Permite editar parámetros de diagnóstico dentro de los límites previstos. Los valores y reglas no deben cambiarse para una campaña sin autorización; el operador conserva el control del protocolo experimental.

## Documentación asociada

- [Modelo nominal de referencia](modelo/README_modelo_nominal.md)
- [Detección de fallas](diagnostico/README_deteccion_fallas.md)
- [Plan estadístico inicial](estadistica/PLAN_DOCUMENTACION_ESTADISTICA.md)

## Estado de validación

El código incorpora módulos B1 y B2 y cuenta con pruebas offline y reproducciones históricas aprobadas. Existe evidencia física parcial. La adquisición integrada no demuestra por sí sola continuidad de CoppeliaSim ni desempeño diagnóstico independiente. No se afirma validación estadística completa, exactitud diagnóstica final ni clasificación física perfecta.

## Gráficas de los nueve ensayos de construcción

Las figuras son de construcción del modelo, no de la campaña independiente ni de las seis vistas en vivo corregidas posteriormente.

### Velocidad del motor
![RPM](modelo/graficas/rpm.svg)

### Trayectorias longitudinales
![Posición frente al tiempo](modelo/graficas/posicion_tiempo.svg)

### Comparación nominal-observada
![Comparación](modelo/graficas/nominal_observada.svg)

### Tiempos de tránsito
![Tránsitos](modelo/graficas/transitos.svg)

## Advertencia de reproducibilidad

Los módulos de Python proceden de las copias compartidas durante el desarrollo y la primera prueba integral; no constituyen una distribución completa ni necesariamente sincronizada entre sí. El SCADA disponible precede a las últimas correcciones reportadas por Codex. Faltan dependencias locales, lanzador actualizado, escena de sombra digital actual, registros completos y versiones definitivas. El modelo y configuración se publican en esta carpeta para consulta; las rutas de trabajo del código local no se han reestructurado. No utilizar este conjunto para accionar hardware sin completar y verificar la instalación. Los datos brutos permanecen en el equipo de trabajo; la evaluación independiente continúa pendiente.

## Archivos de referencia y trazabilidad

- [Informe académico de avance](../04_Documentacion/Avance_Sombra_Digital_2026-12-09.md)
- [Código de integración disponible](../06_Integracion/)
- [Seguimiento visual](../04_Vision_Artificial/iPhone_14_Pro/seguimiento.py)
- [Modelo nominal congelado](modelo/modelo_nominal.json) y [umbrales candidatos](modelo/umbrales_residuales_candidatos.json)
- [Configuración diagnóstica](configuracion/Configuracion_Diagnostico.json) y [correspondencia CAD](configuracion/correspondencia.json)
- [Informe B2 y CoppeliaSim](evidencias/INFORME_CIERRE_B2_COPPELIA_20261209.md)
- [Registro de reproducción](evidencias/prueba_coppelia_reproduccion.json)
