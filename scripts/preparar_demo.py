"""Genera datos/demo, datos/ejemplo y datos/anomalias a partir de VN2 (CC BY 4.0).

Uso: python scripts/preparar_demo.py [ruta_al_zip]
Sin ruta, descarga el archivo desde Zenodo. En ambos casos verifica su huella MD5.
"""

import csv
import hashlib
import io
import random
import sys
import urllib.request
import zipfile
from datetime import date, timedelta
from pathlib import Path

URL = "https://zenodo.org/api/records/23265416/files/SupChains/VN2-v1.0.1.zip/content"
MD5 = "2d86c37ed7fe4a50e18a105d00eb1f1f"
SEMANAS = 26
LEAD_TIME_DIAS = 14  # regla de la competencia: dos semanas
SEMILLA = 20241230
SKU_EJEMPLO = {"17", "103", "124", "126"}
TIENDAS_EJEMPLO = {"0", "2", "4", "9", "14", "18", "19", "27", "34", "40"}
RAIZ = Path(__file__).resolve().parent.parent
COLUMNAS_INV = ["sku", "tienda", "fecha_corte", "stock_fisico", "stock_comprometido", "en_transito",
                "lead_time_dias", "unidad", "categoria"]
COLUMNAS_DEM = ["sku", "tienda", "fecha", "cantidad", "sin_stock"]


def leer(zip_vn2, nombre):
    ruta = next(n for n in zip_vn2.namelist() if n.endswith("Data/" + nombre))
    with zip_vn2.open(ruta) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, "utf-8-sig", newline="")))


def escribir(ruta, columnas, filas, separador=","):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, columnas, lineterminator="\n", delimiter=separador)
        w.writeheader()
        w.writerows(filas)


def entero(texto):
    valor = float(texto)
    if valor != int(valor):
        raise ValueError(f"Se esperaba un número entero: {texto}")
    return int(valor)


def convertir(contenido):
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        ventas = leer(z, "Week 0 - 2024-04-08 - Sales.csv")
        marcas = leer(z, "Week 0 - In Stock.csv")
        estado = leer(z, "Week 0 - 2024-04-08 - Initial State.csv")
        maestro = leer(z, "Week 0 - Master.csv")
    semanas = [c for c in ventas[0] if c not in ("Store", "Product")][-SEMANAS:]
    corte = (date.fromisoformat(semanas[-1]) + timedelta(days=6)).isoformat()
    inventario, demanda = [], []
    for v, m, e, g in zip(ventas, marcas, estado, maestro, strict=True):
        clave = (v["Product"], v["Store"])
        if any(clave != (t["Product"], t["Store"]) for t in (m, e, g)):
            raise ValueError("Los archivos de VN2 no tienen el mismo orden")
        base = {"sku": clave[0], "tienda": clave[1]}
        inventario.append(base | {
            "fecha_corte": corte, "stock_fisico": entero(e["End Inventory"]), "stock_comprometido": 0,
            "en_transito": entero(e["In Transit W+1"]) + entero(e["In Transit W+2"]),
            "lead_time_dias": LEAD_TIME_DIAS, "unidad": "unidad",
            "categoria": g["Department"]})
        for s in semanas:
            demanda.append(base | {"fecha": s, "cantidad": entero(v[s]),
                                   "sin_stock": "no" if m[s] == "True" else "si"})
    return inventario, demanda


def para_ejemplo(filas):
    """Pocos SKU y tiendas, sin alterar datos, con las fechas como DD-MM-AAAA."""
    elegidas = [dict(f) for f in filas if f["sku"] in SKU_EJEMPLO and f["tienda"] in TIENDAS_EJEMPLO]
    for f in elegidas:
        for columna in {"fecha", "fecha_corte"} & set(f):
            f[columna] = "-".join(reversed(f[columna].split("-")))
    return elegidas


def con_anomalias(inventario, demanda):
    """Toma 40 filas y altera 8. Devuelve los datos y el registro de lo alterado."""
    azar = random.Random(SEMILLA)
    inv = [dict(f) for f in azar.sample(inventario, 40)]
    claves = {(f["sku"], f["tienda"]) for f in inv}
    dem = [dict(f) for f in demanda if (f["sku"], f["tienda"]) in claves]
    registro = []

    def anotar(f, problema):
        registro.append({"sku": f["sku"], "tienda": f["tienda"], "problema": problema})

    def fila_dem(f):
        return next(d for d in dem if (d["sku"], d["tienda"]) == (f["sku"], f["tienda"]))

    for f, columna, valor, problema in (
        (inv[0], "lead_time_dias", "", "lead time vacío"),
        (inv[1], "lead_time_dias", 0, "lead time cero"),
        (inv[2], "lead_time_dias", "dos semanas", "lead time no numérico"),
        (inv[3], "stock_fisico", -5, "stock negativo"),
    ):
        f[columna] = valor
        anotar(f, problema)
    fila_dem(inv[4])["cantidad"] = -3
    anotar(inv[4], "demanda negativa")
    dem.append(dict(fila_dem(inv[5])))
    anotar(inv[5], "período repetido en demanda")
    sin_registros = (inv[6]["sku"], inv[6]["tienda"])
    dem = [d for d in dem if (d["sku"], d["tienda"]) != sin_registros]
    anotar(inv[6], "sin registros de demanda")
    inv.append(dict(inv[7]))
    anotar(inv[7], "fila repetida en inventario")
    return inv, dem, registro


def main():
    if len(sys.argv) > 1:
        contenido = Path(sys.argv[1]).read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=60) as r:
            contenido = r.read()
    huella = hashlib.md5(contenido).hexdigest()
    if huella != MD5:
        raise SystemExit(f"El archivo no coincide con VN2 v1.0.1 (MD5 {huella})")
    inventario, demanda = convertir(contenido)
    escribir(RAIZ / "datos/demo/inventario.csv", COLUMNAS_INV, inventario)
    escribir(RAIZ / "datos/demo/demanda.csv", COLUMNAS_DEM, demanda)
    # Con punto y coma, Excel en español abre cada dato en su columna.
    escribir(RAIZ / "datos/ejemplo/inventario.csv", COLUMNAS_INV, para_ejemplo(inventario), ";")
    escribir(RAIZ / "datos/ejemplo/demanda.csv", COLUMNAS_DEM, para_ejemplo(demanda), ";")
    inv, dem, registro = con_anomalias(inventario, demanda)
    escribir(RAIZ / "datos/anomalias/inventario.csv", COLUMNAS_INV, inv)
    escribir(RAIZ / "datos/anomalias/demanda.csv", COLUMNAS_DEM, dem)
    escribir(RAIZ / "datos/anomalias/anomalias_inyectadas.csv", ["sku", "tienda", "problema"], registro)
    print(f"{len(inventario)} filas de inventario y {len(demanda)} de demanda")


if __name__ == "__main__":
    main()
