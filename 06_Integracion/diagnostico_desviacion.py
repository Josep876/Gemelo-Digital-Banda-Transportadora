"""FALLA 02: pérdida de confinamiento observada por el contorno de una ficha."""
from __future__ import annotations


class DesviacionLateral:
    def __init__(self, cfg):
        self.cfg = cfg
        self.pistas = {}
        self.ultima_secuencia = None

    @staticmethod
    def _evento(subtipo, ns, tid, pista, evidencia):
        return {"codigo": "F02", "subtipo": subtipo,
                "host_deteccion_monotono_ns": ns, "id_iphone": tid,
                "id_original": pista.get("id_original"), "certeza": "observada_por_contorno",
                "evidencia": evidencia,
                "procedencia_temporal": "recepcion_PC; captura_fisica_desconocida"}

    def transferir_id(self, anterior, nuevo):
        if anterior in self.pistas and nuevo not in self.pistas:
            self.pistas[nuevo] = self.pistas.pop(anterior)

    def reiniciar(self):
        self.pistas.clear()
        self.ultima_secuencia = None

    def reiniciar_temporizadores(self, ns):
        for pista in self.pistas.values():
            if pista["desde_ns"] is not None and not pista["alarma"]:
                pista["desde_ns"] = ns
                if pista["parcial_desde_ns"] is not None:
                    pista["parcial_desde_ns"] = ns

    def actualizar(self, sombra, admitidas, vision, motor=False):
        ns = int(sombra["host_publicacion_monotono_ns"])
        cfg = self.cfg["f02"]
        semiancho = float(self.cfg["f01"]["semiancho_banda_mm"])
        margen = float(cfg["margen_mm"])
        umbral_ns = int(float(cfg["desviacion_s"]) * 1e9)
        desaparicion_ns = int(float(cfg.get("desaparicion_s", 5.0)) * 1e9)
        confirmaciones = int(cfg.get("salida_confirmaciones", 3))
        seq = (sombra.get("camo") or {}).get("secuencia")
        nuevo_cuadro = seq is not None and seq != self.ultima_secuencia
        if nuevo_cuadro:
            self.ultima_secuencia = seq
        eventos = []
        presentes = set()
        salidas_validas = set()
        if not vision:
            for pista in self.pistas.values():
                pista["salidas_consecutivas"] = 0
                pista["ausente_desde_ns"] = None
                if pista["desde_ns"] is not None and pista["pausa_desde_ns"] is None:
                    pista["pausa_desde_ns"] = ns
        if vision and nuevo_cuadro:
            for pista in self.pistas.values():
                if pista["pausa_desde_ns"] is not None:
                    if pista["desde_ns"] is not None:
                        pausa_ns = max(0, ns-pista["pausa_desde_ns"])
                        pista["desde_ns"] += pausa_ns
                        if pista["parcial_desde_ns"] is not None:
                            pista["parcial_desde_ns"] += pausa_ns
                    pista["pausa_desde_ns"] = None
            for t in sombra.get("trayectorias") or []:
                tid = t.get("id_iphone")
                if tid is None or not admitidas.get(tid, {}).get("admitida"):
                    continue
                pista = self.pistas.setdefault(tid, {"desde_ns": None,
                    "parcial_desde_ns": None,
                    "ultimo_ns": None, "lado": None, "ultima_salida": False,
                    "salidas_consecutivas": 0, "salida_confirmada": False,
                    "motivo_alarma": None,
                    "motivos_activos": [],
                    "ausente_desde_ns": None, "alarma_desaparicion": False,
                    "advertencia": False, "alarma": False, "id_original": None,
                    "ultima_posicion": None, "pausa_desde_ns": None})
                pista["id_original"] = t.get("id_original") or pista["id_original"]
                posicion = t.get("posicion_observada_mm")
                contorno = t.get("contorno_lateral_mm")
                observada = (t.get("vigencia") == "vigente" and
                    t.get("estado_posicion") == "observada" and
                    t.get("estado_seguimiento") in ("visible", "reidentificado") and
                    not t.get("incierta") and isinstance(posicion, (list, tuple)) and
                    len(posicion) == 2 and all(isinstance(v, (int, float)) for v in posicion))
                if observada:
                    presentes.add(tid)
                    if pista["ausente_desde_ns"] is not None:
                        pista["ausente_desde_ns"] = None
                    if pista["alarma_desaparicion"]:
                        pista["alarma_desaparicion"] = False
                        pista["motivos_activos"] = [m for m in pista["motivos_activos"]
                                                    if m != "desaparicion_inesperada"]
                        pista["alarma"] = bool(pista["motivos_activos"])
                        pista["motivo_alarma"] = (pista["motivos_activos"][-1]
                                                  if pista["motivos_activos"] else None)
                        eventos.append(self._evento("reaparicion_tras_desaparicion", ns,
                            tid, pista, {"posicion_mm": list(posicion)}))
                    # F02 usa la última posición longitudinal observada para
                    # excluir la oclusión y respaldar una desaparición. Esta
                    # evidencia no debe depender del contorno lateral, que
                    # puede quedar fuera del ROI de F01-C cerca de la salida.
                    pista["ultima_posicion"] = list(posicion)
                    # Presencia longitudinal válida actualiza desaparición aun
                    # si falta el contorno requerido por el diagnóstico lateral.
                    if (not isinstance(contorno, dict) or not all(
                            isinstance(contorno.get(k), (int, float)) for k in
                            ("x_min", "x_max", "y_min", "y_max")) or
                            float(posicion[0]) >= float(
                                self.cfg["f01_c"]["excluir_desde_x_mm"])):
                        continue
                    y_min, y_max = float(contorno["y_min"]), float(contorno["y_max"])
                    lado = "positivo" if y_max > semiancho + margen else (
                        "negativo" if y_min < -semiancho - margen else None)
                    salida = (y_min > semiancho + margen if lado == "positivo" else
                              y_max < -semiancho - margen if lado == "negativo" else False)
                    muestra_ns = t.get("host_ultima_observacion_camo_ns")
                    if not isinstance(muestra_ns, int) or muestra_ns == pista["ultimo_ns"]:
                        continue
                    pista["ultimo_ns"] = muestra_ns
                    salidas_validas.add(tid)
                    if lado is None:
                        if pista["advertencia"] or pista["alarma"]:
                            eventos.append(self._evento("retorno_lateral_observado", ns, tid,
                                pista, {"posicion_mm": list(posicion),
                                        "contorno_lateral_mm": contorno}))
                        pista.update(desde_ns=None, parcial_desde_ns=None, lado=None,
                                     ultima_salida=False,
                                     salidas_consecutivas=0, salida_confirmada=False,
                                     motivo_alarma=None, motivos_activos=[],
                                     advertencia=False, alarma=False,
                                     ausente_desde_ns=None)
                        continue
                    if pista["desde_ns"] is None or pista["lado"] != lado:
                        pista.update(desde_ns=muestra_ns, parcial_desde_ns=None,
                                     lado=lado, advertencia=True,
                                     ultima_salida=False, salidas_consecutivas=0,
                                     salida_confirmada=False, motivo_alarma=None,
                                     motivos_activos=[],
                                     alarma=False)
                        eventos.append(self._evento("advertencia_desviacion", ns, tid,
                            pista, {"lado": lado, "contorno_lateral_mm": contorno,
                                    "posicion_mm": list(posicion), "margen_mm": margen}))
                    pista["salidas_consecutivas"] = (
                        pista["salidas_consecutivas"] + 1 if salida else 0)
                    pista["parcial_desde_ns"] = (None if salida else
                        pista["parcial_desde_ns"] if pista["parcial_desde_ns"] is not None
                        else muestra_ns)
                    if pista["salidas_consecutivas"] >= confirmaciones:
                        pista["salida_confirmada"] = True
                        pista["ultima_salida"] = True
                    if (pista["salida_confirmada"] and
                            "salida_lateral_completa" not in pista["motivos_activos"]):
                        pista["alarma"] = True
                        pista["motivo_alarma"] = "salida_lateral_completa"
                        pista["motivos_activos"].append("salida_lateral_completa")
                        eventos.append(self._evento("salida_lateral_completa", ns, tid,
                            pista, {"motivo": pista["motivo_alarma"], "lado": lado,
                                    "contorno_lateral_mm": contorno,
                                    "observaciones_consecutivas": pista["salidas_consecutivas"]}))
                    elif ("invasion_persistente" not in pista["motivos_activos"] and not salida and
                          muestra_ns - pista["parcial_desde_ns"] >= umbral_ns):
                        pista["alarma"] = True
                        pista["motivo_alarma"] = "invasion_persistente"
                        pista["motivos_activos"].append("invasion_persistente")
                        eventos.append(self._evento("desviacion_lateral", ns, tid,
                            pista, {"motivo": pista["motivo_alarma"], "lado": lado,
                                    "contorno_lateral_mm": contorno,
                                    "duracion_s": round((muestra_ns-pista["parcial_desde_ns"])/1e9, 3),
                                    "umbral_s": float(cfg["desviacion_s"])}))
            # Una observación inválida o ausente interrumpe la confirmación de
            # salida; la alarma ya confirmada permanece hasta un retorno observado.
            for tid, pista in self.pistas.items():
                if tid not in salidas_validas:
                    pista["salidas_consecutivas"] = 0
                if (tid not in presentes and pista["advertencia"] and
                        not pista["alarma"]):
                    eventos.append(self._evento("advertencia_suspendida_sin_observacion",
                        ns, tid, pista, {"ultima_posicion_observada_mm": pista["ultima_posicion"]}))
                    pista.update(desde_ns=None, parcial_desde_ns=None,
                                 advertencia=False, lado=None,
                                 ultima_salida=False, salida_confirmada=False)
                if tid in presentes or not motor or not vision or pista["salida_confirmada"]:
                    pista["ausente_desde_ns"] = None
                    continue
                recorrido = admitidas.get(tid) or {}
                ultimo = pista["ultima_posicion"]
                if (not recorrido.get("admitida") or recorrido.get("salida_confirmada") or
                        ultimo is None or float(self.cfg["f01_b"]["pre_soporte_x_mm"]) <=
                        ultimo[0] <= float(self.cfg["f01"]["oclusion_x_mm"][1])):
                    pista["ausente_desde_ns"] = None
                    continue
                # Una identidad nueva con el mismo ID original puede ser una
                # reidentificación pendiente; no duplicar una alarma ambigua.
                if pista["id_original"] is not None and any(
                        otro != tid and p.get("admitida") and
                        p.get("id_original") == pista["id_original"]
                        for otro, p in admitidas.items()):
                    pista["ausente_desde_ns"] = None
                    continue
                if pista["ausente_desde_ns"] is None:
                    pista["ausente_desde_ns"] = ns
                elif (not pista["alarma_desaparicion"] and
                      ns - pista["ausente_desde_ns"] >= desaparicion_ns):
                    pista["alarma_desaparicion"] = True
                    pista["alarma"] = True
                    pista["motivo_alarma"] = "desaparicion_inesperada"
                    pista["motivos_activos"].append("desaparicion_inesperada")
                    eventos.append(self._evento("desaparicion_inesperada", ns, tid,
                        pista, {"motivo": "desaparicion_inesperada",
                                "sin_observacion_s": round((ns-pista["ausente_desde_ns"])/1e9, 3),
                                "umbral_s": float(cfg.get("desaparicion_s", 5.0)),
                                "ultima_posicion_observada_mm": ultimo}))
        alertas = [i for i, p in self.pistas.items() if p["alarma"]]
        avisos = [i for i, p in self.pistas.items() if p["advertencia"] and not p["alarma"]]
        estado = ("informacion_insuficiente" if not vision else
                  "alarma" if alertas else "advertencia" if avisos else "normal")
        return eventos, {"estado": estado, "ids_alerta": alertas if vision else [],
                         "ids_advertencia": avisos if vision else [],
                         "ids_incidente_previo": alertas if not vision else [],
                         "segundos_desviacion": {str(i): round(max(0, ns-p["desde_ns"])/1e9, 2)
                             for i, p in self.pistas.items() if p["desde_ns"] is not None
                             and (p["advertencia"] or p["alarma"])},
                         "lados": {str(i): p["lado"] for i, p in self.pistas.items()
                                   if p["advertencia"] or p["alarma"]},
                         "motivos_alarma": {str(i): p["motivo_alarma"]
                             for i, p in self.pistas.items() if p["alarma"]},
                         "motivos_activos": {str(i): list(p["motivos_activos"])
                             for i, p in self.pistas.items() if p["alarma"]},
                         "salidas_pendientes": {str(i): p["salidas_consecutivas"]
                             for i, p in self.pistas.items() if p["salidas_consecutivas"] > 0
                             and not p["salida_confirmada"]},
                         "segundos_desaparicion": {str(i): round((ns-p["ausente_desde_ns"])/1e9, 2)
                             for i, p in self.pistas.items() if p["ausente_desde_ns"] is not None},
                         "umbral_s": float(cfg["desviacion_s"]), "margen_mm": margen}
