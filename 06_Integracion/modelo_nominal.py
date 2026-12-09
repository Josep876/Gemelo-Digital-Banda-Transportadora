"""Ajuste nominal offline; nunca adquiere cámaras, serial ni controla el motor."""
from __future__ import annotations

import csv
import hashlib
import json
import math
import statistics as st
from pathlib import Path

BASE = Path(__file__).parent / "Resultados_Experimentales" / "Modelo_Nominal"
SALIDA = BASE / "Modelo_Ajustado"
IDS = ("R11", "R12", "R15", "A01", "A02", "A03", "V01", "V02", "V03")
BARRERAS = {"entrada": 50., "pre_soporte": 195., "post_soporte": 355., "salida": 460.}


def _filas(ruta):
    with ruta.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _numero(valor):
    try:
        n = float(valor)
        return n if math.isfinite(n) else None
    except (ValueError, TypeError):
        return None


def cruce_geometrico(puntos, x_barrera, max_gap_s=0.4):
    """Interpola solo entre dos observaciones válidas del mismo recorrido."""
    cruces = []
    for (t0, x0), (t1, x1) in zip(puntos, puntos[1:]):
        if x0 <= x_barrera <= x1 and x1 > x0 and 0 < t1-t0 <= max_gap_s:
            cruces.append(t0 + (x_barrera-x0)*(t1-t0)/(x1-x0))
    return cruces[0] if len(cruces) == 1 else None


def cargar_ensayos(base=BASE):
    ensayos = []
    for clave in IDS:
        dirs = list(Path(base).glob(clave + "_*/metadatos.json"))
        if len(dirs) != 1:
            raise ValueError(f"{clave}: se esperaba un único ensayo")
        meta = json.loads(dirs[0].read_text(encoding="utf-8"))
        if meta.get("grupo") != "construccion" or meta.get("elegibilidad_experimental") != "elegible":
            raise ValueError(f"{clave}: no es ensayo elegible de construcción")
        rows = _filas(dirs[0].parent / "trayectoria_observada.csv")
        puntos = sorted({(int(r["host_observacion_pc_ns"])/1e9, _numero(r["x_mm"]))
            for r in rows if r.get("fuente") == "Camo_observado" and
            r.get("calibracion") == "vigente" and r.get("estado_seguimiento") in ("visible", "reidentificado")
            and _numero(r.get("x_mm")) is not None and r.get("id_camo") == str(meta.get("id_camo"))})
        cruces = {k: cruce_geometrico(puntos, x) for k, x in BARRERAS.items()}
        entrada = cruces["entrada"]
        if entrada is None:
            # El evento publicado es referencia temporal secundaria, no cruce geométrico.
            entrada = _numero((meta.get("cruces") or {}).get("entrada"))
            entrada = entrada / 1e9 if entrada is not None else None
        if entrada is None:
            raise ValueError(f"{clave}: entrada sin referencia temporal")
        ensayos.append({"id": clave, "meta": meta, "puntos": puntos,
                         "sha256_metadatos": hashlib.sha256(dirs[0].read_bytes()).hexdigest(),
                         "sha256_trayectoria": hashlib.sha256((dirs[0].parent / "trayectoria_observada.csv").read_bytes()).hexdigest(),
                         "entrada_s": entrada, "cruces_geometricos_s": cruces,
                         "fuente_t0": "geometrico" if cruces["entrada"] is not None else "evento_publicado"})
    return ensayos


def _metricas(residuos, observados):
    if not residuos:
        return {"mae_mm": None, "rmse_mm": None, "r2": None}
    mse = st.mean(e*e for e in residuos)
    var = sum((x-st.mean(observados))**2 for x in observados)
    return {"mae_mm": st.mean(abs(e) for e in residuos), "rmse_mm": math.sqrt(mse),
            "r2": 1-sum(e*e for e in residuos)/var if var > 0 else None}


