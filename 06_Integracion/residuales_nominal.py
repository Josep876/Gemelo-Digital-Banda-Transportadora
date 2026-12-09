"""Evidencia B2 por recorrido; no ordena movimiento ni modifica el diagnóstico B1."""
from __future__ import annotations

import math
import statistics as st
from pathlib import Path

from modelo_nominal import BARRERAS, cruce_geometrico


def _percentil(valores, q):
    if not valores: return None
    s=sorted(valores)
    return s[min(len(s)-1, math.ceil(q*len(s))-1)]


def atribuir_b1(diagnostico, id_iphone=None):
    """F01/F02 son por pieza; F03/F04 pertenecen al sistema completo."""
    diag=diagnostico or {}
    def individual(clave):
        d=diag.get(clave) or {}
        ids=set(d.get("ids_alerta") or [])
        if id_iphone is None:return "informacion_insuficiente"
        if id_iphone in ids:return "alarma"
        if d.get("estado") in ("normal","vigilancia","alarma"):
            return "normal"  # Alarma de otro ID no se transfiere.
        return "informacion_insuficiente"
    return {"F01":individual("f01_a"),"F02":individual("f02"),
            "F03":(diag.get("rpm") or {}).get("estado","informacion_insuficiente"),
            "F04":(diag.get("f08") or {}).get("estado","informacion_insuficiente")}


def umbrales_candidatos(ensayos, modelo):
    """Envolvente conservadora de construcción, no sensibilidad diagnóstica validada."""
    espaciales=[]; temporales={b:[] for b in BARRERAS if b!="entrada"}
    intervalos_p99=[]
    for e in ensayos:
        t0=e["entrada_s"]
        intervalos=[t1-t0p for (t0p,_),(t1,_) in zip(e["puntos"],e["puntos"][1:])
                    if 0<t1-t0p<=.4]
        if intervalos:intervalos_p99.append((e["id"],_percentil(intervalos,.99)))
        residuos=[abs(50+modelo["v_mm_s"]*(t-t0)-x) for t,x in e["puntos"]
                  if 50<=x<=460 and t>=t0 and t-t0<=modelo["tiempo_entrada_salida_s"]]
        if residuos: espaciales.append((e["id"],_percentil(residuos,.95)))
        for b,x in BARRERAS.items():
            if b=="entrada": continue
            tc=cruce_geometrico(e["puntos"],x)
            if tc is not None:
                temporales[b].append((e["id"],tc-t0-modelo["barreras_esperadas_s"][b]))
    # Máximo del p95 por ensayo: cada ensayo contribuye una estadística.
    # R11 se conserva; la persistencia exige continuidad temporal observada.
    return {"espacial_mm":max(v for _,v in espaciales),
            "persistencia_s":4*max(v for _,v in intervalos_p99),
            "temporal_s":{b:max(abs(v) for _,v in filas) if filas else None
                          for b,filas in temporales.items()},
            "distribucion": {"espacial_p95_por_ensayo_mm":dict(espaciales),
                             "intervalo_p99_por_ensayo_s":dict(intervalos_p99),
                             "temporal_por_barrera_s":{b:dict(filas) for b,filas in temporales.items()}},
            "origen":"nueve_ensayos_construccion; candidatos_no_validados"}


