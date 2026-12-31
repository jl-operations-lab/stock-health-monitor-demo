"""Comprueba la Vista de red con ejemplos a mano, el cálculo de control y casos aleatorios."""

import io
import random
from collections import Counter
from fractions import Fraction
from math import floor
from pathlib import Path

import pandas as pd
import pytest

from stock_health import Parametros, analizar
from stock_health.exportacion import red_a_excel
from stock_health.red import (
    SIN_ENTERO,
    ReglasTraslado,
    cota_movimientos,
    emparejar,
    planificar,
    repartir,
    trasladable,
)
from tests import oraculo, oraculo_red

DEMO = Path(__file__).resolve().parent.parent / "datos/demo"
INV = "sku,tienda,fecha_corte,stock_fisico,stock_comprometido,en_transito,lead_time_dias\n"

REGLAS = ReglasTraslado()


def red_de(tiendas, reglas=REGLAS, lead=14):
    """`tiendas` es {nombre: (stock, tránsito, demanda por semana)}, con margen 7 y ciclo 30."""
    inv = "".join(f"A,{t},2024-04-14,{s},0,{tr},{lead}\n" for t, (s, tr, _) in tiendas.items())
    semanas = [f"{f:%Y-%m-%d}" for f in pd.date_range("2024-01-15", periods=13, freq="7D")]
    dem = "".join(f"A,{t},{f},{v}\n" for t, (_, _, v) in tiendas.items() for f in semanas)
    a = analizar((INV + inv).encode(), ("sku,tienda,fecha,cantidad\n" + dem).encode(), Parametros(7))
    red = planificar(a.resultado, a.parametros, reglas)
    return red.por_sku.iloc[0], {(f.desde, f.hacia): f.unidades for f in red.traslados.itertuples()}


# Objetivo: 21 días. Con 7 unidades por semana, d = 1 y el objetivo son 21 unidades.

def test_el_planner_lo_resuelve_todo():
    s, t = red_de({"Norte": (6, 0, 7), "Sur": (60, 0, 7)})
    assert (s.faltan, s.traslado, s.pendiente, s.necesidad_neta) == (15, 15, 0, 0)
    assert t == {("Sur", "Norte"): 15} and s.lectura == "Trasladar"
    assert s.tope_sin_sobrestock == 2 * 51 - 66


def test_solo_se_resuelve_comprando():
    s, t = red_de({"Norte": (6, 0, 7), "Sur": (11, 0, 7)})
    assert (s.faltan, s.traslado, s.necesidad_neta) == (25, 0, 25) and not t and s.lectura == "Evaluar compra"


def test_reparte_parejo_cuando_no_alcanza():
    """Sur puede ceder 9. Norte tiene 3 días y Centro 8: se nivelan en 10 días, no se llena uno solo."""
    s, t = red_de({"Norte": (3, 0, 7), "Centro": (8, 0, 7), "Sur": (30, 0, 7)})
    assert t == {("Sur", "Norte"): 7, ("Sur", "Centro"): 2}
    assert (s.faltan, s.traslado, s.pendiente, s.necesidad_neta) == (31, 9, 22, 22)


def test_ejemplo_de_la_pagina_de_metodo():
    """Los números que la aplicación explica paso a paso salen del cálculo real."""
    inv = INV + "A,T,2024-04-14,40,10,10,14\n"
    dem = "sku,tienda,fecha,cantidad\n" + "".join(
        f"A,T,{f:%Y-%m-%d},14\n" for f in pd.date_range("2024-01-15", periods=13, freq="7D"))
    f = analizar(inv.encode(), dem.encode(), Parametros(7)).resultado.iloc[0]
    assert (f.demanda_diaria, f.disponible, f.posicion, f.cobertura_posicion, f.faltante) == (2, 30, 40, 20, 2)
    assert f.estado == "Riesgo medio"


