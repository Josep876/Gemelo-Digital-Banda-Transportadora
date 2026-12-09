"""Reglas conservadoras de diagnóstico sobre estado_sombra V2.

Solo emplea coordenadas observadas. Las marcas son de recepción en el PC y no
representan el instante físico de captura. Este módulo nunca controla hardware.
"""
from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
from diagnostico_recorrido import RecorridosF01
from diagnostico_desviacion import DesviacionLateral
from diagnostico_rpm import CaidaRPM


class DiagnosticoV1:
    def __init__(self, configuracion=None, habilitar_f01=None):
        ruta = Path(configuracion or Path(__file__).with_name("Configuracion_Diagnostico.json"))
        self.ruta_configuracion = ruta
        self.cfg = json.loads(ruta.read_text(encoding="utf-8"))
        self.habilitar_f01 = (self.cfg.get("fase_activa") != "F08" if habilitar_f01 is None
                             else bool(habilitar_f01))
        self.pistas = {}
        self.eventos = deque(maxlen=100)
        self.emitidos = set()
        self.original_vista = False
        self.original_falla = None
        self.original_ausente_desde_ns = None
        self.f08_subtipo_activo = None
        self.ultimo_estado = {}
        self.recorridos = RecorridosF01(self.cfg)
        self.desviacion = DesviacionLateral(self.cfg)
        self.simultaneas_activas = set()
        self.rpm = CaidaRPM(self.cfg["rpm"])

    def aplicar_tiempos(self, atascamiento_s, desviacion_s, ns):
        """Actualiza los dos umbrales operativos sin tocar RPM/F08 ni IDs."""
        valores = (float(atascamiento_s), float(desviacion_s))
        if any(not 0.5 <= v <= 30 or abs(v * 2 - round(v * 2)) > 1e-9 for v in valores):
            raise ValueError("Cada tiempo debe estar entre 0,5 y 30 s, en pasos de 0,5 s")
        anteriores = {"falla_01_s": self.cfg["f01"]["sin_progreso_s"],
                      "falla_02_s": self.cfg["f02"]["desviacion_s"]}
        nuevo = json.loads(json.dumps(self.cfg))
        nuevo["f01"]["sin_progreso_s"] = valores[0]
        nuevo["f02"]["desviacion_s"] = valores[1]
        temporal = self.ruta_configuracion.with_suffix(".json.tmp")
        try:
            temporal.write_text(json.dumps(nuevo, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8")
            os.replace(temporal, self.ruta_configuracion)
        finally:
            temporal.unlink(missing_ok=True)
        self.cfg["f01"]["sin_progreso_s"] = valores[0]
        self.cfg["f02"]["desviacion_s"] = valores[1]
        for pista in self.pistas.values():
            if pista.get("ancla_ns") is not None and not pista.get("alerta_inmovil"):
                pista["ancla_ns"] = ns
        self.desviacion.reiniciar_temporizadores(ns)
        return {"tipo": "cambio_tiempos_diagnostico", "host_monotono_ns": ns,
                "anteriores": anteriores,
                "nuevos": {"falla_01_s": valores[0], "falla_02_s": valores[1]}}

    def restablecer(self, ns, condiciones):
        """Solo reinicia diagnóstico; no altera seguidor, serial ni registros."""
        previo = {k: self.ultimo_estado.get(k, {}) for k in
                  ("f01_a", "f02", "rpm", "f08")}
        self.pistas.clear()
        self.desviacion.reiniciar()
        self.rpm = CaidaRPM(self.cfg["rpm"])
        self.f08_subtipo_activo = None
        self.original_ausente_desde_ns = None
        self.emitidos.clear()
        self.simultaneas_activas.clear()
        evento = {"codigo": "DIAGNOSTICO", "subtipo": "restablecimiento_diagnostico",
                  "host_deteccion_monotono_ns": ns, "certeza": "accion_operador",
                  "evidencia": {"alarmas_previas": previo,
                                "condiciones_observadas": condiciones},
                  "procedencia_temporal": "recepcion_PC; no_recuperacion_fisica"}
        self.eventos.append(evento)
        return evento

    def _evento(self, codigo, subtipo, ns, id_iphone=None, id_original=None, evidencia=None,
                certeza="sospecha"):
        clave = (codigo, subtipo, id_iphone, id_original)
        if clave in self.emitidos:
            return None
        self.emitidos.add(clave)
        evento = {"codigo": codigo, "subtipo": subtipo, "host_deteccion_monotono_ns": ns,
                  "id_iphone": id_iphone, "id_original": id_original,
                  "certeza": certeza, "evidencia": evidencia or {},
                  "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}
        self.eventos.append(evento)
        return evento

    def evaluar(self, sombra):
        """Devuelve nuevos eventos y estado; jamás crea posiciones ni cruces."""
        ns = int(sombra["host_publicacion_monotono_ns"])
        camo = sombra.get("camo") or {}
        original = sombra.get("original") or {}
        esp32 = sombra.get("esp32") or {}
        tele = esp32.get("telemetria") or {}
        motor = esp32.get("estado") == "vigente" and tele.get("motor") in ("BOOST", "PI")
        vision = camo.get("estado") == "vigente" and camo.get("calibracion") == "vigente"
        nuevos = []
        eventos_rpm, estado_rpm = self.rpm.actualizar(sombra)
        nuevos.extend(eventos_rpm)
        self.eventos.extend(eventos_rpm)
        if original.get("estado") == "vigente" and original.get("imagen_valida") is True:
            if self.f08_subtipo_activo is not None:
                self.eventos.append({"codigo": "F08", "subtipo": "imagen_original_restaurada",
                    "host_deteccion_monotono_ns": ns, "certeza": "observada",
                    "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida",
                    "evidencia": {"subtipo_previo": self.f08_subtipo_activo}})
                nuevos.append(self.eventos[-1])
            self.f08_subtipo_activo = None
            self.original_vista = True
            self.original_falla = None
            self.original_ausente_desde_ns = None
            self.emitidos.discard(("F08", "imagen_original_indisponible", None, None))
            self.emitidos.discard(("F08", "imagen_original_invalida", None, None))
        elif self.original_vista:
            subtipo = ("imagen_original_invalida" if original.get("imagen_valida") is False
                       else "imagen_original_indisponible")
            ultima = original.get("host_ultima_recepcion_ns")
            if self.original_ausente_desde_ns is None:
                self.original_ausente_desde_ns = ultima if isinstance(ultima, int) else ns
            edad_ns = ns - self.original_ausente_desde_ns
            desconectada = original.get("estado") == "desconectado"
            if desconectada or subtipo == "imagen_original_invalida" or edad_ns >= (
                    float(self.cfg["f08"]["sin_imagen_s"]) * 1e9):
                self.f08_subtipo_activo = subtipo
                evento = self._evento("F08", subtipo, ns, evidencia={
                    "estado_fuente": original.get("estado"),
                    "host_ultima_recepcion_ns": ultima,
                    "sin_imagen_s": round(max(0, edad_ns)/1e9, 3),
                    "validez_imagen": original.get("imagen_valida")}, certeza="observada")
                if evento:
                    nuevos.append(evento)
        if not self.habilitar_f01:
            self.ultimo_estado = {
                "motor_observado": tele.get("motor") if esp32.get("estado") == "vigente" else "desconocido",
                "supervision": "vigente" if vision else "indisponible",
                "original": original.get("estado"),
                "f08": {"estado": ("alarma" if self.f08_subtipo_activo else
                          "espera" if not self.original_vista else
                          "normal" if original.get("estado") == "vigente"
                          and original.get("imagen_valida") is True else "retardo"),
                        "subtipo": self.f08_subtipo_activo,
                        "umbral_s": self.cfg["f08"]["sin_imagen_s"]},
                "eventos_recientes": list(self.eventos)[-8:],
                "rpm": estado_rpm,
                "f01": "desactivada_hasta_autorizacion", "f04": "pendiente"}
            return nuevos, self.ultimo_estado
        presentes = set()
        limite_s = float(self.cfg["f01"]["sin_progreso_s"])
        tolerancia = float(self.cfg["f01"]["tolerancia_posicion_mm"])
        fase = self.cfg.get("fase_activa")
        legado_completo = fase == "F01-TODAS"
        solo_inmovil = not legado_completo
        if fase in ("F01-AC", "F01-ABC", "F01-F02"):
            eventos_c, estado_c, estado_b = self.recorridos.actualizar(sombra, motor, vision)
            self.eventos.extend(eventos_c)
            nuevos.extend(eventos_c)
            for evento in eventos_c:
                if evento["subtipo"] == "identidad_recuperada_tras_occlusion":
                    anterior = evento["evidencia"]["id_iphone_anterior"]
                    nuevo = evento["id_iphone"]
                    if anterior in self.pistas and nuevo not in self.pistas:
                        self.pistas[nuevo] = self.pistas.pop(anterior)
                    self.desviacion.transferir_id(anterior, nuevo)
        else:
            estado_c = {"estado": "no_activada", "ids_alerta": []}
            estado_b = {"estado": "no_activada", "ids_alerta": [], "trayectorias": {}}
        if fase == "F01-F02":
            eventos_02, estado_02 = self.desviacion.actualizar(
                sombra, self.recorridos.pistas, vision, motor)
            self.eventos.extend(eventos_02)
            nuevos.extend(eventos_02)
        else:
            estado_02 = {"estado": "no_activada", "ids_alerta": [],
                         "ids_advertencia": []}
        visibles_elegibles = []
        margen = float(self.cfg["f01"]["margen_lateral_mm"])
        banda_y = float(self.cfg["f01"]["semiancho_banda_mm"])
        for t in sombra.get("trayectorias") or []:
            tid = t.get("id_iphone")
            if tid is None:
                continue
            presentes.add(tid)
            pista = self.pistas.setdefault(tid, {"ultima_observacion_ns": None,
                "ultimo_x": None, "ancla_ns": None, "ancla_xy": None,
                "ultimo_estado": None, "id_original": None, "ultima_muestra_ns": None,
                "alerta_inmovil": False})
            pista["id_original"] = t.get("id_original") or pista["id_original"]
            pos = t.get("posicion_observada_mm")
            observada = (vision and t.get("estado_posicion") == "observada" and
                         t.get("vigencia") == "vigente" and isinstance(pos, (list, tuple)) and
                         len(pos) == 2 and all(isinstance(v, (int, float)) for v in pos))
            muestra_ns = t.get("host_ultima_observacion_camo_ns")
            if muestra_ns is None:
                muestra_ns = ns  # Compatibilidad con registros V2 anteriores.
            nueva_muestra = (isinstance(muestra_ns, int) and
                            muestra_ns != pista["ultima_muestra_ns"])
            x_previo = float(pos[0]) if observada else None
            identidad_admitida = (fase not in ("F01-AC", "F01-ABC", "F01-F02") or
                self.recorridos.pistas.get(tid, {}).get("admitida"))
            recorrido = self.recorridos.pistas.get(tid, {})
            elegible = (identidad_admitida and not recorrido.get("salida_confirmada") and
                        observada and motor and t.get("estado_seguimiento") in
                        ("visible", "reidentificado") and not t.get("incierta", False) and
                        not (float(self.cfg["f01"]["oclusion_x_mm"][0]) <= x_previo <=
                             float(self.cfg["f01"]["oclusion_x_mm"][1])) and
                        x_previo < float(self.cfg["f01"]["salida_x_mm"]))
            if not elegible:
                if pista["alerta_inmovil"]:
                    interrupcion = {"codigo": "F01", "subtipo": "alarma_inmovilidad_interrumpida",
                        "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                        "id_original": pista["id_original"], "certeza": "observada",
                        "evidencia": {"motivo": "motor_o_vision_o_posicion_no_elegible",
                                     "motor": tele.get("motor"), "calibracion": camo.get("calibracion")},
                        "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}
                    self.eventos.append(interrupcion); nuevos.append(interrupcion)
                pista["ancla_xy"], pista["ancla_ns"] = None, None
                pista["motor_previo"] = False
                pista["alerta_inmovil"] = False
            else:
                visibles_elegibles.append(tid)
            if observada and nueva_muestra:
                pista["ultima_muestra_ns"] = muestra_ns
                x, y = float(pos[0]), float(pos[1])
                self.emitidos.discard(("F01", "transito_sin_reaparicion", tid, pista["id_original"]))
                if not elegible:
                    pass
                elif pista["ancla_xy"] is None or not pista.get("motor_previo"):
                    pista["ancla_xy"], pista["ancla_ns"] = (x, y), muestra_ns
                    if not pista["alerta_inmovil"]:
                        self.emitidos.discard(("F01", "ficha_inmovil", tid, pista["id_original"]))
                    inicio = {"codigo": "F01", "subtipo": "inicio_vigilancia_inmovilidad",
                              "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                              "id_original": pista["id_original"], "certeza": "observada",
                              "evidencia": {"posicion_mm": [x, y]}}
                    self.eventos.append(inicio); nuevos.append(inicio)
                elif x - pista["ancla_xy"][0] > tolerancia:
                    if pista["alerta_inmovil"]:
                        fin = {"codigo": "F01", "subtipo": "recuperacion_movimiento",
                               "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                               "id_original": pista["id_original"], "certeza": "observada",
                               "evidencia": {"posicion_mm": [x, y]}}
                        self.eventos.append(fin); nuevos.append(fin)
                        pista["alerta_inmovil"] = False
                    pista["ancla_xy"], pista["ancla_ns"] = (x, y), muestra_ns
                    self.emitidos.discard(("F01", "ficha_inmovil", tid, pista["id_original"]))
                elif motor and muestra_ns - pista["ancla_ns"] >= limite_s * 1e9:
                    e = self._evento("F01", "ficha_inmovil", ns, tid, pista["id_original"],
                        {"ancla_mm": list(pista["ancla_xy"]), "posicion_mm": [x, y],
                         "duracion_s": round((muestra_ns-pista["ancla_ns"])/1e9, 3),
                         "tolerancia_mm": tolerancia, "motor": tele.get("motor")})
                    if e:
                        nuevos.append(e)
                        pista["alerta_inmovil"] = True
                pista["ultima_observacion_ns"] = muestra_ns
                pista["ultimo_x"] = x
                if (not solo_inmovil and abs(y) > banda_y + margen and
                        x < float(self.cfg["f01"]["desviador_desde_x_mm"])):
                    e = self._evento("F01", "salida_lateral_sospechada", ns, tid,
                        pista["id_original"], {"posicion_mm": [x, y],
                        "limite_lateral_mm": banda_y+margen})
                    if e: nuevos.append(e)
            pista["motor_previo"] = motor
            pista["ultimo_estado"] = t.get("estado_seguimiento")
        for tid, pista in self.pistas.items():
            if tid not in presentes or not motor or not vision:
                if pista["alerta_inmovil"]:
                    interrupcion = {"codigo": "F01", "subtipo": "alarma_inmovilidad_interrumpida",
                        "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                        "id_original": pista["id_original"], "certeza": "observada",
                        "evidencia": {"motivo": "trayectoria_ausente_o_fuente_invalida",
                                     "motor": tele.get("motor"), "calibracion": camo.get("calibracion")},
                        "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}
                    self.eventos.append(interrupcion); nuevos.append(interrupcion)
                pista["ancla_xy"], pista["ancla_ns"] = None, None
                pista["motor_previo"] = False
                pista["alerta_inmovil"] = False
        # La desaparición requiere imagen vigente, calibración y motor en marcha.
        # Una oclusión conocida, salida por el extremo o falta de vídeo no la prueban.
        if vision and motor and not solo_inmovil:
            for tid, pista in self.pistas.items():
                last = pista["ultima_observacion_ns"]
                if last is None or ns-last < limite_s*1e9:
                    continue
                x = pista["ultimo_x"]
                if x is None or x >= float(self.cfg["f01"]["salida_x_mm"]):
                    continue
                zona_oculta = (float(self.cfg["f01"]["oclusion_x_mm"][0])-
                    float(self.cfg["f01"]["margen_occlusion_mm"]) <= x <=
                    float(self.cfg["f01"]["oclusion_x_mm"][1]))
                e = self._evento("F01", "transito_sin_reaparicion", ns, tid,
                    pista["id_original"], {"ultima_x_observada_mm": x,
                    "sin_observacion_s": round((ns-last)/1e9, 3),
                    "ultima_posicion_cerca_de_occlusion": zona_oculta,
                    "interpretacion": "anomalia_de_transito; atasco_no_confirmado"})
                if e: nuevos.append(e)
        self.ultimo_estado = {"motor_observado": tele.get("motor") if esp32.get("estado")=="vigente" else "desconocido",
            "supervision": "vigente" if vision else "indisponible",
            "f01_a": {"estado": ("informacion_insuficiente" if not motor or not vision or
                      not visibles_elegibles else "alarma" if any(self.pistas[i]["alerta_inmovil"]
                      for i in visibles_elegibles) else "vigilancia"),
                      "ids_visibles": visibles_elegibles,
                      "ids_alerta": [i for i in visibles_elegibles if self.pistas[i]["alerta_inmovil"]],
                      "segundos_sin_movimiento": {str(i): round((self.pistas[i]["ultima_muestra_ns"]-
                          self.pistas[i]["ancla_ns"])/1e9,2)
                          for i in visibles_elegibles if self.pistas[i]["ancla_ns"] is not None},
                      "umbral_s": limite_s, "tolerancia_mm": tolerancia},
            "f01_c": estado_c,
            "f01_b": estado_b,
            "f02": estado_02,
            "rpm": estado_rpm,
            "original": original.get("estado"), "eventos_recientes": list(self.eventos)[-8:],
            "f08": {"estado": "alarma" if self.f08_subtipo_activo else "espera" if not self.original_vista else
                    "normal" if original.get("estado") == "vigente" and original.get("imagen_valida") is True else "retardo",
                    "subtipo": self.f08_subtipo_activo, "umbral_s": self.cfg["f08"]["sin_imagen_s"]},
            "f04": "pendiente_referencia_visual_y_ensayo_fisico"}
        simultaneas = (set(self.ultimo_estado["f01_a"]["ids_alerta"]) &
                      set(self.ultimo_estado["f02"]["ids_alerta"]))
        for tid in sorted(simultaneas - self.simultaneas_activas):
            evento = {"codigo": "DIAGNOSTICO", "subtipo": "activacion_simultanea_01_02",
                "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                "id_original": self.pistas.get(tid, {}).get("id_original"),
                "certeza": "observada_por_reglas",
                "evidencia": {"fallas": ["FALLA 01", "FALLA 02"]},
                "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}
            self.eventos.append(evento)
            nuevos.append(evento)
        self.simultaneas_activas = simultaneas
        self.ultimo_estado["eventos_recientes"] = list(self.eventos)[-8:]
        return nuevos, self.ultimo_estado
