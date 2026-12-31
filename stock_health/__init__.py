"""Cálculo de riesgo de quiebre y sobrestock. No depende de la interfaz."""

from dataclasses import dataclass

import pandas as pd

from stock_health.calculos import Parametros, calcular
from stock_health.clasificacion import clasificar
from stock_health.ingesta import ErrorArchivo, leer_csv
from stock_health.validacion import validar

__all__ = ["Analisis", "ErrorArchivo", "Parametros", "analizar"]


@dataclass(frozen=True)
class Analisis:
    resultado: pd.DataFrame
    problemas: pd.DataFrame
    demanda: pd.DataFrame
    parametros: Parametros
    fecha_corte: pd.Timestamp
    lugar: str  # cómo llama el inventario a la columna `ubicacion`: tienda, bodega, centro o ubicacion


def analizar(inventario, demanda, parametros: Parametros) -> Analisis:
    """Ejecuta el proceso completo. Cada archivo puede ser una ruta o su contenido en bytes."""
    datos = validar(leer_csv(inventario, "inventario"), leer_csv(demanda, "demanda"), parametros.dias_periodo)
    resultado = clasificar(calcular(datos, parametros), parametros)
    return Analisis(resultado, datos.problemas, datos.demanda, parametros, datos.fecha_corte, datos.lugar)
