"""Comprobación local de escena con reproducción física registrada; sin COM4.

Ejecutar solo con CoppeliaSim abierto en puerto 23000 y simulación detenida.
No abre cámaras ni escribe en el prototipo. El puente modifica solo objetos
temporales dentro de Sombra_Digital_V2 de la escena de trabajo.
"""
import json
import time
from pathlib import Path

from puente_coppelia_v2 import Puente, VISUAL_CONFIG

BASE=Path(__file__).resolve().parent
META=BASE/"Resultados_Experimentales/Modelo_Nominal/R11_243025673d/metadatos.json"
SALIDA=BASE/"Resultados_Experimentales/Modelo_Nominal/Modelo_Ajustado/prueba_coppelia_reproduccion.json"


def ejecutar():
    m=json.loads(META.read_text(encoding="utf-8"))
    estados=[]
    with open(m["jsonl_original"],encoding="utf-8") as f:
        f.seek(m["inicio_offset"])
        while f.tell()<m["fin_offset"] and len(estados)<5:
            linea=f.readline()
            if not linea:break
            d=json.loads(linea)
            if d.get("tipo")!="estado_sombra" or (d.get("camo") or {}).get("calibracion")!="vigente":
                continue
            if not any(t.get("posicion_observada_mm") and
                       50<=t["posicion_observada_mm"][0]<=460 for t in d.get("trayectorias") or []):
                continue
            if estados and d["secuencia"]-estados[-1]["secuencia"]<5:continue
            estados.append(d)
    if len(estados)<2:raise RuntimeError("R11: estados físicos insuficientes")
    p=Puente();p.conectar()
    if p.sim.getSimulationState()!=0:raise RuntimeError("La simulación debe estar detenida")
    tiempos=[]
    for d in estados:
        antes=time.perf_counter_ns()
        p.aplicar(d)
        tiempos.append((time.perf_counter_ns()-antes)/1e6)
        time.sleep(.14)
    bruto=p.sim.readCustomStringData(p.root,"ESTADO_SOMBRA_V2")
    recibido=json.loads(bruto)
    resultado={"procedencia":"reproduccion_de_registro_fisico_R11; no_adquisicion_viva",
        "simulacion_detenida":p.sim.getSimulationState()==0,
        "secuencias_enviadas":[d["secuencia"] for d in estados],
        "secuencia_recibida":recibido.get("secuencia"),
        "piezas_visuales":recibido.get("piezas_visuales"),
        "tiempos_rpc_ms":tiempos,
        "mapeo":recibido.get("origen_mapeo"),
        "fuentes":recibido.get("vigencia_fuentes")}
    # Sólo prueba visual: comparación sintética etiquetada, sin escribir datos físicos.
    original_modo=VISUAL_CONFIG.read_bytes() if VISUAL_CONFIG.exists() else None
    prueba=dict(estados[-1])
    pista=next(t for t in prueba["trayectorias"] if t.get("posicion_observada_mm"))
    pista=dict(pista,uuid_recorrido="VISUAL_SINTETICO")
    prueba["trayectorias"]=[pista]
    prueba["procedencia_temporal"]="prueba_sintetica_de_modos; no_observacion_fisica"
    prueba["residuales_b2"]={"VISUAL_SINTETICO":{
        "x_nominal_mm":min(460,pista["posicion_observada_mm"][0]+40),
        "residual_espacial_mm":40,"validez":"prueba_visual_sintetica"}}
    modos={}
    try:
        for i,modo in enumerate(("observada","nominal","comparativa")):
            VISUAL_CONFIG.write_text(json.dumps({"modo":modo}),encoding="utf-8")
            prueba["secuencia"]=estados[-1]["secuencia"]+i+1
            time.sleep(.14)
            if not p.aplicar(prueba):raise RuntimeError("Modo no publicado: "+modo)
            comprobado=json.loads(p.sim.readCustomStringData(p.root,"ESTADO_SOMBRA_V2"))
            if comprobado["modo_visual"]!=modo:raise RuntimeError("Modo incorrecto")
            observado=p.piezas["recorrido:VISUAL_SINTETICO"]
            nominal=p.piezas["nominal:VISUAL_SINTETICO"]
            capas={"observada":p.sim.getObjectInt32Param(observado,p.sim.objintparam_visibility_layer),
                   "nominal":p.sim.getObjectInt32Param(nominal,p.sim.objintparam_visibility_layer)}
            esperadas={"observada":{"observada":1,"nominal":0},
                       "nominal":{"observada":0,"nominal":1},
                       "comparativa":{"observada":1,"nominal":1}}
            if capas!=esperadas[modo]:raise RuntimeError("Visibilidad incorrecta: "+str(capas))
            modos[modo]={"secuencia":comprobado["secuencia"],
                "piezas_virtuales":comprobado["piezas_visuales"],
                "capas":capas,
                "procedencia":comprobado["procedencia_temporal"]}
    finally:
        if original_modo is None:VISUAL_CONFIG.unlink(missing_ok=True)
        else:VISUAL_CONFIG.write_bytes(original_modo)
    resultado["modos_sinteticos_verificados"]=modos
    SALIDA.write_text(json.dumps(resultado,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(resultado,ensure_ascii=False))
    return resultado


if __name__=="__main__":ejecutar()
