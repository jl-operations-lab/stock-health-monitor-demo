"""Pruebas de los errores de la auditoría externa del 30-12-2026.

SW-10, la memoria separada por sesión, no está aquí: se comprobó con dos sesiones de una página mínima que usa el mismo
mecanismo de Streamlit.
"""

import io
from pathlib import Path

import openpyxl
import pandas as pd
import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from stock_health import ErrorArchivo, Parametros, analizar, calculos
from stock_health.exportacion import a_csv, a_excel, red_a_excel
from stock_health.red import SIN_ENTERO, ReglasTraslado, planificar, trasladable
from stock_health.resumen import cruce

RAIZ = Path(__file__).resolve().parent.parent
SEMANAS = [f"{f:%Y-%m-%d}" for f in pd.date_range("2024-01-15", periods=13, freq="7D")]
INV = "sku,tienda,fecha_corte,stock_fisico,stock_comprometido,en_transito,lead_time_dias,unidad"


def analisis(lugares, extra="", encabezado=INV, cola=""):
    """`lugares` es {tienda: (físico, comprometido, tránsito, unidad, ventas)}; ventas es un número por semana o una lista.

    El corte es el 14-04-2024 y el lead time, 14 días. Con 7 unidades por semana, el objetivo es 21.
    """
    inv = "".join(f"A,{t},2024-04-14,{f},{c},{tr},14,{u}{cola}\n" for t, (f, c, tr, u, _) in lugares.items())
    dem = "".join(f"A,{t},{s},{v}\n" for t, (*_, ventas) in lugares.items()
                  for s, v in zip(SEMANAS, ventas if isinstance(ventas, list) else [ventas] * 13, strict=False))
    return analizar(f"{encabezado}\n{inv}".encode(), f"sku,tienda,fecha,cantidad\n{dem}{extra}".encode(), Parametros(7))


def red_de(lugares):
    a = analisis(lugares)
    red = planificar(a.resultado, a.parametros)
    return red, {(f.desde, f.hacia): f.unidades for f in red.traslados.itertuples()}


UNA_VENTA = [1] + [0] * 12  # objetivo de 21 / 91 = 0,231 unidades


def libro_de(contenido):
    return openpyxl.load_workbook(io.BytesIO(contenido))


def sin_formulas(contenido):
    return all(celda.data_type != "f" for hoja in libro_de(contenido) for fila in hoja for celda in fila)


def test_sw01_faltante_sin_demanda_no_divide_por_cero():
    """Norte debe 3 unidades ya comprometidas y no vende: su objetivo es 0. Eso se cubre antes que el resto."""
    red, traslados = red_de({"Norte": (0, 3, 0, "u", 0), "Origen": (23, 0, 0, "u", 7), "Sur": (0, 0, 0, "u", 7)})
    s = red.por_sku.iloc[0]
    assert traslados == {("Origen", "Norte"): 2} and (s.faltan, s.traslado, s.necesidad_neta) == (24, 2, 22)
    _, traslados = red_de({"Norte": (0, 3, 0, "u", 0), "Origen": (30, 0, 0, "u", 7), "Sur": (0, 0, 0, "u", 7)})
    assert traslados == {("Origen", "Norte"): 3, ("Origen", "Sur"): 6}


def test_sw02_filtros_sin_interseccion_muestran_un_aviso():
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
    tiendas, categorias = app.sidebar.multiselect
    tiendas.set_value(["61"])
    categorias.set_value(["59"])
    app.run()
    assert not app.exception and sum("Ningún SKU cumple todos los filtros" in x.value for x in app.info) == 3


@pytest.mark.parametrize("inicio", ["=", "+", "-", "@"])
def test_sw03_ningun_texto_llega_a_excel_como_formula(inicio):
    malo = f"{inicio}1+1"
    a = analisis({malo: (60, 0, 0, malo, 7), "Sur": (6, 0, 0, malo, 7)})
    red = planificar(a.resultado, a.parametros)
    libro = red_a_excel(red, a.parametros, ReglasTraslado(), malo, a.fecha_corte, {"Tienda": [malo], "Categoría": [malo]})
    assert sin_formulas(libro) and sin_formulas(a_excel(a.resultado, a.problemas, a.parametros, malo, a.fecha_corte))
    valores = dict(libro_de(libro)["Parámetros"].iter_rows(values_only=True))
    assert valores["Filtro: Tienda"] == valores["Origen de los datos"] == "'" + malo