class MonitorResiduales:
    def __init__(self, modelo, umbrales):
        if modelo.get("version")!="nominal_lineal_1": raise ValueError("Modelo no compatible")
        self.modelo=modelo; self.umbrales=umbrales; self.recorridos={}

    def cerrar(self, uuid, estado, instante_ns):
        if estado not in ("completado", "anomalo", "inconcluso"):
            raise ValueError("Cierre de recorrido desconocido")
        r=self.recorridos.setdefault(uuid,{"puntos":[],"entrada_s":None,"cruces":{},
            "violacion_desde_s":None,"violacion_signo":None,"ultimo_ns":None,
            "ultimo_observado_s":None,"ultimo_observado_ns":None,"ultimo_estado_ns":None,
            "cierre":None,"detecciones":{},
            "pausa_desde_s":None,"pausa_acumulada_s":0.,"pausa_en_cruce":{}})
        if r["cierre"] is None:
            r["cierre"]={"estado":estado,"host_recepcion_pc_ns":instante_ns}
        r["puntos"].clear();r["violacion_desde_s"]=None
        return dict(r["cierre"])

    def actualizar(self, uuid, instante_ns, *, activo, ref_rpm, motor,
                   fuentes_vigentes, calibracion, identidad_inequivoca,
                   x_observada=None, estado_posicion="desconocida", b1=None,
                   interrupcion=False):
        if not uuid or not isinstance(instante_ns,int):
            return {"validez":"evidencia_insuficiente", "motivo":"uuid_o_tiempo_ausente"}
        r=self.recorridos.setdefault(uuid,{"puntos":[],"entrada_s":None,
            "cruces":{},"violacion_desde_s":None,"violacion_signo":None,
            "ultimo_ns":None,"ultimo_observado_s":None,"ultimo_observado_ns":None,
            "ultimo_estado_ns":None,"cierre":None,"detecciones":{},
            "pausa_desde_s":None,"pausa_acumulada_s":0.,"pausa_en_cruce":{}})
        t=instante_ns/1e9
        valido=(activo and ref_rpm==70 and motor in ("BOOST","PI","RUNNING")
                and fuentes_vigentes and calibracion=="vigente" and identidad_inequivoca)
        observado=(estado_posicion=="observada" and isinstance(x_observada,(int,float))
                   and math.isfinite(x_observada))
        referencia=(r["ultimo_observado_ns"] if observado else r["ultimo_estado_ns"])
        nuevo=(referencia is None or instante_ns>referencia)
        if not nuevo:
            return {"uuid_recorrido":uuid,"version_modelo":self.modelo["version"],
                    "host_recepcion_pc_ns":instante_ns,"validez":"duplicada_o_desordenada",
                    "resultado_b2":"informacion_insuficiente","registrable":False}
        r["ultimo_ns"]=max(r["ultimo_ns"] or instante_ns,instante_ns)
        if observado:r["ultimo_observado_ns"]=instante_ns
        else:r["ultimo_estado_ns"]=instante_ns
        if r["cierre"] is not None:
            return {"uuid_recorrido":uuid,"version_modelo":self.modelo["version"],
                    "host_recepcion_pc_ns":instante_ns,"validez":"recorrido_cerrado",
                    "estado_recorrido":r["cierre"]["estado"],"resultado_b2":"cerrado",
                    "registrable":False}
        parada=motor=="STOPPED"
        if parada and r["pausa_desde_s"] is None:r["pausa_desde_s"]=t
        elif not parada and r["pausa_desde_s"] is not None:
            r["pausa_acumulada_s"]+=max(0,t-r["pausa_desde_s"])
            r["pausa_desde_s"]=None
        if not valido or not observado or interrupcion or (r["ultimo_observado_s"] is not None
                and observado and t-r["ultimo_observado_s"]>.4):
            r["puntos"].clear()
            r["violacion_desde_s"]=None
            r["violacion_signo"]=None
        if valido and observado:
            anterior=r["puntos"][-1] if r["puntos"] else None
            if anterior is None or t>anterior[0]:
                r["puntos"].append((t,float(x_observada)))
                r["puntos"]=r["puntos"][-2:]
                r["ultimo_observado_s"]=t
                if anterior is not None and 0<t-anterior[0]<=.4:
                    nuevos=[]
                    for b,x in BARRERAS.items():
                        if b not in r["cruces"]:
                            cruce=cruce_geometrico([anterior,(t,float(x_observada))],x)
                            if cruce is not None:
                                r["cruces"][b]=cruce
                                r["pausa_en_cruce"][b]=r["pausa_acumulada_s"]
                                nuevos.append(b)
                    r["entrada_s"]=r["cruces"].get("entrada",r["entrada_s"])
                else:nuevos=[]
            else:nuevos=[]
        else:nuevos=[]
        t0=r["entrada_s"]
        base={"uuid_recorrido":uuid,"version_modelo":self.modelo["version"],
              "host_recepcion_pc_ns":instante_ns,"tiempo_desde_entrada_s":None if t0 is None else t-t0,
              "x_observada_mm":x_observada if valido and observado else None,
              "x_nominal_mm":None,"residual_espacial_mm":None,
              "residuales_temporales_s":{},"umbral_espacial_mm":self.umbrales["espacial_mm"],
              "umbrales_temporales_s":self.umbrales["temporal_s"],
              "persistencia_s":self.umbrales["persistencia_s"],
              "validez":"vigente" if valido else "invalida",
              "motivo":None if valido else "fuente_modelo_motor_o_identidad_invalida",
              "resultado_b1":b1,"resultado_b2":"sin_evidencia",
              "cruces_nuevos":nuevos,"registrable":True,
              "procedencia":"recepcion_PC; captura_fisica_desconocida"}
        if t0 is None:
            base.update(validez="evidencia_insuficiente",motivo="entrada_geometrica_ausente")
            base.update(_combinar(b1,base["resultado_b2"],base["validez"],t,r))
            return base
        pausa=r["pausa_acumulada_s"]+(t-r["pausa_desde_s"] if r["pausa_desde_s"] is not None else 0)
        dt=t-t0-pausa+r["pausa_en_cruce"].get("entrada",0)
        base["tiempo_desde_entrada_s"]=dt
        base["tiempo_pausado_s"]=pausa
        for b,cruce in r["cruces"].items():
            if b!="entrada":base["residuales_temporales_s"][b]=(cruce-t0-
                r["pausa_en_cruce"].get(b,0)+r["pausa_en_cruce"].get("entrada",0)-
                self.modelo["barreras_esperadas_s"][b])
        if not valido or dt<0:
            base.update(_combinar(b1,base["resultado_b2"],base["validez"],t,r))
            return base
        tfin=self.modelo["tiempo_entrada_salida_s"]
        if dt>tfin and "salida" not in r["cruces"]:
            base["vigilancia_retraso_s"]=dt-tfin
            base["resultado_b2"]=("retraso_transito_candidato" if dt-tfin >=
                self.umbrales["temporal_s"]["salida"] else "vigilancia_retraso_transito")
        if dt<=tfin:
            base["x_nominal_mm"]=50+self.modelo["v_mm_s"]*dt
            if observado:
                residual=base["x_nominal_mm"]-x_observada
                base["residual_espacial_mm"]=residual
                if abs(residual)>self.umbrales["espacial_mm"]:
                    signo=1 if residual>0 else -1
                    if r["violacion_desde_s"] is None or r["violacion_signo"]!=signo:
                        r["violacion_desde_s"]=t
                    r["violacion_signo"]=signo
                    persist=t-r["violacion_desde_s"]
                    base["persistencia_observada_s"]=persist
                    base["resultado_b2"]=("desviacion_retraso" if residual>0 else "desviacion_adelanto") \
                        if persist>=self.umbrales["persistencia_s"] else "vigilancia_residual"
                else:
                    r["violacion_desde_s"]=None;r["violacion_signo"]=None
                    base["resultado_b2"]="normal_candidato"
            else:
                r["violacion_desde_s"]=None
                base["validez"]="sin_posicion_observada"
        else:
            base["validez"]="fuera_dominio_espacial"
            r["violacion_desde_s"]=None
        excedidos=[b for b,v in base["residuales_temporales_s"].items() if b in nuevos
                   if self.umbrales["temporal_s"].get(b) is not None and
                   abs(v)>self.umbrales["temporal_s"][b]]
        if excedidos:
            base["barreras_desviadas"]=excedidos
            base["resultado_b2"]="desviacion_temporal_candidata"
        base.update(_combinar(b1,base["resultado_b2"],base["validez"],t,r))
        if "salida" in nuevos:
            base["cierre"]=self.cerrar(uuid,"completado",instante_ns)
        return base


