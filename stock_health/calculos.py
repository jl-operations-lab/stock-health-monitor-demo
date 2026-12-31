"""Indicadores por SKU y lugar, según docs/especificacion.md."""

from dataclasses import dataclass
from fractions import Fraction
from math import lcm

import numpy as np
import pandas as pd

from stock_health.validacion import CLAVE, DECIMALES, TEXTOS, DatosValidados, millonesimas

AGOTA_ANTES = "puede agotarse antes de que llegue el tránsito"
SIN_FISICO = "stock físico en 0"
SOBRECOMPROMETIDO = "comprometido mayor que el stock físico"
SIN_REGISTROS = "sin registros de demanda en las últimas 4 semanas"
ALERTAS = [AGOTA_ANTES, SIN_FISICO, SOBRECOMPROMETIDO, SIN_REGISTROS]
UNIDADES = "distintas unidades de medida para el mismo SKU"


@dataclass(frozen=True)
class Parametros:
    dias_periodo: int = 7  # 1 si la demanda es diaria, 7 si es semanal
    margen_dias: int = 7  # S
    ciclo_dias: int = 30  # R
    ventana_dias: int = 91
    minimo_dias: int = 28
    dias_recientes: int = 28
    limite_intermitencia: float = 1.32
    limite_excluidos: float = 0.25
    limite_cambio: float = 1.5

    def __post_init__(self):
        if self.dias_periodo not in (1, 7):
            raise ValueError("dias_periodo debe ser 1 o 7")
        if not all(isinstance(x, int) for x in (self.margen_dias, self.ciclo_dias)):
            raise ValueError("margen_dias y ciclo_dias deben ser enteros")
        if self.margen_dias < 0 or self.ciclo_dias < 0:
            raise ValueError("margen_dias y ciclo_dias no pueden ser negativos")


