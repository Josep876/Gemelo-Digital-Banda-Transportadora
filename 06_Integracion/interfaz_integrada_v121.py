"""SCADA unificado: un solo GestorV12 y Camo supervisor.

Sin --hardware los dispositivos permanecen cerrados. Con --hardware,
«Inicializar sistema» solicita ambas cámaras y COM4 sin arrancar el motor.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
from collections import deque
from datetime import datetime
from pathlib import Path
import shutil
import sys
import threading
import time
import webbrowser
from inicio_coppelia_scada import InicioSombra
import tkinter as tk
from tkinter import ttk, messagebox

import cv2
import numpy as np
from modelo_nominal import (cargar_ensayos, ajustar,
                            cargar as cargar_modelo,
                            sensibilidad as sensibilidad_modelo,
                            comparar_dos_tramos, SALIDA as SALIDA_MODELO)
from residuales_nominal import MonitorResiduales, graficas_construccion, atribuir_b1


def fusionar_camo_pendientes(pendientes, muestra, ultima_secuencia, fusion, aceptar):
    """Entrega B2 cada observación aceptada, incluso cuadros intermedios del ciclo Tk."""
    secuencia, estado, _ = muestra
    ultima=ultima_secuencia; trayectorias=None
    for seq, muestra_estado in pendientes:
        if ultima < seq <= secuencia:
            trayectorias=fusion.camo(muestra_estado)
            aceptar(fusion.estado_sombra or {})
            ultima=seq
    if ultima < secuencia:
        trayectorias=fusion.camo(estado)
        aceptar(fusion.estado_sombra or {})
    return trayectorias


def memoria_proceso_mb():
    """Working set del proceso Windows; None si el sistema no lo expone."""
    try:
        class Contadores(ctypes.Structure):
            _fields_ = [("cb", ctypes.c_ulong), ("fallos_pagina", ctypes.c_ulong),
                        *[(nombre, ctypes.c_size_t) for nombre in (
                            "pico_trabajo", "trabajo", "pico_paginado", "paginado",
                            "pico_no_paginado", "no_paginado", "pagina", "pico_pagina")]]
        dato = Contadores()
        dato.cb = ctypes.sizeof(dato)
        ctypes.windll.kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        ctypes.windll.psapi.GetProcessMemoryInfo.argtypes = (
            ctypes.c_void_p, ctypes.POINTER(Contadores), ctypes.c_ulong)
        ctypes.windll.psapi.GetProcessMemoryInfo.restype = ctypes.c_int
        correcto = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(dato), dato.cb)
        return round(dato.trabajo / 1048576, 1) if correcto else None
    except (AttributeError, OSError):
        return None

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
SCADA_STYLE = {"background": "#0F172A", "panel": "#1E293B", "border": "#334155",
    "accent": "#38BDF8", "text": "#F8FAFC", "muted": "#94A3B8",
    "normal": "#22C55E", "warning": "#F59E0B", "alarm": "#EF4444",
    "unknown": "#64748B", "font": "Segoe UI", "data_font": "Consolas"}
ORIGINAL = ROOT / "04_Vision_Artificial" / "Camara_Original"
if str(ORIGINAL) not in sys.path:
    sys.path.insert(0, str(ORIGINAL))
from interfaz_sombra_v12 import Interfaz  # noqa: E402
from camo_v121 import CamoV121  # noqa: E402
from fusion_v121 import FusionV121  # noqa: E402
from contadores_scada import ContadoresSCADA  # noqa: E402
from calibracion_encoder_v121 import CalibracionEncoder  # noqa: E402
from adquisicion_nominal import AdquisicionNominal  # noqa: E402


def anotar_supervision(frame, estado, trayectorias, historial, segundos_por_id=None,
                       recorridos=None):
    """Dibuja solo observaciones físicas; una oclusión no crea puntos nuevos."""
    segundos_por_id = segundos_por_id or {}
    recorridos = recorridos or {}
    matriz = estado.get("homografia_mm_a_px")
    if matriz is None:
        return []
    escala = frame.shape[1] / max(1, (estado.get("resolucion_camo_px") or [1280])[0])
    transformacion = np.asarray(matriz, dtype=np.float64)
    detecciones = estado.get("detecciones_hsv") or []
    usadas = set()
    visibles = []

    def texto(contenido, xy, tamano=0.38):
        cv2.putText(frame, contenido, xy, cv2.FONT_HERSHEY_SIMPLEX,
                    tamano, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(frame, contenido, xy, cv2.FONT_HERSHEY_SIMPLEX,
                    tamano, (255, 255, 255), 1, cv2.LINE_AA)

    for t in trayectorias or []:
        tid = t.get("id_iphone")
        pos = t.get("posicion_observada_mm")
        if (tid is None or pos is None or
                t.get("estado_seguimiento") not in ("visible", "reidentificado")):
            continue
        px = cv2.perspectiveTransform(np.asarray([[pos]], dtype=np.float32),
                                      transformacion)[0, 0] * escala
        cx, cy = np.rint(px).astype(int)
        if not (0 <= cx < frame.shape[1] and 0 <= cy < frame.shape[0]):
            continue
        if str(tid) in recorridos:
            visibles.append(tid)
        # La asociación de dibujo no modifica la identidad del seguidor.
        opciones = []
        for i, d in enumerate(detecciones):
            if i in usadas or d.get("color_hsv_auxiliar") != t.get("color_hsv_auxiliar"):
                continue
            centro = d.get("centro_px")
            if centro is not None:
                distancia = np.hypot(cx-centro[0]*escala, cy-centro[1]*escala)
                if distancia <= 35:
                    opciones.append((distancia, i))
        if opciones:
            _, indice = min(opciones)
            usadas.add(indice)
            caja = detecciones[indice].get("caja_px")
            if caja:
                x, y, w, h = [round(v*escala) for v in caja]
                cv2.rectangle(frame, (x, y), (x+w, y+h), (0, 0, 0), 4)
                cv2.rectangle(frame, (x, y), (x+w, y+h), (255, 255, 255), 2)
        cv2.circle(frame, (cx, cy), 5, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.circle(frame, (cx, cy), 5, (255, 255, 255), 2, cv2.LINE_AA)
        ruta = historial.setdefault(tid, deque(maxlen=45))
        instante = estado.get("recepcion_monotono_ns") or 0
        if not ruta or ruta[-1][2] != instante:
            ruta.append((cx, cy, instante))
        for (ax, ay, a_ns), (bx, by, b_ns) in zip(ruta, list(ruta)[1:]):
            if 0 < b_ns-a_ns <= 600_000_000:
                cv2.line(frame, (ax, ay), (bx, by), (0, 0, 0), 3, cv2.LINE_AA)
                cv2.line(frame, (ax, ay), (bx, by), (255, 255, 255), 1, cv2.LINE_AA)
        tx = min(max(cx+9, 8), frame.shape[1]-165)
        ty = min(max(cy-14, 55), frame.shape[0]-35)
        texto(f"ID {tid} {t.get('color_hsv_auxiliar','?')} X{pos[0]:.0f} Y{pos[1]:.0f}",
              (tx, ty))
        texto(f"{t.get('estado_seguimiento','visible')} | "
              f"{segundos_por_id.get(str(tid), 0):.1f}s | "
              f"{recorridos.get(str(tid), 'pendiente')[:16]}", (tx, ty+14), 0.34)
    if visibles:
        texto("FICHA CONFIRMADA - ID " + ",".join(map(str, visibles)), (8, 38), 0.43)
        texto("SUPERVISION ACTIVADA", (8, 55), 0.43)
    return visibles


class InterfazIntegrada(Interfaz):
    def __init__(self, root, hardware=False, mm_por_cuenta=None):
        self.fusion = FusionV121(BASE / "Sesiones" / datetime.now().strftime("%Y%m%d_%H%M%S_%f"),
                                mm_por_cuenta=mm_por_cuenta)
        self.calibracion_encoder = CalibracionEncoder(
            BASE / "Resultados" / "Calibracion_Encoder",
            archivo_observaciones=self.fusion.carpeta / "calibracion_encoder" / "observaciones.jsonl")
        self.calibracion_encoder_activa = False
        self._ultimo_estado_calibracion = None
        self._ultima_muestra_encoder = None
        self.camo = None
        self.ultima_secuencia_camo = 0
        self.ultimo_camo_procesado_ns = None
        self.camo_interrumpida = False
        self.ultimo_original_ns = None
        self.ultimo_temporizador_estado_ns = 0
        self._ns_original_actual = None
        self.imagen_camo = None
        self.historial_visual_camo = {}
        self.ventana_camo = None
        self.canvas_camo = None
        self.ventana_calibracion_encoder = None
        self.ensayo_activo = False
        self.estado_camo = tk.StringVar(value="Camo principal cerrado · iPhone 14 Pro Ancho 1×")
        fuentes = ttk.Frame(root, padding=(8, 5, 8, 0))
        fuentes.pack(fill="x")
        tk.Label(fuentes, textvariable=self.estado_camo, wraplength=650,
                 height=2, anchor="w", justify="left").pack(fill="x")
        if hardware:
            acciones = ttk.Frame(fuentes)
            acciones.pack(anchor="w")
            ttk.Button(acciones, text="Abrir/reintentar Camo",
                       command=self.abrir_camo).pack(side="left")
            ttk.Button(acciones, text="PARAR", command=self.parar).pack(side="left", padx=6)
            ttk.Button(acciones, text="Auto Test", command=self.auto_test).pack(side="left")
            ttk.Button(acciones, text="Avanzado…",
                       command=self.abrir_avanzado).pack(side="left", padx=6)
            ttk.Button(acciones, text="RESTABLECER FALLAS",
                       command=self.restablecer_fallas).pack(side="left", padx=6)
            ensayo = ttk.Frame(fuentes)
            ensayo.pack(anchor="w", pady=(3, 0))
            ttk.Button(ensayo, text="Inicializar sistema", command=self.inicializar_sistema).pack(side="left")
            self.boton_ensayo = ttk.Button(ensayo, text="Iniciar ensayo",
                                           command=self.toggle_ensayo)
            self.boton_ensayo.pack(side="left", padx=6)
            ttk.Button(ensayo, text="Exportar resultados",
                       command=self.exportar_resultados).pack(side="left")
            ttk.Button(ensayo, text="CONFIGURACIÓN DE DIAGNÓSTICO",
                       command=self.abrir_config_diagnostico).pack(side="left", padx=5)
        super().__init__(root, hardware=hardware)
        self.inicio_coppelia = InicioSombra()
        self._inicio_coppelia_en_curso = False
        self._coppelia_error = None
        self.canvas.configure(height=230)
        # El panel heredado queda fuera del alto útil del portátil: sus acciones
        # se presentan arriba, donde STOP permanece siempre accesible.
        frames = [w for w in root.winfo_children() if isinstance(w, ttk.Frame)]
        if frames:
            frames[-1].pack_forget()
        if hardware:
            fisicos = ttk.Frame(fuentes)
            fisicos.pack(anchor="w", pady=(3, 0))
            ttk.Button(fisicos, text="Cámara original", command=self.abrir_camara).pack(side="left")
            ttk.Button(fisicos, text="Conectar COM4", command=self.conectar).pack(side="left", padx=5)
            ttk.Button(fisicos, text="Arrancar", command=self.arrancar).pack(side="left")
            ttk.Button(fisicos, text="Aplicar RPM", command=self.aplicar).pack(side="left", padx=5)
            ttk.Label(fisicos, text="RPM").pack(side="left")
            tk.Scale(fisicos, variable=self.rpm, from_=50, to=80, orient="horizontal",
                     length=100, showvalue=True).pack(side="left")
        root.title("Banda · visión, ESP32 V1.2.1 e iPhone")
        root.geometry(f"{min(680, root.winfo_screenwidth()-20)}x"
                      f"{min(700, root.winfo_screenheight()-60)}+0+0")
        self.piezas_integradas = tk.StringVar(value="Sin observaciones integradas")
        tk.Label(root, textvariable=self.piezas_integradas, wraplength=640,
                 height=1, anchor="w").pack(
            before=self.canvas, anchor="w", padx=8)
        self.estado_calibracion_encoder = tk.StringVar(value="Modo inactivo · clasificación normal")
        self.medicion_calibracion_encoder = tk.StringVar(value="Franja X/Y: — · encoder: — · Δ: —")
        self.resultado_calibracion_encoder = tk.StringVar(value="Factor experimental: — · no aplicado")
        self.distancia_referencia_encoder = tk.StringVar(value="")
        self.ensayo_encoder = tk.StringVar(value="A01")
        state = "normal" if hardware else "disabled"
        self.estado_diagnostico = tk.StringVar(value="Diagnóstico: esperando fuentes válidas")
        self.estado_coppelia = tk.StringVar(value="CoppeliaSim: ventana nativa; puente no comprobado en esta sesión")
        tk.Label(root, textvariable=self.estado_diagnostico, wraplength=640,
                 height=1, anchor="w").pack(
            before=self.canvas, anchor="w", padx=8)
        self.panel_alarmas = tk.Frame(root)
        self.panel_alarmas.pack(before=self.canvas, fill="x", padx=8, pady=(2, 3))
        self.panel_alarmas.grid_columnconfigure(0, weight=1)
        self.panel_alarmas.grid_columnconfigure(1, weight=1)
        def indicador(variable, fila, columna):
            label = tk.Label(self.panel_alarmas, textvariable=variable, anchor="w",
                padx=5, pady=3, bg="#fff3cd", fg="#3b3000", width=39)
            label.grid(row=fila, column=columna, sticky="ew", padx=1, pady=1)
            return label
        self.estado_f01 = tk.StringVar(value="FALLA 01 · esperando seguimiento y motor")
        self.indicador_f01 = indicador(self.estado_f01, 0, 0)
        self.estado_f02 = tk.StringVar(value="FALLA 02 · PÉRDIDA DE CONFINAMIENTO · esperando contorno")
        self.indicador_f02 = indicador(self.estado_f02, 0, 1)
        self.estado_rpm = tk.StringVar(value="FALLA 03 · sin telemetría")
        self.indicador_rpm = indicador(self.estado_rpm, 1, 1)
        self.estado_f08 = tk.StringVar(value="FALLA 04 · esperando imagen original")
        self.indicador_f08 = indicador(self.estado_f08, 1, 0)
        tk.Label(root, textvariable=self.estado_coppelia, wraplength=640,
                 height=1, anchor="w").pack(
            before=self.canvas, anchor="w", padx=8)
        # La contabilidad de producción queda fuera de la vista del operador.
        for panel in root.winfo_children():
            for child in panel.winfo_children():
                if isinstance(child, ttk.Label) and child.cget("textvariable") == str(self.cuentas):
                    child.pack_forget()

    def abrir_avanzado(self):
        """Conserva accesible el trabajo experimental suspendido del encoder."""
        if getattr(self, "avanzado", None) and self.avanzado.winfo_exists():
            self.avanzado.lift()
            return
        self.avanzado = tk.Toplevel(self.root)
        self.avanzado.title("Configuración avanzada")
        ttk.Label(self.avanzado, text="Calibración métrica del encoder: suspendida; datos conservados.",
                  padding=12).pack()
        ttk.Button(self.avanzado, text="Abrir calibración experimental",
                   command=self.abrir_ventana_calibracion_encoder).pack(pady=(0, 12))

    def abrir_config_diagnostico(self):
        if getattr(self, "ventana_diagnostico", None) and self.ventana_diagnostico.winfo_exists():
            self.ventana_diagnostico.lift()
            return
        self.ventana_diagnostico = tk.Toplevel(self.root)
        self.ventana_diagnostico.title("CONFIGURACIÓN DE DIAGNÓSTICO")
        self.tiempo_f01 = tk.StringVar(value=str(
            self.fusion.diagnostico.cfg["f01"]["sin_progreso_s"]))
        self.tiempo_f02 = tk.StringVar(value=str(
            self.fusion.diagnostico.cfg["f02"]["desviacion_s"]))
        for fila, (texto, variable) in enumerate((
            ("Tiempo FALLA 01 · Atascamiento (s)", self.tiempo_f01),
            ("Tiempo FALLA 02 - PÉRDIDA DE CONFINAMIENTO DE LA PIEZA (s)", self.tiempo_f02))):
            ttk.Label(self.ventana_diagnostico, text=texto).grid(
                row=fila, column=0, sticky="w", padx=8, pady=5)
            tk.Spinbox(self.ventana_diagnostico, from_=0.5, to=30.0,
                       increment=0.5, textvariable=variable, width=6).grid(
                row=fila, column=1, padx=8, pady=5)
        ttk.Button(self.ventana_diagnostico, text="APLICAR TIEMPOS",
                   command=self.aplicar_tiempos_diagnostico).grid(
            row=2, column=0, columnspan=2, pady=(5, 10))

    def aplicar_tiempos_diagnostico(self):
        try:
            evento = self.fusion.diagnostico.aplicar_tiempos(
                self.tiempo_f01.get(), self.tiempo_f02.get(), time.monotonic_ns())
        except (ValueError, OSError) as exc:
            messagebox.showwarning("Tiempos no aplicados", str(exc),
                                   parent=self.ventana_diagnostico)
            return
        self.fusion._escribir("cambio_tiempos_diagnostico", evento)
        self.fusion.publicar_estado("cambio_tiempos_diagnostico")

    def restablecer_fallas(self):
        sombra = self.fusion.estado_sombra or {}
        condiciones = {"original": (sombra.get("original") or {}).get("estado"),
            "camo": (sombra.get("camo") or {}).get("estado"),
            "calibracion": (sombra.get("camo") or {}).get("calibracion"),
            "esp32": (sombra.get("esp32") or {}).get("estado"),
            "motor": ((sombra.get("esp32") or {}).get("telemetria") or {}).get("motor"),
            "ids_seguidos": [t.get("id_iphone") for t in sombra.get("trayectorias") or []]}
        evento = self.fusion.diagnostico.restablecer(time.monotonic_ns(), condiciones)
        self.fusion._escribir("restablecimiento_diagnostico", evento)
        self.fusion.publicar_estado("restablecimiento_diagnostico")

    def auto_test(self):
        """Solo consulta estados existentes; nunca envía órdenes."""
        s = self.fusion.estado_sombra or {}
        camo = s.get("camo") or {}
        esp = s.get("esp32") or {}
        original = s.get("original") or {}
        resultado = (f"Original: {original.get('estado', 'desconocido')}\n"
                     f"iPhone: {camo.get('estado', 'desconocido')} · ArUco: "
                     f"{len(camo.get('aruco_ids_detectados') or [])} · "
                     f"calibración: {camo.get('calibracion', 'desconocida')}\n"
                     f"ESP32: {esp.get('estado', 'desconocido')}\n"
                     "CoppeliaSim: verificar puente y escena en su ventana nativa")
        self.fusion._escribir("auto_test", {"resultado": resultado})
        messagebox.showinfo("Auto Test · solo lectura", resultado, parent=self.root)

    def inicializar_sistema(self):
        """Prepara dispositivos mediante sus propietarios existentes; no mueve la banda."""
        if not self.hardware:
            return
        if self.camara is None:
            self.abrir_camara()
        if self.camo is None:
            self.abrir_camo()
        if not (self.gestor and self.gestor.conectado):
            self.conectar()
        self.fusion._escribir("inicializar_sistema", {"motor_solicitado": False,
            "camara_original_abierta": self.camara is not None,
            "iphone_solicitado": self.camo is not None,
            "com4_solicitado": self.gestor is not None})

    def toggle_ensayo(self):
        self.ensayo_activo = not self.ensayo_activo
        self.boton_ensayo.configure(text="Finalizar ensayo" if self.ensayo_activo else "Iniciar ensayo")
        self.fusion._escribir("ensayo_inicio" if self.ensayo_activo else "ensayo_fin",
                             {"motor_solicitado": False})

    def exportar_resultados(self):
        """Exporta una copia puntual del JSONL sin alterar la sesión activa."""
        self.fusion.diario.flush()
        destino = BASE / "Resultados" / f"Sesion_{self.fusion.carpeta.name}_{datetime.now():%H%M%S}.jsonl"
        destino.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.fusion.carpeta / "integracion.jsonl", destino)
        messagebox.showinfo("Resultados de sesión",
            f"Copia exportada:\n{destino}",
            parent=self.root)

    def mostrar(self, frame):
        # Solo cambia la escala de presentación; HSV utiliza el cuadro original.
        vista = cv2.resize(frame, (307, 230), interpolation=cv2.INTER_AREA)
        super().mostrar(vista)

    def abrir_ventana_calibracion_encoder(self):
        """Abre los controles del modo en una ventana auxiliar dimensionada a pantalla."""
        if self.ventana_calibracion_encoder is not None and self.ventana_calibracion_encoder.winfo_exists():
            self.ventana_calibracion_encoder.deiconify()
            self.ventana_calibracion_encoder.lift()
            return
        win = tk.Toplevel(self.root)
        self.ventana_calibracion_encoder = win
        win.title("Calibración encoder · franja beige")
        screen_w, screen_h = win.winfo_screenwidth(), win.winfo_screenheight()
        width, height = min(760, screen_w - 40), min(390, screen_h - 80)
        win.geometry(f"{width}x{height}+20+40")
        win.minsize(min(620, width), min(340, height))
        win.protocol("WM_DELETE_WINDOW", self.cerrar_ventana_calibracion_encoder)
        panel = ttk.Frame(win, padding=10)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, textvariable=self.estado_calibracion_encoder,
                  wraplength=width - 30).pack(anchor="w", pady=(0, 5))
        ttk.Label(panel, textvariable=self.medicion_calibracion_encoder,
                  wraplength=width - 30).pack(anchor="w", pady=3)
        ttk.Label(panel, textvariable=self.resultado_calibracion_encoder,
                  wraplength=width - 30).pack(anchor="w", pady=(3, 8))
        state = "normal" if self.hardware else "disabled"
        row = ttk.Frame(panel); row.pack(fill="x", pady=3)
        self.boton_modo_encoder = ttk.Button(row, text="Activar Calibración encoder",
            command=self.toggle_calibracion_encoder, state=state)
        self.boton_modo_encoder.pack(side="left")
        ttk.Button(row, text="Verificar ArUco", command=self.verificar_calibracion_encoder,
                   state=state).pack(side="left", padx=5)
        ttk.Label(row, text="Ensayo").pack(side="left", padx=(10, 3))
        self.selector_ensayo = ttk.Combobox(row, textvariable=self.ensayo_encoder,
            values=("A01", "A02", "A03", "A04", "A05"), width=6, state="readonly")
        self.selector_ensayo.pack(side="left")
        row = ttk.Frame(panel); row.pack(fill="x", pady=3)
        ttk.Button(row, text="Capturar inicial", command=lambda: self.capturar_extremo_encoder("inicio"),
                   state=state).pack(side="left")
        ttk.Button(row, text="Capturar final", command=lambda: self.capturar_extremo_encoder("fin"),
                   state=state).pack(side="left", padx=5)
        ttk.Button(row, text="Guardar ensayo", command=self.guardar_ensayo_encoder,
                   state=state).pack(side="left")
        ttk.Button(row, text="Exportar CSV/análisis", command=self.exportar_ensayos_encoder,
                   state=state).pack(side="left", padx=5)
        row = ttk.Frame(panel); row.pack(fill="x", pady=3)
        ttk.Label(row, text="Referencia independiente (mm)").pack(side="left")
        ttk.Entry(row, textvariable=self.distancia_referencia_encoder, width=9).pack(side="left", padx=5)
        ttk.Button(row, text="Capturar ref. A", command=lambda: self.capturar_referencia_encoder("inicio"),
                   state=state).pack(side="left")
        ttk.Button(row, text="Capturar ref. B", command=lambda: self.capturar_referencia_encoder("fin"),
                   state=state).pack(side="left", padx=5)
        ttk.Button(row, text="Evaluar referencia", command=self.evaluar_referencia_encoder,
                   state=state).pack(side="left")
        ttk.Label(panel, text=("Ensayos: A01–A04 para ajuste y A05 independiente; objetivos de recorrido "
            "100/150/350/400/400 mm. Solo registrar extremos con la banda detenida. "
            "El modo bloquea SORT y no aplica el factor experimental."),
            wraplength=width - 30).pack(anchor="w", pady=(8, 0))

    def cerrar_ventana_calibracion_encoder(self):
        if self.calibracion_encoder_activa:
            self.desactivar_calibracion_encoder(registrar=True)
        if self.ventana_calibracion_encoder is not None:
            self.ventana_calibracion_encoder.destroy()
        self.ventana_calibracion_encoder = None

    def registrar(self, tipo, datos):
        super().registrar(tipo, datos)
        if tipo == "deteccion":
            self.fusion.original(datos["id_provisional"], datos["color"],
                                 datos["centro_px_analisis"], ns=self._ns_original_actual)
        elif tipo == "conexion":
            self.fusion.fuente_estado("esp32", True)
        elif tipo in ("telemetry", "event", "comando", "heartbeat_timing",
                      "serial_worker_timing", "error", "rechazo_local",
                      "linea_invalida", "sin_confirmacion", "sin_confirmacion_sort"):
            self.fusion.serial(tipo, datos.get("datos", datos),
                               host_wall_ns=datos.get("host_ns"))

    def procesar_imagen(self, frame, offline=False):
        ns = time.monotonic_ns()  # recepción/procesamiento, no captura en el sensor
        intervalo_ms = (round((ns - self.ultimo_original_ns) / 1e6, 2)
                        if self.ultimo_original_ns is not None and not offline else None)
        self.ultimo_original_ns = ns if not offline else None
        self._ns_original_actual = ns
        # Un cuadro casi uniforme y negro es inválido; una escena estática no.
        imagen_valida = bool(frame.max() >= 5 and frame.std() >= 2)
        if self.calibracion_encoder_activa:
            self.pieza.set("Calibración encoder activa · clasificación HSV y SORT suspendidos")
            self.mostrar(frame)
            presentes = []
            self.fusion.original_frame(presentes, ns, offline=offline,
                                       intervalo_ms=intervalo_ms,
                                       imagen_valida=imagen_valida)
            self.fusion._escribir("fotograma_original_procesado", {
                "fuente": "Web Camera", "modo": "calibracion_encoder",
                "dimensiones_px": list(frame.shape[1::-1]),
                "intervalo_recepcion_procesamiento_ms": intervalo_ms,
                "clasificacion_suspendida": True}, ns)
            self._ns_original_actual = None
            return
        try:
            super().procesar_imagen(frame, offline=offline)
        finally:
            self._ns_original_actual = None
        ahora = time.monotonic()
        presentes = [{"id_original": p.id, "color": p.color,
                      "centro_px": list(p.centro)} for p in self.vision.piezas
                     if not self.calibracion_encoder_activa and p.confirmada and ahora - p.ultimo < 0.15]
        self.fusion.original_frame(presentes, ns, offline=offline,
                                   intervalo_ms=intervalo_ms,
                                   imagen_valida=imagen_valida)
        self.fusion._escribir("fotograma_original_procesado", {
            "fuente": "Web  Camera", "modo": "offline" if offline else "fisico",
            "dimensiones_px": list(frame.shape[1::-1]),
            "intervalo_recepcion_procesamiento_ms": intervalo_ms,
            "ids_en_memoria": [p.id for p in self.vision.piezas]}, ns)

    def abrir_ivcam(self):
        """Compatibilidad histórica; fuera de los controles operativos."""
        self.abrir_fuente_iphone("e2eSoft iVCam")

    def abrir_camo(self):
        self.abrir_fuente_iphone("Camo")

    def abrir_fuente_iphone(self, nombre):
        if self.camo:
            self.cerrar_camo()
        if self.ventana_camo is None or not self.ventana_camo.winfo_exists():
            self.ventana_camo = tk.Toplevel(self.root)
            self.ventana_camo.title(f"iPhone 14 Pro · {nombre} · Ancho 1×")
            self.ventana_camo.geometry(
                f"+{max(0, self.root.winfo_screenwidth()-660)}+100")
            self.ventana_camo.protocol("WM_DELETE_WINDOW", self.cerrar_camo)
            self.canvas_camo = tk.Canvas(self.ventana_camo, width=640, height=360,
                                         background="#15191e")
            self.canvas_camo.pack(padx=8, pady=8)
            self.camo_image_id = self.canvas_camo.create_image(0, 0, anchor="nw")
        self.camo = CamoV121(self.fusion.velocidad_encoder_vigente, nombre)
        self.camo.start()
        self.estado_camo.set(f"Buscando {nombre} por nombre; objetivo 1280×720 @ 30 FPS")

    def cerrar_camo(self):
        if self.calibracion_encoder_activa:
            self.desactivar_calibracion_encoder(registrar=True)
        if self.camo:
            self.camo.cerrar()
            self.camo = None
        self.fusion.fuente_estado("camo", False)
        if self.ventana_camo is not None and self.ventana_camo.winfo_exists():
            self.ventana_camo.destroy()
        self.ventana_camo = None
        self.canvas_camo = None
        self.imagen_camo = None
        self.ultima_secuencia_camo = 0
        self.ultimo_camo_procesado_ns = None
        self.camo_interrumpida = False
        self.estado_camo.set("Fuente iPhone cerrada · sin nuevas observaciones")

    def actualizar(self):
        original_abierta = self.camara is not None
        serial_conectado = bool(self.gestor and self.gestor.conectado)
        super().actualizar()
        ahora_estado_ns = time.monotonic_ns()
        if ahora_estado_ns - self.ultimo_temporizador_estado_ns >= 500_000_000:
            self.ultimo_temporizador_estado_ns = ahora_estado_ns
            self.fusion.publicar_estado("temporizador_f08", ahora_estado_ns)
        if original_abierta and self.camara is None:
            self.fusion.fuente_estado("original", False)
        if serial_conectado and not (self.gestor and self.gestor.conectado):
            self.fusion.fuente_estado("esp32", False)
        if self.camo:
            if self.camo.error:
                self.fusion.fuente_estado("camo", False)
            self.estado_camo.set(self.camo.estado +
                                 (f" · {self.camo.error}" if self.camo.error else ""))
            pendientes, muestra = self.camo.extraer_muestras()
            if (not self.camo.error and muestra and
                    muestra[0] != self.ultima_secuencia_camo and self.canvas_camo):
                secuencia, estado, frame = muestra
                ultima_anterior = self.ultima_secuencia_camo
                ahora_ns = time.monotonic_ns()
                if self.camo_interrumpida:
                    self.fusion._escribir("camo_reanudado", {"secuencia": secuencia}, ahora_ns)
                    self.camo_interrumpida = False
                self.ultimo_camo_procesado_ns = ahora_ns
                inicio_fusion = time.perf_counter_ns()
                aceptar=(lambda s:self._actualizar_residuales(s,observacion=True)) \
                    if hasattr(self,"_actualizar_residuales") else (lambda s:None)
                trayectorias=fusionar_camo_pendientes(pendientes,muestra,ultima_anterior,
                                                      self.fusion,aceptar)
                self.ultima_secuencia_camo = secuencia
                self._ultimo_fusion_camo_ms = (time.perf_counter_ns() - inicio_fusion) / 1e6
                if self.calibracion_encoder_activa:
                    self._procesar_muestra_encoder(secuencia, estado)
                diagnostico_camo = (self.fusion.estado_sombra or {}).get("diagnostico") or {}
                f01 = diagnostico_camo.get("f01_a") or {}
                f01b = diagnostico_camo.get("f01_b") or {}
                f02 = diagnostico_camo.get("f02") or {}
                matriz = estado.get("homografia_mm_a_px")
                escala = 640 / max(1, (estado.get("resolucion_camo_px") or [1280])[0])
                if matriz:
                    for t in trayectorias or []:
                        tid = t.get("id_iphone")
                        if tid not in (f02.get("ids_alerta", []) + f02.get("ids_advertencia", [])):
                            continue
                        contorno = t.get("contorno_lateral_mm") or {}
                        lado = (f02.get("lados") or {}).get(str(tid))
                        if lado not in ("positivo", "negativo") or not contorno:
                            continue
                        xmin = max(0, float(contorno["x_min"]))
                        xmax = min(355, float(contorno["x_max"]))
                        if xmax <= xmin:
                            continue
                        y = 50 if lado == "positivo" else -50
                        puntos = np.array([[[xmin, y], [xmax, y]]], dtype=np.float32)
                        limite = cv2.perspectiveTransform(
                            puntos, np.asarray(matriz, dtype=np.float64))[0]
                        a, b = np.rint(limite * escala).astype(int)
                        color = (0, 0, 255) if tid in f02.get("ids_alerta", []) else (0, 255, 255)
                        cv2.line(frame, tuple(a), tuple(b), color, 3, cv2.LINE_AA)
                inicio_vista = time.perf_counter_ns()
                visibles_confirmadas = anotar_supervision(
                    frame, estado, trayectorias, self.historial_visual_camo,
                    f01.get("segundos_sin_movimiento"), f01b.get("trayectorias"))
                ancho_vista = max(1, self.canvas_camo.winfo_width())
                alto_vista = max(1, self.canvas_camo.winfo_height())
                factor_vista = min(ancho_vista/frame.shape[1], alto_vista/frame.shape[0])
                vista_camo = cv2.resize(frame,
                    (max(1, int(frame.shape[1]*factor_vista)),
                     max(1, int(frame.shape[0]*factor_vista))),
                    interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(vista_camo, cv2.COLOR_BGR2RGB)
                ppm = f"P6\n{rgb.shape[1]} {rgb.shape[0]}\n255\n".encode() + rgb.tobytes()
                self.imagen_camo = tk.PhotoImage(data=ppm, format="PPM")
                self.canvas_camo.itemconfigure(self.camo_image_id, image=self.imagen_camo)
                self.canvas_camo.coords(self.camo_image_id, ancho_vista // 2, alto_vista // 2)
                self._ultima_vista_tk_ms = (time.perf_counter_ns() - inicio_vista) / 1e6
                resumen = [f"iPhone {t['id_iphone']} / original {t['id_original'] or '?'}: "
                           f"{t['estado_seguimiento']} · {t['origen_posicion']}"
                           for t in trayectorias]
                completadas = [tid for tid in visibles_confirmadas if
                    (f01b.get("trayectorias") or {}).get(str(tid)) == "recorrido_completado"]
                self.piezas_integradas.set(
                    "SALIDA CONFIRMADA - ID " + ",".join(map(str, completadas)) if completadas else
                    "FICHA CONFIRMADA - ID " + ",".join(map(str, visibles_confirmadas)) +
                    " · SUPERVISIÓN ACTIVADA" if visibles_confirmadas else
                    (" | ".join(resumen) if resumen else "Sin pieza visible"))
                visibles = sum(t.get("estado_seguimiento") in ("visible", "reidentificado")
                               for t in estado.get("trayectorias", []))
                self.estado_camo.set(
                    f"{self.camo.nombre_dispositivo} {self.camo.configuracion.get('backend', '?')} "
                    f"{estado.get('resolucion_camo_px', [])} · ArUco "
                    f"{len(estado.get('aruco_ids_detectados', []))} detectados · "
                    f"calibración {estado.get('calibracion', 'desconocida')} · "
                    f"seguimiento visible {visibles} · captura efectiva "
                    f"{self.camo.configuracion.get('efectivos', {}).get('ancho', '?')}×"
                    f"{self.camo.configuracion.get('efectivos', {}).get('alto', '?')} @ "
                    f"{self.camo.configuracion.get('efectivos', {}).get('fps', '?')} FPS")
            elif (self.ultimo_camo_procesado_ns is not None and
                  not self.camo_interrumpida and
                  time.monotonic_ns() - self.ultimo_camo_procesado_ns > 500_000_000):
                self.camo_interrumpida = True
                self.fusion._escribir("camo_sin_cuadros_nuevos", {
                    "umbral_ms": 500, "alcance": "interrupcion de recepcion/procesamiento en PC"})
                self.fusion.publicar_estado("camo_sin_cuadros")
                self.estado_camo.set("Camo: sin cuadros nuevos >500 ms; revisar fuente y reintentar")
        if self.calibracion_encoder_activa and self.camo and self.camo.error:
            self.estado_calibracion_encoder.set(
                f"Calibración activa · fuente caída: {self.camo.error} · sin nuevas mediciones")
        sombra = self.fusion.estado_sombra or {}
        diagnostico = sombra.get("diagnostico") or {}
        f01 = diagnostico.get("f01_a") or {}
        f01b = diagnostico.get("f01_b") or {}
        f02 = diagnostico.get("f02") or {}
        rpm = diagnostico.get("rpm") or {}
        def pintar(label, estado):
            colores = {"alarma": ("#a91521", "white"),
                "normal": ("#b7e4c7", "#123c23"),
                "motor_detenido_o_boost": ("#b7e4c7", "#123c23")}
            bg, fg = colores.get(estado, ("#fff3cd", "#3b3000"))
            label.configure(bg=bg, fg=fg)
        if f01.get("estado") == "alarma":
            self.estado_f01.set(f"FALLA 01 · ATASCAMIENTO ID {f01.get('ids_alerta')}")
            pintar(self.indicador_f01, "alarma")
        elif f01.get("estado") == "vigilancia":
            tiempos = f01.get("segundos_sin_movimiento") or {}
            texto = ", ".join(f"ID {i}: {v:.1f}/{f01.get('umbral_s', 3):.1f} s"
                              for i, v in tiempos.items())
            self.estado_f01.set("FALLA 01 · " + (texto or "vigilando avance"))
            pintar(self.indicador_f01, "vigilancia")
        elif f01.get("motor_observado") == "STOPPED" or diagnostico.get("motor_observado") == "STOPPED":
            self.estado_f01.set("FALLA 01 · motor detenido")
            pintar(self.indicador_f01, "normal")
        else:
            self.estado_f01.set("FALLA 01 · sin evidencia suficiente")
            pintar(self.indicador_f01, "informacion_insuficiente")
        ids_02 = f02.get("ids_alerta") or f02.get("ids_advertencia") or []
        tiempos_02 = f02.get("segundos_desviacion") or {}
        detalle_02 = ", ".join(f"ID {i}: {tiempos_02.get(str(i), 0):.1f}/{f02.get('umbral_s', 3):.1f} s"
                               for i in ids_02)
        self.estado_f02.set(f"FALLA 02 · CONFINAMIENTO · {f02.get('estado', 'sin datos')}" +
                            (" · " + detalle_02 if detalle_02 else ""))
        pintar(self.indicador_f02, f02.get("estado"))
        ref, real, error = rpm.get("referencia_rpm"), rpm.get("rpm_real"), rpm.get("error_rpm")
        self.estado_rpm.set(f"FALLA 03 · RPM {ref if ref is not None else '?'} / {real if real is not None else '?'} "
            f"Δ{round(error, 1) if error is not None else '?'} · {rpm.get('estado', 'sin datos')}")
        pintar(self.indicador_rpm, rpm.get("estado"))
        f08 = diagnostico.get("f08") or {}
        if f08.get("estado") == "alarma":
            self.estado_f08.set(f"FALLA 04 · {f08.get('subtipo')}")
            pintar(self.indicador_f08, "alarma")
        elif f08.get("estado") == "normal":
            self.estado_f08.set("FALLA 04 · imagen original válida")
            pintar(self.indicador_f08, "normal")
        elif f08.get("estado") == "retardo":
            self.estado_f08.set("FALLA 04 · imagen original retrasada")
            pintar(self.indicador_f08, "retardo")
        else:
            self.estado_f08.set("FALLA 04 · esperando imagen original")
            pintar(self.indicador_f08, "espera")
        alarmas = [nombre + ("*" if datos.get("estado") == "alarma_sin_fuente" else "")
            for nombre, datos in (("01", f01), ("02", f02),
            ("03", rpm), ("04", f08))
            if datos.get("estado") in ("alarma", "alarma_sin_fuente")]
        self.estado_diagnostico.set(
            f"FUENTES · original {diagnostico.get('original', 'desconocida')} · "
            f"iPhone {diagnostico.get('supervision', 'desconocida')} · "
            f"alarmas {','.join(alarmas) if alarmas else 'ninguna'}")

    def toggle_calibracion_encoder(self):
        if self.calibracion_encoder_activa:
            self.desactivar_calibracion_encoder(registrar=True)
            return
        try:
            if not self.camo or not self.camo.is_alive() or not self.camo.muestra:
                raise ValueError("Abra iVCam y espere cuadros válidos antes de activar el modo")
            muestra = self.fusion.telemetria_cercana(time.monotonic_ns())
            datos = muestra.get("datos") or {}
            if not muestra.get("fresca") or datos.get("motor") != "STOPPED":
                raise ValueError("Se requiere COM4 con telemetría fresca y motor STOPPED")
            if self.gestor and hasattr(self.gestor, "bloquear_clasificacion"):
                descartadas = self.gestor.bloquear_clasificacion(True)
            else:
                descartadas = 0
            self.calibracion_encoder_activa = True
            self.camo.activar_calibracion_encoder(True)
            self.boton_modo_encoder.configure(text="Desactivar Calibración encoder")
            self.estado_calibracion_encoder.set(
                "Modo activo · SORT bloqueado · franja beige · solo observaciones ArUco vigentes")
            self.fusion._escribir("calibracion_encoder_modo", {
                "activa": True, "sort_bloqueados": True,
                "sort_pendientes_descartados": descartadas,
                "motor": datos.get("motor"), "modo": datos.get("mode"),
                "telemetria_host_monotonic_ns": muestra.get("host_monotonic_ns"),
                "separacion_recepcion_ms": muestra.get("separacion_ms")})
        except (RuntimeError, ValueError) as exc:
            messagebox.showwarning("Calibración encoder", str(exc), parent=self.root)

    def desactivar_calibracion_encoder(self, registrar=False):
        self.calibracion_encoder_activa = False
        if self.camo:
            self.camo.activar_calibracion_encoder(False)
        if self.gestor and hasattr(self.gestor, "bloquear_clasificacion"):
            self.gestor.bloquear_clasificacion(False)
        if getattr(self, "boton_modo_encoder", None):
            self.boton_modo_encoder.configure(text="Activar Calibración encoder")
        if registrar and getattr(self, "fusion", None) and not self.fusion.diario.closed:
            self.fusion._escribir("calibracion_encoder_modo", {
                "activa": False, "sort_bloqueados": False})
        if getattr(self, "estado_calibracion_encoder", None):
            self.estado_calibracion_encoder.set("Modo inactivo · clasificación normal reanudada")

    def _procesar_muestra_encoder(self, secuencia, estado):
        franja = estado.get("franja_calibracion") or {
            "host_observacion_monotonic_ns": time.monotonic_ns(),
            "deteccion_valida": False, "estado_deteccion": "sin_dato",
            "posicion_observada_mm": None}
        ns = int(franja.get("host_observacion_monotonic_ns") or time.monotonic_ns())
        telemetria = self.fusion.telemetria_cercana(ns)
        sample = self.calibracion_encoder.observar(
            franja, telemetria, secuencia, estado.get("calibracion", "desconocida"),
            estado.get("calidad_homografia"), estado.get("aruco_ids_detectados"))
        self._ultima_muestra_encoder = sample
        self._ultimo_estado_calibracion = estado
        self.fusion._escribir("calibracion_encoder_observacion", sample, ns)
        evento = sample.get("evento_conteo_parado")
        if evento:
            self.fusion._escribir("calibracion_encoder_conteo_parado", evento, ns)
        posicion = sample.get("posicion_observada_mm") if sample.get("muestra_valida") else None
        tele = telemetria.get("datos") or {}
        cuenta = sample.get("counts_forward") if sample.get("telemetria_fresca") else None
        delta_c = delta_x = factor = None
        if self.calibracion_encoder.base and posicion and cuenta is not None:
            delta_c = int(cuenta) - int(self.calibracion_encoder.base["counts_forward"])
            delta_x = float(posicion[0]) - float(self.calibracion_encoder.base["posicion_observada_mm"][0])
            if delta_c and delta_x * delta_c > 0:
                factor = abs(delta_x / delta_c)
        xy = (f"X={posicion[0]:.1f} Y={posicion[1]:.1f} mm" if posicion else
              f"franja {sample.get('estado_deteccion')} · posición desconocida")
        count_text = str(cuenta) if cuenta is not None else "— (telemetría no fresca)"
        delta_text = (f"ΔX={delta_x:+.1f} mm · Δcuentas={delta_c:+d}"
                      if delta_x is not None and delta_c is not None else "Δ desde inicial: —")
        self.medicion_calibracion_encoder.set(
            f"Franja {xy} · counts_forward={count_text} · {delta_text} · "
            f"RPM={tele.get('rpm_f', '—')} · motor={tele.get('motor', 'desconocido')} "
            f"({tele.get('mode', '—')}) · Δt recepción={telemetria.get('separacion_ms', '—')} ms")
        factor_text = f"{factor:.6f} mm/cuenta" if factor is not None else "—"
        self.resultado_calibracion_encoder.set(
            f"Factor experimental instantáneo: {factor_text} · no aplicado · "
            f"CV={self.calibracion_encoder.analizar(incluir_transitorios=False)['coeficiente_variacion_pct']}")
        cal = estado.get("calibracion", "desconocida")
        ids = estado.get("aruco_ids_detectados", [])
        if sample.get("estado_deteccion") == "ocluida_o_no_observable":
            franja_state = "oculta/incierta · no se genera posición ni desplazamiento"
        else:
            franja_state = sample.get("estado_identidad", sample.get("estado_deteccion", "desconocida"))
        self.estado_calibracion_encoder.set(
            f"Modo activo · ArUco {cal} ({len(ids)} IDs) · telemetría "
            f"{'fresca' if sample.get('telemetria_fresca') else 'desactualizada/desconectada'} · "
            f"franja {franja_state} · SORT bloqueado")

    def verificar_calibracion_encoder(self):
        if not self.camo or not self.camo.muestra:
            messagebox.showwarning("ArUco", "No hay una muestra iVCam disponible", parent=self.root)
            return
        _, estado, _ = self.camo.muestra
        edad = (time.monotonic_ns() - self.ultimo_camo_procesado_ns) / 1e6 \
            if self.ultimo_camo_procesado_ns is not None else None
        resultado = self.calibracion_encoder.verificar_homografia(estado, edad)
        self.fusion._escribir("calibracion_encoder_verificacion_aruco", resultado)
        texto = (f"{'VIGENTE' if resultado['valida'] else 'NO VIGENTE'} · "
                 f"{len(resultado['aruco_ids'])} ArUco detectados · "
                 f"edad de muestra {resultado['edad_frame_ms']:.0f} ms" if edad is not None else
                 "No hay marca temporal reciente de iVCam")
        messagebox.showinfo("Verificación ArUco", texto, parent=self.root)

    def _capturar(self, cual):
        if not self.calibracion_encoder_activa:
            raise ValueError("Active primero Calibración encoder")
        snapshot = self.calibracion_encoder.capturar_extremo(cual)
        self.fusion._escribir("calibracion_encoder_extremo", {
            "tipo_extremo": cual, "ensayo": self.ensayo_encoder.get(), **snapshot})
        self.resultado_calibracion_encoder.set(
            f"{cual.capitalize()} capturado: X={snapshot['posicion_observada_mm'][0]:.2f} mm · "
            f"conteo mediano={snapshot['counts_forward']} · rango cuenta="
            f"{snapshot['rango_counts_forward']} · rango X={snapshot['rango_x_observado_mm']:.2f} mm · "
            f"extremo {'reproducible' if snapshot['extremo_reproducible'] else 'inestable; revisar movimiento'}")
        return snapshot

    def capturar_extremo_encoder(self, cual):
        try:
            self._capturar(cual)
        except (RuntimeError, ValueError) as exc:
            messagebox.showwarning("Captura de extremo", str(exc), parent=self.root)

    def guardar_ensayo_encoder(self):
        try:
            trial = self.calibracion_encoder.guardar_ensayo(self.ensayo_encoder.get())
            self.fusion._escribir("calibracion_encoder_ensayo", trial)
            analysis = self.calibracion_encoder.analizar()
            self.resultado_calibracion_encoder.set(
                f"{trial['ensayo']}: ΔX={trial['desplazamiento_observado_mm']:.2f} mm · "
                f"Δcuentas={trial['delta_counts_forward']} · factor="
                f"{trial['factor_experimental_mm_por_cuenta']} mm/cuenta · "
                f"factor no aplicado · {analysis['ensayos_ajuste_validos']} ensayos de ajuste válidos")
        except (RuntimeError, ValueError, OSError) as exc:
            messagebox.showwarning("Guardar ensayo", str(exc), parent=self.root)

    def capturar_referencia_encoder(self, cual):
        try:
            snap = self.calibracion_encoder.capturar_referencia(cual)
            self.fusion._escribir("calibracion_encoder_referencia", {"extremo": cual, **snap})
            messagebox.showinfo("Referencia ArUco", f"Extremo {cual} registrado con X="
                                f"{snap['posicion_observada_mm'][0]:.2f} mm", parent=self.root)
        except (RuntimeError, ValueError) as exc:
            messagebox.showwarning("Referencia ArUco", str(exc), parent=self.root)

    def evaluar_referencia_encoder(self):
        try:
            result = self.calibracion_encoder.evaluar_referencia(
                float(self.distancia_referencia_encoder.get().replace(",", ".")))
            self.fusion._escribir("calibracion_encoder_resultado_referencia", result)
            messagebox.showinfo("Error de referencia ArUco",
                f"Regla: {result['distancia_referencia_mm']:.2f} mm · "
                f"ArUco: {result['distancia_aruco_mm']:.2f} mm · "
                f"error: {result['error_porcentual']:.2f}% · objetivo ≤2%: "
                f"{'cumplido' if result['objetivo_2pct'] else 'no cumplido'}", parent=self.root)
        except (RuntimeError, ValueError) as exc:
            messagebox.showwarning("Error de referencia ArUco", str(exc), parent=self.root)

    def exportar_ensayos_encoder(self):
        try:
            csv_path, json_path, analysis = self.calibracion_encoder.exportar()
            self.fusion._escribir("calibracion_encoder_exportacion", {
                "csv": str(csv_path), "analisis_json": str(json_path), "analisis": analysis})
            messagebox.showinfo("Exportación encoder", f"CSV: {csv_path}\nAnálisis: {json_path}\n\n"
                                f"Ensayos A01–A04 en ajuste: {analysis['ensayos_ajuste_validos']}\n"
                                f"A05 se mantiene independiente; factor no aplicado.", parent=self.root)
        except (RuntimeError, ValueError, OSError) as exc:
            messagebox.showwarning("Exportar encoder", str(exc), parent=self.root)

    def cerrar(self):
        if self.calibracion_encoder_activa:
            self.desactivar_calibracion_encoder(registrar=True)
        self.cerrar_camo()
        self.fusion.cerrar()
        super().cerrar()


class InterfazSCADA(InterfazIntegrada):
    """Presentación unificada; reutiliza captura, fusión y controles existentes."""

    def __init__(self, root, hardware=False):
        self.ultimo_color = None
        self.ultimo_destino_ordenado = None
        self.ultima_alarma_scada = "—"
        self._perf_gui = []
        self._perf_fusion = []
        self._perf_vista = []
        self._perf_gui_inicio_ns = time.monotonic_ns()
        self._perf_cpu_inicio_ns = time.process_time_ns()
        super().__init__(root, hardware=hardware)
        self.adquisicion_nominal = AdquisicionNominal(self.fusion)
        self._nominal_procesando = False
        self._nominal_base_camo = 0
        self.contadores_scada = ContadoresSCADA(self.fusion._escribir)
        for widget in root.winfo_children():
            if widget.winfo_manager() == "pack":
                widget.pack_forget()
        root.title("Sombra digital · SCADA de la banda transportadora")
        root.geometry(f"{min(1280, root.winfo_screenwidth()-20)}x"
                      f"{min(720, root.winfo_screenheight()-55)}+0+0")
        root.minsize(960, 600)
        root.configure(background=SCADA_STYLE["background"])
        self._configurar_tema(root)
        for widget in root.winfo_children():
            widget.destroy()

        self.encabezado_scada = ttk.Frame(root, style="Header.TFrame", padding=(14, 5, 14, 3))
        self.encabezado_scada.pack(fill="x")
        identidad = ttk.Frame(self.encabezado_scada, style="Header.TFrame")
        identidad.pack(side="left", fill="y")
        ttk.Label(identidad, text="SOMBRA DIGITAL", style="Title.TLabel").pack(anchor="w")
        ttk.Label(identidad, text="Monitoreo de condición · Ingeniería Mecatrónica | Uniagustiniana",
                  style="Subtitle.TLabel").pack(anchor="w")
        self.rpm_tarjetas = {}
        cabecera_rpm = ttk.Frame(self.encabezado_scada, style="Header.TFrame")
        cabecera_rpm.pack(side="right", padx=(8, 0))
        for titulo, clave in (("RPM SOLICITADAS", "solicitadas"),
                              ("RPM OBSERVADAS", "observadas"),
                              ("DIFERENCIA RPM", "diferencia")):
            tarjeta = ttk.Frame(cabecera_rpm, style="HeaderMetric.TFrame", padding=(9, 3))
            tarjeta.pack(side="left", padx=3)
            ttk.Label(tarjeta, text=titulo, style="HeaderMetricTitle.TLabel").pack(anchor="w")
            valor = tk.StringVar(value="—")
            ttk.Label(tarjeta, textvariable=valor, style="HeaderMetricValue.TLabel").pack(anchor="w")
            self.rpm_tarjetas[clave] = valor
        self.motor_tarjeta = tk.StringVar(value="MOTOR · SIN DATOS")
        ttk.Label(cabecera_rpm, textvariable=self.motor_tarjeta,
                  style="HeaderMotor.TLabel").pack(side="left", padx=8)

        self.barra_scada = ttk.Frame(root, style="Toolbar.TFrame", padding=(12, 5))
        self.barra_scada.pack(fill="x", padx=8, pady=(2, 3))
        if hardware:
            ttk.Button(self.barra_scada, text="Inicializar sistema",
                       command=self.inicializar_sistema, style="Primary.TButton").pack(side="left", padx=(0, 5))
            ttk.Button(self.barra_scada, text="PARAR", command=self.parar,
                       style="Stop.TButton").pack(side="left", padx=5)
            ttk.Button(self.barra_scada, text="Arrancar", command=self.arrancar,
                       style="Start.TButton").pack(side="left", padx=5)
            ttk.Label(self.barra_scada, text="RPM", style="Toolbar.TLabel").pack(side="left", padx=(10, 2))
            self.selector_rpm = tk.Scale(self.barra_scada, variable=self.rpm, from_=50, to=80,
                orient="horizontal", length=112, showvalue=True, resolution=1,
                bg=SCADA_STYLE["panel"], fg=SCADA_STYLE["text"], troughcolor="#0B1220",
                activebackground=SCADA_STYLE["accent"], highlightthickness=0,
                font=(SCADA_STYLE["data_font"], 9), bd=0)
            self.selector_rpm.pack(side="left", padx=(0, 6))
            ttk.Button(self.barra_scada, text="Aplicar RPM", command=self.aplicar,
                       style="Primary.TButton").pack(side="left", padx=5)
            ttk.Button(self.barra_scada, text="Configuración", command=self._alternar_configuracion,
                       style="Secondary.TButton").pack(side="left", padx=(12, 4))
            ttk.Button(self.barra_scada, text="RESTABLECER FALLAS",
                       command=self.restablecer_fallas, style="Secondary.TButton").pack(side="left", padx=4)
            ttk.Button(self.barra_scada, text="REINICIAR CONTADORES",
                       command=self._reiniciar_contadores, style="Secondary.TButton").pack(side="left", padx=4)
        else:
            ttk.Label(self.barra_scada, text="MODO OFFLINE · sin cámaras, conexión serial ni movimiento",
                      style="Toolbar.TLabel").pack(side="left")

        self.estado_cabecera = tk.StringVar(value="Fuentes sin inicializar")
        self.estado_fuentes = {}
        self.etiquetas_fuentes = {}
        franja_estado = ttk.Frame(root, style="Header.TFrame", padding=(12, 2, 12, 5))
        franja_estado.pack(fill="x")
        for clave, titulo in (("original", "CÁMARA ORIGINAL"), ("camo", "CAMO · IPHONE"),
                              ("aruco", "ARUCO"), ("esp32", "ESP32 · COM4"),
                              ("coppelia", "COPPELIASIM")):
            variable = tk.StringVar(value=f"● {titulo} · DESCONOCIDO")
            self.estado_fuentes[clave] = variable
            etiqueta_estado = ttk.Label(franja_estado, textvariable=variable,
                      style="StatusUnknown.TLabel", padding=(8, 3))
            etiqueta_estado.pack(side="left", padx=(0, 6))
            self.etiquetas_fuentes[clave] = etiqueta_estado

        self.nb = ttk.Notebook(root, style="SCADA.TNotebook")
        self.nb.pack(fill="both", expand=True, padx=8, pady=(1, 7))
        self.tab_monitoreo = ttk.Frame(self.nb, padding=8, style="App.TFrame")
        self.tab_analisis = ttk.Frame(self.nb, padding=12, style="App.TFrame")
        self.tab_config = ttk.Frame(self.nb, padding=12, style="App.TFrame")
        self.nb.add(self.tab_monitoreo, text="MONITOREO")
        self.nb.add(self.tab_analisis, text="ANÁLISIS EXPERIMENTAL")
        self.nb.add(self.tab_config, text="CONFIGURACIÓN")
        self._config_tab_index = 2
        self.tab_monitoreo.rowconfigure(1, weight=1, minsize=210)
        self.tab_monitoreo.columnconfigure(0, weight=1)
        self.tab_monitoreo.columnconfigure(1, weight=1)
        self.estado_visual_scada = tk.StringVar(value="Esperando cámaras y telemetría")
        ttk.Label(self.tab_monitoreo, textvariable=self.estado_visual_scada,
                  style="Muted.TLabel", anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.card_original = ttk.LabelFrame(self.tab_monitoreo,
            text="CÁMARA ORIGINAL · clasificación HSV", style="Card.TLabelframe", padding=6)
        self.card_camo = ttk.LabelFrame(self.tab_monitoreo,
            text="IPHONE 14 PRO · CAMO · supervisión", style="Card.TLabelframe", padding=6)
        self.card_original.grid(row=1, column=0, sticky="nsew", padx=(0, 4), pady=(0, 6))
        self.card_camo.grid(row=1, column=1, sticky="nsew", padx=(4, 0), pady=(0, 6))
        self.card_original.rowconfigure(0, weight=1); self.card_original.columnconfigure(0, weight=1)
        self.card_camo.rowconfigure(0, weight=1); self.card_camo.columnconfigure(0, weight=1)
        self.original_scada = tk.Canvas(self.card_original, background="#0B1220",
                                         highlightthickness=1, highlightbackground=SCADA_STYLE["border"])
        self.camo_canvas = tk.Canvas(self.card_camo, background="#0B1220",
                                     highlightthickness=1, highlightbackground=SCADA_STYLE["border"])
        self.original_scada.grid(row=0, column=0, sticky="nsew")
        self.camo_canvas.grid(row=0, column=0, sticky="nsew")
        self.original_scada_id = self.original_scada.create_image(0, 0, anchor="center")
        self.camo_image_id = self.camo_canvas.create_image(0, 0, anchor="center")
        self.canvas_camo = self.camo_canvas
        self.original_scada.bind("<Configure>", lambda _e: self._redisplay_original())
        self.detalle_color = tk.StringVar(value="COLOR ACTUAL: — | ÚLTIMO: — | ID: — | DESTINO ORDENADO: —")
        detalle = ttk.Frame(self.tab_monitoreo, style="Panel.TFrame", padding=(8, 4))
        detalle.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.muestra_color = tk.Label(detalle, text="●", bg=SCADA_STYLE["panel"], fg=SCADA_STYLE["muted"],
                                      width=2, font=(SCADA_STYLE["font"], 18, "bold"))
        self.muestra_color.pack(side="left")
        ttk.Label(detalle, textvariable=self.detalle_color, style="Data.TLabel").pack(side="left", padx=5)
        self.piezas_integradas = tk.StringVar(value="Sin ficha supervisada")
        ttk.Label(detalle, textvariable=self.piezas_integradas, style="Confirmed.TLabel").pack(side="right")
        self.estado_rendimiento = tk.StringVar(value="")
        ttk.Label(self.tab_monitoreo, textvariable=self.estado_rendimiento,
                  style="Muted.TLabel").grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 3))
        self.panel_scada = ttk.LabelFrame(self.tab_monitoreo, text="DIAGNÓSTICO · ESTADO DE FALLAS",
                                           style="Card.TLabelframe", padding=5)
        self.panel_scada.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.alarmas_scada = {}
        indicadores = {}
        self.panel_scada.columnconfigure(0, weight=1)
        self.panel_scada.columnconfigure(1, weight=2)
        self.panel_scada.columnconfigure(2, weight=1)
        self.panel_scada.columnconfigure(3, weight=1)
        self.panel_scada.rowconfigure(0, weight=1)
        for col, nombre in ((0, "Falla 01: atascamiento"),
                            (2, "Falla 03: caída de velocidad"),
                            (3, "Falla 04: pérdida de imagen")):
            var = tk.StringVar(value=f"{nombre} · esperando datos")
            label = tk.Label(self.panel_scada, textvariable=var, anchor="w", justify="left",
                             bg="#172438", fg=SCADA_STYLE["unknown"], padx=7, pady=3,
                             font=(SCADA_STYLE["font"], 9, "bold"), wraplength=230)
            label.grid(row=0, column=col, sticky="nsew", padx=3, pady=2)
            self.alarmas_scada[nombre] = (var, label); indicadores[nombre] = label
        grupo_f02 = ttk.LabelFrame(self.panel_scada, text="FALLA 02 · PÉRDIDA DE CONFINAMIENTO",
                                   style="SubCard.TLabelframe", padding=3)
        grupo_f02.grid(row=0, column=1, sticky="nsew", padx=3, pady=2)
        for col in range(3):
            grupo_f02.columnconfigure(col, weight=1, uniform="f02_motivos")
        for i, nombre in enumerate(("Falla 02: invasión lateral", "Falla 02: salida completa",
                                    "Falla 02: desaparición inesperada")):
            var = tk.StringVar(value=f"{nombre} · esperando datos")
            label = tk.Label(grupo_f02, textvariable=var, anchor="w", justify="left",
                             bg="#172438", fg=SCADA_STYLE["unknown"], padx=4, pady=3,
                             font=(SCADA_STYLE["font"], 8, "bold"), wraplength=135)
            label.grid(row=0, column=i, sticky="nsew", padx=1, pady=1)
            self.alarmas_scada[nombre] = (var, label); indicadores[nombre] = label
        self.indicador_f01 = indicadores["Falla 01: atascamiento"]
        self.indicador_f02 = indicadores["Falla 02: invasión lateral"]
        self.indicador_rpm = indicadores["Falla 03: caída de velocidad"]
        self.indicador_f08 = indicadores["Falla 04: pérdida de imagen"]
        self.resumen_scada = tk.StringVar(value="Recorridos observados · sin datos")
        self.metricas_scada = {}
        valores_metricas = (("Recorridos detectados", "piezas", "0"),
            ("Completados", "completados", "0"), ("Pendientes", "pendientes", "0"),
            ("Anómalos", "anomalos_finalizados", "0"),
            ("Completados %", "porcentaje", "—"))
        self.metricas = ttk.Frame(self.tab_monitoreo, style="App.TFrame")
        self.metricas.grid(row=5, column=0, columnspan=2, sticky="ew")
        for i, (titulo, clave, inicial) in enumerate(valores_metricas):
            self.metricas.columnconfigure(i, weight=1, uniform="metric")
            tarjeta = ttk.Frame(self.metricas, style="Metric.TFrame", padding=(5, 3))
            tarjeta.grid(row=0, column=i, sticky="nsew", padx=2)
            ttk.Label(tarjeta, text=titulo.upper(), style="MetricTitle.TLabel").pack(anchor="w")
            var = tk.StringVar(value=inicial)
            ttk.Label(tarjeta, textvariable=var, style="MetricValue.TLabel").pack(anchor="w")
            self.metricas_scada[clave] = var
        self.metricas.columnconfigure(5, weight=2)
        colores_panel = ttk.Frame(self.metricas, style="Metric.TFrame", padding=(8, 2))
        colores_panel.grid(row=0, column=5, sticky="nsew", padx=2)
        for col, titulo in ((1, "DETECTADAS"), (2, "COMPLETADAS")):
            ttk.Label(colores_panel, text=titulo, style="MetricTitle.TLabel").grid(row=0, column=col, padx=5)
        for fila, (nombre, estilo, sufijo) in enumerate((("ROJA", "MetricRed.TLabel", "rojo"),
                ("AMARILLA", "MetricYellow.TLabel", "amarillo"),
                ("VERDE", "MetricGreen.TLabel", "verde")), start=1):
            ttk.Label(colores_panel, text="● " + nombre, style=estilo).grid(row=fila, column=0, sticky="w")
            for col, prefijo in ((1, "detectadas"), (2, "color")):
                var = tk.StringVar(value="0")
                ttk.Label(colores_panel, textvariable=var, style="MetricSmall.TLabel").grid(row=fila, column=col)
                self.metricas_scada[f"{prefijo}_{sufijo}"] = var
        self.metricas_scada["color_sin_confirmar"] = tk.StringVar(value="0")
        ttk.Label(colores_panel, text="SIN CONFIRMAR", style="MetricTitle.TLabel").grid(
            row=4, column=0, columnspan=2, sticky="w")
        ttk.Label(colores_panel, textvariable=self.metricas_scada["color_sin_confirmar"],
                  style="MetricSmall.TLabel").grid(row=4, column=2)
        self.panel_virtual = ttk.LabelFrame(self.tab_monitoreo,
            text="REPRESENTACIÓN VIRTUAL · COPPELIASIM RECEPTOR PASIVO", style="Card.TLabelframe")
        self.panel_virtual.grid(row=1, column=2, rowspan=7, sticky="nsew", padx=4)
        self.panel_virtual.grid_remove()
        self.virtual_imagen = tk.Canvas(self.panel_virtual, width=320, height=240,
                                        background="#0B1220", highlightthickness=0)
        self.virtual_imagen.pack(fill="both", expand=True)
        self.virtual_estado = tk.StringVar(value="Sin imagen · fuente no conectada")
        ttk.Label(self.panel_virtual, textvariable=self.virtual_estado).pack(anchor="w")
        self.virtual_campos = {}
        for campo in ("ID pieza", "Posición observada", "Posición nominal",
                      "Desviación espacial", "Desviación temporal", "Diagnóstico"):
            var = tk.StringVar(value=f"{campo}: desconocido")
            self.virtual_campos[campo] = var
            ttk.Label(self.panel_virtual, textvariable=var).pack(anchor="w")
        self.vista_virtual = tk.StringVar(value="observada")
        self.vista_virtual.trace_add("write", self._cambiar_modo_virtual)
        ttk.Combobox(self.panel_virtual, textvariable=self.vista_virtual,
            values=("observada", "nominal", "comparativa"), state="readonly",
            style="SCADA.TCombobox").pack(anchor="w")
        self._cambiar_modo_virtual()
        self._construir_analisis()

        ttk.Label(self.tab_config, text="PARÁMETROS DE DIAGNÓSTICO",
                  style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        ttk.Label(self.tab_config, text="Valores persistidos en la configuración activa; aplica los cambios para guardarlos.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 10))
        self.config_scada = ttk.Frame(self.tab_config, style="App.TFrame")
        self.config_scada.pack(fill="both", expand=True, anchor="n")
        cfg = self.fusion.diagnostico.cfg
        self.campos_scada = {}
        familias = (
            ("FALLA 01 · ATASCAMIENTO", (("Tiempo sin avance (s)", "f01", "sin_progreso_s"),)),
            ("FALLA 02 · PÉRDIDA DE CONFINAMIENTO", (
                ("Invasión lateral (s)", "f02", "desviacion_s"),
                ("Salida completa (observaciones)", "f02", "salida_confirmaciones"),
                ("Desaparición inesperada (s)", "f02", "desaparicion_s"))),
            ("FALLA 03 · CAÍDA DE VELOCIDAD", (("Persistencia (s)", "rpm", "persistencia_s"),)),
            ("FALLA 04 · PÉRDIDA DE IMAGEN ORIGINAL", (("Sin imagen (s)", "f08", "sin_imagen_s"),)))
        self.config_familias = []
        for i, (titulo, campos) in enumerate(familias):
            grupo = ttk.LabelFrame(self.config_scada, text=titulo, style="Card.TLabelframe", padding=10)
            grupo.grid(row=i // 2, column=i % 2, sticky="new", padx=5, pady=5)
            self.config_scada.columnconfigure(i % 2, weight=1)
            self.config_familias.append(grupo)
            for j, (etiqueta, familia, clave) in enumerate(campos):
                ttk.Label(grupo, text=etiqueta, style="Body.TLabel").grid(
                    row=j, column=0, sticky="w", padx=(2, 16), pady=5)
                variable = tk.StringVar(value=str(cfg[familia][clave]))
                self.campos_scada[(familia, clave)] = variable
                ttk.Entry(grupo, textvariable=variable, width=10, justify="center",
                          style="SCADA.TEntry").grid(row=j, column=1, sticky="e", padx=3, pady=4)
            grupo.columnconfigure(0, weight=1)
        acciones_cfg = ttk.Frame(self.config_scada, style="App.TFrame")
        acciones_cfg.grid(row=2, column=0, columnspan=2, sticky="w", padx=5, pady=10)
        ttk.Button(acciones_cfg, text="APLICAR CONFIGURACIÓN", command=self._aplicar_configuracion,
                   style="Primary.TButton").pack(side="left")
        self.estado_config = tk.StringVar(value="")
        ttk.Label(acciones_cfg, textvariable=self.estado_config, style="Muted.TLabel").pack(side="left", padx=12)

    def _configurar_tema(self, root):
        """Aplica un tema ttk coherente sin tocar la captura ni el procesamiento."""
        s = ttk.Style(root)
        try:
            s.theme_use("clam")
        except tk.TclError:
            pass
        bg, panel, border = SCADA_STYLE["background"], SCADA_STYLE["panel"], SCADA_STYLE["border"]
        fg, muted, accent = SCADA_STYLE["text"], SCADA_STYLE["muted"], SCADA_STYLE["accent"]
        s.configure("TFrame", background=bg)
        s.configure("App.TFrame", background=bg)
        s.configure("Header.TFrame", background=bg)
        s.configure("HeaderMetric.TFrame", background="#172438")
        s.configure("Toolbar.TFrame", background=panel)
        s.configure("Panel.TFrame", background=panel)
        s.configure("Metric.TFrame", background=panel, relief="flat")
        s.configure("TLabel", background=bg, foreground=fg, font=(SCADA_STYLE["font"], 9))
        s.configure("Header.TLabel", background=bg, foreground=fg)
        s.configure("Title.TLabel", background=bg, foreground=fg,
                    font=(SCADA_STYLE["font"], 21, "bold"))
        s.configure("Subtitle.TLabel", background=bg, foreground=muted,
                    font=(SCADA_STYLE["font"], 9))
        s.configure("Body.TLabel", background=panel, foreground=fg, font=(SCADA_STYLE["font"], 10))
        s.configure("Muted.TLabel", background=bg, foreground=muted, font=(SCADA_STYLE["font"], 9))
        s.configure("Toolbar.TLabel", background=panel, foreground=fg, font=(SCADA_STYLE["font"], 9, "bold"))
        s.configure("Section.TLabel", background=bg, foreground=fg, font=(SCADA_STYLE["font"], 16, "bold"))
        s.configure("Data.TLabel", background=panel, foreground=fg, font=(SCADA_STYLE["data_font"], 9))
        s.configure("Confirmed.TLabel", background=panel, foreground=accent, font=(SCADA_STYLE["font"], 9, "bold"))
        s.configure("MetricTitle.TLabel", background=panel, foreground=muted, font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("MetricRed.TLabel", background=panel, foreground="#EF4444", font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("MetricYellow.TLabel", background=panel, foreground="#F59E0B", font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("MetricGreen.TLabel", background=panel, foreground="#22C55E", font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("MetricValue.TLabel", background=panel, foreground=fg, font=(SCADA_STYLE["data_font"], 17, "bold"))
        s.configure("MetricSmall.TLabel", background=panel, foreground=fg,
                    font=(SCADA_STYLE["data_font"], 10, "bold"))
        s.configure("HeaderMetricTitle.TLabel", background="#172438", foreground=muted,
                    font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("HeaderMetricValue.TLabel", background="#172438", foreground=fg,
                    font=(SCADA_STYLE["data_font"], 16, "bold"))
        s.configure("HeaderMotor.TLabel", background=bg, foreground=accent,
                    font=(SCADA_STYLE["font"], 9, "bold"))
        for name, color in (("StatusUnknown", SCADA_STYLE["unknown"]), ("StatusGood", SCADA_STYLE["normal"]),
                            ("StatusWarning", SCADA_STYLE["warning"]), ("StatusAlarm", SCADA_STYLE["alarm"])):
            s.configure(f"{name}.TLabel", background=panel, foreground=color,
                        font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("TButton", background=panel, foreground=fg,
                    bordercolor=panel, borderwidth=0, relief="flat",
                    focusthickness=0, focuscolor=accent,
                    padding=(9, 5), font=(SCADA_STYLE["font"], 9, "bold"))
        s.map("TButton", background=[("active", "#29384F"), ("disabled", "#263245")],
              foreground=[("disabled", muted)])
        s.configure("Primary.TButton", background="#075985", foreground=fg)
        s.map("Primary.TButton", background=[("active", "#0369A1")])
        s.configure("Stop.TButton", background=SCADA_STYLE["alarm"], foreground="#FFFFFF",
                    padding=(13, 5), font=(SCADA_STYLE["font"], 10, "bold"))
        s.map("Stop.TButton", background=[("active", "#DC2626")])
        s.configure("Start.TButton", background="#166534", foreground="#FFFFFF")
        s.map("Start.TButton", background=[("active", "#15803D")])
        s.configure("Secondary.TButton", background="#263449", foreground=fg)
        s.configure("SCADA.TNotebook", background=bg, borderwidth=0, tabposition="n")
        s.configure("SCADA.TNotebook.Tab", background=panel, foreground=muted,
                    padding=(15, 8), font=(SCADA_STYLE["font"], 9, "bold"))
        s.map("SCADA.TNotebook.Tab", background=[("selected", "#0C4A6E")],
              foreground=[("selected", fg)])
        s.configure("Card.TLabelframe", background=panel, foreground=fg,
                    bordercolor=border, relief="solid", borderwidth=1)
        s.configure("Card.TLabelframe.Label", background=panel, foreground=accent,
                    font=(SCADA_STYLE["font"], 9, "bold"))
        s.configure("SubCard.TLabelframe", background="#172438", foreground=fg,
                    bordercolor=border, relief="solid", borderwidth=1)
        s.configure("SubCard.TLabelframe.Label", background="#172438", foreground=accent,
                    font=(SCADA_STYLE["font"], 8, "bold"))
        s.configure("SCADA.TEntry", fieldbackground="#0B1220", foreground=fg,
                    insertcolor=fg, bordercolor=border, padding=5)
        s.configure("SCADA.TCombobox", fieldbackground="#0B1220", foreground=fg,
                    background=panel, arrowcolor=accent)

    def _alternar_configuracion(self):
        self.nb.select(self.tab_config)

    def _cambiar_modo_virtual(self, *_):
        modo=self.vista_virtual.get()
        if modo not in ("observada","nominal","comparativa"):return
        ruta=Path(__file__).resolve().parent/"visualizacion_sombra.json"
        ruta.write_text(json.dumps({"modo":modo},ensure_ascii=False)+"\n",encoding="utf-8")

    def _construir_analisis(self):
        ttk.Label(self.tab_analisis, text="ANÁLISIS EXPERIMENTAL",
                  style="Section.TLabel").pack(anchor="w")
        self.analisis_estado = tk.StringVar(value="Sin modelo nominal ni muestras cargadas")
        ttk.Label(self.tab_analisis, textvariable=self.analisis_estado,
                  style="Muted.TLabel").pack(anchor="w", pady=(3, 10))
        nominal = ttk.LabelFrame(self.tab_analisis, text="ENSAYO NOMINAL · SOLO ADQUISICIÓN",
                                 style="Card.TLabelframe", padding=7)
        nominal.pack(fill="x", pady=(0, 5))
        self.nominal_color = tk.StringVar(value="ROJO")
        self.nominal_grupo = tk.StringVar(value="construccion")
        self.nominal_id = tk.StringVar(value="R01")
        self.nominal_color.trace_add("write", self._nominal_sugerir_id)
        self.nominal_grupo.trace_add("write", self._nominal_sugerir_id)
        self.nominal_estado = tk.StringVar(value="Pendiente · banda bajo control del operador")
        self.nominal_detalle = tk.StringVar(value="Duración — · observaciones — · cruces — · calidad —")
        self.nominal_progreso = tk.StringVar(value="Construcción 0/9 · Evaluación 0/30")
        barra = ttk.Frame(nominal, style="Panel.TFrame")
        barra.pack(fill="x")
        ttk.Label(barra, text="Color previsto", style="Muted.TLabel").pack(side="left")
        ttk.Combobox(barra, textvariable=self.nominal_color, state="readonly", width=10,
                     values=("ROJO", "AMARILLO", "VERDE")).pack(side="left", padx=4)
        ttk.Label(barra, text="Grupo", style="Muted.TLabel").pack(side="left", padx=(6, 0))
        ttk.Combobox(barra, textvariable=self.nominal_grupo, state="readonly", width=13,
                     values=("construccion", "evaluacion")).pack(side="left", padx=4)
        ttk.Label(barra, text="ID", style="Muted.TLabel").pack(side="left", padx=(6, 0))
        ttk.Entry(barra, textvariable=self.nominal_id, width=10).pack(side="left", padx=4)
        ttk.Button(barra, text="INICIAR ENSAYO NOMINAL", command=self._nominal_iniciar).pack(side="left", padx=3)
        ttk.Button(barra, text="FINALIZAR ENSAYO", command=self._nominal_finalizar).pack(side="left", padx=3)
        ttk.Button(barra, text="EXPORTAR RESULTADOS", command=self._nominal_exportar).pack(side="left", padx=3)
        ttk.Label(nominal, textvariable=self.nominal_estado, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(nominal, textvariable=self.nominal_detalle, style="Muted.TLabel").pack(anchor="w")
        ttk.Label(nominal, textvariable=self.nominal_progreso, style="Muted.TLabel").pack(anchor="w")
        futuro = ttk.Frame(nominal, style="Panel.TFrame")
        futuro.pack(anchor="w")
        self.modelo_nominal = None
        self.modelo_activo = False
        self.monitor_residuales = None
        self._ultimo_residual_camo = None
        self._estados_b2 = {}
        self._series_residuales = deque(maxlen=180)
        self._series_temporales = deque(maxlen=60)
        for texto, comando in (("Construir modelo", self._modelo_construir),
                               ("Cargar modelo", self._modelo_cargar),
                               ("Activar modelo", self._modelo_activar)):
            ttk.Button(futuro, text=texto, command=comando).pack(side="left", padx=(0, 5))
        self._nominal_refrescar_progreso()
        self._nominal_sugerir_id()
        self.panel_analisis = ttk.Frame(self.tab_analisis, style="App.TFrame")
        self.panel_analisis.pack(fill="both", expand=True)
        titulos = ("RPM solicitadas y observadas", "Posición longitudinal frente al tiempo",
                   "Comportamiento nominal frente a observado", "Desviaciones temporales",
                   "Tiempos de tránsito", "Historial de fallas")
        self.bloques_analisis = {}
        for i, titulo in enumerate(titulos):
            bloque = ttk.LabelFrame(self.panel_analisis, text=titulo.upper(),
                                    style="Card.TLabelframe", padding=10)
            bloque.grid(row=i // 2, column=i % 2, sticky="nsew", padx=5, pady=5)
            ttk.Label(bloque, text="Sin serie experimental cargada",
                      style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
            self.panel_analisis.columnconfigure(i % 2, weight=1, uniform="analysis")
            self.panel_analisis.rowconfigure(i // 2, weight=1, uniform="analysis")
            self.bloques_analisis[titulo] = bloque
            if titulo in ("Comportamiento nominal frente a observado", "Desviaciones temporales"):
                canvas = tk.Canvas(bloque, width=340, height=120, bg="#0F172A",
                                   highlightthickness=0)
                canvas.pack(fill="x", pady=3)
                if titulo == "Comportamiento nominal frente a observado":
                    self.grafica_residuales = canvas
                else:
                    self.grafica_temporal = canvas
            if titulo in ("RPM solicitadas y observadas", "Posición longitudinal frente al tiempo",
                          "Comportamiento nominal frente a observado", "Tiempos de tránsito",
                          "Desviaciones temporales"):
                archivo = {"RPM solicitadas y observadas":"rpm.svg",
                           "Posición longitudinal frente al tiempo":"posicion_tiempo.svg",
                           "Comportamiento nominal frente a observado":"residuales_espaciales.svg",
                           "Tiempos de tránsito":"transitos.svg",
                           "Desviaciones temporales":"desviaciones_temporales.svg"}[titulo]
                ttk.Button(bloque, text="Abrir gráfica", command=lambda a=archivo:
                    webbrowser.open((SALIDA_MODELO/a).as_uri()) if (SALIDA_MODELO/a).exists() else
                    messagebox.showinfo("Modelo nominal", "Construya el modelo primero", parent=self.root)).pack(anchor="w")

    def _modelo_construir(self):
        self.nominal_estado.set("Ajustando nueve ensayos fuera del hilo visual…")
        def trabajo():
            try:
                ensayos = cargar_ensayos()
                modelo = ajustar(ensayos)
                congelado = cargar_modelo()
                if abs(modelo["v_mm_s"]-congelado["v_mm_s"])>1e-9:
                    raise ValueError("El ajuste no coincide con el modelo congelado")
                umbrales = json.loads((SALIDA_MODELO / "umbrales_residuales_candidatos.json").read_text(encoding="utf-8"))
                graficas_construccion(ensayos, congelado, umbrales, SALIDA_MODELO)
                self.root.after(0, lambda m=congelado: self._modelo_construido(m))
            except Exception as exc:
                self.root.after(0, lambda e=str(exc): messagebox.showerror("Modelo nominal", e, parent=self.root))
        threading.Thread(target=trabajo, daemon=True, name="AjusteNominal").start()

    def _modelo_construido(self, modelo):
        self.modelo_nominal = modelo
        self.modelo_activo = False
        self.nominal_estado.set(f"Modelo construido · v={modelo['v_mm_s']:.2f} mm/s · pendiente activar")

    def _modelo_cargar(self):
        try:
            self.modelo_nominal = cargar_modelo()
            self.modelo_activo = False
            self.nominal_estado.set("Modelo nominal cargado · pendiente activar")
        except (OSError, ValueError) as exc:
            messagebox.showerror("Modelo nominal", str(exc), parent=self.root)

    def _modelo_activar(self):
        if self.modelo_nominal is None:
            messagebox.showwarning("Modelo nominal", "Cargue o construya el modelo primero", parent=self.root)
            return
        try:
            umbrales = json.loads((SALIDA_MODELO / "umbrales_residuales_candidatos.json").read_text(encoding="utf-8"))
            self.monitor_residuales = MonitorResiduales(self.modelo_nominal, umbrales)
            self._estados_b2.clear()
            self._series_residuales.clear()
            self._series_temporales.clear()
            self._ultimo_contexto_b2 = {}
            self._series_residuales_uuid = {}
            self._series_temporales_uuid = {}
            self._ultimo_b1_general = None
        except (OSError, ValueError, KeyError) as exc:
            messagebox.showerror("Modelo nominal", f"Umbrales candidatos no disponibles: {exc}", parent=self.root)
            return
        self.modelo_activo = True
        self.nominal_estado.set("Modelo nominal activo para consulta; no controla la banda")

    def _graficar_residuales(self):
        for canvas, series, unidad, limite, puntos in (
                (self.grafica_residuales,getattr(self,"_series_residuales_uuid",{}),"mm",150.,False),
                (self.grafica_temporal,getattr(self,"_series_temporales_uuid",{}),"s",1.5,True)):
            canvas.delete("all")
            w=max(340,canvas.winfo_width()); h=120
            canvas.create_line(30,h/2,w-10,h/2,fill="#64748B")
            canvas.create_text(5,12,text=unidad,anchor="nw",fill="#CBD5E1")
            tiempos=[fila[0] for filas in series.values() for fila in filas]
            if not tiempos:continue
            t0,t1=min(tiempos),max(tiempos)
            if t1==t0:t1+=1
            canvas.create_text(w-8,12,text=f"{(t1-t0)/1e9:.1f} s",anchor="ne",fill="#CBD5E1")
            for indice,(uuid,filas) in enumerate(series.items()):
                color=("#38BDF8","#FBBF24","#4ADE80","#F472B6")[indice%4]
                canvas.create_text(32,24+indice*12,text=uuid[:8],anchor="nw",fill=color)
                previo=None
                for fila in filas:
                    ns,valor=fila[0],fila[-1]
                    actual=None if valor is None else (30+(w-45)*(ns-t0)/(t1-t0),
                        h/2-max(-h/2+12,min(h/2-12,valor/limite*(h/2-12))))
                    if actual and previo and not puntos:canvas.create_line(*previo,*actual,fill=color,width=2)
                    if actual and puntos:canvas.create_oval(actual[0]-3,actual[1]-3,actual[0]+3,actual[1]+3,fill=color)
                    previo=actual

    def _actualizar_residuales(self, sombra, observacion=False):
        if not self.modelo_activo or self.monitor_residuales is None:return
        esp=sombra.get("esp32") or {}; tele=esp.get("telemetria") or {}
        camo=sombra.get("camo") or {}
        diagnostico=sombra.get("diagnostico") or {}
        generales=atribuir_b1(diagnostico)
        estado_general=(generales["F03"],generales["F04"])
        if getattr(self,"_ultimo_b1_general",None)!=estado_general:
            self._ultimo_b1_general=estado_general
            self.fusion._escribir("b1_general",{"uuid_recorrido":None,
                "host_recepcion_pc_ns":sombra.get("host_publicacion_monotono_ns"),
                "F03":generales["F03"],"F04":generales["F04"]})
        pistas=self.fusion.diagnostico.recorridos.pistas
        tray=sombra.get("trayectorias") or []
        por_uuid={}
        if observacion:
            for t in tray:
                tid=t.get("id_iphone");pista=pistas.get(tid)
                if not pista or not pista.get("admitida"):continue
                uuid=self.contadores_scada._clave(pista)
                por_uuid.setdefault(uuid,[]).append((t,pista))
        ns_estado=sombra.get("host_publicacion_monotono_ns")
        for uuid in set(self.monitor_residuales.recorridos)|set(por_uuid):
            r=self.monitor_residuales.recorridos.get(uuid)
            items=por_uuid.get(uuid,[])
            pista=items[0][1] if items else next((p for p in pistas.values()
                if p.get("scada_recorrido_id")==uuid),None)
            if r and r.get("cierre"):continue
            if not observacion and not r:continue
            t=items[0][0] if len(items)==1 else None
            ns=(camo.get("host_ultima_recepcion_ns") if observacion else ns_estado)
            if not isinstance(ns,int):continue
            id_b1=t.get("id_iphone") if t else next((tid for tid,p in pistas.items()
                if p is pista),None)
            b1_uuid=atribuir_b1(diagnostico,id_b1)
            contexto=(tele.get("motor"),tele.get("ref_rpm"),esp.get("estado"),
                      camo.get("estado"),camo.get("calibracion"),
                      tuple(sorted(b1_uuid.items())))
            if not observacion:
                ultimo=getattr(self,"_ultimo_contexto_b2",{}).get(uuid)
                edad=(ns-(r or {}).get("ultimo_ns",ns))/1e9
                interrupcion_real=(camo.get("estado")!="vigente" or
                    esp.get("estado")!="vigente" or camo.get("calibracion")!="vigente" or
                    tele.get("motor") not in ("BOOST","PI","RUNNING") or
                    tele.get("ref_rpm")!=70 or (pista or {}).get("identidad_ambigua",False) or
                    edad>.4)
                if not interrupcion_real:
                    # Sin cuadro nuevo se conserva el último par observado. El contexto
                    # B1 se actualizará con la siguiente observación o interrupción real.
                    continue
                if ultimo==contexto and edad<=.4:continue
            self.__dict__.setdefault("_ultimo_contexto_b2",{})[uuid]=contexto
            pos=t.get("posicion_observada_mm") if t else None
            valida=(t is not None and len(items)==1 and not t.get("incierta") and
                    t.get("origen_posicion")=="camo_aruco" and
                    t.get("estado_seguimiento") in ("visible","reidentificado") and
                    isinstance(pos,(list,tuple)) and len(pos)==2)
            dato=self.monitor_residuales.actualizar(uuid,ns,activo=self.modelo_activo,
                ref_rpm=tele.get("ref_rpm"),motor=tele.get("motor"),
                fuentes_vigentes=camo.get("estado")=="vigente" and esp.get("estado")=="vigente",
                calibracion=camo.get("calibracion"),
                identidad_inequivoca=len(items)<=1 and not (pista or {}).get("identidad_ambigua",False),
                x_observada=pos[0] if valida else None,
                estado_posicion="observada" if valida else "desconocida",
                b1=b1_uuid,
                interrupcion=(not valida if observacion else interrupcion_real))
            if not dato.get("registrable"):continue
            self.__dict__.setdefault("_ultimos_b2",{})[uuid]=dato
            self.fusion._escribir("residual_nominal",dato,ns)
            estado=(dato.get("metodos") or {}).get("B1+B2")
            cambio=(dato.get("resultado_b2"),estado)
            if self._estados_b2.get(uuid)!=cambio or dato.get("cruces_nuevos"):
                self._estados_b2[uuid]=cambio
                self.fusion._escribir("desviacion_nominal_evento",dato,ns)
            self.__dict__.setdefault("_series_residuales_uuid",{}).setdefault(uuid,deque(maxlen=180)).append(
                (ns,dato.get("residual_espacial_mm")))
            for b in dato.get("cruces_nuevos",[]):
                if b!="entrada":
                    self.__dict__.setdefault("_series_temporales_uuid",{}).setdefault(uuid,[]).append(
                        (ns,b,dato["residuales_temporales_s"][b]))
            self._series_residuales.append((ns,dato.get("residual_espacial_mm"),uuid))
            for b in dato.get("cruces_nuevos",[]):
                if b!="entrada":self._series_temporales.append((ns,dato["residuales_temporales_s"][b],uuid))
            if pista and pista.get("salida_confirmada"):
                if "salida" not in self.monitor_residuales.recorridos[uuid]["cruces"]:
                    self.fusion._escribir("residual_salida_desconocido",{
                        "uuid_recorrido":uuid,"host_recepcion_pc_ns":ns,
                        "version_modelo":self.modelo_nominal["version"],
                        "residual_temporal_s":None,
                        "motivo":"salida_B1_sin_par_geometrico_B2"},ns)
                self.monitor_residuales.cerrar(uuid,"completado",ns)
        ahora_grafica=time.perf_counter_ns()
        if ahora_grafica-getattr(self,"_ultima_grafica_b2_ns",0)>=200_000_000:
            self._ultima_grafica_b2_ns=ahora_grafica
            self._graficar_residuales()

    def _nominal_refrescar_progreso(self):
        p = self.adquisicion_nominal.progreso()
        self.nominal_progreso.set("Construcción " + str(sum(p[c]["construccion"] for c in p)) +
            "/9 (R " + str(p["ROJO"]["construccion"]) + "/3 · A " +
            str(p["AMARILLO"]["construccion"]) + "/3 · V " +
            str(p["VERDE"]["construccion"]) + "/3) | Evaluación " +
            str(sum(p[c]["validacion"] for c in p)) +
            "/30 (R " + str(p["ROJO"]["validacion"]) + "/10 · A " +
            str(p["AMARILLO"]["validacion"]) + "/10 · V " +
            str(p["VERDE"]["validacion"]) + "/10)")

    def _nominal_sugerir_id(self, *_):
        color, grupo = self.nominal_color.get(), self.nominal_grupo.get()
        if color not in ("ROJO", "AMARILLO", "VERDE") or grupo not in ("construccion", "validacion", "evaluacion"):
            return
        grupo = "validacion" if grupo == "evaluacion" else grupo
        prefijo = {"ROJO": "R", "AMARILLO": "A", "VERDE": "V"}[color]
        clave = "validacion" if grupo == "evaluacion" else grupo
        n = self.adquisicion_nominal.progreso()[color]["registrados_" + clave]
        self.nominal_id.set(f"{prefijo}{(n+1 if grupo == 'construccion' else n+4):02d}")

    def _nominal_iniciar(self):
        try:
            if self._nominal_procesando:
                raise RuntimeError("Espere la evaluación del ensayo anterior")
            unica = messagebox.askyesno("Ensayo nominal", "¿Confirma una sola ficha física para este ensayo?",
                                        parent=self.root)
            nominal = messagebox.askyesno("Ensayo nominal", "¿Confirma condiciones físicas nominales?",
                                          parent=self.root)
            fisico = self.nominal_color.get() if messagebox.askyesno(
                "Ensayo nominal", f"¿Confirma físicamente el color {self.nominal_color.get()}?\n"
                "La selección planificada no basta como evidencia.", parent=self.root) else None
            codigo = self.adquisicion_nominal.iniciar(self.nominal_color.get(),
                        self.nominal_grupo.get(), self.nominal_id.get().strip(),
                        color_fisico_operador=fisico, pieza_unica_confirmada=unica,
                        condicion_nominal_confirmada=nominal)
            self._nominal_base_camo = self.fusion.totales["camo"]
            self.nominal_estado.set(f"ADQUIRIENDO · {codigo} · sin orden de movimiento")
        except (RuntimeError, ValueError, OSError) as exc:
            messagebox.showwarning("Ensayo nominal", str(exc), parent=self.root)

    def _nominal_finalizar(self):
        try:
            intervalo = self.adquisicion_nominal.delimitar_fin()
        except RuntimeError as exc:
            messagebox.showwarning("Ensayo nominal", str(exc), parent=self.root)
            return
        pistas = {i: dict(p) for i, p in self.fusion.diagnostico.recorridos.pistas.items()}
        colores = {i: p.get("color") for i, p in self.fusion.piezas.items()}
        self._nominal_procesando = True
        self.nominal_estado.set("Evaluando intervalo y exportando sin detener la adquisición general…")
        def trabajo():
            try:
                res = self.adquisicion_nominal.finalizar_intervalo(intervalo, pistas, colores)
                self.root.after(0, lambda: self._nominal_terminado(res, None))
            except Exception as exc:
                self.root.after(0, lambda e=str(exc): self._nominal_terminado(None, e))
        self._nominal_hilo = threading.Thread(target=trabajo, daemon=True,
                                              name="ExportacionNominal")
        self._nominal_hilo.start()

    def _nominal_terminado(self, resumen, error):
        self._nominal_procesando = False
        if error:
            self.nominal_estado.set("Error de exportación · revisar registro original")
            messagebox.showerror("Ensayo nominal", error, parent=self.root)
            return
        self.nominal_estado.set(f"{resumen['ensayo_id']} · calidad {resumen.get('calidad_adquisicion')} · "
            f"protocolo {resumen.get('cumplimiento_protocolo')} · "
            f"diagnóstico {resumen.get('resultado_diagnostico')} · "
            f"clasificación {resumen.get('resultado_clasificacion')} · "
            f"elegibilidad {resumen.get('elegibilidad_experimental')}")
        self.nominal_detalle.set(f"{resumen['duracion_s']:.1f} s · "
            f"{resumen['observaciones_validas']} observaciones · "
            f"cruces {','.join(resumen['cruces']) or 'ninguno'} · "
            f"ID Camo {resumen.get('id_camo')} / original {resumen.get('id_original')} · "
            f"color {resumen.get('color_original')} · RPM {resumen.get('rpm_media')} · "
            f"motivos: {','.join(resumen['motivos']) or 'ninguno'}")
        self._nominal_refrescar_progreso()
        self._nominal_sugerir_id()

    def _nominal_exportar(self):
        n = self.adquisicion_nominal.exportar()
        self._nominal_refrescar_progreso()
        self.nominal_estado.set(f"Resumen exportado: {n} ensayos · "
            f"{self.adquisicion_nominal.carpeta}")

    def cerrar(self):
        if getattr(self, "adquisicion_nominal", None) and self.adquisicion_nominal.activo:
            intervalo = self.adquisicion_nominal.delimitar_fin("cierre_interfaz")
            pistas = {i: dict(p) for i, p in self.fusion.diagnostico.recorridos.pistas.items()}
            colores = {i: p.get("color") for i, p in self.fusion.piezas.items()}
            self.adquisicion_nominal.finalizar_intervalo(intervalo, pistas, colores)
        hilo = getattr(self, "_nominal_hilo", None)
        if hilo and hilo.is_alive():
            hilo.join(timeout=10)
        self.inicio_coppelia.cerrar()
        super().cerrar()

    def _redisplay_original(self):
        if getattr(self, "_ultimo_frame_original", None) is not None:
            self.mostrar(self._ultimo_frame_original)

    def _aplicar_configuracion(self):
        d = self.fusion.diagnostico
        try:
            valores = {k: float(v.get()) for k, v in self.campos_scada.items()}
            if not all(math.isfinite(v) for v in valores.values()):
                raise ValueError("Los parámetros deben ser números finitos")
            n = valores[("f02", "salida_confirmaciones")]
            if n != int(n) or not 2 <= n <= 10:
                raise ValueError("La salida completa requiere 2–10 observaciones enteras")
            if any(not 0.5 <= v <= 30 for k, v in valores.items()
                   if k != ("f02", "salida_confirmaciones")):
                raise ValueError("Los tiempos deben estar entre 0,5 y 30 s")
            anteriores = {f"{a}.{b}": d.cfg[a].get(b) for a, b in valores}
            nuevo = json.loads(json.dumps(d.cfg))
            for (a, b), v in valores.items():
                nuevo[a][b] = int(v) if b == "salida_confirmaciones" else v
            ruta = d.ruta_configuracion
            temporal = ruta.with_suffix(".json.tmp")
            try:
                temporal.write_text(json.dumps(nuevo, ensure_ascii=False, indent=2)+"\n",
                                     encoding="utf-8")
                os.replace(temporal, ruta)
            finally:
                temporal.unlink(missing_ok=True)
            for grupo in ("f01", "f02", "rpm", "f08"):
                d.cfg[grupo].update(nuevo[grupo])
            for pista in d.pistas.values():
                if pista.get("ancla_ns") is not None and not pista.get("alerta_inmovil"):
                    pista["ancla_ns"] = time.monotonic_ns()
            d.desviacion.reiniciar_temporizadores(time.monotonic_ns())
            self.fusion._escribir("cambio_configuracion_diagnostico", {
                "anteriores": anteriores, "nuevos": {f"{a}.{b}": d.cfg[a][b]
                                                  for a, b in valores}})
            self.estado_config.set("Configuración aplicada y guardada")
        except (ValueError, OSError) as exc:
            self.estado_config.set("No se aplicaron cambios")
            messagebox.showerror("Configuración", str(exc), parent=self.root)

    def _reiniciar_contadores(self):
        self.contadores_scada.reiniciar(self.fusion.diagnostico.recorridos.pistas,
            {i: p["color"] for i, p in self.fusion.piezas.items()})

    def abrir_fuente_iphone(self, nombre):
        if self.camo:
            self.cerrar_camo()
        self.camo = CamoV121(self.fusion.velocidad_encoder_vigente, nombre)
        self.camo.start()
        self.estado_camo.set(f"Buscando {nombre} por nombre; objetivo 1280×720 @ 30 FPS")

    def cerrar_camo(self):
        if self.camo:
            self.camo.cerrar()
            self.camo = None
        self.fusion.fuente_estado("camo", False)
        self.ultimo_camo_procesado_ns = None

    def inicializar_sistema(self):
        if not self.hardware:
            return
        self._iniciar_coppelia_en_segundo_plano()
        if self.camara is None:
            self.abrir_camara()
        if self.camo is None or self.camo.error:
            self.abrir_camo()
        if not (self.gestor and self.gestor.conectado):
            self.conectar()
        self.fusion._escribir("inicializar_sistema", {"motor_solicitado": False,
            "original": self.camara is not None, "camo": self.camo is not None,
            "serial": bool(self.gestor and self.gestor.conectado)})

    def _iniciar_coppelia_en_segundo_plano(self):
        if self._inicio_coppelia_en_curso:
            return
        self._inicio_coppelia_en_curso = True
        self._coppelia_error = None
        self.panel_virtual.grid(row=1, column=2, rowspan=7, sticky="nsew", padx=4)
        self.virtual_estado.set("Conectando escena y puente · puede reintentar si falla")
        sesion = self.fusion.carpeta / "integracion.jsonl"
        def trabajo():
            try:
                mensaje = self.inicio_coppelia.iniciar(sesion)
                correcto = True
            except Exception as exc:
                mensaje = str(exc)
                correcto = False
            def finalizar():
                self._inicio_coppelia_en_curso = False
                self._coppelia_error = None if correcto else mensaje
                self.virtual_estado.set(mensaje if correcto else "CoppeliaSim: " + mensaje +
                    " · pulse Inicializar sistema para reintentar")
                self.fusion._escribir("coppelia_inicializacion",
                    {"resultado":"conectado" if correcto else "error", "detalle":mensaje,
                     "sesion":str(sesion),"motor_solicitado":False})
            try:
                self.root.after(0, finalizar)
            except RuntimeError:
                pass  # La ventana ya terminó; cerrar() dispone de procesos propios.
        threading.Thread(target=trabajo, name="InicioCoppeliaSCADA", daemon=True).start()

    def mostrar(self, frame):
        if not hasattr(self, "original_scada"):
            return super().mostrar(frame)
        self._ultimo_frame_original = frame.copy()
        ancho = max(1, self.original_scada.winfo_width())
        alto = max(1, self.original_scada.winfo_height())
        escala = min(ancho/frame.shape[1], alto/frame.shape[0])
        vista = cv2.resize(frame, (max(1, int(frame.shape[1]*escala)),
                                   max(1, int(frame.shape[0]*escala))),
                           interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(vista, cv2.COLOR_BGR2RGB)
        self.foto_scada = tk.PhotoImage(data=(f"P6\n{rgb.shape[1]} {rgb.shape[0]}\n255\n".encode()
                                              +rgb.tobytes()), format="PPM")
        self.original_scada.itemconfigure(self.original_scada_id, image=self.foto_scada)
        self.original_scada.coords(self.original_scada_id, ancho // 2, alto // 2)

    def registrar(self, tipo, datos):
        super().registrar(tipo, datos)
        if tipo == "deteccion":
            self.ultimo_color = (datos.get("color"), datos.get("id_provisional"))
        elif tipo == "comando":
            linea = str(datos.get("datos", datos).get("linea", ""))
            partes = linea.split()
            if len(partes) == 3 and partes[0] == "SORT":
                self.ultimo_destino_ordenado = {
                    "AMARILLO": "izquierda (+20°)", "VERDE": "centro (0°)",
                    "ROJO": "derecha (-20°)"}.get(partes[2])

    def actualizar(self):
        inicio_actualizacion = time.perf_counter_ns()
        secuencia_previa = getattr(self, "ultima_secuencia_camo", None)
        super().actualizar()
        if getattr(self, "adquisicion_nominal", None) and self.adquisicion_nominal.activo:
            a = self.adquisicion_nominal.activo
            cruces = {e["barrera"] for filas in self.fusion.cruces_iphone.values()
                       for e in filas if e.get("host_cruce_ns", 0) >= a["inicio_ns"]
                       and e.get("direccion") == "+X"}
            self.nominal_detalle.set(
                f"{(time.monotonic_ns()-a['inicio_ns'])/1e9:.1f} s · "
                f"{self.fusion.totales['camo']-self._nominal_base_camo} cuadros analizados · "
                f"cruces {','.join(c for c in ('entrada','pre_soporte','post_soporte','salida') if c in cruces) or 'ninguno'} · "
                "calidad al finalizar")
        if not hasattr(self, "resumen_scada"):
            return
        if (self.ultima_secuencia_camo != secuencia_previa and
                hasattr(self, "_ultimo_fusion_camo_ms")):
            self._perf_fusion.append(self._ultimo_fusion_camo_ms)
            self._perf_vista.append(self._ultima_vista_tk_ms)
        pistas = self.fusion.diagnostico.recorridos.pistas
        colores = {i: p["color"] for i, p in self.fusion.piezas.items()}
        motivos_f02 = (((self.fusion.estado_sombra or {}).get("diagnostico") or {})
                       .get("f02") or {}).get("motivos_activos") or {}
        self.contadores_scada.actualizar(pistas, colores, motivos_f02)
        self._actualizar_residuales(self.fusion.estado_sombra or {})
        c = self.contadores_scada.estado(pistas)
        pct = "SIN DATOS" if c["porcentaje"] is None else f"{c['porcentaje']:.1f}%"
        self.metricas_scada["piezas"].set(str(c["piezas"]))
        self.metricas_scada["completados"].set(str(c["completados"]))
        self.metricas_scada["pendientes"].set(str(c["pendientes"]))
        self.metricas_scada["anomalos_finalizados"].set(str(c["anomalos_finalizados"]))
        for nombre in ("rojo", "amarillo", "verde"):
            self.metricas_scada["detectadas_" + nombre].set(
                str(c["detectadas_color"][nombre.upper()]))
        self.metricas_scada["color_rojo"].set(str(c["colores"]["ROJO"]))
        self.metricas_scada["color_amarillo"].set(str(c["colores"]["AMARILLO"]))
        self.metricas_scada["color_verde"].set(str(c["colores"]["VERDE"]))
        self.metricas_scada["color_sin_confirmar"].set(str(c["colores"]["SIN CONFIRMAR"]))
        self.metricas_scada["porcentaje"].set(pct)
        esp_resumen = (self.fusion.estado_sombra or {}).get("esp32") or {}
        tele = (esp_resumen.get("telemetria") or {}) if esp_resumen.get("estado") == "vigente" else {}
        ref = tele.get("ref_rpm")
        real = tele.get("rpm_f", tele.get("rpm"))
        self.rpm_tarjetas["solicitadas"].set(f"{float(ref):.1f}" if isinstance(ref, (int, float)) else "—")
        self.rpm_tarjetas["observadas"].set(f"{float(real):.1f}" if isinstance(real, (int, float)) else "—")
        self.rpm_tarjetas["diferencia"].set(
            f"{float(ref)-float(real):+.1f}" if isinstance(ref, (int, float))
            and isinstance(real, (int, float)) else "—")
        self.motor_tarjeta.set("MOTOR · " + str(tele.get("motor") or "SIN DATOS"))
        self.resumen_scada.set(
            f"Piezas detectadas {c['piezas']} · Completados {c['completados']} · "
            f"Pendientes {c['pendientes']} · Anómalos finalizados {c['anomalos_finalizados']} · "
            f"R {c['colores']['ROJO']} / A {c['colores']['AMARILLO']} / "
            f"V {c['colores']['VERDE']} / sin color confirmado {c['colores']['SIN CONFIRMAR']} · "
            f"Completados {pct}")
        actuales = [p for p in self.vision.piezas if p.confirmada and
                    time.monotonic()-p.ultimo < 0.15]
        actual = ", ".join(f"{p.color} ID {p.id}" for p in actuales) or "—"
        color, cid = self.ultimo_color or (None, None)
        self.detalle_color.set(f"COLOR ACTUAL: {actual}   |   ÚLTIMO: {color or '—'}   |   "
                               f"ID: {cid if cid is not None else '—'}   |   "
                               f"DESTINO ORDENADO: {self.ultimo_destino_ordenado or '—'}")
        color_chip = {"ROJO":"#EF4444", "AMARILLO":"#F59E0B",
                      "VERDE":"#22C55E"}.get(color, "#64748B")
        self.muestra_color.configure(fg=color_chip)
        sombra = self.fusion.estado_sombra or {}
        diag = sombra.get("diagnostico") or {}
        f01, f02 = diag.get("f01_a") or {}, diag.get("f02") or {}
        rpm, f08 = diag.get("rpm") or {}, diag.get("f08") or {}
        motivos = f02.get("motivos_activos") or {}
        salidas_pendientes = f02.get("salidas_pendientes") or {}
        def ids_con(motivo):
            return [int(i) for i, activos in motivos.items() if motivo in activos]
        def pintar(nombre, estado, ids=None):
            var, label = self.alarmas_scada[nombre]
            texto_estado = {"normal": "NORMAL", "alarma": "ALARMA",
                            "advertencia": "ADVERTENCIA", "vigilancia": "VIGILANCIA",
                            "informacion_insuficiente": "SIN DATOS"}.get(
                                str(estado).lower(), str(estado).replace("_", " ").upper())
            var.set("● " + nombre + " · " + texto_estado +
                    (f" · ID {','.join(map(str, ids))}" if ids else ""))
            color = {"alarma": ("#7F1D1D", "#FECACA"),
                     "advertencia": ("#78350F", "#FDE68A"),
                     "normal": ("#172438", SCADA_STYLE["normal"]),
                     "vigilancia": ("#78350F", "#FDE68A")}.get(
                         str(estado).lower(), ("#172438", SCADA_STYLE["unknown"]))
            label.configure(bg=color[0], fg=color[1])
        f01_tiempos = f01.get("segundos_sin_movimiento") or {}
        detalle_f01 = " · ".join(f"ID {i} {v:.1f}/{f01.get('umbral_s', 0):.1f} s"
                                 for i, v in f01_tiempos.items())
        pintar("Falla 01: atascamiento", f01.get("estado", "sin datos"), f01.get("ids_alerta"))
        if detalle_f01:
            self.alarmas_scada["Falla 01: atascamiento"][0].set(
                self.alarmas_scada["Falla 01: atascamiento"][0].get() + " · " + detalle_f01)
        pintar("Falla 02: invasión lateral", "alarma" if ids_con("invasion_persistente")
               else "advertencia" if any(str(i) not in salidas_pendientes
                    for i in f02.get("ids_advertencia") or []) else "normal" if
               f02.get("estado") == "normal" else "sin datos", ids_con("invasion_persistente"))
        tiempos_invasion = f02.get("segundos_desviacion") or {}
        if tiempos_invasion:
            extra = " · ".join(f"ID {i} {v:.1f}/{f02.get('umbral_s', 0):.1f} s"
                               for i, v in tiempos_invasion.items())
            var_f02 = self.alarmas_scada["Falla 02: invasión lateral"][0]
            var_f02.set(var_f02.get() + " · " + extra)
        pintar("Falla 02: salida completa", "alarma" if ids_con("salida_lateral_completa")
               else "advertencia" if salidas_pendientes
               else "normal" if f02.get("estado") == "normal" else "sin datos",
               ids_con("salida_lateral_completa"))
        if salidas_pendientes:
            limite_obs = self.fusion.diagnostico.cfg["f02"]["salida_confirmaciones"]
            extra = " · ".join(f"ID {i} {n}/{limite_obs} obs."
                               for i, n in salidas_pendientes.items())
            var_salida = self.alarmas_scada["Falla 02: salida completa"][0]
            var_salida.set(var_salida.get() + " · " + extra)
        ausencias = f02.get("segundos_desaparicion") or {}
        pintar("Falla 02: desaparición inesperada", "alarma" if ids_con("desaparicion_inesperada")
               else "advertencia" if ausencias
               else "normal" if f02.get("estado") == "normal" else "sin datos",
               ids_con("desaparicion_inesperada"))
        if ausencias and not ids_con("desaparicion_inesperada"):
            self.alarmas_scada["Falla 02: desaparición inesperada"][0].set(
                "Falla 02: desaparición inesperada · vigilancia " + ", ".join(
                    f"ID {i}: {v:.1f}/{self.fusion.diagnostico.cfg['f02']['desaparicion_s']:.1f} s"
                    for i, v in ausencias.items()))
        pintar("Falla 03: caída de velocidad", rpm.get("estado", "sin datos"), rpm.get("ids_alerta"))
        if rpm.get("error_rpm") is not None:
            v = self.alarmas_scada["Falla 03: caída de velocidad"][0]
            v.set(v.get() + f" · error {rpm['error_rpm']:.1f}/{rpm.get('umbral_rpm', 0):.1f} RPM")
        pintar("Falla 04: pérdida de imagen", f08.get("estado", "sin datos"))
        if f08.get("estado") in ("alarma", "retardo"):
            v = self.alarmas_scada["Falla 04: pérdida de imagen"][0]
            umbral_f08 = f08.get("umbral_s")
            if umbral_f08 is not None:
                v.set(v.get() + f" · umbral {float(umbral_f08):.1f} s")
        esp = sombra.get("esp32") or {}
        tele = esp.get("telemetria") or {}
        camo = sombra.get("camo") or {}
        original = sombra.get("original") or {}
        for evento in diag.get("eventos_recientes") or []:
            if evento.get("subtipo") in {"ficha_inmovil", "desviacion_lateral",
                    "salida_lateral_completa", "desaparicion_inesperada", "caida_rpm",
                    "imagen_original_indisponible", "imagen_original_invalida"}:
                identificador = evento.get("id_iphone") or evento.get("id_original")
                self.ultima_alarma_scada = (f"{evento['subtipo']} ID {identificador}"
                    if identificador is not None else evento["subtipo"])
        self.estado_visual_scada.set(
            f"Original {original.get('estado','desconocida')} · Camo {camo.get('estado','desconocido')} "
            f"· ArUco {camo.get('calibracion','desconocida')} · ESP32 {esp.get('estado','desconocido')} "
            f"· motor {tele.get('motor','?')} · RPM {tele.get('ref_rpm','?')}/"
            f"{tele.get('rpm_f','?')} · última alarma {self.ultima_alarma_scada}")
        self.estado_cabecera.set(
            f"Original {original.get('estado','desconocida')} · Camo {camo.get('estado','desconocido')} "
            f"/ ArUco {camo.get('calibracion','desconocida')} · ESP32 {esp.get('estado','desconocido')}")
        def estado_fuente(clave, titulo, estado):
            estado = str(estado or "desconocido").lower()
            normalizados = {"vigente": ("OK", "StatusGood.TLabel"),
                            "conectado": ("CONECTADO", "StatusGood.TLabel"),
                            "normal": ("OK", "StatusGood.TLabel"),
                            "desactualizado": ("DESACTUALIZADO", "StatusWarning.TLabel"),
                            "retenida": ("RETENIDA", "StatusWarning.TLabel"),
                            "advertencia": ("AVISO", "StatusWarning.TLabel"),
                            "alarma": ("ALARMA", "StatusAlarm.TLabel"),
                            "desconectado": ("DESCONECTADO", "StatusUnknown.TLabel"),
                            "desconocida": ("DESCONOCIDO", "StatusUnknown.TLabel"),
                            "desconocido": ("DESCONOCIDO", "StatusUnknown.TLabel")}
            texto, estilo = normalizados.get(estado, (estado.upper().replace("_", " "),
                                                       "StatusUnknown.TLabel"))
            self.estado_fuentes[clave].set(f"● {titulo} · {texto}")
            self.etiquetas_fuentes[clave].configure(style=estilo)
        estado_fuente("original", "ORIGINAL", original.get("estado"))
        estado_fuente("camo", "CAMO", camo.get("estado"))
        calibracion = str(camo.get("calibracion", "desconocida")).lower()
        aruco_estado = "vigente" if calibracion == "vigente" else "retenida" if calibracion == "retenida" else "desconocida"
        estado_fuente("aruco", f"ARUCO {len(camo.get('aruco_ids_detectados') or [])}/6", aruco_estado)
        estado_fuente("esp32", "ESP32", esp.get("estado"))
        # Estado publicado por el puente tras una escritura RPC real; sin imagen fingida.
        try:
            salud=json.loads((Path(__file__).resolve().parent/
                "Estado_Puente_Coppelia.json").read_text(encoding="utf-8"))
            conectado=(time.monotonic_ns()-salud["host_monotono_ns"]<2_000_000_000)
        except (OSError,ValueError,KeyError,TypeError):
            salud={};conectado=False
        estado_fuente("coppelia", "COPPELIASIM", "vigente" if conectado else "desconocido")
        if conectado:
            self.panel_virtual.grid(row=1, column=2, rowspan=7, sticky="nsew", padx=4)
            self.virtual_estado.set("Escena conectada · vista 3D en ventana nativa · " +
                f"secuencia {salud.get('secuencia','?')}")
            datos=list(getattr(self,"_ultimos_b2",{}).values())
            ultimo=max(datos,key=lambda d:d.get("host_recepcion_pc_ns") or 0) if datos else {}
            valores={"ID pieza":ultimo.get("uuid_recorrido"),
                "Posición observada":ultimo.get("x_observada_mm"),
                "Posición nominal":ultimo.get("x_nominal_mm"),
                "Desviación espacial":ultimo.get("residual_espacial_mm"),
                "Desviación temporal":ultimo.get("residuales_temporales_s"),
                "Diagnóstico":ultimo.get("metodos")}
            for campo,valor in valores.items():
                self.virtual_campos[campo].set(f"{campo}: {valor if valor is not None else 'desconocido'}")
        else:
            if getattr(self,"_inicio_coppelia_en_curso",False):
                self.virtual_estado.set("Conectando escena y puente · espere")
            elif getattr(self,"_coppelia_error",None):
                self.virtual_estado.set("CoppeliaSim: " + self._coppelia_error +
                    " · pulse Inicializar sistema para reintentar")
            else:
                self.virtual_estado.set("Sin conexión verificada · vista 3D nativa no disponible")
        ahora = time.monotonic_ns()
        self._perf_gui.append((time.perf_counter_ns() - inicio_actualizacion) / 1e6)
        ventana_s = (ahora - self._perf_gui_inicio_ns) / 1e9
        if ventana_s >= 5 and self._perf_gui:
            def percentiles(valores):
                return {"mediana_ms": round(float(np.median(valores)), 2),
                        "p95_ms": round(float(np.percentile(valores, 95)), 2)} if valores else None
            self.fusion._escribir("rendimiento_scada", {
                "ventana_s": round(ventana_s, 2),
                "refresco_hz": round(len(self._perf_gui) / ventana_s, 2),
                "actualizacion_tk": percentiles(self._perf_gui),
                "fusion_camo": percentiles(self._perf_fusion),
                "vista_tk": percentiles(self._perf_vista),
                "escritura_jsonl": percentiles(list(self.fusion.tiempos_escritura_ms)),
                "cpu_proceso_equivalente_pct": round(
                    (time.process_time_ns() - self._perf_cpu_inicio_ns) / (ventana_s * 1e7), 1),
                "ram_mb": memoria_proceso_mb()})
            self._perf_gui.clear()
            self._perf_fusion.clear()
            self._perf_vista.clear()
            self._perf_gui_inicio_ns = ahora
            self._perf_cpu_inicio_ns = time.process_time_ns()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="Habilita controles; no conecta dispositivos")
    args = parser.parse_args()
    cv2.setNumThreads(1)
    root = tk.Tk()
    InterfazSCADA(root, args.hardware)
    root.mainloop()


if __name__ == "__main__":
    main()
