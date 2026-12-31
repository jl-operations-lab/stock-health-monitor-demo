"""Revisión de los datos. Separa los errores que excluyen un SKU de los avisos."""

import re
import unicodedata
from dataclasses import dataclass, replace
from decimal import Decimal

import numpy as np
import pandas as pd

from stock_health.ingesta import ErrorArchivo, Tabla

CLAVE = ["sku", "ubicacion"]
LUGARES = ["tienda", "bodega", "centro", "ubicacion"]  # nombres aceptados; adentro siempre es `ubicacion`
OBLIGATORIAS = {
    "inventario": [*CLAVE, "fecha_corte", "stock_fisico", "lead_time_dias"],
    "demanda": [*CLAVE, "fecha", "cantidad"],
}
MAXIMO, MAXIMO_LEAD = 1_000_000_000, 3650  # sobre esto se supone un error de digitación
DECIMALES = 6  # precisión de las cantidades: una millonésima de unidad
TEXTOS = ["unidad", "descripcion", "categoria"]
SI, NO = {"si", "sí", "true", "1"}, {"no", "false", "0", ""}
COLUMNAS_PROBLEMA = ["gravedad", "archivo", "fila", "columna", "sku", "ubicacion", "problema"]


@dataclass(frozen=True)
class DatosValidados:
    inventario: pd.DataFrame  # una fila por clave; `errores` vacío si puede clasificarse
    demanda: pd.DataFrame  # solo períodos completos hasta `fin`, de claves sin errores
    problemas: pd.DataFrame
    fecha_corte: pd.Timestamp
    lugar: str
    fin: pd.Timestamp  # último día del último período completo


class _Registro:
    def __init__(self):
        self.partes = []

    def filas(self, tabla, nombre, mascara, columna, problema, gravedad="error"):
        """Anota un problema por cada fila marcada."""
        malas = tabla.loc[mascara, ["_fila", *CLAVE]]
        if len(malas):
            self.partes.append(malas.rename(columns={"_fila": "fila"}).assign(
                gravedad=gravedad, archivo=nombre, columna=columna, problema=problema))

    def archivo(self, nombre, columna, problema):
        self.partes.append(pd.DataFrame([{
            "gravedad": "aviso", "archivo": nombre, "fila": pd.NA, "columna": columna,
            "sku": "", "ubicacion": "", "problema": problema}]))

    def tabla(self):
        if not self.partes:
            return pd.DataFrame(columns=COLUMNAS_PROBLEMA)
        t = pd.concat([p.astype({"fila": "Int64"}) for p in self.partes], ignore_index=True)[COLUMNAS_PROBLEMA]
        return t.sort_values(["gravedad", "archivo", "fila"], ascending=[False, False, True],
                             kind="stable", ignore_index=True)


def _decimal(texto: str, separador: str) -> Decimal | None:
    """Interpreta el texto sin aproximarlo. Lo que no se entiende sin ambigüedad queda en None."""
    if separador == ";":
        # En estos archivos la coma suele ser decimal, y 1.234 puede ser mil doscientos treinta y cuatro.
        if re.fullmatch(r"-?\d{1,3}(\.\d{3})+", texto):
            return None
        if re.fullmatch(r"-?\d+,\d+", texto):
            texto = texto.replace(",", ".")
    return Decimal(texto) if re.fullmatch(r"-?\d+(\.\d+)?", texto) else None


def _leer_cantidad(texto: str, separador: str, minimo_estricto: bool, maximo: int) -> tuple[float, str]:
    """El valor con la precisión común y su problema, si lo hay. El signo y el máximo se revisan sin redondear."""
    if texto == "":
        return np.nan, "valor vacío"
    valor = _decimal(texto, separador)
    if valor is None:
        return np.nan, "no es un número reconocible"
    if valor > maximo:
        return np.nan, "supera el máximo admitido: " + f"{maximo:,}".replace(",", ".")
    if valor < 0 and not minimo_estricto:
        return np.nan, "no puede ser negativo"
    preciso = valor.quantize(Decimal(1).scaleb(-DECIMALES)) if valor > 0 else Decimal(0)
    if minimo_estricto and preciso == 0:
        return np.nan, "debe ser mayor que 0"
    return float(preciso), ""


