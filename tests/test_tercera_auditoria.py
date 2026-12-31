"""Pruebas de REG-06, REG-07 y OBS-01, de la tercera auditoría externa."""

import random
from datetime import date, timedelta
from fractions import Fraction

import pandas as pd
import pytest

from stock_health import Parametros, analizar
from stock_health.red import ReglasTraslado, planificar, repartir
from stock_health.validacion import DECIMALES, MAXIMO, millonesimas
from tests import oraculo, oraculo_red
from tests.test_segunda_auditoria import comprobar_red

UNIDAD = 10**DECIMALES
CORTE = date(2024, 4, 14)


def texto(n):
    """Un número entero de millonésimas, escrito como en un CSV."""
    return f"{n // UNIDAD}.{n % UNIDAD:06d}"


def una_tienda(stock, demanda, plazo=1):
    dem = "".join(f"A,B,{CORTE - timedelta(days=i)},{demanda}\n" for i in range(91))
    return analizar(f"sku,tienda,fecha_corte,stock_fisico,lead_time_dias\nA,B,{CORTE},{stock},{plazo}\n".encode(),
                    f"sku,tienda,fecha,cantidad\n{dem}".encode(), Parametros(1, 0, 0))


@pytest.mark.parametrize("bajo_el_maximo", range(20))
def test_reg06_stock_igual_al_objetivo_cerca_del_maximo(bajo_el_maximo):
    cantidad = texto(MAXIMO * UNIDAD - bajo_el_maximo)
    a = una_tienda(cantidad, cantidad)
    f, s = a.resultado.iloc[0], planificar(a.resultado, a.parametros).por_sku.iloc[0]
    assert (f.estado, f.faltante, f.exceso, s.faltan, s.necesidad_neta) == ("Riesgo alto", 0, 0, 0, 0)


def test_una_cantidad_leida_se_convierte_sin_perder_millonesimas():
    azar = random.Random(0)
    tope = MAXIMO * UNIDAD
    enteros = [*range(tope - 5000, tope + 1), *(azar.randint(0, tope) for _ in range(20000))]
    assert millonesimas(pd.Series([float(texto(n)) for n in enteros])).tolist() == enteros


@pytest.mark.parametrize("cantidad, valida", [
    ("1000000000.00000001", False), ("1000000000." + "0" * 40 + "1", False), ("1000000000", True),
    ("1000000000.0", True), ("999999999.9999999", True), ("-0." + "0" * 400 + "1", False), ("-0", True)])
def test_reg07_los_limites_se_revisan_sobre_el_texto(cantidad, valida):
    for a in (una_tienda(cantidad, 7), una_tienda(7, cantidad)):
        assert (a.resultado["estado"].iloc[0] != "Datos insuficientes") == valida


def test_obs01_el_reparto_no_inventa_empates():
    """B tiene una millonésima menos sobre un objetivo de mil millones: recibe la única unidad."""
    objetivo = MAXIMO * UNIDAD
    assert repartir(1, [objetivo - UNIDAD + 1, objetivo - UNIDAD], [objetivo] * 2, [1, 1], UNIDAD) == [0, 1]
    assert repartir(1, [objetivo - UNIDAD] * 2, [objetivo] * 2, [1, 1], UNIDAD) == [1, 0]  # empate real


@pytest.mark.parametrize("semilla", range(40))
def test_reparto_exacto_con_porcentajes_casi_iguales(semilla):
    azar = random.Random(semilla)
    cortos = []
    for j in range(azar.randint(2, 7)):
        objetivo = azar.choice([3, 40, 10**6, 10**9]) * UNIDAD + azar.randint(0, 3)
        falta = azar.randint(1, 30)
        posicion = objetivo - falta * UNIDAD + azar.randint(0, 2)
        cortos.append((j, posicion, objetivo, falta))
    unidades = azar.randint(1, sum(c[3] for c in cortos))
    dado = repartir(unidades, *([c[k] for c in cortos] for k in (1, 2, 3)), UNIDAD)
    control = [(j, Fraction(p, UNIDAD), Fraction(o, UNIDAD), f) for j, p, o, f in cortos]
    assert dado == list(oraculo_red.reparto(unidades, control).values())


@pytest.mark.parametrize("largo", [1, 7])
@pytest.mark.parametrize("semilla", range(12))
def test_cerca_del_maximo_todo_coincide_con_fracciones_exactas(semilla, largo):
    """Ventas distintas cada período, con 6 decimales; stocks a millonésimas de un límite."""
    azar = random.Random(semilla)
    margen, ciclo = azar.choice([(0, 0), (7, 30)])
    inv, dem = [], []
    for k in range(6):
        for t in range(azar.randint(1, 5)):
            base = {"sku": str(k), "ubicacion": str(t)}
            techo = azar.choice([MAXIMO * UNIDAD, MAXIMO * UNIDAD // 60, 10 * UNIDAD])
            ventas, dias = [], 0
            for i in range(91 // largo):
                sin_stock = i > 3 and azar.random() < 0.15
                ventas.append(0 if sin_stock else techo - azar.randint(0, 999_999))
                dias += 0 if sin_stock else largo
                dem.append(base | {"fecha": str(CORTE - timedelta(days=largo * (i + 1) - 1)), "cantidad": texto(ventas[-1]),
                                   "sin_stock": "si" if sin_stock else "no"})
            plazo = azar.choice([1, 2, 14])
            limite = sum(ventas) * (plazo + azar.choice([0, margen, margen + ciclo])) // dias
            stock = min(MAXIMO * UNIDAD, max(0, limite + azar.choice([0, 0, UNIDAD, -UNIDAD]) + azar.randint(-1, 1)))
            transito = azar.choice([0, 0, MAXIMO * UNIDAD - azar.randint(0, 9)])
            inv.append(base | {"fecha_corte": str(CORTE), "stock_fisico": texto(stock), "stock_comprometido": "0",
                               "en_transito": texto(transito), "lead_time_dias": str(plazo)})
    a = analizar(pd.DataFrame(inv).to_csv(index=False).encode(), pd.DataFrame(dem).to_csv(index=False).encode(),
                 Parametros(largo, margen, ciclo))
    control = oraculo.calcular(inv, dem, largo, margen, ciclo)
    for f in a.resultado.itertuples():
        c = control[f.sku, f.ubicacion]
        assert (f.estado, f.motivos_confianza) == (c["estado"], c["motivos"])
        assert (f.faltante, f.exceso) == (float(c["faltante"]), float(c["exceso"]))  # sin tolerancia
        assert pd.isna(f.prioridad) if c.get("prioridad") is None else f.prioridad == c["prioridad"]
    if (margen, ciclo) == (7, 30):  # los criterios con que trabaja el control de la red
        for tiendas in ("01234", "024"):
            for resguardo, exige in ((0, True), (0, False), (15, True)):
                comprobar_red(a, inv, control, tiendas, resguardo, exige)


@pytest.mark.parametrize("crear", [lambda: Parametros(7, 7.5), lambda: Parametros(7, 7, 1.5), lambda: ReglasTraslado(2.5)])
def test_los_dias_deben_ser_enteros(crear):
    with pytest.raises(ValueError, match="entero"):
        crear()
