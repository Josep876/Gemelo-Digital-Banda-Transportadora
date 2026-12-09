"""Delimita ensayos nominales sobre el JSONL existente; no controla hardware."""
from __future__ import annotations

import csv
import json
import math
import statistics
import uuid
from pathlib import Path
from time import monotonic_ns

COLORES = ("ROJO", "AMARILLO", "VERDE")
BARRERAS = ("entrada", "pre_soporte", "post_soporte", "salida")
ALARMAS = {"ficha_inmovil", "salida_lateral_sospechada", "transito_sin_reaparicion",
           "F08_imagen_original_indisponible", "salida_lateral_completa",
           "desviacion_lateral", "desaparicion_inesperada", "caida_rpm",
           "alarma_velocidad_interrumpida"}


def es_alarma_diagnostica(evento):
    """Clasifica por contrato de diagnóstico; certeza observacional no es severidad."""
    return evento.get("codigo") in {"F01", "F02", "F03", "F04", "F08"} and \
           evento.get("subtipo") in ALARMAS


def elegibilidad_ensayo(grupo, calidad, protocolo, diagnostico, clasificacion,
                       calibracion_vigente, entrada, salida, confirmacion_fisica=False,
                       nominal_fisico=False, identidad_unica=False, cobertura=False,
                       fuentes_vigentes=False):
    """Error diagnóstico/clasificador no filtra una evaluación protocolaria válida."""
    ok = (calidad == "completa" and protocolo == "cumple" and
          calibracion_vigente and entrada and salida)
    if grupo == "construccion":
        ok = (ok and diagnostico == "sin_alarma" and confirmacion_fisica and
              nominal_fisico and identidad_unica and cobertura and fuentes_vigentes)
    return "elegible" if ok else "no_elegible"
RAIZ = Path(__file__).resolve().parent / "Resultados_Experimentales" / "Modelo_Nominal"


