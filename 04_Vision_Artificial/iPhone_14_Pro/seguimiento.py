"""Seguimiento conservador en coordenadas físicas para la vista Camo."""

from collections import defaultdict
from dataclasses import dataclass, field
from math import hypot, isfinite

import cv2
import numpy as np

from calibracion_aruco import proyectar

MARGEN_OCLUSION_MM = 30.0
DISTANCIA_CONFIRMACION_MM = 15.0


@dataclass
class Trayectoria:
    id: int
    color_auxiliar: str
    estado: str
    ultima_observacion_ns: int
    posicion_mm: tuple | None
    velocidad_mm_s: tuple | None = None
    tamano_mm: tuple | None = None
    direccion: str = "desconocida"
    ultimo_lado: dict = field(default_factory=dict)
    cruce_pendiente: dict = field(default_factory=dict)
    cruce_conteo: dict = field(default_factory=dict)
    incierta: bool = False
    reidentificada: bool = False
    continuidad_valida: bool = True
    identidad_disputada: bool = False


class Seguidor:
    """Empareja detecciones sin afirmar posiciones durante oclusiones."""

    def __init__(self, barreras=None, oclusion=(210.0, 345.0), retencion_s=4.0,
                 radio_mm=65.0, extrapolacion_s=0.35, oclusion_max_s=10.0,
                 confirmar_id_frames=4):
        self.barreras = list(barreras or [
            {"id": "entrada", "x_mm": 50.0},
            {"id": "pre_soporte", "x_mm": 195.0},
            {"id": "post_soporte", "x_mm": 355.0},
            {"id": "salida", "x_mm": 460.0},
        ])
        self.oclusion = tuple(oclusion)
        self.retencion_ns = int(retencion_s * 1e9)
        self.radio_mm = float(radio_mm)
        self.extrapolacion_ns = int(extrapolacion_s * 1e9)
        self.oclusion_max_ns = int(oclusion_max_s * 1e9)
        self.confirmar_id_frames = int(confirmar_id_frames)
        self.nuevos_pendientes = []
        self.trayectorias = {}
        self.siguiente_id = 1
        self.eventos = []
        self.perdidas = []
        self.ultimo_cuadro_ns = None

    def _centro(self, item, ajuste):
        px = item.get("centro_px")
        if px is None:
            return None
        try:
            # El detector ya recorta al plano útil. La envolvente de los ArUco
            # aceptados puede dejar fuera la salida cuando uno de los marcadores
            # extremos es rechazado, aun con homografía vigente. No usar esa
            # envolvente como límite de seguimiento; medir con el mismo ajuste.
            puntos = (proyectar(ajuste.px_a_mm, [px]) if hasattr(ajuste, "px_a_mm")
                      else ajuste.medir([px]))
            centro = tuple(map(float, puntos[0]))
            return centro if all(map(isfinite, centro)) else None
        except ValueError:
            return None

    def _tamano(self, item, ajuste):
        puntos = item.get("contorno_px")
        if not puntos:
            return None
        try:
            mm = np.asarray(ajuste.medir(puntos), dtype=np.float32)
            rect = cv2.minAreaRect(mm)
            lados = sorted((float(rect[1][0]), float(rect[1][1])), reverse=True)
            return tuple(round(v, 1) for v in lados) if lados[1] > 0 else None
        except (ValueError, cv2.error):
            return None

    def actualizar(self, detecciones, instante_ns, ajuste, velocidad_encoder_mm_s=None):
        """Asocia cuadros vÃ¡lidos. El encoder opcional solo restringe la asociaciÃ³n."""
        self.eventos = []
        self.perdidas = []
        if self.ultimo_cuadro_ns is not None and instante_ns <= self.ultimo_cuadro_ns:
            return self.snapshot(self.ultimo_cuadro_ns)
        self.ultimo_cuadro_ns = instante_ns

        if ajuste is None:
            self.invalidar_continuidad()
        observadas = self._detecciones_visibles(detecciones, ajuste)
        candidatos = []
        ocultas = {}
        for tid, t in list(self.trayectorias.items()):
            gap = instante_ns - t.ultima_observacion_ns
            locales = []
            if t.estado != "oculta" and gap <= self.retencion_ns:
                locales = self._candidatos_visibles(t, observadas, gap)
            if locales:
                candidatos.extend((distancia, tid, i) for distancia, i in locales)
            elif self._puede_ocultarse(t) and gap <= self.oclusion_max_ns:
                t.estado = "oculta"
                t.incierta = True
                t.reidentificada = False
                ocultas[tid] = self._candidatos_ocultos(
                    t, observadas, gap, velocidad_encoder_mm_s)
            elif gap > self.retencion_ns or t.estado == "oculta":
                t.estado = "perdida"
                t.incierta = True
                t.reidentificada = False
                self.perdidas.append(t)
                del self.trayectorias[tid]

        # Una detecciÃ³n puede ser reclamada por una trayectoria visible o por
        # varias ocultas. La competencia suspende la recuperaciÃ³n y el alta.
        reclamos_ocultos = defaultdict(list)
        for tid, indices in ocultas.items():
            for i in indices:
                reclamos_ocultos[i].append(tid)
        reclamos_visibles = {i for _, _, i in candidatos}
        disputadas = reclamos_visibles.intersection(reclamos_ocultos)
        for i, ids in reclamos_ocultos.items():
            if i in disputadas or len(ids) > 1:
                for tid in ids:
                    self.trayectorias[tid].identidad_disputada = True
        usados_t, usados_o = set(), set()
        for tid, indices in ocultas.items():
            if len(indices) != 1:
                continue
            i = indices[0]
            if i in disputadas or len(reclamos_ocultos[i]) != 1:
                continue
            t = self.trayectorias[tid]
            if t.identidad_disputada and self._lado(t.posicion_mm[0]) != self._lado(observadas[i][1][0]):
                continue
            self._observar(t, *observadas[i], instante_ns)
            usados_t.add(tid)
            usados_o.add(i)

        for _, tid, i in sorted(candidatos):
            if i in disputadas or tid in usados_t or i in usados_o:
                continue
            self._observar(self.trayectorias[tid], *observadas[i], instante_ns)
            usados_t.add(tid)
            usados_o.add(i)

        for t in self.trayectorias.values():
            if t.id not in usados_t and t.estado != "oculta":
                self._marcar_ausencia(t, instante_ns, ajuste is not None)

        no_asignadas = [
            i for i, (item, pos, _) in enumerate(observadas)
            if i not in usados_o and i not in reclamos_ocultos
            and not any(item.get("color_hsv") == observadas[j][0].get("color_hsv")
                        and hypot(pos[0] - observadas[j][1][0],
                                  pos[1] - observadas[j][1][1]) <= DISTANCIA_CONFIRMACION_MM
                        for j in usados_o)
        ]
        self._confirmar_nuevas(observadas, no_asignadas, instante_ns)
        return self.snapshot(instante_ns)

    def invalidar_continuidad(self):
        """Invalida los cruces y velocidades que atravesarÃ­an una interrupciÃ³n."""
        self.nuevos_pendientes.clear()
        for t in self.trayectorias.values():
            t.velocidad_mm_s = None
            t.continuidad_valida = False
            self._resincronizar_barreras(t)

    def _lado(self, x):
        if x < self.oclusion[0]:
            return -1
        if x > self.oclusion[1]:
            return 1
        return 0

    def _detecciones_visibles(self, detecciones, ajuste):
        if ajuste is None:
            return []
        por_pixel = {}
        conflictos = set()
        for item in detecciones:
            centro = self._centro(item, ajuste)
            if centro is None or not self._lado(round(centro[0], 1)):
                continue
            px = tuple(item["centro_px"])
            previa = por_pixel.get(px)
            if previa is None:
                por_pixel[px] = item, centro
            elif item.get("color_hsv") != previa[0].get("color_hsv"):
                conflictos.add(px)
        return [(item, centro, self._tamano(item, ajuste))
                for px, (item, centro) in por_pixel.items() if px not in conflictos]

    def _candidatos_visibles(self, t, observadas, gap):
        if t.posicion_mm is None:
            return []
        x, y = t.posicion_mm
        vx, vy = t.velocidad_mm_s or (0.0, 0.0)
        dt = gap / 1e9
        pred_x, pred_y = x + vx * dt, y + vy * dt
        limite = min(250.0, self.radio_mm + 80.0 * dt)
        candidatos = []
        for i, (item, (px, py), _) in enumerate(observadas):
            color = item.get("color_hsv", "desconocido")
            if color != t.color_auxiliar and "desconocido" not in (color, t.color_auxiliar):
                continue
            distancia = hypot(px - pred_x, py - pred_y)
            # Permite continuar una trayectoria confirmada a través de X=460;
            # no cruza la oclusión central ni baja el filtro de asociación.
            cruce_salida_posible = (t.direccion == "+X" and
                x < 460.0 <= px and x >= 345.0 and px <= 500.0 and
                abs(py - pred_y) <= 25.0 and gap <= 1_000_000_000)
            mismo_lado = self._lado(px) == self._lado(x)
            if distancia <= limite and (mismo_lado or cruce_salida_posible):
                candidatos.append((distancia, i))
        return candidatos

    def _puede_ocultarse(self, t):
        x = t.posicion_mm[0]
        izquierda, derecha = self.oclusion
        return (
            t.direccion == "+X" and izquierda - MARGEN_OCLUSION_MM <= x < izquierda
            or t.direccion == "-X" and derecha < x <= derecha + MARGEN_OCLUSION_MM
        )

    def _candidatos_ocultos(self, t, observadas, gap, velocidad_encoder_mm_s):
        if t.color_auxiliar == "desconocido":
            return []
        x, y = t.posicion_mm
        lado_entrada = self._lado(x)
        borde_salida = self.oclusion[0 if lado_entrada == 1 else 1]
        candidatos = []
        for i, (item, (px, py), _) in enumerate(observadas):
            if item.get("color_hsv") != t.color_auxiliar:
                continue
            if self._lado(px) == lado_entrada:
                if hypot(px - x, py - y) <= DISTANCIA_CONFIRMACION_MM:
                    candidatos.append(i)
                continue
            if abs(px - borde_salida) > self.radio_mm or abs(py - y) > MARGEN_OCLUSION_MM:
                continue
            if velocidad_encoder_mm_s is not None:
                x_pred = x + velocidad_encoder_mm_s * (gap / 1e9)
                if abs(px - x_pred) > 60.0:
                    continue
            candidatos.append(i)
        return candidatos

    def _marcar_ausencia(self, t, instante_ns, ajuste_valido):
        gap = instante_ns - t.ultima_observacion_ns
        t.estado = "desconocida"
        t.reidentificada = False
        t.incierta = True
        if ajuste_valido and t.velocidad_mm_s and gap <= self.extrapolacion_ns:
            x = t.posicion_mm[0]
            estimada = round(x + t.velocidad_mm_s[0] * gap / 1e9, 1)
            if self._lado(estimada) == self._lado(x):
                t.estado = "estimada"

    def _confirmar_nuevas(self, observadas, no_asignadas, instante_ns):
        # Confirmar solo con cuadros consecutivos y una correspondencia uno-a-uno.
        opciones = {}
        reclamos = defaultdict(list)
        for pi, pending in enumerate(self.nuevos_pendientes):
            matches = [i for i in no_asignadas
                       if instante_ns - pending["ns"] <= 700_000_000
                       and observadas[i][0].get("color_hsv", "desconocido") == pending["color"]
                       and hypot(observadas[i][1][0] - pending["pos"][0],
                                 observadas[i][1][1] - pending["pos"][1]) <= DISTANCIA_CONFIRMACION_MM]
            opciones[pi] = matches
            for i in matches:
                reclamos[i].append(pi)

        pendientes = []
        for i in no_asignadas:
            item, pos, tam = observadas[i]
            color = item.get("color_hsv", "desconocido")
            previos = reclamos[i]
            if not previos:
                n = 1
            elif len(previos) == 1 and len(opciones[previos[0]]) == 1:
                n = self.nuevos_pendientes[previos[0]]["n"] + 1
            else:
                continue
            if n >= self.confirmar_id_frames:
                posicion = tuple(round(coord, 1) for coord in pos)
                t = Trayectoria(self.siguiente_id, color, "observada", instante_ns,
                                posicion, tamano_mm=tam)
                self._resincronizar_barreras(t)
                self.trayectorias[t.id] = t
                self.siguiente_id += 1
            else:
                pendientes.append({"color": color, "n": n, "pos": pos, "ns": instante_ns})
        self.nuevos_pendientes = pendientes

    def _resincronizar_barreras(self, t):
        """Descarta cruces aún no confirmados antes de la franja sin visibilidad."""
        if t.posicion_mm is None:
            return
        for b in self.barreras:
            bid = b["id"]
            t.ultimo_lado[bid] = t.posicion_mm[0]-b["x_mm"]
            t.cruce_pendiente.pop(bid, None)
            t.cruce_conteo[bid] = 0

    def _observar(self, t, item, pos, tam, instante_ns):
        anterior = t.posicion_mm
        dt = (instante_ns - t.ultima_observacion_ns) / 1e9
        salia_oclusion = t.estado == "oculta"
        continuidad = not salia_oclusion and t.continuidad_valida
        t.velocidad_mm_s = None
        if anterior is not None and dt > 0 and continuidad:
            vx, vy = (pos[0] - anterior[0]) / dt, (pos[1] - anterior[1]) / dt
            if dt <= self.extrapolacion_ns:
                t.velocidad_mm_s = (round(vx, 1), round(vy, 1))
                if abs(vx) > 2:
                    t.direccion = "+X" if vx > 0 else "-X"
            # Solo publicar cruces con observaciones a ambos lados visibles.
            segmento_cruza_occlusion = (anterior[0] < self.oclusion[0] and pos[0] > self.oclusion[1]
                                        or pos[0] < self.oclusion[0] and anterior[0] > self.oclusion[1])
            if not segmento_cruza_occlusion:
                for b in self.barreras:
                    x, bid = b["x_mm"], b["id"]
                    if self.oclusion[0] <= x <= self.oclusion[1]:
                        continue
                    side = pos[0] - x
                    old_side = t.ultimo_lado.get(bid, anterior[0] - x)
                    umbral_lado = 0 if bid == "salida" else 8
                    stable_side = 1 if side > umbral_lado else -1 if side < -umbral_lado else 0
                    old_sign = 1 if old_side > 0 else -1 if old_side < 0 else 0
                    if stable_side and old_sign and stable_side != old_sign:
                        if t.cruce_pendiente.get(bid) == stable_side:
                            t.cruce_conteo[bid] = t.cruce_conteo.get(bid, 0) + 1
                        else:
                            t.cruce_pendiente[bid] = stable_side
                            t.cruce_conteo[bid] = 1
                        if t.cruce_conteo[bid] >= 3:
                            ratio = (x-anterior[0])/(pos[0]-anterior[0]) if pos[0] != anterior[0] else 0.5
                            y_cruce = anterior[1] + ratio*(pos[1]-anterior[1])
                            if b.get("y_min_mm", -50) <= y_cruce <= b.get("y_max_mm", 50):
                                self.eventos.append({"tipo": "cruce_barrera", "barrera": bid,
                                    "trayectoria_id": t.id, "direccion": "+X" if stable_side > 0 else "-X",
                                    "posicion_cruce_mm": [x, round(y_cruce, 1)],
                                    "recepcion_monotono_ns": instante_ns, "estado_posicion": "observada"})
                            t.ultimo_lado[bid] = float(stable_side)
                            t.cruce_pendiente.pop(bid, None); t.cruce_conteo[bid] = 0
                    elif stable_side == old_sign:
                        t.cruce_pendiente.pop(bid, None); t.cruce_conteo[bid] = 0
        t.ultima_observacion_ns = instante_ns
        t.posicion_mm = (round(pos[0], 1), round(pos[1], 1))
        if not continuidad:
            self._resincronizar_barreras(t)
        t.reidentificada = salia_oclusion
        t.identidad_disputada = False
        t.continuidad_valida = True
        t.color_auxiliar = item.get("color_hsv", t.color_auxiliar)
        t.tamano_mm = tam
        t.estado = "observada"; t.incierta = False

    def snapshot(self, instante_ns):
        trayectorias = []
        for t in sorted((*self.trayectorias.values(), *self.perdidas), key=lambda t: t.id):
            estimada = None
            if t.estado == "estimada" and t.posicion_mm is not None and t.velocidad_mm_s is not None:
                dt = (instante_ns-t.ultima_observacion_ns)/1e9
                estimada = [round(t.posicion_mm[i]+t.velocidad_mm_s[i]*dt, 1) for i in range(2)]
            estado_seguimiento = {
                "observada": "reidentificado" if t.reidentificada else "visible",
                "oculta": "ocluido",
                "perdida": "perdido",
            }.get(t.estado, "incierto")
            trayectorias.append({"id": t.id,
                    "estado": "desconocida" if t.estado == "perdida" else t.estado,
                    "estado_seguimiento": estado_seguimiento,
                    "posicion_observada_mm": t.posicion_mm if t.estado == "observada" else None,
                    "posicion_estimada_mm": estimada,
                    "velocidad_mm_s": t.velocidad_mm_s if t.estado == "observada" else None,
                    "direccion": t.direccion, "tamano_aproximado_mm": t.tamano_mm,
                    "color_hsv_auxiliar": t.color_auxiliar, "incierta": t.incierta,
                    "ultima_observacion_monotono_ns": t.ultima_observacion_ns,
                    "edad_observacion_ms": max(0, (instante_ns-t.ultima_observacion_ns)//1_000_000)})
        return {"recepcion_monotono_ns": instante_ns, "eventos": list(self.eventos),
                "trayectorias": trayectorias}
