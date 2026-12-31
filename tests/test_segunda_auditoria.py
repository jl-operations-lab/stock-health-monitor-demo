"""Pruebas de los hallazgos REG-01 a REG-05 de la segunda auditoría externa."""

import io
import random
from fractions import Fraction
from math import ceil, floor
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from stock_health import Parametros, analizar, calculos
from stock_health.exportacion import a_csv, red_a_excel
from stock_health.red import HAY_RANGO, SIN_ENTERO, YA_SOBRA, ReglasTraslado, planificar, trasladable
from stock_health.resumen import cruce
from tests import oraculo, oraculo_red

RAIZ = Path(__file__).resolve().parent.parent
INV = "sku,tienda,fecha_corte,stock_fisico,stock_comprometido,en_transito,lead_time_dias,unidad\n"
SEMANAS = [f"{f:%Y-%m-%d}" for f in pd.date_range("2024-01-15", periods=13, freq="7D")]


def analisis(filas, ventas=7):
    """`filas` es [(tienda, físico, lead time, unidad)]. Vende lo mismo cada semana en todas las tiendas."""
    inv = INV + "".join(f"A,{t},2024-04-14,{f},0,0,{plazo},{u}\n" for t, f, plazo, u in filas)
    dem = "sku,tienda,fecha,cantidad\n" + "".join(
        f"A,{t},{s},{ventas}\n" for t in dict.fromkeys(f[0] for f in filas) for s in SEMANAS)
    return analizar(inv.encode(), dem.encode(), Parametros(7))


def fila_de_red(a):
    return planificar(a.resultado, a.parametros).por_sku.iloc[0]


# REG-01

@pytest.mark.parametrize("plazo, faltan, neta", [("21.000001", 8, 5), ("14.000001", 4, 1), ("14", 0, 0)])
def test_reg01_ejemplos_del_informe(plazo, faltan, neta):
    """A cada tienda le falta un poco más de 1 unidad, un poco más de 0 o nada. Con el cálculo exacto, eso es 2, 1 o 0."""
    a = analisis([(t, 3, plazo, "u") for t in "ABCD"], ventas=1)
    s = fila_de_red(a)
    assert (s.faltan, s.necesidad_neta, s.protegido, s.redondeo) == (faltan, neta, 0, faltan - neta)
    assert (a.resultado["faltante"] > 0).all() == (faltan > 0)  # la tienda y la red dicen lo mismo


def datos_al_borde(azar):
    """Stocks a una millonésima de los límites, decimales incómodos y semanas excluidas, que cambian el divisor."""
    inv, dem = [], []
    for k in range(12):
        for t in range(azar.randint(1, 6)):
            base = {"sku": f"{k:02}", "ubicacion": str(t)}
            venta = azar.choice(["0", "0.000001", "0.1", "0.333333", "1", "1", "7", "13", "1000000"])
            plazo = azar.choice(["0.5", "1", "14", "14.000001", "21.000001", "33.333333"])
            limite = Fraction(venta) / 7 * (Fraction(plazo) + azar.choice([0, 7, 37]))
            corrido = max(Fraction(0), limite + azar.choice([-1, 0, 0, 1]) + Fraction(azar.randint(-2, 2), 10**6))
            inv.append(base | {"fecha_corte": "2024-04-14", "lead_time_dias": plazo,
                               "stock_fisico": f"{round(corrido * 10**6) / 10**6:.6f}",
                               "stock_comprometido": azar.choice(["0", "0", "0.1", "3"]),
                               "en_transito": azar.choice(["0", "0", "0.7", "5"])})
            excluidas = azar.sample(range(1, 13), azar.choice([0, 0, 1, 2, 5]))
            dem += [base | {"fecha": f, "cantidad": venta, "sin_stock": "si" if i in excluidas else "no"}
                    for i, f in enumerate(SEMANAS)]
    return inv, dem


def comprobar_red(a, inv, control, tiendas, resguardo, exige):
    """Contrasta cada SKU con fracciones exactas: componentes, invariantes, capacidad de compra y reparto."""
    r = a.resultado[a.resultado["ubicacion"].isin(list(tiendas))]
    filas = oraculo_red.lugares([f for f in inv if f["ubicacion"] in tiendas], control,
                                resguardo=resguardo, exige_disponible=exige)
    reglas = ReglasTraslado(resguardo, exige)
    red = planificar(r, a.parametros, reglas)
    recibido = red.traslados.groupby(["sku", "hacia"])["unidades"].sum().to_dict()
    assert set(red.por_sku["sku"]) == set(filas)
    for s in red.por_sku.itertuples():
        suyas = filas[s.sku]
        faltan, sobran = sum(f[5] for f in suyas), sum(f[6] for f in suyas)
        enteras = min(faltan, sum(max(0, floor(f[2] - f[3])) for f in suyas))
        neta = max(0, ceil(sum(f[3] - f[2] for f in suyas)))
        capacidad = sum(f[4] - f[2] for f in suyas)
        assert (s.faltan, s.traslado, s.necesidad_neta, s.protegido, s.redondeo) == (
            faltan, min(faltan, sobran), neta, enteras - min(faltan, sobran), faltan - enteras - neta)
        assert s.faltan == s.traslado + s.necesidad_neta + s.protegido + s.redondeo
        assert min(s.traslado, s.necesidad_neta, s.protegido, s.redondeo) >= 0
        assert s.tope_sin_sobrestock == max(0, floor(capacidad))
        assert s.rango_compra == (YA_SOBRA if capacidad < 0 else SIN_ENTERO if neta > floor(capacidad) else HAY_RANGO)
        if min(faltan, sobran) <= 5000:  # el control reparte de a una unidad
            cortos = sorted((f[0], f[2], f[3], f[5]) for f in suyas if f[5])
            esperado = {c[0]: c[3] for c in cortos} if sobran >= faltan else oraculo_red.reparto(sobran, cortos)
            assert {c[0]: recibido.get((s.sku, c[0]), 0) for c in cortos} == esperado
    assert red.traslados["unidades"].sum() == red.por_sku["traslado"].sum() == trasladable(r, a.parametros, reglas)