class AdquisicionNominal:
    def __init__(self, fusion, carpeta=RAIZ):
        self.fusion = fusion
        self.carpeta = Path(carpeta)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.activo = None
        self.ultimo = None

    def progreso(self):
        resultado = {c: {"construccion": 0, "validacion": 0,
                         "registrados_construccion": 0, "registrados_validacion": 0}
                     for c in COLORES}
        for p in self.carpeta.glob("*/metadatos.json"):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                if m.get("tipo_dato") != "fisico":
                    continue
                color, grupo = m.get("color_previsto"), m.get("grupo")
                if color not in COLORES or grupo not in ("construccion", "validacion"):
                    continue
                resultado[color]["registrados_" + grupo] += 1
                if m.get("elegibilidad_experimental") == "elegible":
                    resultado[color][grupo] += 1
            except (OSError, ValueError, KeyError):
                continue
        return resultado

    def iniciar(self, color, grupo, identificador=None, color_fisico_operador=None,
               pieza_unica_confirmada=False, condicion_nominal_confirmada=False):
        if self.activo is not None:
            raise RuntimeError("Ya hay un ensayo activo")
        if grupo == "evaluacion":
            grupo = "validacion"
        if color not in COLORES or grupo not in ("construccion", "validacion"):
            raise ValueError("Seleccione color y grupo válidos")
        n = self.progreso()[color][grupo]
        limite = 3 if grupo == "construccion" else 10
        if n >= limite:
            raise ValueError("Cupo planificado completo; seleccione otro grupo o color")
        registrados = self.progreso()[color]["registrados_" + grupo]
        indice = registrados + 1 if grupo == "construccion" else registrados + 4
        codigo = ("R" if color == "ROJO" else "A" if color == "AMARILLO" else "V") + str(indice).zfill(2)
        identificador = identificador or codigo
        if not identificador.replace("-", "").replace("_", "").isalnum():
            raise ValueError("Identificador: use letras, números, guion o guion bajo")
        if any(p.name.startswith(identificador + "_") for p in self.carpeta.iterdir() if p.is_dir()):
            raise ValueError("Ese identificador de ensayo ya existe; use uno nuevo")
        ensayo_id = f"{identificador}_{uuid.uuid4().hex[:10]}"
        carpeta = self.carpeta / ensayo_id
        carpeta.mkdir(exist_ok=False)
        self.fusion.diario.flush()
        inicio_offset = self.fusion.diario.tell()
        ns = monotonic_ns()
        self.fusion._escribir("ensayo_nominal_inicio", {"ensayo_id": ensayo_id,
            "color_previsto": color, "grupo": grupo, "motor_ordenado": False}, ns)
        self.activo = {"ensayo_id": ensayo_id, "color_previsto": color, "grupo": grupo,
                       "color_fisico_operador": color_fisico_operador if color_fisico_operador in COLORES else None,
                       "pieza_unica_confirmada": bool(pieza_unica_confirmada),
                       "condicion_nominal_confirmada": bool(condicion_nominal_confirmada),
                       "carpeta": carpeta, "inicio_ns": ns, "inicio_offset": inicio_offset,
                       "jsonl_original": self.fusion.diario.name}
        return ensayo_id

    def delimitar_fin(self, motivo="operador"):
        if self.activo is None:
            raise RuntimeError("No hay ensayo activo")
        actual = self.activo
        fin_ns = monotonic_ns()
        self.fusion._escribir("ensayo_nominal_fin", {"ensayo_id": actual["ensayo_id"],
                              "motivo": motivo}, fin_ns)
        self.fusion.diario.flush()
        fin_offset = self.fusion.diario.tell()
        self.activo = None
        return actual, fin_ns, fin_offset

    def finalizar_intervalo(self, intervalo, pistas=None, colores_originales=None,
                           tipo_dato="fisico"):
        if tipo_dato not in ("fisico", "prueba_sintetica"):
            raise ValueError("Procedencia del ensayo no válida")
        actual, fin_ns, fin_offset = intervalo
        resultado = analizar_fragmento(actual["jsonl_original"], actual["inicio_offset"],
                                      fin_offset, actual["inicio_ns"], fin_ns,
                                      pistas or {})
        resumen = {k: v for k, v in actual.items() if k != "carpeta"}
        resumen.update(resultado["resumen"])
        if (resumen.get("id_original") in (colores_originales or {}) and
                resumen.get("estado_asociacion_original") == "confirmada"):
            resumen["color_original"] = colores_originales[resumen["id_original"]]
            if (actual.get("color_fisico_operador") and
                    resumen["color_original"] != actual["color_fisico_operador"]):
                resumen["motivos"].append("color_distinto_al_planificado")
        calidad = "completa" if resumen["resultado"] == "completa" and resumen.get("id_camo") is not None else \
                  "parcial" if resumen["observaciones_validas"] else "invalida"
        protocolo = "cumple" if resumen.get("consigna_rpm") == 70 and resumen.get("cruces", {}).get("entrada") else \
                    "no_cumple" if resumen.get("consigna_rpm") not in (None, 70) else "pendiente"
        diagnostico = "con_alarma" if resumen.get("alarmas", 0) else \
                      "sin_alarma" if resumen.get("eventos_diagnosticos", 0) else "informacion_insuficiente"
        clasificacion = ("pendiente" if resumen.get("color_original") is None or
                         not actual.get("color_fisico_operador") else
                         "correcta" if resumen["color_original"] == actual["color_fisico_operador"] else "incorrecta")
        # Evaluación independiente conserva errores del sistema si la adquisición
        # y el protocolo son utilizables. Construcción exige recorrido completo,
        # identidad y color inequívocos, calibración válida y ausencia de alarmas.
        elegibilidad = elegibilidad_ensayo(actual["grupo"], calidad, protocolo,
            diagnostico, clasificacion, resumen.get("calibraciones_vigentes", 0) > 0,
            resumen.get("cruces", {}).get("entrada") is not None,
            resumen.get("cruces", {}).get("salida") is not None,
            actual.get("pieza_unica_confirmada", False),
            actual.get("condicion_nominal_confirmada", False),
            resumen.get("identidad_unica", False),
            all(resumen.get("cobertura_visible", {}).values()),
            not resumen.get("fuentes_interrumpidas") and not resumen.get("fuentes_no_vigentes"))
        resumen.update({"calidad_adquisicion": calidad,
                        "cumplimiento_protocolo": protocolo,
                        "resultado_diagnostico": diagnostico,
                        "resultado_clasificacion": clasificacion,
                        "elegibilidad_experimental": elegibilidad})
        resumen["resultado"] = calidad
        resumen.update({"fin_ns": fin_ns, "fin_offset": fin_offset,
                       "duracion_s": round((fin_ns-actual["inicio_ns"])/1e9, 3),
                       "tipo_dato": tipo_dato, "tiempo": "recepcion/procesamiento_PC; captura_fisica_desconocida",
                       "mm_por_cuenta": None,
                       "referencia": {"longitud_mm": 500, "ancho_mm": 100,
                           "barreras_x_mm": [50, 195, 355, 460], "oclusion_x_mm": [210, 345],
                           "direccion": "+X", "rpm_planificada": 70}})
        carpeta = actual["carpeta"]
        _csv(carpeta / "trayectoria_observada.csv", resultado["trayectoria"])
        _csv(carpeta / "eventos.csv", resultado["eventos"])
        _csv(carpeta / "telemetria.csv", resultado["telemetria"])
        (carpeta / "metadatos.json").write_text(json.dumps(resumen, ensure_ascii=False,
                                            indent=2, allow_nan=False)+"\n", encoding="utf-8")
        self.ultimo = resumen
        self.exportar()
        return resumen

    def exportar(self):
        filas = []
        for p in self.carpeta.glob("*/metadatos.json"):
            try:
                m = json.loads(p.read_text(encoding="utf-8"))
                filas.append({k: m.get(k) for k in ("ensayo_id", "color_previsto", "grupo",
                    "resultado", "motivos", "uuid_recorrido", "id_camo", "id_original",
                    "color_original", "color_fisico_operador", "color_detectado_original",
                    "color_hsv_auxiliar", "estado_asociacion_original", "duracion_s", "observaciones_validas", "cruces",
                    "rpm_media", "intervalo_p95_ms", "duplicadas", "jsonl_original",
                    "calidad_adquisicion", "cumplimiento_protocolo", "resultado_diagnostico",
                    "resultado_clasificacion", "elegibilidad_experimental")})
            except (OSError, ValueError):
                continue
        filas.sort(key=lambda x: x["ensayo_id"] or "")
        _csv(self.carpeta / "resumen_ensayos.csv", filas)
        (self.carpeta / "resumen_ensayos.json").write_text(
            json.dumps(filas, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        return len(filas)


def _csv(path, filas):
    if not filas:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(filas[0]), extrasaction="ignore")
        w.writeheader(); w.writerows(filas)


def analizar_fragmento(ruta, inicio, fin, inicio_ns, fin_ns, pistas):
    """Lee solo el intervalo delimitado; ninguna posición estimada pasa a trayectoria."""
    trayectoria, eventos, telemetria, rpm, intervalos = [], [], [], [], []
    seen, ids, secuencias = set(), set(), set()
    duplicadas = 0; calib = 0; camo_total = 0; camo_ultimo = None
    cruces = {}; cruce_registros = []; alarmas = []; diag_count = 0
    estados_fuente = set(); transitos = []; asociaciones = {}; estados_asociacion = {}
    asociaciones_ambiguas = set(); colores_originales = {}
    fuentes_no_vigentes = set()
    with open(ruta, encoding="utf-8") as f:
        f.seek(inicio)
        while f.tell() < fin:
            linea = f.readline()
            if not linea: break
            try: d = json.loads(linea)
            except ValueError: continue
            tipo = d.get("tipo"); ns = d.get("host_monotono_ns")
            if tipo == "observacion_camo":
                camo_total += 1
                sec = d.get("secuencia_camo")
                if sec in secuencias: duplicadas += 1
                secuencias.add(sec)
                if camo_ultimo is not None and isinstance(ns, int):
                    intervalos.append((ns-camo_ultimo)/1e6)
                camo_ultimo = ns
                bruto = d.get("seguimiento_bruto") or {}
                calibracion = d.get("calibracion", bruto.get("calibracion"))
                if calibracion == "vigente": calib += 1
                tracks = d.get("trayectorias") or []
                for t in tracks:
                    pos = t.get("posicion_observada_mm"); tid = t.get("id_iphone")
                    observacion_ns = t.get("host_ultima_observacion_camo_ns", ns)
                    if (calibracion != "vigente" or t.get("origen_posicion") != "camo_aruco"
                        or t.get("estado_seguimiento") not in ("visible", "reidentificado") or t.get("incierta") or
                        not isinstance(pos, (list, tuple)) or len(pos) != 2): continue
                    key = (tid, observacion_ns)
                    if key in seen: duplicadas += 1; continue
                    seen.add(key); ids.add(tid)
                    oid = t.get("id_original")
                    if isinstance(tid, int) and isinstance(oid, int):
                        asociaciones.setdefault(tid, set()).add(oid)
                        estados_asociacion.setdefault((tid, oid), set()).add(
                            t.get("estado_asociacion") or "registrada")
                    fila = {"host_observacion_pc_ns": key[1], "host_registro_pc_ns": ns,
                        "t_desde_inicio_s": round((key[1]-inicio_ns)/1e9, 4) if isinstance(key[1], int) else None,
                        "t_desde_entrada_s": round((key[1]-cruces["entrada"])/1e9, 4)
                            if "entrada" in cruces and isinstance(key[1], int) else None,
                        "uuid_recorrido": pistas.get(tid, {}).get("scada_recorrido_id"),
                        "id_camo": tid, "id_original": oid, "color_hsv_auxiliar": t.get("color_hsv_auxiliar"),
                        "color_original": None, "x_mm": pos[0], "y_mm": pos[1],
                        "velocidad_x_observada_mm_s": (t.get("velocidad_observada_mm_s") or [None])[0],
                        "estado_seguimiento": t.get("estado_seguimiento"),
                        "calibracion": calibracion, "fuente": "Camo_observado"}
                    trayectoria.append(fila)
                for ev in bruto.get("eventos") or []:
                    if (ev.get("tipo") == "cruce_barrera" and ev.get("barrera") in BARRERAS
                        and ev.get("direccion") == "+X" and ev.get("estado_posicion") == "observada"):
                        cruce_registros.append({**ev, "host_publicacion_ns": ns})
            elif tipo == "esp32_telemetry":
                tele = d.get("datos") or {}
                telemetria.append({"host_recepcion_pc_ns": ns, "esp32_ms": tele.get("ms"),
                    "seq": tele.get("seq"), "ref_rpm": tele.get("ref_rpm"),
                    "rpm_f": tele.get("rpm_f"), "pwm": tele.get("pwm"),
                    "counts_forward": tele.get("counts_forward"), "motor": tele.get("motor")})
                if isinstance(tele.get("rpm_f"), (int,float)) and tele.get("motor") != "STOPPED":
                    rpm.append(float(tele["rpm_f"]))
            elif tipo == "cruce_barrera":
                cruce_registros.append({**d, "host_publicacion_ns": ns})
                eventos.append({"tipo": tipo, "host_evento_pc_ns": ns, "id_camo": d.get("id_iphone"),
                    "id_original": d.get("id_original"), "detalle": json.dumps(d, ensure_ascii=False)})
            elif tipo == "tiempo_transito":
                transitos.append(d)
                if isinstance(d.get("id_iphone"), int) and isinstance(d.get("id_original"), int):
                    asociaciones.setdefault(d["id_iphone"], set()).add(d["id_original"])
                    estados_asociacion.setdefault((d["id_iphone"], d["id_original"]), set()).add(
                        d.get("estado_asociacion") or "registrada")
            elif tipo == "diagnostico_evento":
                diag_count += 1
                if es_alarma_diagnostica(d):
                    alarmas.append(d)
                eventos.append({"tipo": tipo, "host_evento_pc_ns": ns, "id_camo": d.get("id_iphone"),
                    "id_original": d.get("id_original"), "detalle": json.dumps(d, ensure_ascii=False)})
            elif tipo in ("esp32_event", "esp32_comando", "deteccion_original",
                          "asociacion", "asociacion_ambigua", "cruce_barrera_vinculado"):
                if tipo == "deteccion_original":
                    ev = d.get("datos") or d
                    if isinstance(ev.get("id_original"), int):
                        oid = ev["id_original"]
                        if ev.get("color") in COLORES: colores_originales[oid] = ev["color"]
                elif tipo == "asociacion":
                    if isinstance(d.get("id_iphone"), int) and isinstance(d.get("id_original"), int):
                        asociaciones.setdefault(d["id_iphone"], set()).add(d["id_original"])
                        estados_asociacion.setdefault((d["id_iphone"], d["id_original"]), set()).add(
                            d.get("estado_asociacion") or "registrada")
                elif tipo == "asociacion_ambigua" and isinstance(d.get("id_iphone"), int):
                    asociaciones_ambiguas.add(d["id_iphone"])
                eventos.append({"tipo": tipo, "host_evento_pc_ns": ns,
                    "id_camo": d.get("id_iphone"), "id_original": d.get("id_original"),
                    "detalle": json.dumps(d, ensure_ascii=False)})
            elif tipo == "estado_fuente": estados_fuente.add(d.get("fuente"))
            elif tipo == "estado_sombra":
                for fuente in ("camo", "original", "esp32"):
                    if (d.get(fuente) or {}).get("estado") != "vigente":
                        fuentes_no_vigentes.add(fuente)
    # La pertenencia se determina por observaciones y memoria de recorridos; la
    # selección manual de color jamás confirma el color físico.
    # El recorrido se identifica por cruces observados, nunca por una asociación
    # provisional con la cámara original. Si compiten dos trayectorias, no elegir.
    completos = {i for i in ids if {"entrada", "salida"}.issubset({
        e.get("barrera") for e in cruce_registros
        if (e.get("id_iphone") == i or e.get("trayectoria_id") == i)
        and e.get("direccion") == "+X" and e.get("estado_posicion") == "observada"})}
    candidatos = completos if completos else ids
    candidato = next(iter(candidatos)) if len(candidatos) == 1 else None
    identidad_unica = len(ids) == 1
    pista = pistas.get(candidato) if candidato is not None else None
    uuid_ruta = pista.get("scada_recorrido_id") if pista else None
    for bid in BARRERAS:
        candidates = [e for e in cruce_registros if candidato is not None
            and e.get("barrera") == bid
            and e.get("direccion") == "+X" and e.get("estado_posicion") == "observada"
            and (e.get("id_iphone") == candidato or e.get("trayectoria_id") == candidato)
            and (not e.get("uuid_recorrido") or not uuid_ruta or
                 e.get("uuid_recorrido") == uuid_ruta)]
        if candidates:
            cruces[bid] = candidates[0].get("recepcion_monotono_ns") or candidates[0].get("host_publicacion_ns")
    asociados = {e.get("id_original") for e in transitos if e.get("id_iphone") == candidato
                 and isinstance(e.get("id_original"), int)}
    asociados.update(r.get("id_original") for r in trayectoria if r.get("id_camo") == candidato
                     and isinstance(r.get("id_original"), int))
    asociados.update(asociaciones.get(candidato, set()))
    if pista and isinstance(pista.get("id_original"), int):
        asociados.add(pista["id_original"])
        estados_asociacion.setdefault((candidato, pista["id_original"]), set()).add(
            pista.get("estado_asociacion") or "registrada")
    # Una coincidencia singleton entre las cámaras no es una asociación. Solo
    # conservar el ID original si una fuente explícita y no ambigua lo vincula.
    oid = next(iter(asociados)) if len(asociados) == 1 and candidato not in asociaciones_ambiguas else None
    estado_asociacion_original = "desconocida"
    if candidato in asociaciones_ambiguas or len(asociados) > 1:
        estado_asociacion_original = "ambigua"
    elif oid is not None:
        estados = {str(x).strip().lower() for x in estados_asociacion.get((candidato, oid), set())}
        estado_asociacion_original = ("confirmada" if "confirmada" in estados else
                                      "provisional" if any(x.startswith("provisional") for x in estados)
                                      else "registrada")
    for row in trayectoria:
        if candidato is None or row.get("id_camo") != candidato:
            row["id_original"] = None
            row["estado_asociacion_original"] = (
                "ambigua" if row.get("id_camo") in asociaciones_ambiguas else "desconocida")
        else:
            row["id_original"] = oid
            row["estado_asociacion_original"] = estado_asociacion_original
    for row in trayectoria:
        if isinstance(row.get("host_observacion_pc_ns"), int):
            row["t_desde_entrada_s"] = round(
                (row["host_observacion_pc_ns"]-cruces["entrada"])/1e9, 4) if "entrada" in cruces else None
    color_original = (((pista.get("color_original") if pista else None) or colores_originales.get(oid))
                      if estado_asociacion_original == "confirmada" else None)
    motivos = []
    if not identidad_unica: motivos.append("identidad_no_unica" if ids else "sin_ficha_observada")
    if oid is None: motivos.append("asociacion_original_desconocida")
    if color_original is None: motivos.append("color_original_desconocido")
    if "entrada" not in cruces: motivos.append("sin_cruce_entrada")
    if "salida" not in cruces: motivos.append("sin_cruce_salida")
    if camo_total and calib != camo_total: motivos.append("calibracion_intermitente")
    if duplicadas: motivos.append("muestras_duplicadas")
    if alarmas: motivos.append("alarmas_registradas")
    if not rpm: motivos.append("sin_marcha_registrada")
    ventana = [r for r in telemetria if r["motor"] not in (None, "STOPPED")
        and ("entrada" not in cruces or (r["host_recepcion_pc_ns"] or 0) >= cruces["entrada"])
        and ("salida" not in cruces or (r["host_recepcion_pc_ns"] or 0) <= cruces["salida"])]
    referencias = [r["ref_rpm"] for r in ventana if isinstance(r["ref_rpm"], (int, float))]
    consigna = statistics.median(referencias) if referencias else None
    if referencias and any(not math.isclose(r, consigna, abs_tol=0.01) for r in referencias):
        motivos.append("consigna_distinta_de_70_rpm")
    if estados_fuente: motivos.append("fuente_interrumpida")
    if fuentes_no_vigentes: motivos.append("fuente_desactualizada_o_desconectada")
    xs = [r["x_mm"] for r in trayectoria]
    cobertura = {"antes_soporte": any(x < 210 for x in xs),
                 "despues_soporte": any(x > 345 for x in xs)}
    if not all(cobertura.values()): motivos.append("cobertura_visible_incompleta")
    # Los cruces publicados no equivalen al instante físico exacto: t=0 usa
    # la marca de observación cuando existe en el evento bruto.
    t0 = cruces.get("entrada")
    ordenados = sorted(intervalos)
    def percentil(q):
        return ordenados[min(len(ordenados)-1, math.ceil(q*len(ordenados))-1)] if ordenados else None
    p95, p99 = percentil(.95), percentil(.99)
    resultado = ("completa" if {"entrada", "salida"}.issubset(cruces) and trayectoria and not duplicadas
                 else "parcial" if trayectoria else "invalida")
    valores_rpm = [r["rpm_f"] for r in ventana if isinstance(r["rpm_f"], (int,float))]
    estados_motor = sorted({r["motor"] for r in telemetria if r.get("motor")})
    return {"trayectoria": trayectoria, "eventos": eventos, "telemetria": telemetria,
      "resumen": {"resultado": resultado, "motivos": motivos, "uuid_recorrido": pista.get("scada_recorrido_id") if pista else None,
        "id_camo": candidato, "id_original": oid,
        "identidad_unica": identidad_unica,
        "estado_asociacion_original": estado_asociacion_original,
        "color_original": color_original,
        "color_detectado_original": (colores_originales.get(oid) if oid is not None else None),
        "color_hsv_auxiliar": (next(iter({r.get("color_hsv_auxiliar") for r in trayectoria
            if r.get("id_camo") == candidato and r.get("color_hsv_auxiliar") in COLORES}), None)
            if len({r.get("color_hsv_auxiliar") for r in trayectoria if r.get("id_camo") == candidato
                    and r.get("color_hsv_auxiliar") in COLORES}) == 1 else None),
        "observaciones_validas": len(trayectoria), "observaciones_camo": camo_total,
        "calibraciones_vigentes": calib, "cruces": cruces,
        "barreras_sin_cruce": [b for b in BARRERAS if b not in cruces],
        "t0_entrada_observada_pc_ns": t0, "tiempos_transito": transitos,
        "consigna_rpm": consigna,
        "rpm_media": round(statistics.mean(valores_rpm), 3) if valores_rpm else None,
        "rpm_mediana": round(statistics.median(valores_rpm), 3) if valores_rpm else None,
        "rpm_minima": min(valores_rpm) if valores_rpm else None,
        "rpm_maxima": max(valores_rpm) if valores_rpm else None,
        "rpm_desviacion_estandar": round(statistics.pstdev(valores_rpm), 3) if valores_rpm else None,
        "rpm_muestras": len(valores_rpm), "estados_motor": estados_motor,
        "muestras_telemetria_recorrido": len(ventana), "cobertura_visible": cobertura,
        "intervalo_p95_ms": round(p95, 2) if p95 is not None else None,
        "intervalo_p99_ms": round(p99, 2) if p99 is not None else None,
        "intervalo_max_ms": round(max(intervalos), 2) if intervalos else None,
        "duplicadas": duplicadas, "frecuencia_observacion_hz": round(camo_total/((fin_ns-inicio_ns)/1e9),2) if fin_ns>inicio_ns else None,
        "alarmas": len(alarmas), "eventos_diagnosticos": diag_count,
        "fuentes_interrumpidas": sorted(estados_fuente),
        "fuentes_no_vigentes": sorted(fuentes_no_vigentes)}}
