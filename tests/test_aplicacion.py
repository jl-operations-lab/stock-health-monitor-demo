"""Compara la aplicación con los casos escritos a mano y con el cálculo de control."""

import io
import random
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from stock_health import ErrorArchivo, Parametros, analizar, clasificacion
from stock_health.exportacion import a_csv, a_excel
from stock_health.resumen import cruce, separar_pequenos
from tests import oraculo

RAIZ = Path(__file__).resolve().parent.parent
NUMERICAS = ["demanda_diaria", "disponible", "posicion", "faltante", "exceso", "prioridad"]
INV = "sku,ubicacion,fecha_corte,stock_fisico,stock_comprometido,en_transito,lead_time_dias\n"
DEM = "sku,ubicacion,fecha,cantidad,sin_stock\n"


def ejecutar(carpeta, largo, **p):
    return analizar(carpeta / "inventario.csv", carpeta / "demanda.csv", Parametros(largo, **p))


def semanas(sku="A", cantidad="70", cuantas=13, inicio=date(2024, 1, 15), extra=",no"):
    return "".join(f"{sku},B,{inicio + timedelta(7 * i)},{cantidad}{extra}\n" for i in range(cuantas))


def uno(inv="A,B,2024-04-14,300,0,0,14\n", dem=None, encabezado=INV, encabezado_dem=DEM, largo=7):
    dem = semanas() if dem is None else dem
    return analizar((encabezado + inv).encode(), (encabezado_dem + dem).encode(), Parametros(largo))


def comparar_con_control(resultado, control):
    assert len(resultado) == len(control)
    for f in resultado.to_dict("records"):
        c = control[f["sku"], f["ubicacion"]]
        clave = (f["sku"], f["ubicacion"])
        assert f["estado"] == c["estado"], clave
        assert (f["confianza"], f["motivos_confianza"]) == (c.get("confianza", ""), c.get("motivos", "")), clave
        for columna in NUMERICAS:
            if c.get(columna) is None:
                assert pd.isna(f[columna]), (clave, columna)
            else:
                assert f[columna] == pytest.approx(float(c[columna]), abs=1e-6), (clave, columna)


@pytest.mark.parametrize("carpeta, largo", [("semanal", 7), ("diaria", 1)])
def test_casos_escritos_a_mano(carpeta, largo):
    ruta = RAIZ / "tests/casos" / carpeta
    esperado = {}
    for e in oraculo.leer(ruta / "esperado.csv"):
        numeros = {c: float(e[c]) if e[c] else None for c in NUMERICAS}
        esperado[e["sku"], e["ubicacion"]] = e | numeros
    comparar_con_control(ejecutar(ruta, largo).resultado, esperado)


@pytest.mark.parametrize("carpeta", ["demo", "anomalias"])
@pytest.mark.parametrize("margen, ciclo", [(7, 30), (0, 0), (14, 60)])
def test_vn2_coincide_con_el_control(carpeta, margen, ciclo):
    ruta = RAIZ / "datos" / carpeta
    control = oraculo.calcular(
        oraculo.leer(ruta / "inventario.csv"), oraculo.leer(ruta / "demanda.csv"), 7, margen, ciclo)
    comparar_con_control(ejecutar(ruta, 7, margen_dias=margen, ciclo_dias=ciclo).resultado, control)


def test_vn2_conteos_publicados():
    assert Counter(ejecutar(RAIZ / "datos/demo", 7).resultado["estado"]) == {
        "Riesgo alto": 152, "Riesgo medio": 223, "Depende del tránsito": 53,
        "Normal": 145, "Posible sobrestock": 23, "Sin demanda reciente": 3}