def ajustar(ensayos):
    # Igual peso por ensayo: primero ajuste de cada pendiente y luego media.
    pendientes = []
    for e in ensayos:
        # Ningún punto se sintetiza en la oclusión.
        pares = [(t-e["entrada_s"], x-50) for t, x in e["puntos"]
                 if 50 <= x <= 460 and t >= e["entrada_s"]]
        denom = sum(t*t for t, _ in pares)
        if denom == 0:
            raise ValueError(e["id"] + ": trayectoria insuficiente")
        pendientes.append(sum(t*dx for t, dx in pares)/denom)
    v = st.mean(pendientes)
    por_ensayo = []
    for e, vi in zip(ensayos, pendientes):
        pares = [(t-e["entrada_s"], x) for t, x in e["puntos"]
                 if 50 <= x <= 460 and t >= e["entrada_s"]]
        resid = [x-(50+v*t) for t, x in pares]
        salto = max(((abs(x1-x0), t1-t0) for (t0,x0),(t1,x1) in zip(e["puntos"],e["puntos"][1:])
                     if 0 < t1-t0 <= .4), default=(0., 0.))
        por_ensayo.append({"id": e["id"], "color": e["meta"]["color_previsto"],
            "n": len(pares), "pendiente_mm_s": vi, "metricas": _metricas(resid,[x for _,x in pares]),
            "cruces_geometricos_s": {k: (t-e["entrada_s"] if t is not None else None)
                                      for k,t in e["cruces_geometricos_s"].items()},
            "cruces_publicados_s": {k: (ns/1e9-e["entrada_s"])
                                     for k,ns in e["meta"].get("cruces",{}).items()},
            "salto_maximo_mm_dt_s": salto, "fuente_t0": e["fuente_t0"]})
    # Promedio de errores por ensayo, no por fotograma.
    ajuste = {k: st.mean(z["metricas"][k] for z in por_ensayo if z["metricas"][k] is not None)
              for k in ("mae_mm", "rmse_mm", "r2")}
    return {"version": "nominal_lineal_1", "origen_x_mm": 50., "v_mm_s": v,
        "ecuacion": "x_nom_mm(t_s)=50+v_mm_s*t_s", "tiempo_entrada_salida_s": 410/v,
        "barreras_esperadas_s": {k:(x-50)/v for k,x in BARRERAS.items()},
        "pendientes_por_ensayo_mm_s": pendientes, "desviacion_entre_ensayos_mm_s": st.stdev(pendientes),
        "ajuste_medio_por_ensayo": ajuste, "ensayos": por_ensayo,
        "fuentes": [e["meta"]["ensayo_id"] for e in ensayos],
        "sha256_fuentes": {e["meta"]["ensayo_id"]: {
            "metadatos": e["sha256_metadatos"], "trayectoria": e["sha256_trayectoria"]}
            for e in ensayos},
        "tipo": "ajuste_construccion; evaluacion_independiente_pendiente",
        "tiempo": "recepcion_PC; instante_captura_fisica_desconocido"}


