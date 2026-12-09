"""Fusiona observaciones sin intervenir la clasificación física ni abrir hardware.

Todos los tiempos ``host_monotono_ns`` son marcas de recepción/procesamiento en el PC.
El ``ms`` del ESP32 conserva su reloj propio; no se presenta como tiempo de captura.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import time
from diagnostico_v1 import DiagnosticoV1


class FusionV121:
    """Consume registros del gestor único y estados del seguidor ya existentes."""

    MAX_ALINEACION_NS = 250_000_000
    MAX_VIGENCIA_NS = 500_000_000
    HISTORIAL_MAX = 64

    def __init__(self, carpeta, mm_por_cuenta=None, reloj_ns=time.monotonic_ns):
        if mm_por_cuenta is not None and (not math.isfinite(mm_por_cuenta) or mm_por_cuenta <= 0):
            raise ValueError("mm_por_cuenta debe ser positivo y calibrado")
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=False)
        self.mm_por_cuenta = mm_por_cuenta
        self.reloj_ns = reloj_ns
        self.ancla_mono_ns = reloj_ns()
        self.ancla_utc_ns = time.time_ns()
        self.diario = (self.carpeta / "integracion.jsonl").open("x", encoding="utf-8", buffering=1)
        self.piezas = {}  # ID original -> ficha; acotado al número de piezas de la sesión
        self.iphone_a_original = {}
        self.track_anchors = {}
        self.track_latest = {}
        self.aproximaciones_soporte = {}
        self.evidencias_asociacion = {}
        self.ultimo_camo_ns = None
        self.ultimo_serial_ms = None
        self.ultimo_serial_seq = None
        self.ultimo_serial_ns = None
        self.original_presentes = []
        self.original_presencia_ns = None
        self.ultimo_original_intervalo_ms = None
        self.ultimo_telemetria_intervalo_ms = None
        self.historial_original = deque(maxlen=self.HISTORIAL_MAX)
        self.historial_telemetria = deque(maxlen=self.HISTORIAL_MAX)
        self.ultimas_trayectorias = []
        self.ultimo_estado_camo = None
        self.fuentes_disponibles = {"original": False, "camo": False, "esp32": False}
        self.secuencia_sombra = 0
        self.encoder_muestras = {}
        self.estado_sombra = None
        self.diagnostico = DiagnosticoV1()
        self.imagen_original_valida = None
        self.ultimo_desviador = None
        self.cuentas = None
        self.cuentas_ns = None
        self.velocidad_encoder_mm_s = None
        self.telemetria = None
        self.cruces = set()
        self.cruces_iphone = {}
        self.transitos_emitidos = set()
        self.tiempos_escritura_ms = deque(maxlen=256)
        self.totales = {"original": 0, "camo": 0, "telemetria": 0,
                        "evento_esp32": 0, "asociaciones": 0, "ambiguas": 0,
                        "cruces": 0, "estimaciones_encoder": 0,
                        "pares_encoder_aruco": 0}
        self._escribir("inicio", {"version_firmware_declarada": "V1.2.1",
                                 "mm_por_cuenta": mm_por_cuenta,
                                 "reloj": "recepcion_PC_monotonic_ns; ESP32_ms_independiente"}, self.ancla_mono_ns)

    def _escribir(self, tipo, datos, ns=None):
        inicio_escritura = time.perf_counter_ns()
        ns = self.reloj_ns() if ns is None else ns
        utc = datetime.fromtimestamp((self.ancla_utc_ns + ns - self.ancla_mono_ns) / 1e9,
                                     timezone.utc).isoformat(timespec="milliseconds")
        self.diario.write(json.dumps({"tipo": tipo, "host_monotono_ns": ns,
                                      "utc_aproximada": utc, **datos},
                                     ensure_ascii=False, allow_nan=False) + "\n")
        self.tiempos_escritura_ms.append((time.perf_counter_ns() - inicio_escritura) / 1e6)

    def _cercana(self, historial, referencia_ns):
        """Muestra disponible más cercana en recepción, anterior o posterior."""
        if not historial:
            return None
        muestra = min(historial, key=lambda x: (abs(x[0] - referencia_ns),
                                               x[0] > referencia_ns))
        return muestra if abs(muestra[0] - referencia_ns) <= self.MAX_ALINEACION_NS else None

    def _uuid_recorrido(self, tid):
        return self.diagnostico.recorridos.pistas.get(tid, {}).get("scada_recorrido_id")

    def _registrar_pareja_temporal(self, tid, oid, aproximacion, original_ns):
        """Marca una coincidencia de recepción; aún no confirma identidad física."""
        ficha = self.piezas.get(oid)
        if ficha is None or ficha["color"] != aproximacion["color"]:
            return
        anterior = self.evidencias_asociacion.get(tid)
        if anterior and anterior["id_original"] == oid:
            return  # No perder la evidencia de oclusión por detecciones repetidas.
        self.evidencias_asociacion[tid] = {
            "id_original": oid, "color_original": ficha["color"],
            "color_hsv_auxiliar": aproximacion["color"],
            "x_aproximacion_observada_mm": aproximacion["x_mm"],
            "host_aproximacion_camo_ns": aproximacion["ns"],
            "host_deteccion_original_ns": original_ns,
            "separacion_recepcion_ms": round((original_ns - aproximacion["ns"]) / 1e6, 2),
            "oclusion_observada": False, "estado": "provisional"}

    def _candidatas_originales_recientes(self, color, ns):
        return [p for p in self.piezas.values()
                if p["color"] == color and
                abs(ns - p["ultima_original_ns"]) <= self.MAX_ALINEACION_NS]

    def _vigencia(self, fuente, ultimo_ns, publicacion_ns):
        if not self.fuentes_disponibles[fuente]:
            return "desconectado"
        if ultimo_ns is None or publicacion_ns - ultimo_ns > self.MAX_VIGENCIA_NS:
            return "desactualizado"
        return "vigente"

    def fuente_estado(self, fuente, disponible, ns=None):
        """Indica cierre/error explícito; una pausa sin cierre solo vence por edad."""
        if fuente not in self.fuentes_disponibles:
            raise ValueError(f"Fuente desconocida: {fuente}")
        disponible = bool(disponible)
        if self.fuentes_disponibles[fuente] != disponible:
            self.fuentes_disponibles[fuente] = disponible
            ns = self.reloj_ns() if ns is None else ns
            self._escribir("estado_fuente", {"fuente": fuente,
                                             "disponible": disponible}, ns)
            self._publicar_estado_sombra(ns, f"estado_{fuente}")

    def publicar_estado(self, disparador, ns=None):
        self._publicar_estado_sombra(self.reloj_ns() if ns is None else ns, disparador)

    def _registrar_transitos(self, oid, tid, ns):
        cruces = self.piezas[oid]["cruces"]
        for inicio, fin in (("entrada", "pre_soporte"),
                            ("pre_soporte", "post_soporte"),
                            ("post_soporte", "salida"), ("entrada", "salida")):
            key = (oid, inicio, fin)
            if (key in self.transitos_emitidos or inicio not in cruces or fin not in cruces or
                    cruces[fin] < cruces[inicio]):
                continue
            self.transitos_emitidos.add(key)
            self._escribir("tiempo_transito", {"id_original": oid,
                "id_iphone": tid, "desde": inicio, "hasta": fin,
                "host_cruce_inicio_ns": cruces[inicio], "host_cruce_fin_ns": cruces[fin],
                "segundos_recepcion": round((cruces[fin] - cruces[inicio]) / 1e9, 3),
                "estado_asociacion": "provisional_unica",
                "criterio": "cruces observados; no latencia de captura"}, ns)

    def _vincular_cruces_pendientes(self, tid, oid, ns):
        """Conserva eventos previos sin convertir estimaciones en cruces."""
        for e in self.cruces_iphone.get(tid, []):
            bid, direccion = e["barrera"], e["direccion"]
            key = (oid, bid, direccion)
            if key in self.cruces:
                continue
            self.cruces.add(key)
            if direccion == "+X":
                self.piezas[oid]["cruces"][bid] = e["host_cruce_ns"]
            self._escribir("cruce_barrera_vinculado", {"id_original": oid,
                "id_iphone": tid, **e, "estado_asociacion": "provisional_unica"}, ns)
        self._registrar_transitos(oid, tid, ns)

    def _publicar_estado_sombra(self, disparador_ns, disparador):
        """Contrato local v2, emitido por cualquier fuente; sin comandos al modelo."""
        ns = max(disparador_ns, self.reloj_ns())
        ref_ns = (self.ultimo_camo_ns if self._vigencia("camo", self.ultimo_camo_ns, ns)
                  == "vigente" else ns)
        original = self._cercana(self.historial_original, ref_ns)
        telemetria = self._cercana(self.historial_telemetria, ref_ns)
        estado_original = self._vigencia("original", self.original_presencia_ns, ns)
        estado_camo = self._vigencia("camo", self.ultimo_camo_ns, ns)
        estado_esp32 = self._vigencia("esp32", self.ultimo_serial_ns, ns)
        if estado_original != "vigente":
            original = None
        if estado_esp32 != "vigente":
            telemetria = None
        piezas_original = original[1] if original else None
        desviador = None
        if self.ultimo_desviador is not None:
            desviador = dict(self.ultimo_desviador)
            edad_desviador_ns = max(0, ns - desviador["host_monotono_ns"])
            desviador["edad_recepcion_ms"] = round(edad_desviador_ns / 1e6, 2)
            desviador["vigencia"] = (estado_esp32 if estado_esp32 == "desconectado" else
                                     "vigente" if estado_esp32 == "vigente" and
                                     edad_desviador_ns <= self.MAX_VIGENCIA_NS else
                                     "desactualizado")
        trayectorias = []
        for t in self.ultimas_trayectorias:
            fila = dict(t)
            fila["vigencia"] = estado_camo
            fila["host_ultima_observacion_camo_ns"] = self.ultimo_camo_ns
            if estado_camo != "vigente":
                fila["ultima_posicion_observada_mm"] = fila.get("posicion_observada_mm")
                fila["posicion_observada_mm"] = None
                fila["contorno_lateral_mm"] = None
                fila["posicion_estimada_encoder_mm"] = None
                fila["posicion_estimada_seguidor_mm"] = None
                fila["origen_posicion"] = "desconocida"
                fila["presencia_original_reciente_en_occlusion"] = False
                fila["centro_px_original"] = None
            else:
                coincidentes = [p for p in (piezas_original or [])
                                if p["color"] == fila["color_hsv_auxiliar"]]
                presencia = (fila["estado_seguimiento"] == "ocluido" and
                             fila["id_original"] is not None and len(coincidentes) == 1 and
                             coincidentes[0]["id_original"] == fila["id_original"])
                fila["presencia_original_reciente_en_occlusion"] = presencia
                fila["centro_px_original"] = (coincidentes[0]["centro_px"]
                                               if presencia else None)
            fila["estado_posicion"] = ("observada" if fila["posicion_observada_mm"] is not None else
                                       "estimada" if fila["posicion_estimada_encoder_mm"] is not None
                                       or fila["posicion_estimada_seguidor_mm"] is not None else
                                       "desconocida")
            trayectorias.append(fila)
        self.secuencia_sombra += 1
        self.estado_sombra = {
            "version": 2, "secuencia": self.secuencia_sombra,
            "host_publicacion_monotono_ns": ns, "disparador": disparador,
            "host_disparador_monotono_ns": disparador_ns,
            "referencia_alineacion_ns": ref_ns,
            "ventana_compatibilidad_recepcion_ms": self.MAX_ALINEACION_NS // 1_000_000,
            "procedencia_temporal": "recepcion/procesamiento_PC; latencia_captura_desconocida",
            "camo": {"estado": estado_camo,
                     "host_ultima_recepcion_ns": self.ultimo_camo_ns,
                     "calibracion": (self.ultimo_estado_camo or {}).get("calibracion")
                     if estado_camo == "vigente" else "desconocida",
                     "secuencia": (self.ultimo_estado_camo or {}).get("secuencia_camo"),
                     "intervalo_recepcion_muestreada_ms": (
                         self.ultimo_estado_camo or {}).get("intervalo_recepcion_muestreada_ms"),
                     "salto_secuencia_captura": (
                         self.ultimo_estado_camo or {}).get("salto_secuencia_captura"),
                     "aruco_ids_detectados": (self.ultimo_estado_camo or {}).get(
                         "aruco_ids_detectados", []) if estado_camo == "vigente" else []},
            "original": {"estado": estado_original,
                         "imagen_valida": self.imagen_original_valida if estado_original == "vigente" else None,
                         "host_ultima_recepcion_ns": self.original_presencia_ns,
                         "intervalo_recepcion_procesamiento_ms": self.ultimo_original_intervalo_ms,
                         "host_muestra_alineada_ns": original[0] if original else None,
                         "separacion_recepcion_ms": round((original[0] - ref_ns) / 1e6, 2)
                         if original else None,
                         "alineacion": "compatible_por_recepcion" if original else "desconocida",
                         "piezas": piezas_original},
            "esp32": {"estado": estado_esp32,
                      "host_ultima_recepcion_ns": self.ultimo_serial_ns,
                      "intervalo_recepcion_telemetria_ms": self.ultimo_telemetria_intervalo_ms,
                      "host_muestra_alineada_ns": telemetria[0] if telemetria else None,
                      "separacion_recepcion_ms": round((telemetria[0] - ref_ns) / 1e6, 2)
                      if telemetria else None,
                      "alineacion": "compatible_por_recepcion" if telemetria else "desconocida",
                      "telemetria": telemetria[1] if telemetria else None,
                      "desviador_ultimo": desviador,
                      "mm_por_cuenta_validado": self.mm_por_cuenta},
            "trayectorias": trayectorias}
        eventos, estado_diagnostico = self.diagnostico.evaluar(self.estado_sombra)
        self.estado_sombra["diagnostico"] = estado_diagnostico
        for evento in eventos:
            self._escribir("diagnostico_evento", evento, ns)
        self._escribir("estado_sombra", self.estado_sombra, ns)

    def serial(self, tipo, datos, ns=None, host_wall_ns=None):
        """Ingerir cada Registro del GestorV12 una sola vez, sin tomar el puerto."""
        ns = (self.ancla_mono_ns + host_wall_ns - self.ancla_utc_ns
              if ns is None and type(host_wall_ns) is int else
              self.reloj_ns() if ns is None else ns)
        paquete = {"datos": dict(datos), "gestor_host_wall_ns": host_wall_ns}
        if tipo in ("telemetry", "event", "comando"):
            self.fuentes_disponibles["esp32"] = True
        if tipo == "telemetry":
            sec, ms = datos.get("seq"), datos.get("ms")
            intervalo_recepcion_ms = (round((ns - self.ultimo_serial_ns) / 1e6, 2)
                                      if self.ultimo_serial_ns is not None else None)
            if (type(sec) is int and type(ms) is int and
                    (self.ultimo_serial_seq is None or sec > self.ultimo_serial_seq)):
                self.ultimo_telemetria_intervalo_ms = intervalo_recepcion_ms
                cuenta = datos.get("counts_forward")
                if (type(cuenta) is int and self.mm_por_cuenta is not None and
                    self.cuentas is not None and self.ultimo_serial_ms is not None and
                    ms > self.ultimo_serial_ms and cuenta >= self.cuentas and
                    ms - self.ultimo_serial_ms <= 1000):
                    self.velocidad_encoder_mm_s = ((cuenta - self.cuentas) *
                                                   self.mm_por_cuenta * 1000 / (ms - self.ultimo_serial_ms))
                else:
                    self.velocidad_encoder_mm_s = None
                self.cuentas = cuenta if type(cuenta) is int else None
                self.cuentas_ns = ns if self.cuentas is not None else None
                self.ultimo_serial_ms = ms
                self.ultimo_serial_seq = sec
                self.ultimo_serial_ns = ns
                self.telemetria = dict(datos)
                self.historial_telemetria.append((ns, dict(datos)))
            self.totales["telemetria"] += 1
            paquete["velocidad_encoder_mm_s"] = self.velocidad_encoder_mm_s
            paquete["intervalo_recepcion_telemetria_ms"] = intervalo_recepcion_ms
        elif tipo == "event":
            self.totales["evento_esp32"] += 1
            piece_id = datos.get("id")
            if piece_id in self.piezas and datos.get("event", "").startswith("SORT"):
                self.piezas[piece_id]["estado_orden"] = datos["event"]
            if "SERVO" in str(datos.get("event", "")):
                self.ultimo_desviador = {"tipo": tipo, "datos": dict(datos), "host_monotono_ns": ns}
        elif tipo == "comando" and "SORT" in str(datos):
            self.ultimo_desviador = {"tipo": tipo, "datos": dict(datos), "host_monotono_ns": ns}
        self._escribir("esp32_" + tipo, paquete, ns)
        self._publicar_estado_sombra(ns, "esp32")

    def velocidad_encoder_vigente(self):
        if (self.cuentas_ns is None or self.reloj_ns() - self.cuentas_ns > self.MAX_ALINEACION_NS):
            return None
        return self.velocidad_encoder_mm_s

    def telemetria_cercana(self, referencia_ns):
        """Devuelve telemetría compatible por recepción, sin inferir latencia de captura."""
        muestra = self._cercana(self.historial_telemetria, int(referencia_ns))
        if muestra is None:
            return {"datos": None, "host_monotonic_ns": None,
                    "separacion_ms": None, "fresca": False}
        separacion_ms = (muestra[0] - int(referencia_ns)) / 1e6
        edad_ns = abs(muestra[0] - int(referencia_ns))
        return {"datos": dict(muestra[1]), "host_monotonic_ns": muestra[0],
                "separacion_ms": round(separacion_ms, 3),
                "fresca": bool(self.fuentes_disponibles["esp32"] and
                               edad_ns <= self.MAX_ALINEACION_NS)}

    def original(self, piece_id, color, centro_px, ns=None):
        """Recibe solo IDs confirmados por VisionControl; nunca emite SORT."""
        ns = self.reloj_ns() if ns is None else ns
        color = color.upper()
        if color not in ("ROJO", "AMARILLO", "VERDE") or type(piece_id) is not int:
            raise ValueError("Detección original inválida")
        ficha = self.piezas.setdefault(piece_id, {"id_original": piece_id, "color": color,
                                                    "primera_original_ns": ns, "iphone_id": None,
                                                    "iphone_ids": [],
                                                    "cruces": {}, "estado_orden": "sin_dato"})
        if ficha["color"] != color:
            raise ValueError("Un ID original no puede cambiar de color")
        ficha["ultima_original_ns"] = ns
        ficha["centro_px_original"] = list(centro_px)
        self.totales["original"] += 1
        muestra_telemetria = self._cercana(self.historial_telemetria, ns)
        self._escribir("deteccion_original", {"id_original": piece_id, "color": color,
                                            "centro_px": list(centro_px),
                                            "cuentas_encoder_alineadas": (
                                                muestra_telemetria[1].get("counts_forward")
                                                if muestra_telemetria else None),
                                            "separacion_recepcion_telemetria_ms": (
                                                round((muestra_telemetria[0] - ns) / 1e6, 2)
                                                if muestra_telemetria else None)}, ns)
        aproximaciones = [(tid, a) for tid, a in self.aproximaciones_soporte.items()
                          if a["color"] == color and
                          abs(ns - a["ns"]) <= self.MAX_ALINEACION_NS]
        if (len(aproximaciones) == 1 and
                len(self._candidatas_originales_recientes(color, ns)) == 1):
            tid, aproximacion = aproximaciones[0]
            self._registrar_pareja_temporal(tid, piece_id, aproximacion, ns)
        return ficha

    def original_frame(self, presentes, ns, offline=False, intervalo_ms=None,
                       imagen_valida=None):
        """Presencia visual actual de IDs confirmados; sin coordenadas físicas."""
        self.original_presentes = list(presentes) if not offline else []
        self.original_presencia_ns = ns if not offline else None
        if not offline:
            self.ultimo_original_intervalo_ms = intervalo_ms
            self.imagen_original_valida = imagen_valida
            self.fuentes_disponibles["original"] = True
            self.historial_original.append((ns, list(presentes)))
        if presentes and not offline:
            for p in presentes:
                ficha = self.piezas.get(p["id_original"])
                if ficha is not None and ficha["color"] == p["color"]:
                    ficha["ultima_original_ns"] = ns
                    ficha["centro_px_original"] = p["centro_px"]
            self._escribir("presencia_original", {"piezas": list(presentes)}, ns)
        if not offline:
            self._publicar_estado_sombra(ns, "original")

    def _par_encoder_aruco(self, tid, oid, fisica, ns, muestra_telemetria):
        """Guardar pares independientes; jamás activar mm/conteo automáticamente."""
        if fisica is None or muestra_telemetria is None:
            return
        cuentas_ns, telemetria = muestra_telemetria
        cuenta = telemetria.get("counts_forward")
        if type(cuenta) is not int:
            return
        actual = {"x_observada_mm": float(fisica[0]), "counts_forward": cuenta,
                  "host_camo_ns": ns, "host_telemetria_ns": cuentas_ns,
                  "separacion_recepcion_ms": round((cuentas_ns - ns) / 1e6, 2),
                  "esp32_ms": telemetria.get("ms"), "esp32_seq": telemetria.get("seq")}
        anterior = self.encoder_muestras.get(tid)
        if anterior is None:
            self.encoder_muestras[tid] = actual
            self._escribir("muestra_encoder_aruco", {"id_iphone": tid, "id_original": oid,
                                                      **actual}, ns)
            return
        dx = actual["x_observada_mm"] - anterior["x_observada_mm"]
        dc = actual["counts_forward"] - anterior["counts_forward"]
        if abs(dx) < 20 and dc < 20:
            return
        self.encoder_muestras[tid] = actual
        self._escribir("muestra_encoder_aruco", {"id_iphone": tid, "id_original": oid,
                                                  **actual}, ns)
        if dx > 0 and dc > 0:
            self.totales["pares_encoder_aruco"] += 1
            self._escribir("par_encoder_aruco", {"id_iphone": tid, "id_original": oid,
                                                 "origen": anterior, "fin": actual,
                                                 "delta_x_observada_mm": round(dx, 2),
                                                 "delta_counts_forward": dc,
                                                 "mm_por_cuenta_candidato": round(dx / dc, 6),
                                                 "validez": "experimental; verificar arrastre sin deslizamiento"}, ns)

    def camo(self, estado):
        """Asocia únicamente candidatos únicos; los HSV de Camo no deciden SORT."""
        ns = estado["recepcion_monotono_ns"]
        if self.ultimo_camo_ns is not None and ns <= self.ultimo_camo_ns:
            return None
        intervalo_camo_ms = (round((ns - self.ultimo_camo_ns) / 1e6, 2)
                             if self.ultimo_camo_ns is not None else None)
        self.ultimo_camo_ns = ns
        self.ultimo_estado_camo = dict(estado)
        self.fuentes_disponibles["camo"] = True
        muestra_original = self._cercana(self.historial_original, ns)
        originales_en_momento = muestra_original[1] if muestra_original else []
        muestra_telemetria = self._cercana(self.historial_telemetria, ns)
        cuentas_ns, datos_encoder = muestra_telemetria if muestra_telemetria else (None, {})
        cuentas = datos_encoder.get("counts_forward")
        cuentas = cuentas if type(cuentas) is int else None
        self.totales["camo"] += 1
        calibrado = estado.get("calibracion") in ("vigente", "retenida")
        trayectorias = []
        presentes = {t["id"]: t for t in estado.get("trayectorias", [])}
        libres = [t for t in estado.get("trayectorias", [])
                  if t["id"] not in self.iphone_a_original]
        for t in estado.get("trayectorias", []):
            tid = t["id"]
            color = str(t.get("color_hsv_auxiliar", "")).upper()
            fisica = t.get("posicion_observada_mm") if calibrado else None
            if t.get("estado_seguimiento") not in ("visible", "reidentificado"):
                fisica = None
            if fisica is not None and cuentas is not None:
                self.track_anchors[tid] = (fisica[0], cuentas, ns)
            x = fisica[0] if fisica else None
            if estado.get("calibracion") == "vigente" and x is not None and \
                    color in ("ROJO", "AMARILLO", "VERDE") and 180 <= x <= 210:
                self.aproximaciones_soporte[tid] = {"x_mm": float(x), "ns": ns,
                                                    "color": color}
                aproximaciones = [(i, a) for i, a in self.aproximaciones_soporte.items()
                                  if a["color"] == color and
                                  abs(ns - a["ns"]) <= self.MAX_ALINEACION_NS]
                originales = self._candidatas_originales_recientes(color, ns)
                if len(aproximaciones) == len(originales) == 1:
                    self._registrar_pareja_temporal(tid, originales[0]["id_original"],
                                                   aproximaciones[0][1],
                                                   originales[0]["ultima_original_ns"])
            if t.get("estado_seguimiento") == "ocluido":
                evidencia = self.evidencias_asociacion.get(tid)
                if evidencia is not None:
                    evidencia["oclusion_observada"] = True
            if (calibrado and tid not in self.iphone_a_original and
                    color in ("ROJO", "AMARILLO", "VERDE")):
                candidatos = []
                for p in self.piezas.values():
                    if p["color"] != color or abs(ns - p["ultima_original_ns"]) > 10_000_000_000:
                        continue
                    if p["iphone_id"] is None:
                        candidatos.append(p)
                        continue
                    anterior = p["iphone_id"]
                    actual = presentes.get(anterior)
                    estado_anterior = (actual.get("estado_seguimiento") if actual else
                                       self.track_latest.get(anterior, (None, None))[0])
                    tiempo_anterior = self.track_latest.get(anterior, (None, None))[1]
                    if (estado_anterior in ("ocluido", "perdido") and
                            tiempo_anterior is not None and ns - tiempo_anterior <= 10_000_000_000 and
                            x is not None and 345 <= x <= 380):
                        if (self.mm_por_cuenta is not None and cuentas is not None and
                                p.get("ancla_cuentas") is not None):
                            previsto = (p["ancla_x_mm"] +
                                        (cuentas - p["ancla_cuentas"]) * self.mm_por_cuenta)
                            if cuentas < p["ancla_cuentas"] or abs(previsto - x) > 50:
                                continue
                        candidatos.append(p)
                # La cámara clasificadora está bajo el soporte. Vincular solo
                # trayectorias en esa región, o que reaparecen justo después.
                elegible = (t.get("estado_seguimiento") == "ocluido" or
                            x is not None and 180 <= x <= 380)
                ancla = self.track_anchors.get(tid)
                if (elegible and self.mm_por_cuenta is not None and ancla is not None and
                        cuentas is not None and cuentas >= ancla[1]):
                    pred = ancla[0] + (cuentas - ancla[1]) * self.mm_por_cuenta
                    elegible = 180 <= pred <= 380 and (x is None or abs(pred - x) <= 50)
                competidores = [otro for otro in libres if otro["id"] != tid
                                and str(otro.get("color_hsv_auxiliar", "")).upper() == color
                                and (otro.get("estado_seguimiento") == "ocluido" or
                                     otro.get("posicion_observada_mm") is not None and
                                     180 <= otro["posicion_observada_mm"][0] <= 380)]
                if elegible and len(candidatos) == 1 and not competidores:
                    ficha = candidatos[0]
                    anterior = ficha["iphone_id"]
                    ficha["iphone_id"] = tid
                    if tid not in ficha["iphone_ids"]:
                        ficha["iphone_ids"].append(tid)
                    self.iphone_a_original[tid] = ficha["id_original"]
                    if anterior is not None and anterior in self.evidencias_asociacion:
                        self.evidencias_asociacion.setdefault(
                            tid, dict(self.evidencias_asociacion[anterior]))
                    ficha["estado_asociacion"] = "provisional"
                    if ancla is not None:
                        ficha["ancla_x_mm"], ficha["ancla_cuentas"], ficha["ancla_ns"] = ancla
                    self.totales["asociaciones"] += 1
                    self._escribir("asociacion", {"id_original": ficha["id_original"],
                                                  "id_iphone": tid, "id_iphone_anterior": anterior,
                                                  "uuid_recorrido": self._uuid_recorrido(anterior if anterior is not None else tid),
                                                  "color_original": ficha["color"],
                                                  "color_hsv_auxiliar": color,
                                                  "evidencia": self.evidencias_asociacion.get(tid),
                                                  "criterio": ("reaparicion_apoyada_original" if anterior
                                                               else "color_tiempo_zona_unicos"),
                                                  "estado": "provisional"}, ns)
                    self._vincular_cruces_pendientes(tid, ficha["id_original"], ns)
                elif elegible and (len(candidatos) > 1 or competidores):
                    self.totales["ambiguas"] += 1
                    self._escribir("asociacion_ambigua", {"id_iphone": tid,
                                                         "candidatos_originales": [p["id_original"] for p in candidatos]}, ns)
            oid = self.iphone_a_original.get(tid)
            estimada = None
            ficha = self.piezas.get(oid) if oid is not None else None
            evidencia = self.evidencias_asociacion.get(tid)
            competidores_post = [otro for otro in estado.get("trayectorias", [])
                if otro["id"] != tid and
                str(otro.get("color_hsv_auxiliar", "")).upper() == color and
                otro.get("posicion_observada_mm") is not None and
                345 <= otro["posicion_observada_mm"][0] <= 380]
            if (ficha and evidencia and evidencia["id_original"] == oid and
                    evidencia["estado"] == "provisional" and
                    evidencia["oclusion_observada"] and
                    estado.get("calibracion") == "vigente" and
                    x is not None and 345 <= x <= 380 and not competidores_post and
                    0 <= ns - evidencia["host_deteccion_original_ns"] <= 10_000_000_000):
                evidencia["estado"] = "confirmada"
                evidencia["host_confirmacion_ns"] = ns
                ficha["estado_asociacion"] = "confirmada"
                self._escribir("asociacion", {"id_original": oid, "id_iphone": tid,
                    "uuid_recorrido": self._uuid_recorrido(tid),
                    "color_original": ficha["color"], "color_hsv_auxiliar": color,
                    "estado": "confirmada", "criterio": "aproximacion_original_occlusion_reaparicion_unicas",
                    "evidencia": dict(evidencia)}, ns)
            self._par_encoder_aruco(tid, oid, fisica, ns, muestra_telemetria)
            originales_color = [p for p in originales_en_momento if p["color"] == color]
            presencia_oculta = (t.get("estado_seguimiento") == "ocluido" and
                                oid is not None and muestra_original is not None and
                                len(originales_color) == 1 and
                                originales_color[0]["id_original"] == oid)
            if ficha and fisica is not None and cuentas is not None:
                ficha["ancla_x_mm"] = fisica[0]
                ficha["ancla_cuentas"] = cuentas
                ficha["ancla_ns"] = ns
            elif (ficha and t.get("estado_seguimiento") == "ocluido" and
                  self.mm_por_cuenta is not None and cuentas is not None and
                  ficha.get("ancla_cuentas") is not None and
                  cuentas >= ficha["ancla_cuentas"]):
                x_pred = round(ficha["ancla_x_mm"] +
                               (cuentas - ficha["ancla_cuentas"]) * self.mm_por_cuenta, 1)
                if 210 <= x_pred <= 345:
                    estimada = [x_pred, None]
                    self.totales["estimaciones_encoder"] += 1
            trayectorias.append({"id_iphone": tid, "id_original": oid, "color_hsv_auxiliar": color,
                                 "uuid_recorrido": self._uuid_recorrido(tid),
                                 "estado_asociacion": (evidencia or {}).get("estado", "provisional")
                                     if oid is not None else "desconocida",
                                 "color_original_asociado": ficha["color"]
                                     if ficha and ficha.get("estado_asociacion") == "confirmada" else None,
                                 "estado_seguimiento": t.get("estado_seguimiento"),
                                 "posicion_observada_mm": fisica, "posicion_estimada_encoder_mm": estimada,
                                 "posicion_estimada_seguidor_mm": t.get("posicion_estimada_mm"),
                                 "origen_posicion": ("camo_aruco" if fisica is not None else
                                                     "encoder_calibrado" if estimada else
                                                     "seguidor_camo" if t.get("posicion_estimada_mm")
                                                     is not None else "desconocida"),
                                 "velocidad_observada_mm_s": t.get("velocidad_mm_s") if fisica else None,
                                 "direccion": t.get("direccion", "desconocida"),
                                 "tamano_aproximado_mm": t.get("tamano_aproximado_mm"),
                                 "contorno_lateral_mm": t.get("contorno_lateral_mm") if fisica else None,
                                 "edad_observacion_ms": t.get("edad_observacion_ms"),
                                 "presencia_original_reciente_en_occlusion": bool(presencia_oculta),
                                 "centro_px_original": (originales_color[0]["centro_px"]
                                                         if presencia_oculta else None),
                                 "incierta": t.get("incierta", True)})
            self.track_latest[tid] = (t.get("estado_seguimiento"), ns)
        for e in estado.get("eventos", []):
            if e.get("tipo") != "cruce_barrera" or e.get("estado_posicion") != "observada" or not calibrado:
                continue
            tid, bid = e["trayectoria_id"], e["barrera"]
            oid = self.iphone_a_original.get(tid)
            direccion = e.get("direccion")
            key = (("iphone", tid), bid, direccion)
            if key in self.cruces or oid is not None and (oid, bid, direccion) in self.cruces:
                continue
            self.cruces.add(key)
            self.cruces_iphone.setdefault(tid, deque(maxlen=16)).append({
                "barrera": bid, "direccion": direccion,
                "posicion_cruce_mm": e.get("posicion_cruce_mm"),
                "host_cruce_ns": ns})
            self.totales["cruces"] += 1
            self._escribir("cruce_barrera", {"id_iphone": tid, "id_original": oid,
                                             "barrera": bid, "direccion": direccion,
                                             "posicion_cruce_mm": e.get("posicion_cruce_mm"),
                                             "estado_posicion": "observada"}, ns)
            if oid is not None:
                self._vincular_cruces_pendientes(tid, oid, ns)
        for fila in trayectorias:
            fila["cruces_observados"] = list(self.cruces_iphone.get(fila["id_iphone"], ()))
        self._escribir("observacion_camo", {"calibracion": estado.get("calibracion"),
                                            "motivo_calibracion": estado.get("motivo_calibracion"),
                                            "detecciones_hsv": estado.get("detecciones_hsv", []),
                                            "resolucion_camo_px": estado.get("resolucion_camo_px"),
                                            "seguimiento_bruto": estado,
                                            "trayectorias": trayectorias,
                                            "secuencia_camo": estado.get("secuencia_camo"),
                                            "intervalo_recepcion_procesamiento_ms": intervalo_camo_ms}, ns)
        self.ultimas_trayectorias = trayectorias
        self._publicar_estado_sombra(ns, "camo")
        return trayectorias

    def cerrar(self):
        if self.diario.closed:
            return
        for ficha in self.piezas.values():
            cruces = ficha["cruces"]
            ficha["transitos_s"] = {
                a + "_a_" + b: round((cruces[b] - cruces[a]) / 1e9, 3)
                for a, b in (("entrada", "pre_soporte"), ("pre_soporte", "post_soporte"),
                             ("post_soporte", "salida"), ("entrada", "salida"))
                if a in cruces and b in cruces and cruces[b] >= cruces[a]}
        self._escribir("fin", {"totales": self.totales})
        self.diario.close()
        (self.carpeta / "resumen.json").write_text(
            json.dumps({"estado_sesion": "cerrada", "totales": self.totales,
                        "piezas": list(self.piezas.values()),
                        "cruces_iphone": {str(k): list(v) for k, v in self.cruces_iphone.items()},
                        "mm_por_cuenta": self.mm_por_cuenta},
                       ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.cerrar()
