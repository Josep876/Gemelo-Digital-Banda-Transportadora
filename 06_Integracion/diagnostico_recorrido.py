"""Memoria de recorridos observados y salida lateral; no controla el prototipo."""
from __future__ import annotations


class RecorridosF01:
    def __init__(self, cfg):
        self.cfg = cfg
        self.pistas = {}
        self.ultima_secuencia_camo = None

    @staticmethod
    def _evento(subtipo, ns, tid, pista, evidencia, certeza="sospecha"):
        return {"codigo": "F01", "subtipo": subtipo,
                "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                "id_original": pista.get("id_original"), "certeza": certeza,
                "evidencia": evidencia,
                "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}

    def actualizar(self, sombra, motor, vision):
        """Solo cuenta muestras nuevas, observadas y con calibración vigente."""
        ns = int(sombra["host_publicacion_monotono_ns"])
        cfg = self.cfg
        c = cfg["f01_c"]
        b = cfg["f01_b"]
        activar_b = cfg.get("fase_activa") == "F01-ABC"
        activar_c_legacy = cfg.get("fase_activa") == "F01-ABC"
        banda = float(cfg["f01"]["semiancho_banda_mm"])
        eventos = []
        visibles = []
        secuencia = (sombra.get("camo") or {}).get("secuencia")
        nuevo_cuadro = (secuencia != self.ultima_secuencia_camo and secuencia is not None)
        if nuevo_cuadro:
            self.ultima_secuencia_camo = secuencia
        observadas_nuevas = set()
        presentes = {}
        for t in sombra.get("trayectorias") or []:
            tid = t.get("id_iphone")
            if tid is None:
                continue
            asociacion_ambigua = False
            if tid not in self.pistas and t.get("id_original") is not None:
                pos_nueva = t.get("posicion_observada_mm")
                if (isinstance(pos_nueva, (list, tuple)) and len(pos_nueva) == 2 and
                        float(cfg["f01"]["oclusion_x_mm"][1]) <= pos_nueva[0] <= 380):
                    candidatas = [(viejo, p) for viejo, p in self.pistas.items()
                        if p["id_original"] == t["id_original"] and p["admitida"] and
                        p["estado_recorrido"] in ("oclusion_temporal", "anomalia_de_transporte") and
                        p["ultima_xy"] is not None and
                        float(b["pre_soporte_x_mm"]) <= p["ultima_xy"][0] <=
                        float(cfg["f01"]["oclusion_x_mm"][1])]
                    if len(candidatas) == 1:
                        viejo, pista_anterior = candidatas[0]
                        self.pistas[tid] = self.pistas.pop(viejo)
                        self.pistas[tid]["ultimo_ns"] = None
                        self.pistas[tid]["ancla_salida"] = None
                        eventos.append(self._evento("identidad_recuperada_tras_occlusion", ns,
                            tid, pista_anterior, {"id_iphone_anterior": viejo,
                                "criterio": "id_original_unico_y_reaparicion_compatible"},
                            certeza="asociacion_provisional"))
                    elif len(candidatas) > 1:
                        asociacion_ambigua = True
            presentes[tid] = t
            pista = self.pistas.setdefault(tid, {"admitida": False, "ultimo_ns": None,
                "estado_recorrido": "esperando_entrada", "ultima_xy": None,
                "dentro_previo": False, "fuera_consecutivos": 0,
                "dentro_consecutivos": 0, "alerta_lateral": False,
                "id_original": None, "color": None, "ultima_observacion_ns": None,
                "ausente_desde_ns": None, "oclusion_desde_ns": None,
                "anomalia_transito": False, "salida_confirmada": False,
                "entrada_x": None, "avance_confirmado": False,
                "ancla_salida": None})
            pista["id_original"] = t.get("id_original") or pista["id_original"]
            pista["color"] = t.get("color_hsv_auxiliar") or pista["color"]
            pos = t.get("posicion_observada_mm")
            muestra_ns = t.get("host_ultima_observacion_camo_ns")
            # El alta visual no depende del motor ni de un cruce de entrada.
            # El seguidor ya exige confirmación persistente y asociación única.
            observado = (vision and t.get("vigencia") == "vigente" and
                         t.get("estado_posicion") == "observada" and
                         t.get("estado_seguimiento") in ("visible", "reidentificado") and
                         not t.get("incierta", False) and isinstance(pos, (list, tuple)) and
                         len(pos) == 2 and all(isinstance(v, (int, float)) for v in pos))
            if not observado:
                # Un cuadro sin detección no invalida por sí solo el último
                # punto observado. Se conserva brevemente para acreditar el
                # segmento cuando reaparece el mismo ID al otro lado de salida.
                # Pérdida de visión/calibración y oclusión sí rompen continuidad.
                ancla = pista["ancla_salida"]
                if (not vision or t.get("estado_seguimiento") in ("ocluido", "reidentificado")
                        or ancla is None or ns - ancla[2] > 1_000_000_000):
                    pista["ancla_salida"] = None
                pista["fuera_consecutivos"] = 0
                pista["dentro_consecutivos"] = 0
                if pista["admitida"] and t.get("estado_seguimiento") == "ocluido":
                    pista["estado_recorrido"] = "oclusion_temporal"
                continue
            if not isinstance(muestra_ns, int) or muestra_ns == pista["ultimo_ns"]:
                continue
            anterior = pista["estado_recorrido"]
            pista["ultimo_ns"] = muestra_ns
            x, y = float(pos[0]), float(pos[1])
            salida_x = float(b["salida_x_mm"])  # Barrera longitudinal existente: X=460 mm.
            ancla_salida = pista["ancla_salida"]
            if t.get("estado_seguimiento") == "reidentificado":
                ancla_salida = None
                pista["ancla_salida"] = None
            oculto_x = cfg["f01"]["oclusion_x_mm"]
            borde = t.get("contorno_lateral_mm") or {}
            toca_caucho = (abs(y) <= banda or
                all(isinstance(borde.get(k), (int, float)) for k in ("y_min", "y_max"))
                and borde["y_min"] <= banda and borde["y_max"] >= -banda and
                abs(y) <= banda + float(c["roi_lateral_extra_mm"]))
            if (not pista["admitida"] and not asociacion_ambigua and
                    0 <= x <= 500 and toca_caucho and
                    not float(oculto_x[0]) <= x <= float(oculto_x[1])):
                pista["admitida"] = True
                pista["entrada_x"] = x
                pista["dentro_previo"] = True
                pista["estado_recorrido"] = "supervision_activa"
                eventos.append(self._evento("inicio_recorrido", ns, tid, pista,
                    {"primera_posicion_observada_mm": [x, y],
                     "criterio": "trayectoria_visual_confirmada_en_caucho"},
                    certeza="observada"))
            if not pista["admitida"]:
                continue
            # Confirma el segmento entre muestras observadas del mismo ID. La
            # franja de histéresis evita cruces causados por jitter en la línea.
            cruce_geometrico = (ancla_salida is not None and
                t.get("estado_seguimiento") == "visible" and
                0 < muestra_ns - ancla_salida[2] <= 1_000_000_000 and
                ancla_salida[0] < salida_x <= x and
                x <= 500 and abs(ancla_salida[1]) <= banda and abs(y) <= banda)
            if x < salida_x and x >= float(oculto_x[1]):
                pista["ancla_salida"] = (x, y, muestra_ns)
            elif x >= salida_x or muestra_ns - (ancla_salida[2] if ancla_salida else muestra_ns) > 1_000_000_000:
                pista["ancla_salida"] = None
            observadas_nuevas.add(tid)
            pista["ultima_xy"] = [x, y]
            pista["ultima_observacion_ns"] = muestra_ns
            pista["ausente_desde_ns"] = None
            pista["oclusion_desde_ns"] = None
            visibles.append(tid)
            cruces = t.get("cruces_observados") or []
            if activar_b:
                if (x - pista["entrada_x"] > float(cfg["f01"]["tolerancia_posicion_mm"]) or
                    any(e.get("barrera") == "entrada" and e.get("direccion") == "+X"
                        for e in cruces)):
                    pista["avance_confirmado"] = True
                if pista["anomalia_transito"]:
                    pista["anomalia_transito"] = False
                    eventos.append(self._evento("recuperacion_transito", ns, tid, pista,
                        {"posicion_observada_mm": [x, y]}, certeza="observada"))
            cruce_seguidor = any(e.get("barrera") == "salida" and e.get("direccion") == "+X"
                                   for e in cruces)
            if not pista["salida_confirmada"] and (cruce_seguidor or cruce_geometrico):
                pista["salida_confirmada"] = True
                pista["estado_recorrido"] = "recorrido_completado"
                pista["ausente_desde_ns"] = None
                pista["oclusion_desde_ns"] = None
                segmento = ([round(ancla_salida[0], 1), round(ancla_salida[1], 1)],
                            [round(x, 1), round(y, 1)]) if cruce_geometrico else None
                eventos.append(self._evento("salida_confirmada", ns, tid, pista,
                    {"posicion_observada_mm": [x, y], "barrera": "salida",
                     "direccion": "+X",
                     "criterio": "cruce_seguidor" if cruce_seguidor else "segmento_observado",
                     "segmento_observado_mm": segmento},
                    certeza="observada"))
            elif pista["salida_confirmada"]:
                pista["estado_recorrido"] = "recorrido_completado"
            elif anterior == "oclusion_temporal" and x >= cfg["f01"]["oclusion_x_mm"][1]:
                pista["estado_recorrido"] = "reaparicion_despues_soporte"
                eventos.append(self._evento("reaparicion_tras_occlusion", ns, tid, pista,
                    {"posicion_observada_mm": [x, y]}, certeza="observada"))
            elif x >= float(b["pre_soporte_x_mm"]) and x < cfg["f01"]["oclusion_x_mm"][0]:
                pista["estado_recorrido"] = "transito_antes_soporte"
            elif x >= cfg["f01"]["oclusion_x_mm"][1]:
                pista["estado_recorrido"] = "transito_hacia_salida"
            elif x >= 50:
                pista["estado_recorrido"] = "transito_antes_soporte"
            if not activar_c_legacy:
                continue
            if abs(y) <= banda:
                pista["dentro_previo"] = True
            # El desviador y la salida longitudinal no son salidas laterales.
            if x >= float(c["excluir_desde_x_mm"]) or x < 0:
                pista["fuera_consecutivos"] = 0
                continue
            fuera = (motor and abs(y) > banda + float(c["margen_mm"]) and pista["dentro_previo"])
            if fuera:
                pista["fuera_consecutivos"] += 1
                pista["dentro_consecutivos"] = 0
                if not pista["alerta_lateral"] and pista["fuera_consecutivos"] >= int(c["confirmaciones"]):
                    pista["alerta_lateral"] = True
                    eventos.append(self._evento("salida_lateral", ns, tid, pista, {
                        "posicion_mm": [x, y], "limite_mm": banda,
                        "margen_mm": float(c["margen_mm"]),
                        "observaciones_consecutivas": pista["fuera_consecutivos"],
                        "calibracion": "vigente", "motor": "funcionando"}))
            elif abs(y) <= banda:
                pista["fuera_consecutivos"] = 0
                if pista["alerta_lateral"]:
                    pista["dentro_consecutivos"] += 1
                    if pista["dentro_consecutivos"] >= int(c["confirmaciones"]):
                        pista["alerta_lateral"] = False
                        pista["dentro_consecutivos"] = 0
                        eventos.append(self._evento("recuperacion_lateral", ns, tid, pista,
                            {"posicion_mm": [x, y], "observaciones_consecutivas": int(c["confirmaciones"])},
                            certeza="observada"))
            else:
                pista["fuera_consecutivos"] = 0
                pista["dentro_consecutivos"] = 0
        for tid, pista in self.pistas.items():
            if (tid not in presentes and pista["admitida"] and
                    not pista["salida_confirmada"] and pista["ultima_xy"] is not None and
                    float(b["pre_soporte_x_mm"]) <= pista["ultima_xy"][0] <=
                    float(cfg["f01"]["oclusion_x_mm"][1])):
                pista["estado_recorrido"] = "oclusion_temporal"
        if activar_b:
            for tid, pista in self.pistas.items():
                if (not pista["admitida"] or not pista["avance_confirmado"] or
                        pista["salida_confirmada"] or tid in observadas_nuevas):
                    continue
                if not motor or not vision:
                    pista["ausente_desde_ns"] = None
                    pista["oclusion_desde_ns"] = None
                    continue
                if not nuevo_cuadro or pista["ultima_observacion_ns"] is None:
                    continue
                ultima_x = pista["ultima_xy"][0]
                if ultima_x >= float(b["zona_salida_sin_alarma_x_mm"]):
                    continue
                t = presentes.get(tid) or {}
                cerca_oclusion = (float(b["pre_soporte_x_mm"]) <= ultima_x <=
                    float(cfg["f01"]["oclusion_x_mm"][1]))
                if t.get("estado_seguimiento") == "ocluido" or cerca_oclusion:
                    if pista["oclusion_desde_ns"] is None:
                        pista["oclusion_desde_ns"] = ns
                        pista["estado_recorrido"] = "oclusion_temporal"
                    if (not pista["anomalia_transito"] and
                            ns - pista["oclusion_desde_ns"] >=
                            float(b["ventana_reaparicion_s"]) * 1e9):
                        pista["anomalia_transito"] = True
                        pista["estado_recorrido"] = "anomalia_de_transporte"
                        eventos.append(self._evento("reaparicion_fuera_de_ventana", ns, tid, pista,
                            {"ultima_x_observada_mm": ultima_x,
                             "ventana_s": float(b["ventana_reaparicion_s"]),
                             "interpretacion": "sospecha; oclusion_no_es_atasco_confirmado"}))
                    continue
                if pista["ausente_desde_ns"] is None:
                    pista["ausente_desde_ns"] = ns
                    eventos.append(self._evento("inicio_vigilancia_desaparicion", ns, tid, pista,
                        {"ultima_x_observada_mm": ultima_x}, certeza="observada"))
                elif (not pista["anomalia_transito"] and
                      ns - pista["ausente_desde_ns"] >= float(b["desaparicion_s"]) * 1e9):
                    pista["anomalia_transito"] = True
                    pista["estado_recorrido"] = "anomalia_de_transporte"
                    eventos.append(self._evento("desaparicion_anormal", ns, tid, pista,
                        {"ultima_x_observada_mm": ultima_x,
                         "sin_observacion_s": round((ns-pista["ausente_desde_ns"])/1e9, 3),
                         "umbral_s": float(b["desaparicion_s"]),
                         "interpretacion": "anomalia_de_transito; atasco_no_confirmado"}))
        alarmas = [tid for tid, p in self.pistas.items() if p["alerta_lateral"]] if activar_c_legacy else []
        estado = {"estado": ("no_activada" if not activar_c_legacy else
                             "alarma" if alarmas and motor and vision else
                             "alarma_sin_fuente" if alarmas else
                             "informacion_insuficiente" if not motor or not vision else "normal"),
                  "ids_alerta": alarmas, "ids_visibles": visibles,
                  "margen_mm": float(c["margen_mm"]),
                  "confirmaciones": int(c["confirmaciones"])}
        alarmas_b = [tid for tid, p in self.pistas.items() if p["anomalia_transito"]] if activar_b else []
        estado_b = {"estado": ("no_activada" if not activar_b else
                               "alarma" if alarmas_b and motor and vision else
                               "alarma_sin_fuente" if alarmas_b else
                               "informacion_insuficiente" if not motor or not vision else "normal"),
                    "ids_alerta": alarmas_b,
                    "trayectorias": {str(tid): p["estado_recorrido"] for tid, p in self.pistas.items()
                                    if p["admitida"]},
                    "umbral_desaparicion_s": float(b["desaparicion_s"]),
                    "ventana_reaparicion_s": float(b["ventana_reaparicion_s"])}
        return eventos, estado, estado_b