def guardar(modelo, destino=SALIDA):
    destino = Path(destino); destino.mkdir(parents=True, exist_ok=True)
    ruta = destino / "modelo_nominal.json"
    ruta.write_text(json.dumps(modelo, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return ruta


def cargar(ruta=SALIDA / "modelo_nominal.json"):
    m = json.loads(Path(ruta).read_text(encoding="utf-8"))
    ensayos = cargar_ensayos()
    hashes = {e["meta"]["ensayo_id"]: {"metadatos": e["sha256_metadatos"],
              "trayectoria": e["sha256_trayectoria"]} for e in ensayos}
    if m.get("version") != "nominal_lineal_1" or m.get("sha256_fuentes") != hashes:
        raise ValueError("Versión o trazabilidad de nueve ensayos inválida")
    return m


def posicion_nominal(modelo, t_s):
    return None if t_s is None or not 0 <= t_s <= modelo["tiempo_entrada_salida_s"] else \
        50 + modelo["v_mm_s"]*t_s


def sensibilidad(ensayos, modelo):
    v = modelo["v_mm_s"]
    loo = {e["id"]: ajustar([o for o in ensayos if o is not e])["v_mm_s"]-v for e in ensayos}
    # Solo análisis contrafactual: muestras originales intactas.
    filtrados = []
    for e in ensayos:
        copia = dict(e)
        puntos = e["puntos"]
        excluir = {i for i in range(1,len(puntos)) if
                   0 < puntos[i][0]-puntos[i-1][0] <= .4 and
                   abs(puntos[i][1]-puntos[i-1][1])/(puntos[i][0]-puntos[i-1][0]) > 300}
        copia["puntos"] = [p for i,p in enumerate(puntos) if i not in excluir]
        filtrados.append(copia)
    return {"sin_ensayo_delta_mm_s": loo,
            "sin_saltos_mayores_300_mm_s_delta_mm_s": ajustar(filtrados)["v_mm_s"]-v,
            "nota": "Sensibilidad contrafactual; no elimina muestras del ajuste oficial"}


def comparar_dos_tramos(ensayos, modelo):
    """Candidato exploratorio con bisagra fija en tiempo esperado de pre_soporte."""
    tb = modelo["barreras_esperadas_s"]["pre_soporte"]
    a11=a12=a22=b1=b2=0.
    for e in ensayos:
        pares=[(t-e["entrada_s"],x-50) for t,x in e["puntos"] if 50<=x<=460 and t>=e["entrada_s"]]
        w=1/len(pares)
        for t,dx in pares:
            h=max(0,t-tb)
            a11+=w*t*t; a12+=w*t*h; a22+=w*h*h
            b1+=w*t*dx; b2+=w*h*dx
    det=a11*a22-a12*a12
    if det<=0: return {"ajustable":False}
    v1=(b1*a22-b2*a12)/det; cambio=(a11*b2-a12*b1)/det
    rmse=[]
    for e in ensayos:
        pares=[(t-e["entrada_s"],x) for t,x in e["puntos"] if 50<=x<=460 and t>=e["entrada_s"]]
        rmse.append(_metricas([x-50-v1*t-cambio*max(0,t-tb) for t,x in pares],
                              [x for _,x in pares])["rmse_mm"])
    return {"ajustable":True,"t_bisagra_s":tb,"v_antes_mm_s":v1,
            "v_despues_mm_s":v1+cambio,"rmse_medio_por_ensayo_mm":st.mean(rmse),
            "caracter":"exploratorio; bisagra basada en modelo lineal, sin validación independiente"}


def _svg(ruta, titulo, series, ymax=None):
    ancho, alto = 940, 440
    valores = [(x,y) for _, puntos, _ in series for x,y in puntos if x is not None and y is not None]
    if not valores: return
    xmin, xmax = min(x for x,_ in valores), max(x for x,_ in valores)
    ymin = min(y for _,y in valores) if ymax is None else 0
    ymax = max(y for _,y in valores) if ymax is None else ymax
    if xmax == xmin: xmax += 1
    if ymax == ymin: ymax += 1
    X = lambda x: 70+820*(x-xmin)/(xmax-xmin)
    Y = lambda y: 380-320*(y-ymin)/(ymax-ymin)
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{ancho}" height="{alto}" viewBox="0 0 {ancho} {alto}">',
         '<rect width="100%" height="100%" fill="#0F172A"/>',
         f'<text x="70" y="32" fill="white" font-size="20">{titulo}</text>',
         '<path d="M70 60 V380 H890" stroke="white" fill="none"/>',
         f'<text x="70" y="410" fill="white">t: {xmin:.2f}–{xmax:.2f} s</text>',
         f'<text x="600" y="410" fill="white">valor: {ymin:.1f}–{ymax:.1f}</text>']
    for k,(nombre,puntos,color) in enumerate(series):
        if len(puntos) >= 2:
            coords = " ".join(f'{X(x):.1f},{Y(y):.1f}' for x,y in puntos if x is not None and y is not None)
            s.append(f'<polyline points="{coords}" stroke="{color}" fill="none" stroke-width="2"/>')
        s.append(f'<text x="{80+260*(k%3)}" y="{55+18*(k//3)}" fill="{color}" font-size="12">{nombre}</text>')
    s.append('</svg>')
    ruta.write_text("\n".join(s), encoding="utf-8")


def graficas(ensayos, modelo, destino=SALIDA):
    destino = Path(destino); destino.mkdir(parents=True, exist_ok=True)
    paleta = ["#38BDF8", "#FBBF24", "#4ADE80", "#F87171", "#C084FC",
              "#F472B6", "#67E8F9", "#FDBA74", "#A3E635"]
    pos = [(e["id"], [(t-e["entrada_s"],x) for t,x in e["puntos"] if
            0 <= t-e["entrada_s"] <= 5], paleta[i]) for i,e in enumerate(ensayos)]
    _svg(destino/"posicion_tiempo.svg", "Posición longitudinal observada · construcción", pos)
    nominal = [(t/50,50+modelo["v_mm_s"]*t/50) for t in range(0,251)]
    _svg(destino/"nominal_observada.svg", "Modelo lineal frente a posiciones observadas",
         pos+[("nominal",nominal,"#FFFFFF")])
    rpm_series = []
    for i,e in enumerate(ensayos):
        rows = _filas(next(Path(BASE).glob(e["id"]+"_*/telemetria.csv")))
        pts = [((_numero(r.get("host_recepcion_pc_ns")) or 0)/1e9-e["entrada_s"],
                _numero(r.get("rpm_f"))) for r in rows]
        rpm_series.append((e["id"],[(t,y) for t,y in pts if 0 <= t <= 5 and y is not None],paleta[i]))
    _svg(destino/"rpm.svg", "RPM observadas; consigna 70 RPM",
         rpm_series+[("consigna",[(0,70),(5,70)],"#FFFFFF")])
    transit = [(i, e["cruces_geometricos_s"]["salida"]) for i,e in enumerate(modelo["ensayos"])
               if e["cruces_geometricos_s"]["salida"] is not None]
    _svg(destino/"transitos.svg", "Tránsito geométrico entrada–salida por ensayo",
         [("ensayo 0–8",transit,"#38BDF8"),
          ("nominal",[(0,modelo["tiempo_entrada_salida_s"]),(8,modelo["tiempo_entrada_salida_s"])],"#FFFFFF")])
