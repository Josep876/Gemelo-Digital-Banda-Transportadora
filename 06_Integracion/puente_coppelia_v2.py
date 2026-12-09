"""Puente unidireccional de estados sombra V2 hacia la copia de la escena CAD.

Proceso separado: no importa el gestor serial ni bloquea la interfaz de clasificación.
El modo --historico adapta observaciones Camo ya registradas, sin alegar captura viva.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import msvcrt
import os
from pathlib import Path
import sys
import time

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
DEPS = BASE / ".deps"
if DEPS.is_dir():
    sys.path.insert(0, str(DEPS))
from coppeliasim_zmqremoteapi_client import RemoteAPIClient  # noqa: E402
import zmq  # noqa: E402

SCENE = ROOT / "02_Gemelo_Digital" / "Sombra_Digital"
CONFIG = json.loads((SCENE / "correspondencia.json").read_text(encoding="utf-8"))
MANIFIESTO = json.loads((ROOT / "01_CAD" /
                        "BANDA TRANSPORTADORA VALIDACION MECANICA V2" /
                        "EXPORTACION_COPPELIASIM" / "Manifiesto.json").read_text(encoding="utf-8"))
REF_CAD = MANIFIESTO["ReferenciasFuncionales"]
COLORS = {"ROJO": [0.9, 0.05, 0.05], "AMARILLO": [0.95, 0.75, 0.02],
          "VERDE": [0.05, 0.7, 0.1]}
MAX_RETENCION_VISUAL_NS = 5_000_000_000  # solo interfaz; no umbral de falla
VISUAL_CONFIG = BASE / "visualizacion_sombra.json"
HEALTH_FILE = BASE / "Estado_Puente_Coppelia.json"


def log(mensaje):
    """Incluye UTC y reloj monotónico para correlación entre fuentes del host."""
    utc = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    print(f"{utc} host_monotono_ns={time.monotonic_ns()} {mensaje}", flush=True)


def punto_escena(pos):
    """Transformación preliminar rígida mm→m; sin calibración dimensional añadida."""
    if not isinstance(pos, (list, tuple)) or len(pos) != 2 or pos[0] is None or pos[1] is None:
        return None
    x0, y0, _ = CONFIG["origen_escena_m"]
    x = x0 + CONFIG["x_escena_por_x_fisica"] * pos[0]
    x_cad_mm = x * 1000
    segmentos = REF_CAD["RamalSuperiorSegmentosMm"]
    a, b = next(((a, b) for a, b in segmentos if a[0] <= x_cad_mm <= b[0]),
                min(segmentos, key=lambda ab: min(abs(x_cad_mm - ab[0][0]),
                                                   abs(x_cad_mm - ab[1][0]))))
    fraccion = max(0.0, min(1.0, (x_cad_mm - a[0]) / (b[0] - a[0])))
    y_cad_mm = a[1] + fraccion * (b[1] - a[1])
    z = (y_cad_mm - REF_CAD["PisoCadYMm"]) * 0.001 + CONFIG["altura_visual_m"]
    return [x,
            y0 + CONFIG["y_escena_por_y_fisica"] * pos[1],
            z]


def normalizar_historico(reg):
    """Conserva exclusivamente observaciones físicas almacenadas; no infiere ESP32."""
    if reg.get("tipo") != "observacion_camo":
        return None
    return {"version": 2, "secuencia": reg.get("secuencia_camo"),
            "procedencia_temporal": "reproduccion_historica_de_recepcion_PC; no_captura_viva",
            "host_publicacion_monotono_ns": reg["host_monotono_ns"],
            "camo": {"estado": "vigente", "calibracion": reg.get("calibracion")},
            "original": {"estado": "desconocido"},
            "esp32": {"estado": "desconectado", "telemetria": None, "desviador_ultimo": None},
            "trayectorias": reg.get("trayectorias", [])}


class Puente:
    def __init__(self):
        self.client = None
        self.sim = None
        self.root = None
        self.piezas = {}
        self.ultimo_ns = time.monotonic_ns()
        self.ultima_secuencia = None
        self.vencido = False
        self.ultima_aplicacion_ns = 0
        self.visual_cache = {}
        self.ultimo_y_observado = {}
        self.iphone_clave = {}
        self.ultimo_salud_ns = 0
        self.juntas = {}
        self.angulo_rodillos = 0.0
        self.ultimo_giro_ns = None

    @staticmethod
    def modo_visual():
        try:
            modo = json.loads(VISUAL_CONFIG.read_text(encoding="utf-8")).get("modo")
            return modo if modo in ("observada", "nominal", "comparativa") else "comparativa"
        except (OSError, ValueError):
            return "comparativa"

    def conectar(self):
        self.client = RemoteAPIClient()
        self.client.socket.setsockopt(zmq.RCVTIMEO, 1800)
        self.client.socket.setsockopt(zmq.SNDTIMEO, 1800)
        self.sim = self.client.require("sim")
        self.sim.getObject("/Banda_Clasificadora_V2")  # impedir dibujar sobre otra escena
        try:
            self.root = self.sim.getObject("/Sombra_Digital_V2")
        except Exception:
            self.root = self.sim.createDummy(0.005)
            self.sim.setObjectAlias(self.root, "Sombra_Digital_V2")
        # Solo este contenedor es propiedad del puente. Evita iconos duplicados al reiniciar.
        while (h := self.sim.getObjectChild(self.root, 0)) != -1:
            self.sim.removeObjects([h])
        for nombre in ("Junta_motriz", "Junta_conducido", "Junta_intermedio_1",
                       "Junta_intermedio_2", "Junta_intermedio_3", "Junta_desviador"):
            try:
                self.juntas[nombre] = self.sim.getObject("/Banda_Clasificadora_V2/" + nombre)
            except Exception:
                self.juntas[nombre] = None
        log("Conectado a escena CAD V2.1; mapeo físico-CAD provisional")

    def _nuevo(self, clave):
        h = self.sim.createDummy(0.018)  # icono, no dimensión de pieza
        self.sim.setObjectAlias(h, "Sombra_" + str(clave).replace(":", "_"))
        self.sim.setObjectParent(h, self.root, True)
        self.piezas[clave] = h
        self.visual_cache[h] = {}
        return h

    def _ocultar(self, h):
        if self.visual_cache.setdefault(h, {}).get("visible") is not False:
            self.sim.setObjectInt32Param(h, self.sim.objintparam_visibility_layer, 0)
            self.visual_cache[h]["visible"] = False

    def aplicar(self, estado):
        if estado.get("version") != 2:
            return False
        ahora = time.monotonic_ns()
        if ahora - self.ultima_aplicacion_ns < 125_000_000:
            return False
        secuencia = estado.get("secuencia_puente", estado.get("secuencia"))
        if secuencia is not None and secuencia == self.ultima_secuencia:
            return False
        self.ultima_secuencia = secuencia
        self.ultimo_ns = ahora
        self.ultima_aplicacion_ns = ahora
        self.vencido = False
        vistos = set()
        piezas_dato = []
        modo = self.modo_visual()
        residuales = estado.get("residuales_b2") or {}
        camo = estado.get("camo") or {}
        calibrada = camo.get("calibracion") in ("vigente", "retenida")
        colores_originales = {p.get("id_original"): p.get("color")
                             for p in ((estado.get("original") or {}).get("piezas") or [])}
        for indice, t in enumerate(estado.get("trayectorias") or []):
            tid = t.get("id_iphone")
            if tid is None:
                continue
            # El ID de seguimiento gobierna la pieza visual; una asociación no crea otra.
            uuid = t.get("uuid_recorrido")
            clave = "recorrido:" + str(uuid) if uuid else "iphone:" + str(tid)
            vistos.add(clave)
            h = self.piezas.get(clave)
            if h is None:
                anterior = self.iphone_clave.get(tid)
                if anterior in self.piezas and anterior not in vistos:
                    h = self.piezas.pop(anterior)
                    self.piezas[clave] = h
                else:
                    h = self._nuevo(clave)
            self.iphone_clave[tid] = clave
            vigencia = t.get("vigencia", camo.get("estado"))
            observada = (calibrada and camo.get("estado") == "vigente" and vigencia == "vigente" and
                         t.get("estado_posicion", "observada" if t.get("posicion_observada_mm") else "desconocida") == "observada")
            if observada:
                pos, clase = t.get("posicion_observada_mm"), "OBSERVADA"
            elif vigencia == "vigente" and camo.get("estado") == "vigente":
                pos = (t.get("posicion_estimada_encoder_mm") or
                       t.get("posicion_estimada_seguidor_mm"))
                clase = "ESTIMADA" if pos is not None else "DESCONOCIDA"
            elif vigencia == "desactualizado":
                ultima = t.get("host_ultima_observacion_camo_ns")
                reciente = (ultima is not None and
                            estado.get("host_publicacion_monotono_ns", 0) - ultima
                            <= MAX_RETENCION_VISUAL_NS)
                pos = t.get("ultima_posicion_observada_mm") if reciente else None
                clase = "DESACTUALIZADA" if reciente and pos is not None else "DESCONOCIDA"
            else:
                pos, clase = None, "DESCONOCIDA"
            y_origen = "observada" if observada else "no_disponible"
            if observada and pos is not None and pos[1] is not None:
                self.ultimo_y_observado[clave] = pos[1]
            elif (clase == "ESTIMADA" and pos is not None and pos[1] is None and
                  clave in self.ultimo_y_observado):
                pos = [pos[0], self.ultimo_y_observado[clave]]
                y_origen = "ultima_y_observada_retenida"
            xyz = punto_escena(pos)
            if clase == "ESTIMADA" and xyz is None:
                clase = "DESCONOCIDA"
            if xyz is None:
                # Zona de estado fuera de la banda: no representa una posición física.
                xyz = [-0.27 + 0.025 * indice, -0.19, 0.18]
            color_original = t.get("color_original_asociado") if t.get("estado_asociacion") == "confirmada" else None
            color_original = color_original or (colores_originales.get(t.get("id_original"))
                if t.get("estado_asociacion") == "confirmada" else None)
            color_nombre = str(color_original or t.get("color_hsv_auxiliar") or "").upper()
            piezas_dato.append({"uuid_recorrido": uuid,"id_iphone": tid, "id_original": t.get("id_original"),
                                "estado_asociacion":t.get("estado_asociacion"),
                                "estado_seguimiento":t.get("estado_seguimiento"),
                                "estado_recorrido":t.get("estado_recorrido"),
                                "color_hsv_auxiliar":t.get("color_hsv_auxiliar"),
                                "color_visual": color_nombre or None,
                                "fuente_color": "camara_original" if color_original else "camo_hsv_auxiliar",
                                "estado_posicion": clase, "posicion_fisica_mm": pos,
                                "posicion_escena_m": xyz if pos is not None else None,
                                "comparacion_b2":residuales.get(str(uuid)) if uuid else None,
                                "origen_posicion": t.get("origen_posicion"),
                                "origen_y": y_origen})
            cache = self.visual_cache[h]
            if cache.get("xyz") != xyz:
                self.sim.setObjectPosition(h, xyz)
                cache["xyz"] = xyz
            visible_observada = modo != "nominal"
            if cache.get("visible") != visible_observada:
                self.sim.setObjectInt32Param(h, self.sim.objintparam_visibility_layer,
                                             1 if visible_observada else 0)
                cache["visible"] = visible_observada
            color = COLORS.get(color_nombre, [0.65, 0.65, 0.65])
            if clase == "DESACTUALIZADA":
                color = [0.35, 0.35, 0.35]
            elif clase == "DESCONOCIDA":
                color = [0.18, 0.18, 0.18]
            elif not observada:
                color = [0.45 + 0.3 * c for c in color]  # pálido = estimado
            if cache.get("color") != color:
                self.sim.setObjectColor(h, 0, self.sim.colorcomponent_ambient_diffuse, color)
                cache["color"] = color
            etiqueta = clase + "_i" + str(tid)
            if t.get("id_original") is not None:
                etiqueta += "_o" + str(t["id_original"])
            if cache.get("alias") != etiqueta:
                self.sim.setObjectAlias(h, "Sombra_" + etiqueta)
                cache["alias"] = etiqueta
            b2 = residuales.get(str(uuid)) if uuid else None
            nominal = (b2 or {}).get("x_nominal_mm")
            nclave = "nominal:" + str(uuid) if uuid else None
            if nclave and isinstance(nominal, (int,float)) and 50 <= nominal <= 460:
                vistos.add(nclave)
                hn = self.piezas.get(nclave) or self._nuevo(nclave)
                xyz_nom = punto_escena([nominal, 0])
                if xyz_nom is not None:
                    self.sim.setObjectPosition(hn, xyz_nom)
                    self.sim.setObjectColor(hn, 0, self.sim.colorcomponent_ambient_diffuse,
                                            [0.45, 0.75, 0.95])
                    self.sim.setObjectAlias(hn, "Sombra_NOMINAL_" + str(uuid)[:12])
                    self.sim.setObjectInt32Param(hn, self.sim.objintparam_visibility_layer,
                                                 0 if modo == "observada" else 1)
        for clave, h in self.piezas.items():
            if clave not in vistos:
                self._ocultar(h)
        esp = estado.get("esp32") or {}
        tele = esp.get("telemetria") if esp.get("estado") == "vigente" else None
        rpm_real = (tele or {}).get("rpm_f")
        marcha=(tele or {}).get("motor") in ("BOOST","PI","RUNNING")
        if isinstance(rpm_real,(int,float)) and marcha:
            if self.ultimo_giro_ns is not None:
                dt=min(0.5,max(0,(ahora-self.ultimo_giro_ns)/1e9))
                self.angulo_rodillos=(self.angulo_rodillos+rpm_real*2*math.pi/60*dt)%(2*math.pi)
                for nombre in ("Junta_motriz", "Junta_conducido", "Junta_intermedio_1",
                               "Junta_intermedio_2", "Junta_intermedio_3"):
                    if self.juntas.get(nombre) is not None:
                        self.sim.setJointPosition(self.juntas[nombre],self.angulo_rodillos)
            self.ultimo_giro_ns=ahora
        else:
            self.ultimo_giro_ns=None
        desv=esp.get("desviador_ultimo") or {}
        razon=(desv.get("datos") or {}).get("reason")
        angulo={"AMARILLO":20,"VERDE":0,"ROJO":-20,"IDLE":0}.get(razon)
        if angulo is not None and self.juntas.get("Junta_desviador") is not None:
            self.sim.setJointPosition(self.juntas["Junta_desviador"],math.radians(angulo))
        # El ángulo virtual representa la consigna recibida, no el movimiento físico.
        resumen = {"version": 2, "secuencia": secuencia,
                   "modo_visual":modo,"residuales_b2":residuales,
                   "diagnostico_b1":estado.get("diagnostico"),
                   "b1_general":estado.get("b1_general"),
                   "vigencia_fuentes":{"camo":camo.get("estado"),
                       "original":(estado.get("original") or {}).get("estado"),
                       "esp32":esp.get("estado")},
                   "procedencia_temporal": estado.get("procedencia_temporal"),
                   "origen_mapeo": CONFIG["estado"], "camo": camo,
                   "original_estado": (estado.get("original") or {}).get("estado"),
                   "esp32_estado": esp.get("estado"),
                   "telemetria": esp.get("telemetria") if esp.get("estado") == "vigente" else None,
                   "rodillos_angulo_visual_rad":self.angulo_rodillos if marcha else None,
                   "superficie_estado_visual":("marcha_segun_rpm" if marcha else
                       "detenida" if tele and tele.get("motor")=="STOPPED" else "desconocida"),
                   "desviador_angulo_comandado_deg":angulo,
                   "desviador_comando_no_posicion_fisica": esp.get("desviador_ultimo"),
                   "diagnostico": estado.get("diagnostico"),
                   "piezas_visuales": sum(
                       1 for clave in vistos if
                       (modo != "observada" or not clave.startswith("nominal:")) and
                       (modo != "nominal" or clave.startswith("nominal:"))),
                   "piezas": piezas_dato}
        self.sim.writeCustomStringData(self.root, "ESTADO_SOMBRA_V2",
                                       json.dumps(resumen, ensure_ascii=False))
        if ahora-self.ultimo_salud_ns >= 500_000_000:
            temporal=HEALTH_FILE.with_suffix(".tmp")
            temporal.write_text(json.dumps({"estado":"conectado","host_monotono_ns":ahora,
                "secuencia":secuencia,"piezas":len(vistos),"modo":modo},ensure_ascii=False),
                encoding="utf-8")
            os.replace(temporal,HEALTH_FILE)
            self.ultimo_salud_ns=ahora
        return True

    def vencer(self):
        if self.vencido or time.monotonic_ns() - self.ultimo_ns < 800_000_000:
            return
        for h in self.piezas.values():
            self._ocultar(h)
        self.sim.writeCustomStringData(self.root, "ESTADO_SOMBRA_V2",
                                       json.dumps({"version": 2, "estado": "desactualizado",
                                                   "motivo": "sin publicaciones nuevas >800 ms"}))
        self.vencido = True


class EstadoExtendido:
    """Une estado_sombra V2 y evidencias B2 sin intervenir la adquisición."""
    def __init__(self):
        self.base = None
        self.residuales = {}
        self.b1_general = None
        self.secuencia = 0

    def agregar(self, reg):
        tipo = reg.get("tipo")
        if tipo == "estado_sombra" and reg.get("version") == 2:
            self.base = reg
        elif tipo == "residual_nominal" and reg.get("uuid_recorrido"):
            self.residuales[str(reg["uuid_recorrido"])] = reg
        elif tipo == "b1_general":
            self.b1_general = reg
        else:
            return None
        if self.base is None:
            return None
        if tipo != "estado_sombra":
            instante_evento = reg.get("host_recepcion_pc_ns") or reg.get("host_monotono_ns")
            instante_base = self.base.get("host_publicacion_monotono_ns")
            if (isinstance(instante_evento, int) and isinstance(instante_base, int)
                    and instante_evento - instante_base > 800_000_000):
                return None  # un evento tardío no rejuvenece una observación física vieja
        self.secuencia += 1
        estado = dict(self.base)
        estado["secuencia_puente"] = self.secuencia
        ns=estado.get("host_publicacion_monotono_ns") or 0
        estado["residuales_b2"] = {u:d for u,d in self.residuales.items()
            if abs(ns-(d.get("host_recepcion_pc_ns") or d.get("host_monotono_ns") or 0)) <= 800_000_000}
        estado["b1_general"] = self.b1_general
        return estado


def registros_vivos(path):
    combinador = EstadoExtendido()
    with path.open(encoding="utf-8") as f:
        f.seek(0, 2)  # sesión viva: solo estados nuevos; histórico tiene modo separado
        while True:
            linea = f.readline()
            if not linea:
                yield None
                time.sleep(0.1)
                continue
            try:
                reg = json.loads(linea)
            except json.JSONDecodeError:
                continue
            estado = combinador.agregar(reg)
            if estado is not None:
                yield estado


def main():
    p = argparse.ArgumentParser(description=__doc__)
    grupo = p.add_mutually_exclusive_group(required=True)
    grupo.add_argument("--sesion", type=Path, help="integracion.jsonl V2 de la interfaz abierta")
    grupo.add_argument("--historico", type=Path, help="registro físico previo, reproducción etiquetada")
    p.add_argument("--limite", type=int, default=60, help="máximo de estados en reproducción histórica")
    args = p.parse_args()
    # Un solo puente puede ser propietario del contenedor Sombra_Digital_V2.
    # La limpieza al conectar invalidaría los handles de otro proceso activo.
    candado = (BASE / ".puente_coppelia_v2.lock").open("a+b")
    try:
        candado.seek(0)
        msvcrt.locking(candado.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        log("Otro puente CoppeliaSim sigue activo; cierrelo antes de iniciar otro.")
        candado.close()
        return 2
    puente = Puente()
    while True:
        try:
            puente.conectar()
            break
        except Exception as exc:
            log(f"Esperando escena CoppeliaSim V2.1: {exc}")
            time.sleep(1)
    if args.historico:
        previo = None
        emitidos = 0
        with args.historico.open(encoding="utf-8") as f:
            for linea in f:
                reg = normalizar_historico(json.loads(linea))
                if reg is None:
                    continue
                if previo is not None:
                    time.sleep(min(0.2, max(0, (reg["host_publicacion_monotono_ns"] - previo) / 1e9)))
                puente.aplicar(reg)
                emitidos += 1
                previo = reg["host_publicacion_monotono_ns"]
                if emitidos >= args.limite:
                    break
        time.sleep(0.85)
        puente.vencer()
        log(f"Reproducción histórica terminada: {emitidos} estados; piezas históricas retiradas")
        return
    for reg in registros_vivos(args.sesion):
        try:
            if reg is None:
                puente.vencer()
            else:
                puente.aplicar(reg)
        except Exception as exc:
            log(f"CoppeliaSim interrumpido: {exc}; reintento")
            puente = Puente()
            while True:
                try:
                    puente.conectar()
                    break
                except Exception as nuevo:
                    log(f"Sin escena disponible: {nuevo}")
                    time.sleep(1)


if __name__ == "__main__":
    raise SystemExit(main())
