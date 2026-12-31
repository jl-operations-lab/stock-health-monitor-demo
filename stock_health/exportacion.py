"""Descarga de resultados en CSV y Excel."""

import io

import pandas as pd

from stock_health.calculos import Parametros
from stock_health.red import Red, ReglasTraslado

COLUMNAS = [
    "prioridad", "sku", "ubicacion", "descripcion", "categoria", "unidad", "estado", "motivo", "accion",
    "confianza", "motivos_confianza", "alertas", "stock_fisico", "stock_comprometido", "en_transito", "lead_time_dias",
    "disponible", "posicion", "demanda_diaria", "cobertura_disponible", "cobertura_posicion", "faltante",
    "exceso", "dias_validos", "periodos_excluidos", "periodos_completados",
    "ultimo_registro",
]


def _neutralizar(t: pd.DataFrame) -> pd.DataFrame:
    """Evita que una planilla ejecute como fórmula un texto. Se aplica a toda descarga, sin elegir columnas."""
    def celda(x):
        return "'" + x if isinstance(x, str) and x.startswith(("=", "+", "-", "@", "\t", "\r")) else x

    t = t.rename(columns=celda)
    textos = [c for c in t if not pd.api.types.is_numeric_dtype(t[c])]
    return t.assign(**{c: t[c].map(celda) for c in textos})


def tabla_resultados(resultado: pd.DataFrame) -> pd.DataFrame:
    return resultado[COLUMNAS].sort_values(["prioridad", "estado", "sku", "ubicacion"], ignore_index=True)


def _sin_opcionales_vacias(t: pd.DataFrame) -> pd.DataFrame:
    """Quita descripción, categoría o unidad cuando los datos no las traen."""
    return t.drop(columns=[c for c in ("descripcion", "categoria", "unidad") if (t[c] == "").all()])


def _para_descargar(resultado: pd.DataFrame, lugar: str) -> pd.DataFrame:
    t = _sin_opcionales_vacias(tabla_resultados(resultado))
    t["ultimo_registro"] = t["ultimo_registro"].dt.strftime("%d-%m-%Y").fillna("")
    return t.rename(columns={"ubicacion": lugar})


def a_csv(resultado: pd.DataFrame, lugar: str = "ubicacion", regional: bool = False) -> bytes:
    """`regional` usa punto y coma y coma decimal, como Excel configurado para Chile."""
    formato = {"sep": ";", "decimal": ","} if regional else {}
    t = _neutralizar(_para_descargar(resultado, lugar))
    return t.to_csv(index=False, lineterminator="\n", **formato).encode("utf-8-sig")


def _libro(hojas: dict[str, pd.DataFrame]) -> bytes:
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as libro:
        for nombre, tabla in hojas.items():
            _neutralizar(tabla).to_excel(libro, sheet_name=nombre, index=False)
            hoja = libro.sheets[nombre]
            hoja.freeze_panes = "A2"
            hoja.auto_filter.ref = hoja.dimensions
            for columna in hoja.columns:
                ancho = max(len(str(c.value)) for c in columna[:200] if c.value is not None)
                hoja.column_dimensions[columna[0].column_letter].width = min(ancho + 2, 60)
    return salida.getvalue()


def _hoja_parametros(p: Parametros, origen: str, fecha_corte: pd.Timestamp, otras: list[tuple]) -> pd.DataFrame:
    return pd.DataFrame([
        ("Origen de los datos", origen),
        ("Fecha de corte", f"{fecha_corte:%d-%m-%Y}"),
        ("Frecuencia de la demanda", "diaria" if p.dias_periodo == 1 else "semanal"),
        ("Margen de seguridad (días)", p.margen_dias),
        ("Ciclo de reposición (días)", p.ciclo_dias),
        ("Ventana de demanda (días)", p.ventana_dias),
        ("Mínimo de días válidos", p.minimo_dias),
        *otras,
    ], columns=["parametro", "valor"])


def a_excel(resultado: pd.DataFrame, problemas: pd.DataFrame, p: Parametros, origen: str,
            fecha_corte: pd.Timestamp, lugar: str = "ubicacion") -> bytes:
    return _libro({
        "Resultados": _para_descargar(resultado, lugar),
        "Problemas": problemas.rename(columns={"ubicacion": lugar}),
        "Parámetros": _hoja_parametros(p, origen, fecha_corte, [
            ("Alcance", "Estimación por reglas. No predice quiebres ni recomienda cantidades de compra.")])})


def red_a_excel(red: Red, p: Parametros, reglas: ReglasTraslado, origen: str, fecha_corte: pd.Timestamp,
                filtros: dict[str, list[str]] | None = None) -> bytes:
    """`filtros` son los que limitaron los datos: título y valores elegidos."""
    return _libro({
        "Red por SKU": red.por_sku,
        "Traslados": red.traslados,
        "Parámetros": _hoja_parametros(p, origen, fecha_corte, [
            *([(f"Filtro: {titulo}", ", ".join(valores)) for titulo, valores in filtros.items()] if filtros else
              [("Filtros", "ninguno")]),
            ("SKU excluidos por tener distintas unidades de medida", ", ".join(red.excluidos) or "ninguno"),
            ("El origen cubre su lead time sin tránsito", "sí" if reglas.exige_disponible else "no"),
            ("Resguardo adicional del origen (días)", reglas.resguardo_dias),
            ("Alcance", "Unidades por evaluar. No es una orden de compra ni de traslado.")])})