@pytest.mark.parametrize("semilla", range(40))
def test_reg01_la_identidad_se_cumple_con_datos_al_azar(semilla):
    """Compara con fracciones exactas y exige F = T + N + protegidas + redondeo, sin negativos, con y sin filtro."""
    azar = random.Random(semilla)
    inv, dem = datos_al_borde(azar)
    a = analizar(pd.DataFrame(inv).to_csv(index=False).encode(), pd.DataFrame(dem).to_csv(index=False).encode(), Parametros(7))
    control = oraculo.calcular(inv, dem, 7)
    for f in a.resultado.itertuples():
        c = control[f.sku, f.ubicacion]
        assert f.estado == c["estado"]
        assert ((f.faltante > 0), (f.exceso > 0)) == (c["faltante"] > 0, c["exceso"] > 0)
    for tiendas in ("012345", azar.sample("012345", 3)):
        for resguardo, exige in ((0, True), (0, False), (azar.randint(1, 40), True)):
            comprobar_red(a, inv, control, tiendas, resguardo, exige)


# REG-02 y REG-03

@pytest.mark.parametrize("filas", [
    [("A", 0, 14, "kg"), ("B", 60, 14, "kg"), ("C", 60, 14, "cajas")],
    [("A", 0, 14, "kg"), ("B", 60, 14, "kg"), ("C", 60, 14, "kg"), ("C", 60, 14, "cajas")],  # C repetida
    [("A", 0, 14, "kg"), ("B", 60, 14, "kg"), ("C", 60, "", "cajas")],  # C con un error de datos
], ids=["filtro", "fila repetida", "fila con error"])
@pytest.mark.parametrize("tiendas", ["ABC", "AB", "C"])
def test_reg02_reg03_la_exclusion_es_la_misma_en_todo_el_proceso(filas, tiendas):
    a = analisis(filas)
    r = a.resultado[a.resultado["ubicacion"].isin(list(tiendas))]
    red = planificar(r, a.parametros)
    assert red.excluidos == ["A"] and red.por_sku.empty and red.traslados.empty
    assert trasladable(r, a.parametros, ReglasTraslado()) == 0
    assert pd.isna(cruce(r, "sku")["faltante"].iloc[0])
    assert a.problemas.loc[a.problemas["columna"] == "unidad", "sku"].tolist() == ["A"]
    assert pd.read_csv(io.BytesIO(a_csv(r)))["alertas"].str.contains(calculos.UNIDADES).all()
    libro = pd.read_excel(io.BytesIO(red_a_excel(red, a.parametros, ReglasTraslado(), "x", a.fecha_corte)), "Parámetros")
    assert dict(libro.to_numpy())["SKU excluidos por tener distintas unidades de medida"] == "A"


# REG-04

@pytest.mark.parametrize("stock, plazo, problema", [
    ("-0.0000004", 14, "no puede ser negativo"), ("1000000000.0000004", 14, "supera el máximo"),
    (300, "0.0000004", "debe ser mayor que 0"), (300, "-0.0000004", "debe ser mayor que 0")])
def test_reg04_se_valida_el_valor_original(stock, plazo, problema):
    a = analisis([("A", stock, plazo, "u")])
    assert a.resultado["estado"].tolist() == ["Datos insuficientes"] and problema in a.problemas["problema"].iloc[0]


# REG-05

@pytest.mark.parametrize("stock, neta, tope, rango", [
    (100, 0, 0, YA_SOBRA), (51, 0, 0, HAY_RANGO), (50, 0, 2, HAY_RANGO), (0, 42, 102, HAY_RANGO)])
def test_reg05_distingue_el_sobrestock_que_ya_existe(stock, neta, tope, rango):
    """Dos tiendas con venta de 1 por día. El límite es de 51 días en cada una."""
    s = fila_de_red(analisis([("A", stock, 14, "u"), ("B", stock, 14, "u")]))
    assert (s.necesidad_neta, s.tope_sin_sobrestock, s.rango_compra) == (neta, tope, rango)


def test_la_interfaz_explica_exclusiones_filtradas_y_sobrestock(monkeypatch):
    def abrir(datos):
        st.cache_data.clear()
        monkeypatch.setattr("stock_health.analizar", lambda *_: datos)
        return AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()

    app = abrir(analisis([("A", 0, 14, "kg"), ("B", 60, 14, "kg"), ("C", 60, 14, "cajas")]))
    app.sidebar.multiselect[0].set_value(["A", "B"]).run()
    assert not app.exception and any("estén o no en el filtro: A" in x.value for x in app.warning)
    assert any("1 SKU con distintas unidades de medida" in x.value for x in app.markdown)
    app = abrir(analisis([("A", 100, 14, "u"), ("B", 100, 14, "u")]))
    assert not app.exception and any("1 SKU ya superan el límite" in x.value for x in app.caption)
    st.cache_data.clear()