def _combinar(b1,b2,validez,t,recorrido):
    """B1 conserva su clase; B2 aislado es anomalía sin clase específica."""
    estados=b1.values() if isinstance(b1,dict) else ()
    alarma_b1=any(str(v).lower() in ("alarma","alerta") for v in estados)
    normal_b1=bool(b1) and all(str(v).lower() in ("normal","no_activada") for v in estados)
    anomalia_b2=b2 in ("desviacion_retraso","desviacion_adelanto",
                        "desviacion_temporal_candidata","retraso_transito_candidato")
    estado_b1="anomalia" if alarma_b1 else "normal" if normal_b1 else "informacion_insuficiente"
    estado_b2="anomalia" if anomalia_b2 and validez in ("vigente","fuera_dominio_espacial") else \
              "normal" if b2=="normal_candidato" and validez=="vigente" else "informacion_insuficiente"
    combinado="anomalia" if estado_b1=="anomalia" or estado_b2=="anomalia" else \
              "normal" if estado_b1==estado_b2=="normal" else "informacion_insuficiente"
    for clave,estado in (("B1",estado_b1),("B2",estado_b2),("B1+B2",combinado)):
        if estado=="anomalia" and clave not in recorrido["detecciones"]:
            recorrido["detecciones"][clave]=round(t*1e9)
    return {"metodos":{"B1":estado_b1,"B2":estado_b2,"B1+B2":combinado},
            "detecciones_host_recepcion_pc_ns":dict(recorrido["detecciones"]),
            "clase_b2":"anomalía_sin_clase_específica" if estado_b2=="anomalia" else None}


