# Cierre funcional B2 e integración con CoppeliaSim — 9 de diciembre de 2026

## Resultado

Se conserva `nominal_lineal_1`: x_nom(t)=50+109.74518403026438t mm, con nueve ensayos y umbrales sin cambios. El SCADA procesa la última observación y el cruce geométrico antes de cerrar el UUID. Sin par válido de salida registra residual desconocido. F01/F02 se atribuyen a la ficha respectiva; F03/F04 quedan como estados globales, incluso sin UUID. Las series gráficas se actualizan como máximo a 5 Hz sin descartar observaciones aceptadas por fusión.

El puente ZeroMQ sigue en proceso independiente y solo escribe en la copia de escena V2.1. Combina `estado_sombra` V2 con `residual_nominal` y `b1_general`, usa UUID para una pieza virtual, distingue posición observada, estimada, desactualizada y desconocida, y vence publicaciones antiguas. Muestra una referencia nominal solo cuando Python B2 suministra X válida dentro de 50–460 mm. Los modos observada, nominal y comparativa se seleccionan desde el panel SCADA. El color confirmado procede exclusivamente de la cámara original. RPM y ángulo del desviador son telemetría y consigna, respectivamente; no prueban movimiento físico. La rotación virtual de rodillos usa RPM observada; el desplazamiento visual de la superficie no quedó comprobado.

## Verificación y evidencia

- 25/25 pruebas dirigidas de residuales y puente; `py_compile` de interfaz, monitor, puente y prueba de escena aprobado. Son pruebas offline, no validación física.
- CoppeliaSim Edu 4.10.0, simulación detenida: reproducción de cinco estados registrados de R11 (secuencias 23852–23872); la última secuencia fue leída de `ESTADO_SOMBRA_V2`, con una ficha virtual. RPC por estado en la última ejecución: 29.98, 78.50, 117.26, 115.73 y 109.31 ms. Son tiempos de esta muestra pequeña; no demuestran FPS integrados ni latencia de captura.
- Los tres modos se publicaron en una prueba sintética de visualización, etiquetada como tal. Una consulta posterior quedó bloqueada por el cuadro modal de registro de CoppeliaSim, que se cerró. La repetición final del RPC no pudo ejecutarse por rechazo automático al agotarse el límite de uso; no se afirma que esa consulta aprobó.
- Evidencia: `Resultados_Experimentales/Modelo_Nominal/Modelo_Ajustado/prueba_coppelia_reproduccion.json` y `Evidencias/Coppelia_B2_20261209/escena_R11_reproduccion.jpg`. La imagen muestra la escena real detenida; la ficha es un icono de referencia, no una reproducción dimensional validada.

## Correspondencia y límites

`correspondencia.json` conserva origen, escala X de 0.001 m/mm y signo Y negativo. La altura visual y la relación entre barreras físicas y CAD son provisionales. No se verificó con referencias físicas la precisión espacial ni el signo de desplazamiento del desviador. No se abrió COM4, ni se accionaron motor o servo. No se midieron CPU/RAM ni condiciones equivalentes SCADA con/sin CoppeliaSim; la campaña independiente y la validación física integral siguen pendientes. No se reajustó el modelo, los umbrales ni mm_por_cuenta.

## Rutas y puesta en marcha posterior

- Interfaz: `06_Integracion/interfaz_integrada_v121.py`.
- Residuales: `06_Integracion/residuales_nominal.py`.
- Puente: `06_Integracion/puente_coppelia_v2.py`.
- Correspondencia: `02_Gemelo_Digital/Sombra_Digital/correspondencia.json` (sin cambios).
- Escena de trabajo: `02_Gemelo_Digital/Sombra_Digital/Banda_Sombra_Digital_V21.ttt` (sin cambios guardados); no se modificaron scripts Lua.
- Pruebas: `06_Integracion/test_residuales_nominal.py`, `test_puente_coppelia_v2.py`, `test_coppelia_runtime_v2.py`.
- Respaldo previo: `06_Integracion/Respaldos_Configuracion/pre_coppelia_b2_20261209/MANIFIESTO_SHA256.csv` (11 entradas).

Para la siguiente prueba autorizada: disponer del iPhone con Camo, cámara original, seis ArUco y una pieza; comprobar fuente de 12 V, servo independiente y motor detenido antes de conectar COM4 manualmente. Abrir la escena V2.1 en puerto 23000 con el lanzador existente, confirmar simulación detenida y cerrar cualquier aviso modal. Abrir una sola interfaz, activar el modelo nominal y arrancar un solo puente con `--sesion` apuntando al `integracion.jsonl` activo. Verificar frescura, UUID, barreras y correspondencia CAD–ArUco; el operador controla cualquier arranque y parada. No iniciar la campaña independiente sin autorización.