@pytest.mark.parametrize("semilla", range(12))
@pytest.mark.parametrize("largo", [1, 7])
def test_datos_aleatorios_coinciden_con_el_control(semilla, largo):
    """Historias cortas, huecos, quiebres, decimales y cortes a mitad de semana."""
    azar = random.Random(semilla)
    corte = date(2024, 4, 14) + timedelta(days=azar.randrange(7))
    inv, dem = [], []
    for k in range(40):
        base = {"sku": f"{k:03}", "ubicacion": azar.choice("AB")}
        inv.append(base | {
            "fecha_corte": str(corte), "stock_fisico": str(azar.choice([0, 5, 40, 140, 210, 510, 900])),
            "stock_comprometido": str(azar.choice([0, 0, 5, 50])), "en_transito": str(azar.choice([0, 0, 70, 300])),
            "lead_time_dias": str(azar.choice([1, 7, 14, 45, 2.5]))})
        periodos, hueco = azar.randint(1, 150 // largo), azar.choice([0, 0.3, 0.8])
        quiebre = azar.choice([0, 0.1, 0.5])
        primero = date(2024, 4, 8) + timedelta(days=7 if largo == 7 else 13) - timedelta(days=largo * periodos)
        for i in range(periodos):
            if i == 0 or azar.random() >= hueco:
                dem.append(base | {
                    "fecha": str(primero + timedelta(days=largo * i)), "sin_stock": azar.choices(
                        ["si", "no"], [quiebre, 1 - quiebre])[0], "cantidad": azar.choice(["0", "0.1", "3", "10", "70"])})
    dem.sort(key=lambda f: f["fecha"])
    csv_inv = pd.DataFrame(inv).to_csv(index=False).encode()
    csv_dem = pd.DataFrame(dem).to_csv(index=False).encode()
    comparar_con_control(analizar(csv_inv, csv_dem, Parametros(largo)).resultado, oraculo.calcular(inv, dem, largo))


@pytest.mark.parametrize("inv, dem, columna, fila", [
    ("A,B,2024-04-14,300,0,0,\n", None, "lead_time_dias", 2),
    ("A,B,2024-04-14,300,0,0,0\n", None, "lead_time_dias", 2),
    ("A,B,2024-04-14,300,0,0,-3\n", None, "lead_time_dias", 2),
    ("A,B,2024-04-14,300,0,0,dos semanas\n", None, "lead_time_dias", 2),
    ("A,B,2024-04-14,,0,0,14\n", None, "stock_fisico", 2),
    ("A,B,2024-04-14,-1,0,0,14\n", None, "stock_fisico", 2),
    ("A,B,2024-04-14,300,x,0,14\n", None, "stock_comprometido", 2),
    ("A,B,2024-04-14,300,0,nan,14\n", None, "en_transito", 2),
    ("A,B,2024-04-14,300,0,0,14\n" * 2, None, "sku, ubicacion", 2),
    ("A,B,2024-04-14,300,0,0,14\n", semanas("Z"), "sku, ubicacion", 2),
    ("A,B,2024-04-14,300,0,0,14\n", semanas() + "A,B,2024-01-15,1,no\n", "fecha", 2),
    ("A,B,2024-04-14,300,0,0,14\n", semanas() + "A,B,2024-02-30,1,no\n", "fecha", 15),
    ("A,B,2024-04-14,300,0,0,14\n", semanas() + "A,B,30-02-2024,1,no\n", "fecha", 15),
    ("A,B,2024-04-14,300,0,0,14\n", semanas() + "A,B,15-01-2024,1,no\n", "fecha", 2),  # repite la semana 1
    ("A,B,2024-04-14,300,0,0,14\n", semanas(cuantas=12) + "A,B,2024-04-08,-1,no\n", "cantidad", 14),
    ("A,B,2024-04-14,300,0,0,14\n", semanas(cuantas=12) + "A,B,2024-04-08,1,quizás\n", "sin_stock", 14),
])
def test_error_excluye_el_sku_e_indica_donde(inv, dem, columna, fila):
    a = uno(inv, dem)
    assert a.resultado["estado"].tolist() == ["Datos insuficientes"]
    assert a.resultado["motivo"].iloc[0] != ""
    errores = a.problemas[(a.problemas["gravedad"] == "error") & (a.problemas["sku"] == "A")]
    assert (errores["columna"].iloc[0], errores["fila"].iloc[0]) == (columna, fila)


def test_un_error_no_afecta_a_otros_sku():
    a = uno("A,B,2024-04-14,300,0,0,\nC,B,2024-04-14,300,0,0,14\n", semanas("A") + semanas("C"))
    assert a.resultado.set_index("sku")["estado"].to_dict() == {"A": "Datos insuficientes", "C": "Normal"}


@pytest.mark.parametrize("inv, dem, texto", [
    (b"", None, "vacío"),
    (INV.encode(), None, "no tiene datos"),
    (b"PK\x03\x04", None, "no es un CSV"),
    (b"sku,ubicacion\nA,B\n", None, "faltan las columnas fecha_corte"),
    (b"sku,sku\nA,B\n", None, "columnas repetidas"),
    ((INV + "A,B,2024-04-14,300\n").encode(), None, "fila 2: tiene 4 valores"),
    ((INV + "A,B,14/04/2024,300,0,0,14\n").encode(), None, "DD-MM-AAAA"),
    ((INV + "A,B,2024-04-14,1,0,0,14\nC,B,2024-04-15,1,0,0,14\n").encode(), None, "más de una fecha_corte"),
    (None, semanas() + "A,B,2024-01-17,5,no\n", "no empiezan todas el mismo día"),
])
def test_archivo_rechazado_con_mensaje(inv, dem, texto):
    inv = (INV + "A,B,2024-04-14,300,0,0,14\n").encode() if inv is None else inv
    with pytest.raises(ErrorArchivo, match=texto):
        analizar(inv, (DEM + (dem or semanas())).encode(), Parametros(7))


def test_formato_regional_con_punto_y_coma():
    inv = (INV + "Ñ-01,B,2024-04-14,300,0,0,14\nC,B,2024-04-14,1.234,0,0,14\n").replace(",", ";").encode("cp1252")
    dem = (DEM + semanas("Ñ-01", "70#5") + semanas("C")).replace(",", ";").replace("#", ",").encode("cp1252")
    r = analizar(inv, dem, Parametros(7)).resultado.set_index("sku")
    assert r.loc["Ñ-01", "demanda_diaria"] == pytest.approx(70.5 / 7)
    assert r.loc["C", "estado"] == "Datos insuficientes"  # 1.234 es ambiguo


def test_conserva_ceros_iniciales():
    assert uno("007,B,2024-04-14,300,0,0,14\n", semanas("007")).resultado["sku"].tolist() == ["007"]


def test_columnas_opcionales_ausentes_se_avisan():
    a = uno("A,B,2024-04-14,300,14\n", semanas(extra=""),
            "sku,ubicacion,fecha_corte,stock_fisico,lead_time_dias\n", "sku,ubicacion,fecha,cantidad\n")
    assert a.resultado["estado"].tolist() == ["Normal"]
    assert set(a.problemas["columna"]) == {"stock_comprometido", "en_transito", "sin_stock"}


def test_avisos_de_demanda():
    a = uno(dem=semanas(cuantas=11) + semanas("Z", cuantas=11) + "A,B,2024-04-15,999,no\n")
    textos = " | ".join(a.problemas["problema"])
    assert "termina el 31-03-2024" in textos and "no está en inventario" in textos and "filas ignoradas: 1" in textos
    assert a.resultado["periodos_completados"].tolist() == [2]


def test_exportacion_conserva_los_valores():
    a = ejecutar(RAIZ / "datos/anomalias", 7)
    original = a.resultado.set_index(["sku", "ubicacion"]).sort_index()
    libro = a_excel(a.resultado, a.problemas, a.parametros, "prueba", a.fecha_corte)
    hojas = pd.read_excel(io.BytesIO(libro), sheet_name=None, dtype={"sku": str, "ubicacion": str})
    assert set(hojas) == {"Resultados", "Problemas", "Parámetros"} and len(hojas["Problemas"]) == len(a.problemas)
    csv = pd.read_csv(io.BytesIO(a_csv(a.resultado)), dtype={"sku": str, "ubicacion": str})
    for leido in (hojas["Resultados"], csv):
        leido = leido.set_index(["sku", "ubicacion"]).sort_index()
        assert leido.index.equals(original.index)
        assert (leido["estado"] == original["estado"]).all()
        for c in NUMERICAS:
            pd.testing.assert_series_equal(leido[c].astype(float), original[c].astype(float), rtol=1e-9)


def test_exportacion_no_deja_formulas():
    a = uno("=1+1,B,2024-04-14,300,0,0,14\n", semanas("=1+1"))
    assert b"'=1+1" in a_csv(a.resultado)
    libro = a_excel(a.resultado, a.problemas, a.parametros, "prueba", a.fecha_corte)
    assert pd.read_excel(io.BytesIO(libro))["sku"].tolist() == ["'=1+1"]


def test_sin_ningun_sku_evaluable():
    a = uno("A,B,2024-04-14,300,0,0,\n")
    assert a_csv(a.resultado) and a_excel(a.resultado, a.problemas, a.parametros, "x", a.fecha_corte)


def test_fecha_con_dia_primero_da_el_mismo_resultado():
    """Incluye días 1 a 12, donde confundir día y mes no daría error."""
    carpeta = RAIZ / "tests/casos/diaria"
    girados = [re.sub(r"(\d{4})-(\d\d)-(\d\d)", r"\3-\2-\1", (carpeta / n).read_text(encoding="utf-8")).encode()
               for n in ("inventario.csv", "demanda.csv")]
    girado, original = analizar(*girados, Parametros(1)), ejecutar(carpeta, 1)
    assert girado.fecha_corte == original.fecha_corte
    pd.testing.assert_frame_equal(girado.resultado, original.resultado)
    pd.testing.assert_frame_equal(girado.demanda, original.demanda)


def test_exportacion_omite_columnas_opcionales_vacias():
    columnas = pd.read_csv(io.BytesIO(a_csv(ejecutar(RAIZ / "datos/demo", 7).resultado))).columns
    assert "categoria" in columnas and "descripcion" not in columnas


@pytest.mark.parametrize("nombre", ["tienda", "bodega", "centro", "ubicacion"])
def test_el_lugar_conserva_el_nombre_del_inventario(nombre):
    a = uno("A,B,2024-04-14,300,0,0,\n", encabezado=INV.replace("ubicacion", nombre))
    assert a.lugar == nombre and a.resultado["ubicacion"].tolist() == ["B"]
    assert nombre in pd.read_csv(io.BytesIO(a_csv(a.resultado, a.lugar))).columns
    hojas = pd.read_excel(io.BytesIO(a_excel(a.resultado, a.problemas, a.parametros, "x", a.fecha_corte, a.lugar)),
                          sheet_name=None)
    assert nombre in hojas["Resultados"].columns and nombre in hojas["Problemas"].columns


def test_dos_columnas_de_lugar_se_rechazan():
    with pytest.raises(ErrorArchivo, match="usa solo una de estas columnas: tienda, ubicacion"):
        uno("A,B,2024-04-14,300,0,0,14,X\n", encabezado=INV.strip() + ",tienda\n")


@pytest.mark.parametrize("por, posicion", [("sku", 0), ("ubicacion", 1)])
def test_cruces_de_vn2_coinciden_con_el_control(por, posicion):
    ruta = RAIZ / "datos/demo"
    control = oraculo.calcular(oraculo.leer(ruta / "inventario.csv"), oraculo.leer(ruta / "demanda.csv"), 7)
    cuentas, faltante = Counter(), Counter()
    for clave, c in control.items():
        cuentas[clave[posicion], c["estado"]] += 1
        if c["estado"] in ("Sin disponible", "Riesgo alto"):
            faltante[clave[posicion]] += float(c["faltante"])
    t = cruce(ejecutar(ruta, 7).resultado, por)
    assert t["total"].sum() == 599
    for f in t.to_dict("records"):
        assert {e: f[e] for e in clasificacion.ESTADOS} == {e: cuentas[f[por], e] for e in clasificacion.ESTADOS}
        assert f["faltante"] == pytest.approx(faltante[f[por]], abs=1e-6)
    assert t[por].tolist()[:2] == (["124", "17"] if por == "sku" else ["61", "60"])


def test_tiendas_pequenas_se_agrupan_sin_perder_casos():
    t = cruce(ejecutar(RAIZ / "datos/demo", 7).resultado, "ubicacion")
    principales, resto = separar_pequenos(t)
    assert (len(principales), len(resto)) == (5, 62) and resto["total"].max() == 3
    assert principales["total"].sum() + resto["total"].sum() == 599


@pytest.mark.parametrize("codificacion, separador", [("utf-8", ","), ("utf-8-sig", ";"), ("cp1252", ";")])
def test_categoria_con_texto_y_tildes(codificacion, separador):
    """Incluye el CSV que guarda Excel en español en Windows: Windows-1252, punto y coma y CRLF."""
    inv = INV.strip() + ",categoria\nA,B,14-04-2024,300,0,0,14,Electrodomésticos\nC,B,14-04-2024,50,0,0,14,Niños y bebés\n"
    archivos = [t.replace(",", separador).replace("\n", "\r\n").encode(codificacion)
                for t in (inv, DEM + semanas("A") + semanas("C"))]
    a = analizar(*archivos, Parametros(7))
    esperado = ["Electrodomésticos", "Niños y bebés"]
    assert a.problemas.empty and a.resultado["categoria"].tolist() == esperado
    leidos = (pd.read_csv(io.BytesIO(a_csv(a.resultado))),
              pd.read_excel(io.BytesIO(a_excel(a.resultado, a.problemas, a.parametros, "x", a.fecha_corte))))
    for leido in leidos:
        assert sorted(leido["categoria"]) == esperado


def categorias(*valores):
    filas = "".join(f"S{i},B,2024-04-14,300,0,0,14,{v}\n" for i, v in enumerate(valores))
    a = uno(filas, "".join(semanas(f"S{i}") for i in range(len(valores))), INV.strip() + ",categoria\n")
    return a.resultado["categoria"].tolist(), a.problemas["problema"].tolist()


def test_categorias_escritas_distinto_se_unifican_y_se_avisa():
    e = "Electrodomésticos"
    valores, avisos = categorias("electrodomesticos", e, e, "ELECTRODOMÉSTICOS", "Electrodome\u0301sticos", "Jardín")
    assert valores == [e] * 5 + ["Jardín"] and len(avisos) == 1
    assert avisos[0].startswith(f"se unificaron como «{e}»") and "«electrodomesticos»" in avisos[0]


def test_categorias_que_no_deben_unificarse():
    distintas = ["Caña", "Cana", "Hogar", "Hogar y jardín", ""]
    assert categorias(*distintas) == (distintas, [])


def test_empate_entre_categorias_usa_la_primera():
    assert categorias("niños  y bebes", "Niños y bebés")[0] == ["niños  y bebes"] * 2
