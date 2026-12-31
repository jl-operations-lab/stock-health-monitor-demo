"""Comprueba los casos escritos a mano, los datos de demostración y el cálculo de control."""

from collections import Counter
from fractions import Fraction
from pathlib import Path

import pytest

from tests import oraculo

RAIZ = Path(__file__).resolve().parent.parent
CASOS = RAIZ / "tests/casos"
NUMERICAS = ["demanda_diaria", "disponible", "posicion", "faltante", "exceso", "prioridad"]


def ejecutar(carpeta, largo, **parametros):
    return oraculo.calcular(
        oraculo.leer(carpeta / "inventario.csv"), oraculo.leer(carpeta / "demanda.csv"), largo, **parametros)


@pytest.mark.parametrize("carpeta, largo", [("semanal", 7), ("diaria", 1)])
def test_casos_escritos_a_mano(carpeta, largo):
    resultado = ejecutar(CASOS / carpeta, largo)
    esperado = oraculo.leer(CASOS / carpeta / "esperado.csv")
    assert {(e["sku"], e["ubicacion"]) for e in esperado} == set(resultado)
    for e in esperado:
        r = resultado[e["sku"], e["ubicacion"]]
        assert r["estado"] == e["estado"], e["sku"]
        assert (r.get("confianza", ""), r.get("motivos", "")) == (e["confianza"], e["motivos"]), e["sku"]
        for columna in NUMERICAS:
            valor = Fraction(e[columna]) if e[columna] else None
            assert r.get(columna) == valor, (e["sku"], columna)


def test_demo_vn2_conteos():
    resultado = ejecutar(RAIZ / "datos/demo", 7)
    assert Counter(r["estado"] for r in resultado.values()) == {
        "Riesgo alto": 152, "Riesgo medio": 223, "Depende del tránsito": 53,
        "Normal": 145, "Posible sobrestock": 23, "Sin demanda reciente": 3}


def test_orden_del_archivo_no_cambia_el_resultado():
    inventario = oraculo.leer(CASOS / "semanal/inventario.csv")
    demanda = oraculo.leer(CASOS / "semanal/demanda.csv")
    assert oraculo.calcular(inventario, demanda, 7) == oraculo.calcular(inventario[::-1], demanda[::-1], 7)


def test_anomalias_quedan_como_datos_insuficientes():
    resultado = ejecutar(RAIZ / "datos/anomalias", 7)
    demo = ejecutar(RAIZ / "datos/demo", 7)
    alteradas = {(f["sku"], f["ubicacion"])
                 for f in oraculo.leer(RAIZ / "datos/anomalias/anomalias_inyectadas.csv")}
    assert len(alteradas) == 8 and len(resultado) == 40
    for clave, r in resultado.items():
        if clave in alteradas:
            assert r["estado"] == "Datos insuficientes", clave
        else:
            assert r["estado"] == demo[clave]["estado"], clave