def test_sw04_no_traslada_ni_suma_unidades_distintas():
    lugares = {"Norte": (0, 0, 0, "kg", 7), "Sur": (60, 0, 0, "cajas", 7)}
    a = analisis(lugares)
    red = planificar(a.resultado, a.parametros)
    assert red.por_sku.empty and red.traslados.empty and red.excluidos == ["A"]
    assert trasladable(a.resultado, a.parametros, ReglasTraslado()) == 0
    aviso = a.problemas[a.problemas["columna"] == "unidad"].iloc[0]
    assert (aviso["sku"], aviso["gravedad"]) == ("A", "aviso") and "(kg, cajas)" in aviso["problema"]
    assert pd.isna(cruce(a.resultado, "sku")["faltante"].iloc[0])
    assert "Datos insuficientes" not in set(a.resultado["estado"])  # cada tienda por separado sí es válida


@pytest.mark.parametrize("norte, sur, compatibles", [("kg", " KG", True), ("", "", True), ("kg", "", False)])
def test_sw04_formas_de_escribir_la_unidad(norte, sur, compatibles):
    red, traslados = red_de({"Norte": (6, 0, 0, norte, 7), "Sur": (60, 0, 0, sur, 7)})
    assert bool(traslados) == compatibles == (not red.excluidos)


def test_sw05_caracter_de_control_se_rechaza_e_indica_donde():
    with pytest.raises(ErrorArchivo, match="inventario, fila 2, columna tienda: hay un carácter de control"):
        analisis({"N\x01": (1, 0, 0, "u", 7)})


def test_sw06_un_registro_futuro_no_cambia_el_calendario():
    a = analisis({"Norte": (300, 0, 0, "u", 7)}, extra="A,Norte,2024-04-16,5\n")  # martes, después del corte
    assert a.resultado["demanda_diaria"].tolist() == [1]
    assert "filas ignoradas: 1" in " ".join(a.problemas["problema"])


def test_sw07_columnas_con_nombres_internos_no_interfieren():
    limpio = analisis({"Norte": (6, 0, 0, "u", 7)})
    a = analisis({"Norte": (6, 0, 0, "u", 7)}, encabezado=INV + ",_fila,errores", cola=",99,x")
    pd.testing.assert_frame_equal(a.resultado, limpio.resultado)
    a = analizar(f"{INV},_fila\nA,B,2024-04-14,1,0,0,,u,99\n".encode(), b"sku,tienda,fecha,cantidad\nA,B,2024-04-08,1\n",
                 Parametros(7))
    assert a.problemas[["fila", "columna"]].head(1).to_numpy().tolist() == [[2, "lead_time_dias"]]


@pytest.mark.parametrize("stock, falta", [("20.9999999", 0), ("20.99999", 1)])
def test_sw08_la_red_y_la_tienda_usan_la_misma_precision(stock, falta):
    a = analisis({"Norte": (stock, 0, 0, "u", 7), "Sur": (21, 0, 0, "u", 7)})
    s = planificar(a.resultado, a.parametros).por_sku.iloc[0]
    assert s.faltan == falta == int((a.resultado["faltante"] > 0).sum())


@pytest.mark.parametrize("cantidad", ["1000000001", "9" * 25, "9" * 400])
def test_sw09_cantidades_fuera_de_rango_son_un_error_de_datos(cantidad):
    for a in (analisis({"Norte": (cantidad, 0, 0, "u", 7)}), analisis({"Norte": (1, 0, 0, "u", cantidad)})):
        assert a.resultado["estado"].tolist() == ["Datos insuficientes"]
        assert "supera el máximo admitido: 1.000.000.000" in a.problemas["problema"].iloc[0]


def test_sw09_el_maximo_admitido_no_desborda():
    red, _ = red_de({t: (0, 0, 0, "u", 10**9) for t in ("Norte", "Sur")})
    s = red.por_sku.iloc[0]
    assert s.faltan == s.necesidad_neta == 6 * 10**9


def test_sw11_la_descarga_de_red_registra_todos_los_filtros():
    a = analisis({"Norte": (6, 0, 0, "u", 7), "Sur": (60, 0, 0, "u", 7)})
    red = planificar(a.resultado, a.parametros)
    libro = red_a_excel(red, a.parametros, ReglasTraslado(), "x", a.fecha_corte, {"Tienda": ["Norte", "Sur"], "Categoría": ["40"]})
    valores = dict(libro_de(libro)["Parámetros"].iter_rows(values_only=True))
    assert (valores["Filtro: Tienda"], valores["Filtro: Categoría"]) == ("Norte, Sur", "40")


def test_sw12_csv_para_excel_en_chile():
    a = analisis({"Norte": ("6.5", 0, 0, "u", 7)})
    contenido = a_csv(a.resultado, "tienda", regional=True)
    assert ";6,5;" in contenido.decode("utf-8-sig")
    regional = pd.read_csv(io.BytesIO(contenido), sep=";", decimal=",")
    pd.testing.assert_frame_equal(regional, pd.read_csv(io.BytesIO(a_csv(a.resultado, "tienda"))))


