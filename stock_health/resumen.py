"""Cruces de situación por SKU, por lugar o por categoría."""

import pandas as pd

from stock_health.clasificacion import ALTO, ESTADOS, SIN_DISPONIBLE

URGENTES = [SIN_DISPONIBLE, ALTO]


def cruce(resultado: pd.DataFrame, por: str) -> pd.DataFrame:
    """Cuenta filas por situación. Primero van los grupos con más casos urgentes y luego con más faltante."""
    t = pd.crosstab(resultado[por], resultado["estado"]).reindex(columns=ESTADOS, fill_value=0)
    t.columns.name = None
    t["total"] = t[ESTADOS].sum(axis=1)
    t["urgentes"] = t[URGENTES].sum(axis=1)
    urgentes = resultado[resultado["estado"].isin(URGENTES)]
    t["faltante"] = urgentes.groupby(por)["faltante"].sum().round(6).reindex(t.index, fill_value=0.0)
    if por == "sku":  # no se suman kilos con cajas
        t.loc[resultado.loc[resultado["unidad_inconsistente"], "sku"].unique(), "faltante"] = float("nan")
    return t.reset_index().sort_values(["urgentes", "faltante", por], ascending=[False, False, True],
                                       ignore_index=True)


def separar_pequenos(t: pd.DataFrame, minimo: int = 4, maximo: int = 10) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Divide el cruce entre los grupos que se muestran por separado y los que conviene agrupar."""
    grandes = t[t["total"] >= minimo]
    principales = (t if grandes.empty else grandes).head(maximo)
    resto = t.drop(principales.index)
    return (t, resto.iloc[:0]) if len(resto) == 1 else (principales, resto)
