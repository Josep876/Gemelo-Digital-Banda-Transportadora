"""Contrato B2 offline: ningún caso prueba capacidad diagnóstica física."""
import unittest
from collections import deque
from types import SimpleNamespace
from modelo_nominal import cargar, cargar_ensayos
from residuales_nominal import MonitorResiduales, umbrales_candidatos, atribuir_b1
from interfaz_integrada_v121 import fusionar_camo_pendientes, InterfazSCADA


class ResidualesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.modelo=cargar()
        cls.umbral=umbrales_candidatos(cargar_ensayos(),cls.modelo)

    def setUp(self):
        self.m=MonitorResiduales(self.modelo,self.umbral)

    def obs(self, segundo, x, uuid="u1", **cambios):
        d=dict(activo=True,ref_rpm=70,motor="PI",fuentes_vigentes=True,
               calibracion="vigente",identidad_inequivoca=True,
               x_observada=x,estado_posicion="observada" if x is not None else "desconocida")
        d.update(cambios)
        return self.m.actualizar(uuid,int((10+segundo)*1e9),**d)

    def entrada(self):
        self.obs(0,40)
        return self.obs(.2,60)

    def test_nominal_y_tiempo_entrada_interpolado(self):
        r=self.entrada()
        self.assertAlmostEqual(r["tiempo_desde_entrada_s"],.1)
        r=self.obs(1.1,50+self.modelo["v_mm_s"])
        self.assertAlmostEqual(r["residual_espacial_mm"],0,places=4)

    def test_adelanto_retraso_y_persistencia(self):
        self.entrada()
        self.obs(1.0,5);self.obs(1.3,6)
        r=self.obs(1.6,7)
        self.assertEqual(r["resultado_b2"],"desviacion_retraso")
        m=MonitorResiduales(self.modelo,{**self.umbral,"espacial_mm":10})
        self.m=m;self.entrada();self.obs(1.0,300);self.obs(1.3,301)
        self.assertEqual(self.obs(1.6,302)["resultado_b2"],"desviacion_adelanto")

    def test_oclusion_y_perdida_no_inventan_residual(self):
        self.entrada()
        for i,kw in enumerate(({"estado_posicion":"estimada"},{"fuentes_vigentes":False})):
            r=self.obs(1+i*.1,None,**kw)
            self.assertIsNone(r["residual_espacial_mm"])
            if kw.get("fuentes_vigentes",True):
                self.assertIsNotNone(r["x_nominal_mm"])

    def test_sin_entrada_no_extrapola_y_gap_no_cruza(self):
        self.obs(0,40);r=self.obs(1,60)
        self.assertEqual(r["validez"],"evidencia_insuficiente")

    def test_cruce_temporal_geometrico_no_publicacion(self):
        self.entrada()
        self.obs(1.3,190)
        r=self.obs(1.5,210)
        self.assertAlmostEqual(self.m.recorridos["u1"]["cruces"]["pre_soporte"],11.35)
        self.assertAlmostEqual(r["residuales_temporales_s"]["pre_soporte"],
                               1.25-self.modelo["barreras_esperadas_s"]["pre_soporte"])

    def test_motor_y_consigna_invalidan(self):
        self.entrada()
        for i,kw in enumerate(({"motor":"STOPPED"},{"ref_rpm":80},{"calibracion":"desconocida"},
                   {"identidad_inequivoca":False})):
            self.assertEqual(self.obs(1+i*.1,100,**kw)["validez"],"invalida")

    def test_llegada_tardia_sigue_supervisada(self):
        self.entrada()
        t=self.modelo["tiempo_entrada_salida_s"]+self.umbral["temporal_s"]["salida"]+1
        r=self.obs(t+.1,None)
        self.assertEqual(r["resultado_b2"],"retraso_transito_candidato")
        self.assertIsNone(r["x_nominal_mm"])

    def test_identidades_independientes_y_recarga(self):
        self.entrada();self.obs(0,40,uuid="u2")
        self.assertIsNone(self.m.recorridos["u2"]["entrada_s"])
        self.assertEqual(MonitorResiduales(cargar(),self.umbral).recorridos,{})

    def test_umbrales_solo_construccion(self):
        self.assertEqual(len(self.umbral["distribucion"]["espacial_p95_por_ensayo_mm"]),9)
        self.assertGreater(self.umbral["espacial_mm"],0)

    def test_interrupcion_reinicia_persistencia_y_no_cruza_hueco(self):
        self.entrada();self.obs(1,5);self.obs(1.2,None)
        r=self.obs(1.4,6)
        self.assertEqual(r["resultado_b2"],"vigilancia_residual")
        self.obs(2,190)
        r=self.obs(2.6,210)
        self.assertNotIn("pre_soporte",r["residuales_temporales_s"])

    def test_signo_cambia_y_muestra_duplicada_no_acumula(self):
        self.m=MonitorResiduales(self.modelo,{**self.umbral,"espacial_mm":10})
        self.entrada();self.obs(1,5);self.obs(1.3,300)
        self.assertEqual(self.obs(1.3,300)["validez"],"duplicada_o_desordenada")
        self.assertEqual(self.obs(1.6,301)["resultado_b2"],"vigilancia_residual")
        self.assertEqual(self.obs(1.5,302)["validez"],"duplicada_o_desordenada")

    def test_parada_rearranque_no_cuenta_tiempo_parado(self):
        self.entrada();self.obs(1,5)
        self.obs(1.2,None,motor="STOPPED")
        self.obs(6.2,None,motor="STOPPED")
        r=self.obs(6.4,6)
        self.assertEqual(r["resultado_b2"],"vigilancia_residual")
        self.assertGreaterEqual(r["tiempo_pausado_s"],5)

    def test_salida_cierra_uuid_y_conserva_historia(self):
        self.entrada();self.obs(3.5,450)
        r=self.obs(3.7,470)
        self.assertEqual(r["cierre"]["estado"],"completado")
        self.assertEqual(r["cruces_nuevos"],["salida"])
        self.assertFalse(self.obs(4,480)["registrable"])
        self.assertEqual(self.m.recorridos["u1"]["cierre"]["estado"],"completado")
        self.assertEqual(self.m.cerrar("u2","anomalo",15_000_000_000)["estado"],"anomalo")
        self.assertEqual(self.m.cerrar("u3","inconcluso",15_000_000_000)["estado"],"inconcluso")

    def test_salida_temprana_cierra_sin_vigilar_retraso(self):
        self.entrada();self.obs(2.0,450)
        r=self.obs(2.2,470)
        self.assertEqual(r["cierre"]["estado"],"completado")
        self.assertNotIn("vigilancia_retraso_s",r)

    def test_fuente_perdida_sin_cuadro_nuevo_rompe_continuidad(self):
        self.entrada();self.obs(1,5)
        self.obs(1.2,None,fuentes_vigentes=False)
        r=self.obs(1.3,6)
        self.assertEqual(r["resultado_b2"],"vigilancia_residual")

    def test_b1_individual_no_se_transfiere_a_otro_uuid(self):
        diag={"f01_a":{"estado":"alarma","ids_alerta":[3]},
              "f02":{"estado":"alarma","ids_alerta":[3]},
              "rpm":{"estado":"alarma"},"f08":{"estado":"normal"}}
        otro=atribuir_b1(diag,4)
        self.assertEqual((otro["F01"],otro["F02"]),("normal","normal"))
        self.assertEqual(otro["F03"],"alarma")
        self.assertEqual(atribuir_b1(diag,3)["F01"],"alarma")
        self.assertEqual(atribuir_b1(diag)["F03"],"alarma")

    def test_metodo_combinado_b1_sin_b2_y_b2_sin_b1(self):
        r=self.obs(0,40,b1={"f01":"alarma"})
        self.assertEqual(r["metodos"]["B1+B2"],"anomalia")
        self.assertEqual(r["metodos"]["B2"],"informacion_insuficiente")
        self.m=MonitorResiduales(self.modelo,{**self.umbral,"espacial_mm":10})
        self.obs(0,40,b1={"f01":"normal"});self.obs(.2,60,b1={"f01":"normal"})
        self.obs(1,5,b1={"f01":"normal"});self.obs(1.3,6,b1={"f01":"normal"})
        r=self.obs(1.6,7,b1={"f01":"normal"})
        self.assertEqual(r["metodos"]["B2"],"anomalia")
        self.assertEqual(r["metodos"]["B1+B2"],"anomalia")
        self.assertEqual(r["clase_b2"],"anomalía_sin_clase_específica")

    def test_cuadros_intermedios_entran_a_fusion_y_b2(self):
        class Fusion:
            estado_sombra={}
            def camo(self, e):
                self.estado_sombra={"secuencia":e["n"]}
                return [e["n"]]
        vistos=[]
        salida=fusionar_camo_pendientes([(2,{"n":2}),(3,{"n":3})],
                 (4,{"n":4},None),1,Fusion(),lambda s:vistos.append(s["secuencia"]))
        self.assertEqual(vistos,[2,3,4])
        self.assertEqual(salida,[4])

    def test_ciclo_scada_sin_cuadro_no_borra_cruce_de_entrada(self):
        class Fusion:
            def __init__(self,pista):
                self.diagnostico=SimpleNamespace(recorridos=SimpleNamespace(pistas={7:pista}))
                self.registros=[]
            def _escribir(self,tipo,dato,*args):self.registros.append((tipo,dato))
        pista={"admitida":True,"scada_recorrido_id":"recorrido_prueba",
               "salida_confirmada":False,"identidad_ambigua":False}
        ui=InterfazSCADA.__new__(InterfazSCADA)
        ui.modelo_activo=True;ui.monitor_residuales=MonitorResiduales(self.modelo,self.umbral)
        ui.modelo_nominal=self.modelo;ui.fusion=Fusion(pista)
        ui.contadores_scada=SimpleNamespace(_clave=lambda p:p["scada_recorrido_id"])
        ui._estados_b2={};ui._series_residuales=deque(maxlen=180)
        ui._series_temporales=deque(maxlen=180);ui._graficar_residuales=lambda:None
        def sombra(ns,x=None):
            return {"host_publicacion_monotono_ns":ns,
                    "esp32":{"estado":"vigente","telemetria":{"motor":"PI","ref_rpm":70}},
                    "camo":{"estado":"vigente","calibracion":"vigente",
                            "host_ultima_recepcion_ns":ns},
                    "diagnostico":{"f01_a":{"estado":"normal"},"f02":{"estado":"normal"},
                                   "rpm":{"estado":"normal"},"f08":{"estado":"normal"}},
                    "trayectorias":[] if x is None else [{"id_iphone":7,
                        "posicion_observada_mm":[x,0],"origen_posicion":"camo_aruco",
                        "estado_seguimiento":"visible"}]}
        for i,x in enumerate((40,60,80,100)):
            ns=10_000_000_000+i*200_000_000
            InterfazSCADA._actualizar_residuales(ui,sombra(ns,x),observacion=True)
            if i<3:
                InterfazSCADA._actualizar_residuales(ui,sombra(ns+100_000_000),observacion=False)
        datos=[d for tipo,d in ui.fusion.registros if tipo=="residual_nominal"]
        self.assertEqual(len(datos),4)
        self.assertIn("entrada",datos[1]["cruces_nuevos"])
        self.assertEqual(ui.monitor_residuales.recorridos["recorrido_prueba"]["puntos"][-1][1],100)
        self.assertAlmostEqual(datos[-1]["x_nominal_mm"],
            50+self.modelo["v_mm_s"]*.5,places=5)
        self.assertEqual(datos[-1]["uuid_recorrido"],"recorrido_prueba")


if __name__=="__main__":unittest.main()
