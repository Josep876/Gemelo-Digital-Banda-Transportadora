"""Comprobaciones dirigidas sin cámaras, COM4 ni CoppeliaSim."""
import unittest
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from puente_coppelia_v2 import Puente, punto_escena, normalizar_historico, EstadoExtendido


class PuenteContratoTest(unittest.TestCase):
    def test_estado_v2_con_b2_y_b1_general(self):
        a=EstadoExtendido()
        self.assertIsNone(a.agregar({"tipo":"residual_nominal","uuid_recorrido":"u","host_recepcion_pc_ns":10}))
        s=a.agregar({"tipo":"estado_sombra","version":2,"secuencia":1,
                     "host_publicacion_monotono_ns":20,"trayectorias":[]})
        self.assertEqual(s["residuales_b2"]["u"]["uuid_recorrido"],"u")
        s=a.agregar({"tipo":"b1_general","F03":"alarma","F04":"normal"})
        self.assertEqual(s["b1_general"]["F03"],"alarma")
        self.assertEqual(s["secuencia_puente"],2)

    def test_evento_tardio_no_rejuvenece_estado_fisico(self):
        a=EstadoExtendido()
        a.agregar({"tipo":"estado_sombra","version":2,"secuencia":1,
                   "host_publicacion_monotono_ns":1_000_000_000,"trayectorias":[]})
        self.assertIsNone(a.agregar({"tipo":"residual_nominal","uuid_recorrido":"u",
                                    "host_recepcion_pc_ns":2_000_000_001}))

    def test_modo_nominal_oculta_observada_sin_alternar_cada_ciclo(self):
        class Sim:
            colorcomponent_ambient_diffuse=0
            objintparam_visibility_layer=10
            def __init__(self):self.proximo=20;self.capas=[]
            def createDummy(self,*a):self.proximo+=1;return self.proximo
            def setObjectAlias(self,*a):pass
            def setObjectParent(self,*a):pass
            def setObjectPosition(self,*a):pass
            def setObjectInt32Param(self,*args):self.capas.append(args)
            def setObjectColor(self,*a):pass
            def writeCustomStringData(self,*a):pass
            def setJointPosition(self,*a):pass
        p=Puente();p.sim=Sim();p.root=1;p.ultimo_salud_ns=time.monotonic_ns()
        p.modo_visual=lambda:"nominal"
        base={"version":2,"secuencia":1,"camo":{"estado":"vigente","calibracion":"vigente"},
              "original":{"estado":"desconectado"},"esp32":{"estado":"desconectado"},
              "trayectorias":[{"uuid_recorrido":"u","id_iphone":3,
                "posicion_observada_mm":[100,0],"estado_posicion":"observada"}],
              "residuales_b2":{"u":{"x_nominal_mm":110}}}
        self.assertTrue(p.aplicar(base))
        observada=p.piezas["recorrido:u"]
        self.assertEqual([c for c in p.sim.capas if c[0]==observada],[(observada,10,0)])
        p.ultima_aplicacion_ns=0
        base["secuencia"]=2
        self.assertTrue(p.aplicar(base))
        self.assertEqual([c for c in p.sim.capas if c[0]==observada],[(observada,10,0)])

    def test_uuid_persistente_y_nominal_sin_orden_fisica(self):
        class Sim:
            colorcomponent_ambient_diffuse=0
            objintparam_visibility_layer=10
            def __init__(self):self.siguientes=100;self.posiciones={};self.datos=[]
            def createDummy(self,*a):self.siguientes+=1;return self.siguientes
            def setObjectAlias(self,*a):pass
            def setObjectParent(self,*a):pass
            def setObjectPosition(self,h,xyz):self.posiciones[h]=xyz
            def setObjectInt32Param(self,*a):pass
            def setObjectColor(self,*a):pass
            def writeCustomStringData(self,*a):self.datos.append(a)
            def setJointPosition(self,*a):pass
        p=Puente();p.sim=Sim();p.root=1
        p.ultimo_salud_ns=time.monotonic_ns()
        base={"version":2,"secuencia":1,"camo":{"estado":"vigente","calibracion":"vigente"},
              "original":{"estado":"desconectado"},"esp32":{"estado":"desconectado"},
              "trayectorias":[{"uuid_recorrido":"u","id_iphone":3,
                "posicion_observada_mm":[100,0],"estado_posicion":"observada",
                "color_hsv_auxiliar":"ROJO"}],
              "residuales_b2":{"u":{"x_nominal_mm":110}}}
        self.assertTrue(p.aplicar(base))
        self.assertIn("recorrido:u",p.piezas)
        self.assertIn("nominal:u",p.piezas)
        self.assertEqual(len(p.sim.datos),1)
        self.assertEqual(len(p.piezas),2)
    def test_origen_y_escala_provisionales(self):
        self.assertEqual(punto_escena([0, 0])[:2],
                         [-0.26312589894, -0.02160376423])
        self.assertAlmostEqual(punto_escena([200, 10])[0] - punto_escena([0, 10])[0], 0.2)
        self.assertGreater(punto_escena([200, 0])[2], punto_escena([0, 0])[2])
        self.assertIsNone(punto_escena([200, None]))

    def test_reproduccion_mantiene_procedencia(self):
        reg = {"tipo": "observacion_camo", "host_monotono_ns": 123,
               "calibracion": "vigente", "secuencia_camo": 4,
               "trayectorias": [{"id_iphone": 1, "posicion_observada_mm": [40, 0]}]}
        estado = normalizar_historico(reg)
        self.assertEqual(estado["version"], 2)
        self.assertIn("historica", estado["procedencia_temporal"])
        self.assertEqual(estado["esp32"]["estado"], "desconectado")
        self.assertEqual(estado["trayectorias"], reg["trayectorias"])
        self.assertIsNone(normalizar_historico({"tipo": "telemetry"}))

    def test_interrupcion_oculta_piezas_y_marca_dato_vencido(self):
        class SimFalso:
            objintparam_visibility_layer = 10

            def __init__(self):
                self.visibilidad = []
                self.datos = []

            def setObjectInt32Param(self, *args):
                self.visibilidad.append(args)

            def writeCustomStringData(self, *args):
                self.datos.append(args)

        puente = Puente()
        puente.sim = SimFalso()
        puente.root = 1
        puente.piezas = {"iphone:1": 2}
        puente.ultimo_ns = 0
        puente.vencer()
        self.assertEqual(puente.sim.visibilidad, [(2, 10, 0)])
        self.assertIn("desactualizado", puente.sim.datos[0][2])
        puente.vencer()
        self.assertEqual(len(puente.sim.datos), 1)


if __name__ == "__main__":
    unittest.main()
