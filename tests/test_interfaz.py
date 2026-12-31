"""Abre la aplicación sin navegador y comprueba lo que muestra."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from stock_health import Parametros, analizar

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def abrir(origen=None):
    app = AppTest.from_file(APP, default_timeout=60).run()
    if origen:
        app.sidebar.radio[0].set_value(origen).run()
    assert not app.exception
    return app


def metricas(app):
    return {m.label: m.value for m in app.metric}


def test_abre_con_la_demo_sin_preparar_archivos():
    app = abrir()
    assert {k: v for k, v in list(metricas(app).items())[:5]} == {"Sin disponible": "0", "Riesgo alto": "152", "Medio o en tránsito": "276",
                             "Posible sobrestock": "23", "Datos insuficientes": "0"}
    assert "escenario" in app.caption[0].value


def test_demo_con_errores_los_muestra():
    app = abrir("Demostración con errores")
    assert metricas(app)["Datos insuficientes"] == "8"


def test_mis_archivos_pide_los_dos_csv():
    app = abrir("Mis archivos")
    assert "Sube los dos archivos" in app.info[0].value and not app.metric
    assert "No subas información confidencial" in app.sidebar.warning[0].value


def test_los_archivos_de_ejemplo_se_pueden_subir():
    app = abrir("Mis archivos")
    for i, nombre in enumerate(("inventario", "demanda")):
        contenido = (Path(APP).parent / f"datos/ejemplo/{nombre}.csv").read_bytes()
        app.sidebar.file_uploader[i].set_value((f"{nombre}.csv", contenido, "text/csv"))
    app.run()
    assert not app.exception and not app.error
    m = metricas(app)
    assert m["Riesgo alto"] != "0" and m["Posible sobrestock"] != "0" and m["Datos insuficientes"] == "0"


def test_los_ejemplos_son_una_parte_de_la_demo():
    raiz = Path(APP).parent / "datos"
    p = Parametros(7)
    ejemplo = analizar(raiz / "ejemplo/inventario.csv", raiz / "ejemplo/demanda.csv", p)
    demo = analizar(raiz / "demo/inventario.csv", raiz / "demo/demanda.csv", p).resultado
    assert ejemplo.problemas.empty
    clave, valores = ["sku", "ubicacion"], ["estado", "faltante", "exceso", "demanda_diaria"]
    par = ejemplo.resultado.merge(demo, on=clave, suffixes=("", "_demo"))
    assert len(par) == len(ejemplo.resultado) > 10
    for v in valores:
        assert par[v].equals(par[f"{v}_demo"])


def test_cambiar_el_margen_recalcula():
    app = abrir()
    app.sidebar.number_input[0].set_value(14).run()
    assert not app.exception and metricas(app)["Medio o en tránsito"] == "322"


def test_filtro_por_ubicacion_afecta_los_indicadores():
    app = abrir()
    app.sidebar.multiselect[0].set_value(["61"]).run()
    assert not app.exception and int(metricas(app)["Riesgo alto"]) < 152


def test_filtro_por_categoria_afecta_los_indicadores():
    app = abrir()
    next(m for m in app.sidebar.multiselect if m.label == "Categorías").set_value(["40"]).run()
    assert not app.exception and 0 < int(metricas(app)["Riesgo alto"]) < 152


def elegir(app, etiqueta, valor):
    next(s for s in app.selectbox if s.label == etiqueta).set_value(valor).run()
    assert not app.exception


@pytest.mark.parametrize("tienda, situacion", [
    ("65", "Riesgo alto"), ("0", "Posible sobrestock"), ("60", "Normal")])
def test_detalle_de_un_sku_en_cada_tienda(tienda, situacion):
    app = abrir()
    elegir(app, "SKU", "126")
    elegir(app, "Tienda", tienda)
    assert any(m.value.startswith(f"**{situacion}.**") for m in app.markdown)


@pytest.mark.parametrize("estado", ["Sin demanda reciente", "Sin disponible"])
def test_filtro_por_situacion(estado):
    app = abrir()
    next(m for m in app.multiselect if m.label == "Situación").set_value([estado]).run()
    assert not app.exception


def test_detalle_de_datos_insuficientes():
    app = abrir("Demostración con errores")
    elegir(app, "SKU", "268")
    assert any(m.value.startswith("**Datos insuficientes.**") for m in app.markdown)


def test_una_sola_tienda_no_muestra_cruces_vacios():
    app = abrir()
    app.sidebar.multiselect[0].set_value(["61"]).run()
    assert not app.exception
    titulos = " ".join(m.value for m in app.markdown)
    assert "En cuántas tiendas" not in titulos and "¿Cómo está cada categoría?" in titulos


def test_vista_de_red_con_la_demo():
    app = abrir()
    m = metricas(app)
    assert (m["Faltan"], m["Planner: trasladar"], m["Necesidad neta"],
            m["Protegidas"], m["Redondeo"]) == ("1.298", "29", "1.141", "30", "98")
    assert any("**21 movimientos para trasladar 29 unidades.** Es la menor cantidad posible" in x.value
               for x in app.markdown)


def test_regla_de_origen_cambia_los_traslados():
    app = abrir()
    next(x for x in app.radio if "conserva" in x.label).set_value(True).run()
    assert not app.exception and metricas(app)["Planner: trasladar"] == "59"
    next(x for x in app.number_input if "Resguardo" in x.label).set_value(30).run()
    assert not app.exception and metricas(app)["Planner: trasladar"] == "5"


def test_vista_de_red_necesita_dos_tiendas():
    app = abrir()
    app.sidebar.multiselect[0].set_value(["61"]).run()
    assert not app.exception and any("compara tiendas" in x.value for x in app.info)