def test_mod01_el_redondeo_no_se_presenta_como_stock():
    """Dos tiendas sin stock ni tránsito, con 1 venta en 91 días: no hay ninguna unidad que mover ni que proteger."""
    s = red_de({t: (0, 0, 0, "u", UNA_VENTA) for t in ("Norte", "Sur")})[0].por_sku.iloc[0]
    assert (s.faltan, s.traslado, s.necesidad_neta, s.protegido, s.redondeo) == (2, 0, 1, 0, 1)


def test_mod01_lo_protegido_si_existe():
    """Sur tiene 40 unidades, pero solo 16 en mano: cede 2 y conserva 13 que Norte necesita."""
    s = red_de({"Norte": (6, 0, 0, "u", 7), "Sur": (16, 0, 24, "u", 7)})[0].por_sku.iloc[0]
    assert (s.faltan, s.traslado, s.necesidad_neta, s.protegido, s.redondeo) == (15, 2, 0, 13, 0)


def test_mod02_se_avisa_si_ninguna_cantidad_entera_cumple_ambos_criterios():
    """La red necesita 0,231 y su límite es 0,560: una unidad cubre lo que falta, pero pasa el límite."""
    s = red_de({"Norte": (0, 0, 0, "u", UNA_VENTA), "Sur": (0, 0, 0, "u", 0)})[0].por_sku.iloc[0]
    assert (s.necesidad_neta, s.tope_sin_sobrestock, s.rango_compra) == (1, 0, SIN_ENTERO)


ALERTAS = {
    "MOD-03": ((1, 0, 20, "u", 7), "Riesgo medio", calculos.AGOTA_ANTES),
    "MOD-04": ((0, 0, 0, "u", 0), "Sin demanda reciente", calculos.SIN_FISICO),
    "MOD-05": ((10, 30, 0, "u", 7), "Sin disponible", calculos.SOBRECOMPROMETIDO),
    "sin alertas": ((300, 0, 5, "u", 7), "Posible sobrestock", ""),
    "tránsito con stock suficiente": ((15, 0, 20, "u", 7), "Normal", ""),
}


@pytest.mark.parametrize("caso", ALERTAS)
def test_alertas_que_el_estado_no_muestra(caso):
    datos, estado, alerta = ALERTAS[caso]
    f = analisis({"Norte": datos}).resultado.iloc[0]
    assert (f.estado, f.alertas) == (estado, alerta)


@pytest.mark.parametrize("semanas, alerta", [(13, ""), (10, ""), (9, calculos.SIN_REGISTROS)])
def test_mod06_avisa_si_los_registros_son_antiguos(semanas, alerta):
    a = analisis({"Norte": (300, 0, 0, "u", [7] * semanas), "Sur": (300, 0, 0, "u", 7)})
    f = a.resultado.iloc[0]
    assert f.alertas == alerta and f"{f.ultimo_registro:%Y-%m-%d}" == SEMANAS[semanas - 1]


def test_mod06_un_unico_registro_de_hace_meses():
    a = analisis({"Norte": (300, 0, 0, "u", []), "Sur": (300, 0, 0, "u", 7)}, extra="A,Norte,2023-10-02,5\n")
    f = a.resultado.iloc[0]
    assert (f.estado, f.alertas) == ("Sin demanda reciente", calculos.SIN_REGISTROS)


def test_la_interfaz_muestra_unidades_incompatibles_y_alertas(monkeypatch):
    """Recorre las vistas con datos que activan todos los avisos nuevos."""
    a = analisis({"Norte": (0, 3, 0, "kg", 0), "Sur": (1, 0, 20, "cajas", 7)})
    b = analisis({"Norte": (0, 3, 0, "u", 0), "Origen": (23, 0, 0, "u", 7), "Sur": (0, 0, 0, "u", 7)})
    c = analisis({"Norte": (0, 0, 0, "u", UNA_VENTA), "Sur": (0, 0, 0, "u", 0)})
    esperados = ("unidad de medida", "", "ninguna cantidad entera")
    for datos, esperado in zip((a, b, c), esperados, strict=True):
        st.cache_data.clear()
        monkeypatch.setattr("stock_health.analizar", lambda *_, d=datos: d)
        app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=60).run()
        assert not app.exception
        assert esperado in " ".join(x.value for x in app.warning)
        assert any("Otras alertas" in x.value for x in app.markdown)
    st.cache_data.clear()