def graficas_construccion(ensayos, modelo, umbrales, destino):
    """Gráficas derivadas: separa huecos observados y limita el dominio nominal."""
    destino=Path(destino);destino.mkdir(parents=True,exist_ok=True)
    colores=["#38BDF8","#FBBF24","#4ADE80","#F87171","#C084FC",
             "#F472B6","#67E8F9","#FDBA74","#A3E635"]
    def svg(nombre,titulo,ylabel,series,limite_x=None):
        todos=[(x,y) for _,p,_ in series for tramo in p for x,y in tramo]
        if not todos:return
        xmax=limite_x or max(x for x,_ in todos); ymin=min(y for _,y in todos); ymax=max(y for _,y in todos)
        if ymin==ymax:ymax+=1
        W,H=960,460
        X=lambda x:70+840*x/xmax
        Y=lambda y:385-315*(y-ymin)/(ymax-ymin)
        s=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">',
           '<rect width="100%" height="100%" fill="#0F172A"/>',
           f'<text x="70" y="28" fill="white" font-size="19">{titulo}</text>',
           '<path d="M70 65 V385 H910" stroke="white" fill="none"/>',
           f'<text x="70" y="425" fill="white">Tiempo desde entrada: 0–{xmax:.2f} s</text>',
           f'<text x="600" y="425" fill="white">{ylabel}: {ymin:.2f}–{ymax:.2f}</text>']
        for i,(label,tramos,color) in enumerate(series):
            s.append(f'<text x="{80+210*(i%4)}" y="{50+16*(i//4)}" fill="{color}" font-size="11">{label}</text>')
            for tramo in tramos:
                if len(tramo)>1:
                    coords=" ".join(f'{X(x):.1f},{Y(y):.1f}' for x,y in tramo)
                    s.append(f'<polyline points="{coords}" stroke="{color}" fill="none" stroke-width="2"/>')
                elif tramo:
                    x,y=tramo[0]
                    s.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="4" fill="{color}"/>')
        s.append('</svg>')
        (destino/nombre).write_text("\n".join(s),encoding="utf-8")
    def segmentos(e, transformar):
        salida=[];actual=[];previo=None; xprevio=None
        for t,x in e["puntos"]:
            dt=t-e["entrada_s"]
            if not 0<=dt<=modelo["tiempo_entrada_salida_s"] or x<50 or x>460:continue
            if previo is not None and (t-previo>.4 or
                    (xprevio is not None and xprevio<210 and x>345)):
                if actual:salida.append(actual)
                actual=[]
            actual.append((dt,transformar(dt,x)));previo=t;xprevio=x
        if actual:salida.append(actual)
        return salida
    posiciones=[(e["id"],segmentos(e,lambda dt,x:x),colores[i]) for i,e in enumerate(ensayos)]
    nominal=[(t*modelo["tiempo_entrada_salida_s"]/100,
              50+modelo["v_mm_s"]*t*modelo["tiempo_entrada_salida_s"]/100) for t in range(101)]
    svg("posicion_tiempo.svg","Posición observada; huecos de oclusión abiertos","X (mm)",posiciones)
    svg("nominal_observada.svg","Modelo en su dominio frente a observaciones","X (mm)",
        posiciones+[("nominal",[nominal],"#FFFFFF")],modelo["tiempo_entrada_salida_s"])
    resid=[(e["id"],segmentos(e,lambda dt,x:50+modelo["v_mm_s"]*dt-x),colores[i])
           for i,e in enumerate(ensayos)]
    limite=umbrales["espacial_mm"]
    svg("residuales_espaciales.svg","Residual de construcción; sin evaluación independiente","x_nom - x_obs (mm)",
        resid+[("umbral +",[[(0,limite),(modelo["tiempo_entrada_salida_s"],limite)]],"#FFFFFF"),
               ("umbral -",[[(0,-limite),(modelo["tiempo_entrada_salida_s"],-limite)]],"#CBD5E1")])
    temporal=[]
    for i,e in enumerate(ensayos):
        puntos=[]
        for b in ("pre_soporte","post_soporte","salida"):
            tc=cruce_geometrico(e["puntos"],BARRERAS[b])
            if tc is not None:puntos.append((modelo["barreras_esperadas_s"][b],
                tc-e["entrada_s"]-modelo["barreras_esperadas_s"][b]))
        temporal.append((e["id"],[[p] for p in puntos],colores[i]))
    # Puntos aislados se dibujan como círculos, sin unir barreras distintas.
    # La tabla JSON conserva valores numéricos y etiquetas de barrera.
    svg("desviaciones_temporales.svg","Residual temporal geométrico por barrera","t_obs - t_esp (s)",temporal)
    p=destino/"desviaciones_temporales.svg"
    contenido=p.read_text(encoding="utf-8")
    xmax=max(modelo["barreras_esperadas_s"][b] for b in ("pre_soporte","post_soporte","salida"))
    etiquetas="".join(f'<text x="{70+840*modelo["barreras_esperadas_s"][b]/xmax:.1f}" y="402" fill="white" font-size="11" text-anchor="middle">{b}</text>'
                     for b in ("pre_soporte","post_soporte","salida"))
    p.write_text(contenido.replace("</svg>",etiquetas+"</svg>"),encoding="utf-8")
