"""Vista de red: qué falta sumando todos los lugares y qué puede resolverse con traslados."""

import heapq
from dataclasses import dataclass
from fractions import Fraction
from functools import cache

import numpy as np
import pandas as pd

from stock_health.calculos import Parametros, exactas
from stock_health.clasificacion import INSUFICIENTES

HAY_RANGO, SIN_ENTERO, YA_SOBRA = "Hay rango", "Ninguna cantidad entera", "Ya hay sobrestock"
EXACTAS = ["posicion_e", "objetivo_e", "tope_e"]
FINURA = 2**64  # pasos en que se divide el 100% del objetivo para buscar el nivel común
TAMANO_EXACTO = 12  # orígenes más destinos hasta los que se revisan todas las combinaciones


@dataclass(frozen=True)
class ReglasTraslado:
    resguardo_dias: int = 0  # días que el origen conserva por sobre su objetivo
    exige_disponible: bool = True  # el origen debe cubrir su lead time sin contar el tránsito

    def __post_init__(self):
        if not isinstance(self.resguardo_dias, int) or self.resguardo_dias < 0:
            raise ValueError("resguardo_dias debe ser un entero, 0 o más")


@dataclass(frozen=True)
class Red:
    por_sku: pd.DataFrame
    traslados: pd.DataFrame  # sku, desde, hacia, unidades y coberturas antes y después
    excluidos: list[str]  # SKU con distintas unidades de medida: no pueden sumarse ni trasladarse