def test_descarga_de_la_red():
    a = analizar(DEMO / "inventario.csv", DEMO / "demanda.csv", Parametros(7))
    red = planificar(a.resultado, a.parametros)
    libro = red_a_excel(red, a.parametros, REGLAS, "prueba", a.fecha_corte)
    hojas = pd.read_excel(io.BytesIO(libro), sheet_name=None)
    assert hojas["Traslados"]["unidades"].sum() == 29 and len(hojas["Red por SKU"]) == 297


def test_el_origen_no_queda_dependiendo_del_transito():
    """Sur tiene 40 unidades en total, pero solo 16 en mano: puede ceder 2 y no 19."""
    tiendas = {"Norte": (6, 0, 7), "Sur": (16, 24, 7)}
    s, t = red_de(tiendas)
    assert t == {("Sur", "Norte"): 2} and s.lectura == "Trasladar y revisar unidades protegidas"
    assert red_de(tiendas, ReglasTraslado(exige_disponible=False))[1] == {("Sur", "Norte"): 15}
    assert red_de({"Norte": (6, 0, 7), "Sur": (30, 0, 7)}, ReglasTraslado(resguardo_dias=5))[1] == {
        ("Sur", "Norte"): 4}


def test_sobrestock_de_red():
    s, _ = red_de({"Norte": (70, 0, 7), "Sur": (52, 0, 7)})
    assert s.exceso_red == pytest.approx(20) and s.lectura == "Sobra en la red" and s.tope_sin_sobrestock == 0


def test_datos_insuficientes_quedan_fuera_y_se_cuentan():
    a = analizar(DEMO.parent / "anomalias/inventario.csv", DEMO.parent / "anomalias/demanda.csv", Parametros(7))
    red = planificar(a.resultado, a.parametros)
    malos = a.resultado[a.resultado["estado"] == "Datos insuficientes"]
    assert red.por_sku["lugares"].sum() == len(a.resultado) - len(malos)
    vacio = planificar(malos, a.parametros)
    assert vacio.por_sku.empty and vacio.traslados.empty


