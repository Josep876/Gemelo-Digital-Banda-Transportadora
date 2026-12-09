# Sombra digital de una banda transportadora

**Trabajo de grado | Ingeniería Mecatrónica | Uniagustiniana**  
**Corte de avance: 9 de diciembre de 2026. Estado: prototipo integrado y evaluación experimental pendiente.**

## Alcance actual

Monitoreo de condición y detección de desviaciones temporales en una banda transportadora mediante una sombra digital orientada al diagnóstico de fallas. Se ha adoptado una arquitectura **unidireccional físico → digital**: CoppeliaSim representa el estado recibido, no controla la planta. El nombre histórico del repositorio se conserva para no romper los enlaces.

La documentación de la [versión mecánica V2.1](https://github.com/Josep876/Gemelo-Digital-Banda-Transportadora/blob/e79dcbfae1ab126e64690ba950b4b06805768fc3/README.md) corresponde a una etapa anterior; no debe interpretarse como el alcance vigente.

## Visualización SCADA

![Interfaz principal SCADA: Monitoreo](05_Sombra_Digital/evidencias/scada/SCADA_Monitoreo_20261209.webp)

*Captura real del 9 de diciembre de 2026. Vista principal de monitoreo: cámaras, telemetría, diagnóstico y contadores. El motor está detenido, las cámaras, ArUco y ESP32 figuran operativos y la conexión a CoppeliaSim no está verificada en esta captura. Es evidencia de la interfaz, no de desempeño diagnóstico definitivo.*

[Consultar la interfaz anterior utilizada para adquirir los datos de construcción del modelo nominal](05_Sombra_Digital/evidencias/scada/SCADA_Analisis_20261208.jpg).

## Arquitectura

```mermaid
flowchart LR
    A[ESP32 y encoder] --> P[Python: fusión y seguimiento]
    B[Cámara USB: HSV y clasificación] --> P
    C[iPhone Camo: HSV auxiliar y ArUco] --> P
    P --> D[B1: reglas de condición]
    P --> E[B2: residuales nominales]
    D --> F[SCADA Tkinter]
    E --> F
    P --> G[CoppeliaSim: receptor pasivo]
    E --> G
    P --> H[Registro JSONL]
    B --> K[Órdenes físicas de clasificación]
    K --> A
```

El motor y el servo se controlan en el prototipo; la representación virtual no envía órdenes. La cámara original conserva la autoridad de clasificación por color. Camo aporta seguimiento métrico e identificación de trayectorias.

## Avance técnico

| Componente | Evidencia y estado |
|---|---|
| CAD y simulación V2.1 | Ensamble, STEP, STL y 16 escenarios simulados conservados en la versión histórica. |
| ESP32, PI y clasificación HSV | Prototipo operativo; firmware y cadena de clasificación física desarrollados. |
| ArUco y seguimiento | Superficie útil de 500 × 100 mm; seis marcadores, cuatro barreras virtuales. |
| Sombra digital y SCADA | Comunicación inicial con las fuentes y CoppeliaSim comprobada; movimiento virtual observado por el operador. |
| Modelo nominal | Nueve ensayos físicos de construcción; modelo lineal congelado. |
| Diagnóstico | B1 por reglas, B2 por residuales y combinación; evidencia física inicial de B2, no validación definitiva. |
| Estabilización | Correcciones de puente, cierre por UUID, gráficas y rendimiento reportadas por Codex; falta recargar y validar físicamente la última revisión. |
| Evaluación independiente | Campaña prevista de 150 ensayos, aún no completada. No se afirma exactitud diagnóstica definitiva. |

## Cumplimiento de objetivos

| Objetivo específico | Estado técnico |
|---|---|
| OE1 · Caracterización del prototipo | Cumplido en el alcance instrumental previsto |
| OE2 · Representación digital automática | Implementado y probado inicialmente; validación de continuidad pendiente |
| OE3 · Detección de desviaciones nominal–observado | Implementado con evidencia física parcial |
| OE4 · Evaluación experimental | Preparación metodológica y piloto; campaña independiente pendiente |

[Consultar matriz de cumplimiento, evidencias y condiciones de cierre](04_Documentacion/Cumplimiento_Objetivos_2026-12-09.md). Los objetivos corresponden a la propuesta académica ajustada, pendiente de aprobación formal.

## Modelo nominal a 70 RPM

**x_nom(t) = 50 + 109,745184 t [mm]**, con tiempo en segundos desde el cruce geométrico de entrada. Dominio: 50–460 mm; tránsito esperado: 3,735927 s. El residual espacial es x_nom − x_obs y el temporal es t_obs − t_nom. Se conserva el modelo y los umbrales candidatos, sin reajuste con datos de evaluación.

| Familia | Condición observada |
|---|---|
| F01 | Atascamiento |
| F02 | Pérdida de confinamiento: invasión lateral, salida lateral completa o desaparición inesperada |
| F03 | Caída de velocidad |
| F04 | Pérdida de imagen de la cámara original |

B2 detecta desviaciones; no identifica por sí solo una clase de falla. Las condiciones sin observación válida se mantienen como información insuficiente.

## Material para revisión

- [Visualización SCADA y gráficas de construcción](05_Sombra_Digital/README.md).
- [Modelo nominal: ecuación, residuales y umbrales](05_Sombra_Digital/modelo/README_modelo_nominal.md).
- [Metodología de detección B1, B2 y B1+B2](05_Sombra_Digital/diagnostico/README_deteccion_fallas.md).
- [Plan de documentación estadística y evaluación](05_Sombra_Digital/estadistica/PLAN_DOCUMENTACION_ESTADISTICA.md).
- [Código de integración disponible](06_Integracion/).
- [Informe de avance y trazabilidad académica](04_Documentacion/Avance_Sombra_Digital_2026-12-09.md).
- [CAD, escena histórica y documentación mecánica](01_CAD/).
- [Firmware histórico](02_Control_ESP32/) y [visión histórica](03_Vision_Artificial/).
- [Documentación técnica anterior](04_Documentacion/README.md).

El repositorio público no contiene necesariamente una copia íntegra del entorno Windows actual. Las versiones de código que se incorporen como evidencia deben identificarse por su corte; no deben sustituir el prototipo operativo sin verificar sus dependencias. No arrancar el motor desde scripts de prueba ni asumir que la escena histórica corresponde a la sombra digital vigente.

## Próximo hito

Validar el puente y las seis vistas con la versión corregida, confirmar cierre de recorridos y adquisición de entrada, implementar el registro por ensayo independiente y evaluar S0, F01, F02, F03 y F04. Conservar ground truth del operador, datos originales y resultados inconclusos.
