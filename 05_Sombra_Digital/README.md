# Material técnico para revisión académica

Corte: 9 de diciembre de 2026. Esta carpeta complementa el CAD y la simulación histórica que ya existían en el repositorio.

- [Informe académico de avance](../04_Documentacion/Avance_Sombra_Digital_2026-12-09.md)
- [Código de integración disponible](../06_Integracion/)
- [Seguimiento visual](../04_Vision_Artificial/iPhone_14_Pro/seguimiento.py)
- [Modelo nominal congelado](modelo/modelo_nominal.json) y [umbrales candidatos](modelo/umbrales_residuales_candidatos.json)
- [Configuración diagnóstica](configuracion/Configuracion_Diagnostico.json) y [correspondencia CAD](configuracion/correspondencia.json)
- [Informe B2 y CoppeliaSim](evidencias/INFORME_CIERRE_B2_COPPELIA_20261209.md)
- [Registro de reproducción](evidencias/prueba_coppelia_reproduccion.json)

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