def _hacia_arriba(x: pd.Series, unidad: int) -> pd.Series:
    """Unidades completas que cubren esa cantidad exacta, 0 o más."""
    return np.maximum(-(-x // unidad), 0).astype("int64")


def _hacia_abajo(x: pd.Series, unidad: int) -> pd.Series:
    """Unidades completas que caben en esa cantidad exacta, 0 o más."""
    return np.maximum(x // unidad, 0).astype("int64")


def _por_lugar(resultado: pd.DataFrame, p: Parametros, reglas: ReglasTraslado) -> tuple[pd.DataFrame, int]:
    """Lo que falta y lo que se puede ceder en cada lugar. Las columnas `_e` son exactas; el entero dice su unidad."""
    evaluables = resultado[(resultado["estado"] != INSUFICIENTES) & ~resultado["unidad_inconsistente"]]
    e, unidad = exactas(evaluables, p)
    t = evaluables[["sku", "ubicacion", "demanda_diaria", "posicion"]].copy()
    t["posicion_e"], t["objetivo_e"], t["tope_e"] = e["posicion"], e["objetivo"], e["tope"]
    sobre_objetivo = e["posicion"] - e["objetivo"]
    t["falta"] = _hacia_arriba(-sobre_objetivo, unidad)
    t["sobra"] = _hacia_abajo(sobre_objetivo, unidad)  # antes de aplicar la regla de origen
    en_mano = e["disponible"] - e["en_lead_time"] if reglas.exige_disponible else e["disponible"]
    t["excedente"] = _hacia_abajo(np.minimum(en_mano, sobre_objetivo - e["por_dia"] * reglas.resguardo_dias), unidad)
    return t, unidad


def trasladable(resultado: pd.DataFrame, p: Parametros, reglas: ReglasTraslado) -> int:
    """Unidades que pueden moverse con esas reglas, sin decidir entre qué lugares."""
    t = _por_lugar(resultado, p, reglas)[0].groupby("sku")[["falta", "excedente"]].sum()
    return int(t.min(axis=1).sum())


def repartir(unidades: int, posicion: list[int], objetivo: list[int], falta: list[int], unidad: int = 1) -> list[int]:
    """Reparte lo que no alcanza. Cada unidad va al lugar con menor porcentaje de su objetivo cubierto.

    Posición y objetivo son enteros exactos, con `unidad` de ellos por cada unidad. Los porcentajes se comparan como
    fracciones y los empates siguen el orden de la lista. Con objetivo 0 solo puede faltar lo ya comprometido por sobre lo
    que hay: eso va primero.
    """
    dado, n = [0] * len(falta), []
    for j, u in enumerate(falta):
        if objetivo[j] > 0:
            n.append(j)
        else:
            dado[j] = min(u, unidades)
            unidades -= dado[j]
    if not n or not unidades:
        return dado

    def hasta(nivel):
        """Unidades que se entregan mientras cada lugar esté bajo nivel / FINURA de su objetivo."""
        return {j: min(falta[j], max(0, -((posicion[j] * FINURA - nivel * objetivo[j]) // (unidad * FINURA)))) for j in n}

    # Primero sube a todos al mayor nivel común que alcance; así no se recorre unidad por unidad.
    bajo, alto = min(posicion[j] * FINURA // objetivo[j] for j in n), FINURA + 1
    while alto - bajo > 1:
        medio = (bajo + alto) // 2
        bajo, alto = (medio, alto) if sum(hasta(medio).values()) <= unidades else (bajo, medio)
    for j, u in hasta(bajo).items():
        dado[j] = u
        unidades -= u

    def cubierto(j):
        return Fraction(posicion[j] + dado[j] * unidad, objetivo[j]), j

    cola = [cubierto(j) for j in n if dado[j] < falta[j]]
    heapq.heapify(cola)
    for _ in range(unidades):
        _, j = heapq.heappop(cola)
        dado[j] += 1
        if dado[j] < falta[j]:
            heapq.heappush(cola, cubierto(j))
    return dado


def _cuantos(meta: int, mayores: list[int]) -> int:
    """Cuántos de los mayores se necesitan, como mínimo, para sumar la meta."""
    suma = 0
    for k, x in enumerate(mayores, 1):
        suma += x
        if suma >= meta:
            return k
    raise ValueError("La oferta no alcanza")


def cota_movimientos(oferta: list[int], demanda: list[int]) -> int:
    """Número de movimientos que ninguna solución puede bajar."""
    o, d = sorted(oferta, reverse=True), sorted(demanda, reverse=True)
    cota = max(sum(_cuantos(x, o) for x in d), _cuantos(sum(d), o))
    if sum(o) == sum(d):  # todos los orígenes se vacían
        cota = max(cota, sum(_cuantos(x, d) for x in o))
    return cota


def _voraz(oferta, demanda, ajustado: bool, conocidos: frozenset):
    """Una solución rápida: evita dividir una entrega y calza cantidades iguales."""
    resta, movimientos = list(oferta), []
    pendientes = sorted(range(len(demanda)), key=lambda j: (-demanda[j], j))
    for exactos in (True, False):
        for j in list(pendientes):
            falta = demanda[j]
            while falta:
                iguales = [i for i, x in enumerate(resta) if x == falta]
                if exactos and not iguales:
                    break
                caben = iguales or [i for i, x in enumerate(resta) if x >= falta]
                if caben:
                    i = min(caben, key=lambda i: ((i, j) not in conocidos, resta[i] if ajustado else -resta[i], i))
                else:
                    i = max(range(len(resta)), key=lambda i: (resta[i], -i))
                u = min(resta[i], falta)
                movimientos.append((i, j, u))
                resta[i] -= u
                falta -= u
            if not falta:
                pendientes.remove(j)
    return movimientos


def _exacto(oferta, demanda):
    """Revisa todas las formas de separar el problema en grupos independientes.

    Un grupo con k orígenes y m destinos necesita k + m - 1 movimientos. Como los destinos son fijos, conviene la
    separación con menos orígenes sobrantes por grupo.
    """
    n, m = len(oferta), len(demanda)
    suma_o = [sum(oferta[i] for i in range(n) if s >> i & 1) for s in range(1 << n)]
    suma_d = [sum(demanda[j] for j in range(m) if s >> j & 1) for s in range(1 << m)]

    @cache
    def mejor(origenes, destinos):
        if not destinos:
            return 0, ()
        primero = destinos & -destinos
        otros, solucion = destinos ^ primero, None
        g = otros
        while True:
            grupo = g | primero
            s = origenes
            while s:
                if suma_o[s] >= suma_d[grupo]:
                    costo = s.bit_count() - 1
                    if solucion is None or costo < solucion[0]:
                        resto = mejor(origenes ^ s, destinos ^ grupo)
                        if resto and (solucion is None or costo + resto[0] < solucion[0]):
                            solucion = costo + resto[0], ((s, grupo), *resto[1])
                s = (s - 1) & origenes
            if not g:
                return solucion
            g = (g - 1) & otros

    movimientos = []
    for s, g in mejor((1 << n) - 1, (1 << m) - 1)[1]:
        fuentes = [[i, oferta[i]] for i in range(n) if s >> i & 1]
        for j in (j for j in range(m) if g >> j & 1):
            falta = demanda[j]
            while falta:
                u = min(fuentes[0][1], falta)
                movimientos.append((fuentes[0][0], j, u))
                fuentes[0][1] -= u
                falta -= u
                if not fuentes[0][1]:
                    fuentes.pop(0)
    return movimientos


def emparejar(oferta: list[int], demanda: list[int], conocidos: frozenset = frozenset()):
    """Cubre toda la demanda con pocos movimientos. Devuelve los movimientos y si se demostró que son el mínimo.

    `conocidos` son pares (origen, destino) que ya usa otro SKU; se prefieren solo entre soluciones igual de cortas.
    """
    opciones = [_voraz(oferta, demanda, ajustado, c) for ajustado in (True, False) for c in (conocidos, frozenset())]
    if sum(oferta) == sum(demanda):
        opciones += [[(i, j, u) for j, i, u in _voraz(demanda, oferta, ajustado, frozenset())]
                     for ajustado in (True, False)]
    mejor = min(opciones, key=lambda ms: (len(ms), sum((i, j) not in conocidos for i, j, _ in ms)))
    if len(mejor) == cota_movimientos(oferta, demanda):
        return mejor, True
    if len(oferta) + len(demanda) > TAMANO_EXACTO:
        return mejor, False
    exacto = _exacto(oferta, demanda)
    return (exacto if len(exacto) < len(mejor) else mejor), True


def _traslados_de(t: pd.DataFrame, unidad: int, pares: set):
    """Decide los traslados de un SKU. `pares` acumula los pares de lugares usados por los SKU anteriores."""
    origenes, destinos = t[t["excedente"] > 0], t[t["falta"] > 0]
    oferta, demanda = origenes["excedente"].tolist(), destinos["falta"].tolist()
    if sum(oferta) < sum(demanda):
        demanda = repartir(sum(oferta), destinos["posicion_e"].tolist(), destinos["objetivo_e"].tolist(), demanda, unidad)
        destinos = destinos[np.array(demanda) > 0]
        demanda = [u for u in demanda if u]
    desde, hacia = origenes["ubicacion"].tolist(), destinos["ubicacion"].tolist()
    conocidos = frozenset((i, j) for i, a in enumerate(desde) for j, b in enumerate(hacia) if (a, b) in pares)
    movimientos, demostrado = emparejar(oferta, demanda, conocidos)
    filas = [(desde[i], hacia[j], u) for i, j, u in movimientos]
    pares.update((a, b) for a, b, _ in filas)
    return filas, demostrado


def _lectura(f) -> str:
    if not f.faltan:
        return "Sobra en la red" if f.exceso_red > 0 else "Sin faltante"
    partes = ["trasladar"] if f.traslado else []
    if f.necesidad_neta:
        partes.append("evaluar compra")
    elif f.protegido:
        partes.append("revisar unidades protegidas")
    if not partes:
        return "Solo efecto de redondeo"
    return " y ".join(partes).capitalize()


def planificar(resultado: pd.DataFrame, p: Parametros, reglas: ReglasTraslado = ReglasTraslado()) -> Red:
    """Resume cada SKU en toda la red y propone traslados a evaluar."""
    t, unidad = _por_lugar(resultado, p, reglas)
    t = t.sort_values(["sku", "ubicacion"], ignore_index=True)
    t["corto"] = t["falta"] > 0
    s = t.groupby("sku").agg(
        lugares=("ubicacion", "size"), lugares_con_faltante=("corto", "sum"), faltan=("falta", "sum"),
        excedente=("excedente", "sum"), sobra=("sobra", "sum"), demanda_diaria=("demanda_diaria", "sum"), posicion=("posicion", "sum"),
        **{c: (c, "sum") for c in EXACTAS})
    s["sin_evaluar"] = (resultado["estado"] == INSUFICIENTES).groupby(resultado["sku"]).sum().reindex(s.index)
    s["traslado"] = s[["faltan", "excedente"]].min(axis=1)
    s["pendiente"] = s["faltan"] - s["traslado"]
    s["necesidad_neta"] = _hacia_arriba(s["objetivo_e"] - s["posicion_e"], unidad)
    # Lo que ni se traslada ni falta en la red se debe solo a dos causas. Sin redondear a unidades enteras y sin regla
    # de origen, faltante = trasladable + necesidad neta; por eso todo lo que no es protección es redondeo.
    s["protegido"] = s[["faltan", "sobra"]].min(axis=1) - s["traslado"]
    s["redondeo"] = s["pendiente"] - s["necesidad_neta"] - s["protegido"]
    s["tope_sin_sobrestock"] = _hacia_abajo(s["tope_e"] - s["posicion_e"], unidad)
    s["exceso_red"] = (np.maximum(s["posicion_e"] - s["tope_e"], 0) / unidad).astype(float)
    # Un tope de 0 puede significar tres cosas: no conviene comprar más, ya sobra, o con muy poca demanda una unidad entera
    # cubre lo que falta y a la vez pasa el límite.
    s["rango_compra"] = np.select(
        [s["exceso_red"] > 0, s["necesidad_neta"] > s["tope_sin_sobrestock"]], [YA_SOBRA, SIN_ENTERO], HAY_RANGO)
    s["cobertura_red"] = (s["posicion"] / s["demanda_diaria"].where(s["demanda_diaria"] > 0)).astype(float)
    s["movimientos"], s["minimo_demostrado"] = 0, True

    pares, filas = set(), []
    por_sku = dict(tuple(t[t["sku"].isin(s.index[s["traslado"] > 0])].groupby("sku")))
    # Los SKU con más por mover van primero: sus pares de lugares pueden servirles a los demás.
    for sku in s[s["traslado"] > 0].sort_values("traslado", ascending=False, kind="stable").index:
        propias, demostrado = _traslados_de(por_sku[sku], unidad, pares)
        s.loc[sku, ["movimientos", "minimo_demostrado"]] = [len(propias), demostrado]
        filas += [(sku, *f) for f in propias]
    s["lectura"] = [_lectura(f) for f in s.itertuples()]
    s = s.drop(columns=[*EXACTAS, "sobra"]).reset_index()
    s = s.sort_values(["necesidad_neta", "faltan", "sku"], ascending=[False, False, True], ignore_index=True)

    m = pd.DataFrame(filas, columns=["sku", "desde", "hacia", "unidades"]).astype({"unidades": "int64"})
    lugar = t.set_index(["sku", "ubicacion"])
    for extremo, signo in (("desde", -1), ("hacia", 1)):
        claves = pd.MultiIndex.from_frame(m[["sku", extremo]])
        base = lugar.reindex(claves)
        dias = base["demanda_diaria"].where(base["demanda_diaria"] > 0).to_numpy(dtype=float)
        movido = m.groupby(["sku", extremo])["unidades"].transform("sum").to_numpy()
        antes = base["posicion"].to_numpy(dtype=float)
        m[f"cobertura_{extremo}_antes"] = antes / dias
        m[f"cobertura_{extremo}_despues"] = (antes + signo * movido) / dias
    m = m.sort_values(["desde", "hacia", "unidades", "sku"], ascending=[True, True, False, True], ignore_index=True)
    return Red(s, m, sorted(resultado.loc[resultado["unidad_inconsistente"], "sku"].unique()))