def millonesimas(x: pd.Series) -> pd.Series:
    """Cada cantidad leída, como número entero de millonésimas de unidad.

    Es exacto para un valor individual: hasta el máximo admitido son 10^15 millonésimas, y un número de coma flotante
    distingue enteros hasta 9 × 10^15. No lo es para una suma en coma flotante, así que primero se convierte y luego se suma.
    """
    return np.rint(x * 10**DECIMALES).astype("int64")


def _fechas(textos: pd.Series) -> pd.Series:
    """Acepta DD-MM-AAAA y AAAA-MM-DD. El lugar del año distingue una de otra."""
    dia_primero = textos.str.fullmatch(r"\d{2}-\d{2}-\d{4}").astype(bool)
    anio_primero = textos.str.fullmatch(r"\d{4}-\d{2}-\d{2}").astype(bool)
    fechas = pd.to_datetime(textos.where(dia_primero), format="%d-%m-%Y", errors="coerce").fillna(
        pd.to_datetime(textos.where(anio_primero), format="%Y-%m-%d", errors="coerce"))
    return fechas.dt.as_unit("s")


def _unificar_lugar(tabla: Tabla) -> tuple[Tabla, str]:
    """Renombra la columna del lugar a `ubicacion` y devuelve el nombre que traía."""
    presentes = [c for c in LUGARES if c in tabla.datos.columns]
    if len(presentes) > 1:
        raise ErrorArchivo(f"{tabla.nombre}: usa solo una de estas columnas: {', '.join(presentes)}.")
    if not presentes:
        return tabla, "tienda"
    return replace(tabla, datos=tabla.datos.rename(columns={presentes[0]: "ubicacion"})), presentes[0]


def _exigir_columnas(tabla: Tabla):
    faltan = [c for c in OBLIGATORIAS[tabla.nombre] if c not in tabla.datos.columns]
    faltan = ["tienda (o bodega, centro, ubicacion)" if c == "ubicacion" else c for c in faltan]
    if faltan:
        raise ErrorArchivo(f"{tabla.nombre}: faltan las columnas {', '.join(faltan)}.")


def _fecha_corte(inv: pd.DataFrame) -> pd.Timestamp:
    fechas = _fechas(inv["fecha_corte"])
    if fechas.isna().any():
        fila = inv.loc[fechas.isna(), "_fila"].iloc[0]
        raise ErrorArchivo(f"inventario, fila {fila}: fecha_corte debe tener el formato DD-MM-AAAA.")
    if fechas.nunique() > 1:
        raise ErrorArchivo("inventario: hay más de una fecha_corte. Usa un archivo por fecha.")
    return fechas.iloc[0]


def _cantidad(tabla, columna, separador, registro, nombre, minimo_estricto=False, maximo=MAXIMO):
    """Lee una columna de cantidades y anota sus errores. Los valores con error quedan vacíos."""
    leidos = {x: _leer_cantidad(x, separador, minimo_estricto, maximo) for x in tabla[columna].unique()}
    problemas = tabla[columna].map({x: problema for x, (_, problema) in leidos.items()})
    for problema in problemas[problemas != ""].unique():
        registro.filas(tabla, nombre, problemas == problema, columna, problema)
    return tabla[columna].map({x: valor for x, (valor, _) in leidos.items()}).astype(float)


def _forma_comun(texto: str) -> str:
    """Quita mayúsculas, tildes y espacios de más. Conserva la ñ, que distingue palabras."""
    texto = unicodedata.normalize("NFC", " ".join(texto.split())).lower()
    letras = (c if c == "ñ" else unicodedata.normalize("NFD", c) for c in texto)
    return "".join(c for c in "".join(letras) if not unicodedata.combining(c))


def _unificar_categorias(categorias: pd.Series, registro) -> pd.Series:
    """Junta las formas de escribir una misma categoría. Queda la más usada o, si empatan, la primera."""
    veces = categorias[categorias != ""].value_counts(sort=False)
    grupos = {}
    for forma in veces.index:  # en el orden del archivo
        grupos.setdefault(_forma_comun(forma), []).append(forma)
    cambios = {}
    for formas in grupos.values():
        elegida = max(formas, key=veces.get)
        otras = [f for f in formas if f != elegida]
        if otras:
            cambios |= dict.fromkeys(otras, elegida)
            registro.archivo("inventario", "categoria", f"se unificaron como «{elegida}» estas otras formas de "
                                                        f"escribirla: {', '.join(f'«{f}»' for f in otras)}")
    return categorias.replace(cambios)


