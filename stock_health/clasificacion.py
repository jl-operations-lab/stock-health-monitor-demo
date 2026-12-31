"""Estado, motivo, acción y prioridad. Las reglas se aplican en el orden de la especificación."""

import numpy as np
import pandas as pd

from stock_health.calculos import Parametros, exactas

INSUFICIENTES = "Datos insuficientes"
SIN_DEMANDA = "Sin demanda reciente"
SIN_DISPONIBLE = "Sin disponible"
ALTO = "Riesgo alto"
MEDIO = "Riesgo medio"
TRANSITO = "Depende del tránsito"
SOBRESTOCK = "Posible sobrestock"
NORMAL = "Normal"
ESTADOS = [SIN_DISPONIBLE, ALTO, MEDIO, TRANSITO, SOBRESTOCK, SIN_DEMANDA, INSUFICIENTES, NORMAL]
ATENCION = [SIN_DISPONIBLE, ALTO, MEDIO, TRANSITO]

ACCIONES = {
    INSUFICIENTES: "Completar o corregir los datos indicados",
    SIN_DEMANDA: "Si queda stock, revisar si el producto está obsoleto",
    SIN_DISPONIBLE: "Confirmar el stock y las recepciones pendientes",
    ALTO: "Revisar reposición urgente o alternativas de abastecimiento",
    MEDIO: "Revisar si corresponde reponer ahora",
    TRANSITO: "Confirmar la fecha de llegada de lo pedido",
    SOBRESTOCK: "Revisar próximos pedidos y la vigencia de la demanda",
    NORMAL: "Sin acción",
}


def numero(valor: float, decimales: int = 1) -> str:
    """Formato para leer en español: 1.234,5"""
    texto = f"{valor:,.{decimales}f}"
    if "." in texto:
        texto = texto.rstrip("0").rstrip(".")
    return texto.translate(str.maketrans(",.", ".,"))


def _motivo(f, p: Parametros) -> str:
    plazo = numero(f.lead_time_dias)
    cobertura = f"cobertura de {numero(f.cobertura_posicion)} días con lo que está en tránsito"
    if f.estado == INSUFICIENTES:
        return f.errores
    if f.estado == SIN_DEMANDA:
        quedan = f"quedan {numero(f.disponible)} disponibles" if f.disponible > 0 else "no quedan unidades disponibles"
        return f"Sin ventas en {int(f.dias_validos)} días válidos; {quedan}"
    if f.estado == SIN_DISPONIBLE:
        if f.stock_fisico == 0:
            return "Quiebre observado: el stock físico es 0"
        return f"Stock comprometido por completo: {numero(f.stock_comprometido)} de {numero(f.stock_fisico)}"
    if f.estado == ALTO:
        return f"No dura más que el lead time: {cobertura} y lead time de {plazo}"
    if f.estado == MEDIO:
        return f"Supera el lead time, pero no el margen de {p.margen_dias} días: {cobertura} y lead time de {plazo}"
    if f.estado == TRANSITO:
        return (f"Lo disponible dura {numero(f.cobertura_disponible)} días y el lead time es {plazo}; "
                f"depende de {numero(f.en_transito)} en tránsito")
    limite = numero(f.lead_time_dias + p.margen_dias + p.ciclo_dias)
    if f.estado == SOBRESTOCK:
        return f"Supera el límite de {limite} días: {cobertura}"
    return f"Entre el margen y el límite de {limite} días: {cobertura}"


def clasificar(t: pd.DataFrame, p: Parametros) -> pd.DataFrame:
    e, _ = exactas(t, p)
    reglas = [
        (t["errores"] != "", INSUFICIENTES),
        (t["demanda_diaria"] == 0, SIN_DEMANDA),
        (t["disponible"] <= 0, SIN_DISPONIBLE),
        (e["posicion"] <= e["en_lead_time"], ALTO),
        (e["posicion"] <= e["objetivo"], MEDIO),
        (e["disponible"] <= e["en_lead_time"], TRANSITO),
        (e["posicion"] > e["tope"], SOBRESTOCK),
    ]
    t = t.assign(estado=np.select([r for r, _ in reglas], [e for _, e in reglas], NORMAL))
    t["motivo"] = [_motivo(f, p) for f in t.itertuples()]
    t["accion"] = t["estado"].map(ACCIONES)

    # Mayor faltante primero, comparado con enteros exactos
    cola = t[t["estado"].isin(ATENCION)].assign(
        nivel=lambda x: x["estado"].map(ATENCION.index), orden=np.minimum(e["posicion"] - e["objetivo"], 0))
    cola = cola.sort_values(["nivel", "orden", "sku", "ubicacion"])
    t["prioridad"] = pd.Series(range(1, len(cola) + 1), index=cola.index, dtype="Int64")
    return t