def exactas(t: pd.DataFrame, p: Parametros) -> tuple[pd.DataFrame, int]:
    """Las cantidades de cada fila como números enteros, y cuántos de esos forman una unidad.

    La única aproximación es la de lectura, que deja las cantidades y el lead time con 6 decimales. Desde ahí se opera con
    enteros de Python sobre un denominador común, porque la demanda diaria es una división y casi nunca es exacta en coma
    flotante. Estados, faltantes y Vista de red usan estas columnas; así, lo de cada lugar siempre cuadra con lo de la red.
    Las filas con errores quedan en cero.
    """
    escala, sanas = 10**DECIMALES, t["errores"] == ""

    def entero(x):
        return millonesimas(x.where(sanas, 0)).astype(object)

    dias = t["dias_validos"].where(sanas, 1).astype(int)
    comun = lcm(*dias.unique().tolist())
    por_dia = t["vendido_e"].where(sanas, 0) * (comun // dias.astype(object))
    plazo, s, r = entero(t["lead_time_dias"]), p.margen_dias * escala, p.ciclo_dias * escala
    disponible = entero(t["stock_fisico"]) - entero(t["stock_comprometido"])
    return pd.DataFrame({
        "por_dia": por_dia * escala, "disponible": disponible * comun * escala,
        "posicion": (disponible + entero(t["en_transito"])) * comun * escala,
        "en_lead_time": por_dia * plazo, "objetivo": por_dia * (plazo + s), "tope": por_dia * (plazo + s + r),
    }, index=t.index, dtype=object), comun * escala**2


def _resumir_demanda(datos: DatosValidados, p: Parametros) -> pd.DataFrame:
    largo = p.dias_periodo
    dem = datos.demanda
    grupos = dem.groupby(CLAVE)["fecha"].agg(primero="min", ultimo_registro="max")
    historia = (datos.fin - grupos["primero"]).dt.days + 1
    n = np.minimum(historia, p.ventana_dias) // largo  # los períodos sin fila cuentan como cero
    n_rec = np.minimum(n, p.dias_recientes // largo)

    d = dem.assign(orden=(datos.fin - dem["fecha"]).dt.days // largo)
    d = d[d["orden"] < p.ventana_dias // largo]
    d["reciente"] = d["orden"] < p.dias_recientes // largo
    d["valida"] = millonesimas(d["cantidad"]).where(~d["sin_stock"], 0)  # enteros: su suma es exacta
    d["valida_rec"] = d["valida"].where(d["reciente"], 0)
    d["excluida_rec"] = d["sin_stock"] & d["reciente"]
    suma = d.groupby(CLAVE).agg(
        filas=("cantidad", "size"), excluidos=("sin_stock", "sum"), total=("valida", "sum"),
        total_rec=("valida_rec", "sum"), excl_rec=("excluida_rec", "sum"))
    r = grupos.join(suma.reindex(grupos.index, fill_value=0))

    # Semanas con al menos un día válido y semanas con venta
    por_semana = 7 // largo
    s = d.assign(semana=d["orden"] // por_semana).groupby([*CLAVE, "semana"]).agg(
        venta=("valida", "sum"), excluidos=("sin_stock", "sum")).reset_index("semana")
    largo_semana = np.minimum(por_semana, n.reindex(s.index) - s["semana"] * por_semana)
    anuladas = (s["excluidos"] >= largo_semana).groupby(CLAVE).sum()
    con_venta = (s["venta"] > 0).groupby(CLAVE).sum()

    r["dias_historia"] = historia
    r["dias_sin_registros"] = (datos.fin - r["ultimo_registro"]).dt.days + 1 - largo
    r["periodos_ventana"] = n
    r["periodos_excluidos"] = r["excluidos"].astype(int)
    r["periodos_completados"] = (n - r["filas"]).astype(int)
    r["dias_validos"] = (n - r["excluidos"]) * largo
    r["vendido_e"] = r["total"].astype(object)  # enteros de Python: al unir tablas no vuelven a coma flotante
    r["demanda_diaria"] = r["total"] / 10**DECIMALES / r["dias_validos"].where(r["dias_validos"] > 0)
    semanas = np.ceil(n / por_semana) - anuladas.reindex(r.index).fillna(0)
    r["intervalo_venta"] = semanas / con_venta.reindex(r.index).where(lambda x: x > 0)

    dias_rec = (n_rec - r["excl_rec"]) * largo
    dias_prev = r["dias_validos"] - dias_rec
    limite = Fraction(str(p.limite_cambio))
    # Promedios comparados como productos de enteros: a / m > b / n equivale a a × n > b × m
    reciente = r["total_rec"].astype(object) * dias_prev.astype(object)
    previa = (r["total"] - r["total_rec"]).astype(object) * dias_rec.astype(object)
    r["cambiante"] = (dias_rec > 0) & (dias_prev > 0) & (
        (reciente * limite.denominator > previa * limite.numerator)
        | (previa * limite.denominator > reciente * limite.numerator))
    return r[["dias_historia", "periodos_ventana", "periodos_excluidos", "periodos_completados", "dias_validos",
              "vendido_e", "demanda_diaria", "intervalo_venta", "cambiante", "ultimo_registro",
              "dias_sin_registros"]]


def _unir(condiciones: dict[str, pd.Series], indice) -> pd.Series:
    """Por fila, los nombres de las condiciones que se cumplen, separados por punto y coma."""
    tabla = pd.DataFrame({k: np.where(v, k, "") for k, v in condiciones.items()}, index=indice)
    return tabla.apply(lambda fila: "; ".join(x for x in fila if x), axis=1)


def _alertas(t: pd.DataFrame, e: pd.DataFrame, p: Parametros) -> pd.Series:
    """Hechos que el estado, por ser uno solo, puede ocultar. No lo modifican."""
    d = t["demanda_diaria"]
    return _unir({
        AGOTA_ANTES: (t["en_transito"] > 0) & (t["disponible"] > 0) & (d > 0)
        & (e["disponible"] <= e["en_lead_time"]),
        SIN_FISICO: t["stock_fisico"] == 0,
        SOBRECOMPROMETIDO: t["stock_comprometido"] > t["stock_fisico"],
        SIN_REGISTROS: t["dias_sin_registros"] >= p.dias_recientes,
    }, t.index)


def _motivos_confianza(t: pd.DataFrame, p: Parametros) -> pd.Series:
    return _unir({
        "demanda intermitente": t["intervalo_venta"] >= p.limite_intermitencia,
        "historia corta": t["dias_historia"] < p.ventana_dias,
        "muchos quiebres": t["periodos_excluidos"] > t["periodos_ventana"] * p.limite_excluidos,
        "demanda cambiante": t["cambiante"].eq(True),
    }, t.index)


def calcular(datos: DatosValidados, p: Parametros) -> pd.DataFrame:
    """Una fila por SKU y lugar. Los que no pueden evaluarse quedan sin indicadores."""
    columnas = [*CLAVE, *TEXTOS, "stock_fisico", "stock_comprometido", "en_transito", "lead_time_dias",
                "unidad_inconsistente", "errores"]
    t = datos.inventario[columnas].merge(
        _resumir_demanda(datos, p).reset_index(), on=CLAVE, how="left", validate="one_to_one")
    corta = (t["errores"] == "") & ~(t["dias_validos"] >= p.minimo_dias)
    t.loc[corta, "errores"] = (
        "demanda: " + t.loc[corta, "dias_validos"].fillna(0).astype(int).astype(str)
        + f" días válidos y se necesitan {p.minimo_dias}")

    d = t["demanda_diaria"]
    e, unidad = exactas(t, p)
    t["disponible"], t["posicion"] = ((e[c] / unidad).astype(float) for c in ("disponible", "posicion"))
    con_demanda = d.where(d > 0)
    t["cobertura_disponible"] = t["disponible"] / con_demanda
    t["cobertura_posicion"] = t["posicion"] / con_demanda
    t["faltante"] = (np.maximum(e["objetivo"] - e["posicion"], 0) / unidad).astype(float)
    t["exceso"] = (np.maximum(e["posicion"] - e["tope"], 0) / unidad).astype(float)

    t["motivos_confianza"] = _motivos_confianza(t, p).where(d > 0, "")
    t["confianza"] = np.select([~(d > 0), t["motivos_confianza"] != ""], ["", "baja"], "alta")

    t["alertas"] = _alertas(t, e, p)

    malas = t["errores"] != ""
    t.loc[malas, ["demanda_diaria", "disponible", "posicion", "cobertura_disponible", "cobertura_posicion",
                  "faltante", "exceso"]] = np.nan
    t.loc[malas, ["confianza", "motivos_confianza", "alertas"]] = ""
    distintas = t["unidad_inconsistente"]
    t.loc[distintas, "alertas"] = (t.loc[distintas, "alertas"] + "; " + UNIDADES).str.removeprefix("; ")
    return t