def _unidades_incompatibles(tabla: pd.DataFrame) -> list[str]:
    """SKU con distinta unidad de medida según el lugar, o con la unidad vacía solo en algunos."""
    formas = tabla["unidad"].map(_forma_comun).groupby(tabla["sku"]).nunique()
    return sorted(formas.index[formas > 1])


def _validar_inventario(tabla: Tabla, registro) -> pd.DataFrame:
    inv, nombre = tabla.datos.copy(), "inventario"
    sin_clave = (inv["sku"] == "") | (inv["ubicacion"] == "")
    registro.filas(inv, nombre, sin_clave, "sku, ubicacion", "falta el identificador; la fila se omite")
    inv = inv[~sin_clave].copy()
    if inv.empty:
        raise ErrorArchivo("inventario: ninguna fila tiene completos el sku y el lugar.")
    inv["stock_fisico"] = _cantidad(inv, "stock_fisico", tabla.separador, registro, nombre)
    inv["lead_time_dias"] = _cantidad(inv, "lead_time_dias", tabla.separador, registro, nombre, True, MAXIMO_LEAD)
    for columna in ("stock_comprometido", "en_transito"):
        if columna in inv:
            inv[columna] = _cantidad(inv, columna, tabla.separador, registro, nombre)
        else:
            inv[columna] = 0.0
            registro.archivo(nombre, columna, "falta la columna; se asume 0 para todos los SKU")
    registro.filas(inv, nombre, inv.duplicated(CLAVE, keep=False), "sku, ubicacion", "fila repetida")
    for columna in TEXTOS:
        if columna not in inv:
            inv[columna] = ""
    inv["categoria"] = _unificar_categorias(inv["categoria"], registro)
    # Se decide aquí, con el archivo completo, y se conserva: filtrar o quitar filas repetidas no debe cambiarlo.
    incompatibles = _unidades_incompatibles(inv)
    inv["unidad_inconsistente"] = inv["sku"].isin(incompatibles)
    for sku in incompatibles:
        suyas = inv[inv["sku"] == sku]
        formas = ", ".join(u or "vacía" for u in dict.fromkeys(suyas["unidad"]))
        registro.filas(suyas.head(1).assign(ubicacion=""), nombre, slice(None), "unidad", "el SKU tiene distintas "
                       f"unidades de medida ({formas}); no se suma entre lugares ni entra en la Vista de red, aunque se filtre", "aviso")
    return inv


def _ultimo_fin(dem: pd.DataFrame, corte: pd.Timestamp, dias_periodo: int) -> pd.Timestamp:
    """Último día del último período completo. En datos semanales respeta el día en que empiezan."""
    dias = dem.loc[dem["fecha"] <= corte, "fecha"].dt.day_of_week  # lo posterior se ignora
    if dias_periodo == 1 or dias.empty:
        return corte
    if dias.nunique() > 1:
        otra = dem.loc[dias.index[dias != dias.iloc[0]][0], "_fila"]
        raise ErrorArchivo(
            f"demanda, fila {otra}: las semanas no empiezan todas el mismo día. "
            "Si los datos son diarios, elige esa frecuencia.")
    fin_semana = (int(dias.iloc[0]) + 6) % 7
    return corte - pd.Timedelta(days=(corte.day_of_week - fin_semana) % 7)