@pytest.mark.parametrize("resguardo", [0, 7, 30])
@pytest.mark.parametrize("exige", [True, False])
def test_vn2_coincide_con_el_control(resguardo, exige):
    inventario = oraculo.leer(DEMO / "inventario.csv")
    control = oraculo_red.lugares(
        inventario, oraculo.calcular(inventario, oraculo.leer(DEMO / "demanda.csv"), 7),
        resguardo=resguardo, exige_disponible=exige)
    a = analizar(DEMO / "inventario.csv", DEMO / "demanda.csv", Parametros(7))
    reglas = ReglasTraslado(resguardo, exige)
    red = planificar(a.resultado, a.parametros, reglas)
    recibido, enviado = Counter(), Counter()
    for f in red.traslados.itertuples():
        recibido[f.sku, f.hacia] += f.unidades
        enviado[f.sku, f.desde] += f.unidades
    for s in red.por_sku.itertuples():
        filas = control[s.sku]
        faltan, sobran = sum(f[5] for f in filas), sum(f[6] for f in filas)
        neta = sum(f[3] - f[2] for f in filas)
        assert (s.faltan, s.traslado) == (faltan, min(faltan, sobran))
        existen = sum(max(0, floor(f[2] - f[3])) for f in filas)  # enteras y sobre el objetivo, con tránsito
        assert s.protegido == min(faltan, existen) - min(faltan, sobran)
        assert 0 <= s.redondeo == faltan - min(faltan, existen) - s.necesidad_neta < len(filas)
        assert s.necesidad_neta == max(0, -(-neta // 1)) <= s.pendiente or not neta > 0
        cortos = sorted((f[0], f[2], f[3], f[5]) for f in filas if f[5])
        esperado = ({c[0]: c[3] for c in cortos} if sobran >= faltan else oraculo_red.reparto(sobran, cortos))
        assert {c[0]: recibido[s.sku, c[0]] for c in cortos} == esperado, s.sku
        for f in filas:
            assert enviado[s.sku, f[0]] <= f[6]
    assert trasladable(a.resultado, a.parametros, reglas) == red.traslados["unidades"].sum()


def test_vn2_cifras_publicadas():
    a = analizar(DEMO / "inventario.csv", DEMO / "demanda.csv", Parametros(7))
    red = planificar(a.resultado, a.parametros)
    s = red.por_sku
    assert (s["faltan"].sum(), s["necesidad_neta"].sum(), s["traslado"].sum()) == (1298, 1141, 29)
    assert (s["protegido"].sum(), s["redondeo"].sum(), (s["rango_compra"] == SIN_ENTERO).sum()) == (30, 98, 0)
    assert len(red.traslados) == s["movimientos"].sum() == 21 and s["minimo_demostrado"].all()
    assert [trasladable(a.resultado, a.parametros, ReglasTraslado(g, False)) for g in (0, 7, 14, 30)] == [59, 45, 20, 5]


def comprobar_plan(movimientos, oferta, demanda):
    assert all(u > 0 for *_, u in movimientos) and len({m[:2] for m in movimientos}) == len(movimientos)
    for j, falta in enumerate(demanda):
        assert sum(u for _, k, u in movimientos if k == j) == falta
    for i, hay in enumerate(oferta):
        assert sum(u for k, _, u in movimientos if k == i) <= hay


@pytest.mark.parametrize("semilla", range(150))
def test_minimo_de_movimientos_contra_fuerza_bruta(semilla):
    azar = random.Random(semilla)
    oferta = [azar.randint(1, 9) for _ in range(azar.randint(1, 4))]
    demanda = [azar.randint(1, 9) for _ in range(azar.randint(1, 3))]
    if semilla % 2 or sum(demanda) > sum(oferta):  # la mitad agota todos los orígenes
        cortes = sorted(azar.sample(range(1, sum(oferta)), min(len(demanda), sum(oferta)) - 1))
        demanda = [b - a for a, b in zip([0, *cortes], [*cortes, sum(oferta)], strict=True)]
    movimientos, demostrado = emparejar(oferta, demanda)
    comprobar_plan(movimientos, oferta, demanda)
    minimo = oraculo_red.minimo_movimientos(oferta, demanda)
    assert demostrado and len(movimientos) == minimo >= cota_movimientos(oferta, demanda)


def test_caso_grande_no_afirma_un_minimo_sin_demostrarlo():
    azar = random.Random(1)
    sin_demostrar = 0
    for _ in range(30):
        oferta = [azar.randint(5, 60) for _ in range(20)]
        cortes = sorted(azar.sample(range(1, sum(oferta)), 17))
        demanda = [b - a for a, b in zip([0, *cortes], [*cortes, sum(oferta)], strict=True)]
        movimientos, demostrado = emparejar(oferta, demanda)
        comprobar_plan(movimientos, oferta, demanda)
        assert demostrado == (len(movimientos) == cota_movimientos(oferta, demanda))
        sin_demostrar += not demostrado
    assert sin_demostrar


@pytest.mark.parametrize("semilla", range(40))
def test_reparto_igual_al_de_unidad_por_unidad(semilla):
    azar = random.Random(semilla)
    cortos = []
    for j in range(azar.randint(1, 8)):
        objetivo = azar.randint(5, 400)
        if semilla % 4 == 0 and j < 2:
            objetivo = 0  # sin demanda, pero con más comprometido que stock
        posicion = azar.randint(-5, objetivo - 1)
        cortos.append((j, posicion, objetivo, objetivo - posicion))
    unidades = azar.randint(1, sum(c[3] for c in cortos))
    dado = repartir(unidades, *([c[k] for c in cortos] for k in (1, 2, 3)))
    assert dado == list(oraculo_red.reparto(unidades, cortos).values())
    assert Fraction(sum(dado)) == unidades
