"""Cálculo de control de la Vista de red, con fracciones exactas y métodos distintos a los de la aplicación.

Reparte unidad por unidad y busca el mínimo de movimientos probando conjuntos de pares cada vez mayores.
No importa nada de `stock_health`.
"""

from fractions import Fraction
from itertools import combinations
from math import ceil, floor


def lugares(inventario, resultados, margen=7, ciclo=30, resguardo=0, exige_disponible=True):
    """Devuelve {sku: [(lugar, d, posicion, objetivo, tope, falta, excedente)]}."""
    salida = {}
    for f in inventario:
        c = resultados[f["sku"], f["ubicacion"]]
        if c["estado"] == "Datos insuficientes":
            continue
        d, plazo = c["demanda_diaria"], Fraction(f["lead_time_dias"])
        objetivo = d * (plazo + margen)
        reserva = d * plazo if exige_disponible else 0
        libre = min(c["disponible"] - reserva, c["posicion"] - objetivo - d * resguardo)
        salida.setdefault(f["sku"], []).append((
            f["ubicacion"], d, c["posicion"], objetivo, objetivo + d * ciclo,
            max(0, ceil(objetivo - c["posicion"])), max(0, floor(libre))))
    return salida


def reparto(unidades, cortos):
    """`cortos` es [(lugar, posicion, objetivo, falta)]. Entrega de a una unidad al menos cubierto."""
    dado = {c[0]: 0 for c in cortos}
    for _ in range(unidades):
        abiertos = [c for c in cortos if dado[c[0]] < c[3]]
        elegido = min(abiertos, key=lambda c: (
            c[2] > 0, Fraction(c[1] + dado[c[0]]) / c[2] if c[2] else 0, c[0]))
        dado[elegido[0]] += 1
    return dado


def _alcanza(pares, oferta, demanda):
    """Flujo máximo por caminos: ¿cubren estos pares toda la demanda?"""
    resta, falta = list(oferta), list(demanda)
    flujo = dict.fromkeys(pares, 0)

    def buscar(j, vistos):
        """Consigue una unidad más para el destino j, reordenando lo ya asignado si hace falta."""
        for i, k in pares:
            if k != j or i in vistos:
                continue
            vistos.add(i)
            if resta[i]:
                resta[i] -= 1
                flujo[i, j] += 1
                return True
            for i2, otro in pares:
                if i2 == i and otro != j and flujo[i, otro] and buscar(otro, vistos):
                    flujo[i, otro] -= 1
                    flujo[i, j] += 1
                    return True
        return False

    for j in range(len(falta)):
        while falta[j]:
            if not buscar(j, set()):
                return False
            falta[j] -= 1
    return True


def minimo_movimientos(oferta, demanda):
    todos = [(i, j) for i in range(len(oferta)) for j in range(len(demanda))]
    for k in range(len(demanda), len(todos) + 1):
        if any(_alcanza(p, oferta, demanda) for p in combinations(todos, k)):
            return k
    raise ValueError("La oferta no alcanza")