def _validar_demanda(tabla: Tabla, corte, dias_periodo, registro):
    dem, nombre = tabla.datos.copy(), "demanda"
    sin_clave = (dem["sku"] == "") | (dem["ubicacion"] == "")
    registro.filas(dem, nombre, sin_clave, "sku, ubicacion", "falta el identificador; la fila se omite")
    dem = dem[~sin_clave].copy()
    dem["fecha"] = _fechas(dem["fecha"])
    fin = _ultimo_fin(dem, corte, dias_periodo)

    posterior = dem["fecha"] + pd.Timedelta(days=dias_periodo - 1) > fin
    if posterior.any():
        registro.archivo(nombre, "fecha", f"filas ignoradas: {int(posterior.sum())}, de períodos que terminan "
                                          f"después del {fin:%d-%m-%Y}")
    dem = dem[~posterior].copy()
    registro.filas(dem, nombre, dem["fecha"].isna(), "fecha", "la fecha debe tener el formato DD-MM-AAAA")
    dem["cantidad"] = _cantidad(dem, "cantidad", tabla.separador, registro, nombre)
    if "sin_stock" in dem:
        marca = dem["sin_stock"].str.lower()
        registro.filas(dem, nombre, ~marca.isin(SI | NO), "sin_stock", "usa si o no")
        dem["sin_stock"] = marca.isin(SI)
    else:
        dem["sin_stock"] = False
        registro.archivo(nombre, "sin_stock", "falta la columna; si hubo quiebres, la demanda y el riesgo "
                                              "pueden estar subestimados")
    registro.filas(dem, nombre, dem["fecha"].notna() & dem.duplicated([*CLAVE, "fecha"], keep=False), "fecha",
                   "período repetido")

    if dem["fecha"].notna().any():
        ultimo = dem["fecha"].max() + pd.Timedelta(days=dias_periodo - 1)
        if ultimo < fin:
            registro.archivo(nombre, "fecha", f"la demanda termina el {ultimo:%d-%m-%Y}, antes del corte; los "
                                              "períodos que faltan se cuentan como demanda cero")
        if dias_periodo == 1 and dem["fecha"].nunique() > 2 and dem["fecha"].dt.day_of_week.nunique() == 1:
            registro.archivo(nombre, "fecha", "todas las fechas caen el mismo día de la semana; comprueba si los "
                                              "datos son semanales")
    return dem, fin


def validar(inventario: Tabla, demanda: Tabla, dias_periodo: int) -> DatosValidados:
    inventario, lugar = _unificar_lugar(inventario)
    demanda, lugar_demanda = _unificar_lugar(demanda)
    _exigir_columnas(inventario)
    _exigir_columnas(demanda)
    registro = _Registro()
    corte = _fecha_corte(inventario.datos)
    inv = _validar_inventario(inventario, registro)
    dem, fin = _validar_demanda(demanda, corte, dias_periodo, registro)

    claves_inv = pd.MultiIndex.from_frame(inv[CLAVE])
    claves_dem = pd.MultiIndex.from_frame(dem[CLAVE])
    registro.filas(inv, "inventario", ~claves_inv.isin(claves_dem), "sku, ubicacion", "sin registros de demanda")
    huerfanas = dem[~claves_dem.isin(claves_inv)].drop_duplicates(CLAVE)
    registro.filas(huerfanas, "demanda", slice(None), "sku, ubicacion",
                   "tiene demanda, pero no está en inventario; no se clasifica", "aviso")

    problemas = registro.tabla()
    for archivo, nombre in (("inventario", lugar), ("demanda", lugar_demanda)):
        propias = problemas["archivo"] == archivo
        problemas.loc[propias, "columna"] = problemas.loc[propias, "columna"].str.replace("ubicacion", nombre)
    errores = problemas[problemas["gravedad"] == "error"]
    detalle = errores["columna"] + ": " + errores["problema"]
    por_clave = detalle.groupby([errores[c] for c in CLAVE]).agg(lambda s: "; ".join(dict.fromkeys(s)))
    inv = inv.drop_duplicates(CLAVE).sort_values(CLAVE, ignore_index=True)
    inv["errores"] = por_clave.reindex(pd.MultiIndex.from_frame(inv[CLAVE])).fillna("").to_numpy()
    sanas = pd.MultiIndex.from_frame(inv.loc[inv["errores"] == "", CLAVE])
    dem = dem[pd.MultiIndex.from_frame(dem[CLAVE]).isin(sanas)]
    dem = dem[[*CLAVE, "fecha", "cantidad", "sin_stock"]].sort_values([*CLAVE, "fecha"], ignore_index=True)
    return DatosValidados(inv, dem, problemas, corte, lugar, fin)
