"""Cálculo de control, separado de la aplicación.

Sigue docs/especificacion.md con aritmética exacta y sin Pandas. La aplicación no debe importarlo:
su utilidad depende de que ambos cálculos sean independientes.
"""

import csv
from collections import Counter, defaultdict
from datetime import date, timedelta
from fractions import Fraction

VENTANA, MINIMO, RECIENTE = 91, 28, 28
ATENCION = ["Sin disponible", "Riesgo alto", "Riesgo medio", "Depende del tránsito"]
INSUFICIENTES = "Datos insuficientes"


def leer(ruta):
    with open(ruta, encoding="utf-8", newline="") as f:
        filas = csv.DictReader(f)
        filas.fieldnames = ["ubicacion" if c == "tienda" else c for c in filas.fieldnames]
        return list(filas)


def numero(texto):
    try:
        valor = Fraction(texto.strip())
    except (ValueError, ZeroDivisionError):
        return None
    return valor if valor >= 0 else None


def periodos_de(filas, corte, largo):
    """Devuelve {inicio: (cantidad, sin_stock)}, o None si hay un error de datos."""
    leidos = {}
    for f in filas:
        inicio = date.fromisoformat(f["fecha"])
        if inicio + timedelta(days=largo - 1) > corte:
            continue
        cantidad = numero(f["cantidad"])
        if cantidad is None or inicio in leidos:
            return None
        leidos[inicio] = (cantidad, f.get("sin_stock", "no") == "si")
    return leidos


def confianza_de(validos, excluidos, primero, corte, largo):
    motivos = []
    semanas = defaultdict(Fraction)
    for inicio, cantidad in validos.items():
        semanas[(corte - inicio).days // 7] += cantidad
    con_venta = sum(1 for v in semanas.values() if v > 0)
    if Fraction(len(semanas), con_venta) >= Fraction(132, 100):
        motivos.append("demanda intermitente")
    if (corte - primero).days + 1 < VENTANA:
        motivos.append("historia corta")
    if Fraction(excluidos, excluidos + len(validos)) > Fraction(1, 4):
        motivos.append("muchos quiebres")
    limite = corte - timedelta(days=RECIENTE)
    nuevos = [c for i, c in validos.items() if i > limite]
    previos = [c for i, c in validos.items() if i <= limite]
    if nuevos and previos:
        a = sum(nuevos) / (len(nuevos) * largo)
        b = sum(previos) / (len(previos) * largo)
        if a > b * Fraction(3, 2) or a < b * Fraction(2, 3):
            motivos.append("demanda cambiante")
    return motivos


def cierre(corte, demanda, largo):
    """Último día del último período completo, según el día en que empiezan las semanas."""
    if largo == 7 and demanda:
        inicio = date.fromisoformat(demanda[0]["fecha"])
        return corte - timedelta(days=((corte - inicio).days + 1) % 7)
    return corte


def evaluar(fila, filas_demanda, corte, largo, margen, ciclo):
    malo = {"estado": INSUFICIENTES}
    fisico, plazo = numero(fila["stock_fisico"]), numero(fila["lead_time_dias"])
    comprometido, transito = numero(fila["stock_comprometido"]), numero(fila["en_transito"])
    if None in (fisico, comprometido, transito) or not plazo:
        return malo
    leidos = periodos_de(filas_demanda, corte, largo)
    if not leidos:
        return malo
    primero = min(leidos)
    validos, excluidos = {}, 0
    for k in range(VENTANA // largo):
        inicio = corte + timedelta(days=1) - timedelta(days=largo * (k + 1))
        if inicio < primero:
            break
        cantidad, sin_stock = leidos.get(inicio, (Fraction(0), False))
        if sin_stock:
            excluidos += 1
        else:
            validos[inicio] = cantidad
    dias = len(validos) * largo
    if dias < MINIMO:
        return malo
    d = sum(validos.values()) / dias
    disponible = fisico - comprometido
    posicion = disponible + transito
    if d == 0:
        estado = "Sin demanda reciente"
    elif disponible <= 0:
        estado = "Sin disponible"
    elif posicion <= d * plazo:
        estado = "Riesgo alto"
    elif posicion <= d * (plazo + margen):
        estado = "Riesgo medio"
    elif disponible <= d * plazo:
        estado = "Depende del tránsito"
    elif posicion > d * (plazo + margen + ciclo):
        estado = "Posible sobrestock"
    else:
        estado = "Normal"
    motivos = confianza_de(validos, excluidos, primero, corte, largo) if d else []
    return {
        "estado": estado, "demanda_diaria": d, "disponible": disponible, "posicion": posicion,
        "faltante": max(Fraction(0), d * (plazo + margen) - posicion),
        "exceso": max(Fraction(0), posicion - d * (plazo + margen + ciclo)),
        "confianza": ("baja" if motivos else "alta") if d else "", "motivos": "; ".join(motivos),
    }


def calcular(inventario, demanda, largo, margen=7, ciclo=30):
    """Devuelve {(sku, ubicacion): resultado}. `largo` es 1 (diaria) o 7 (semanal)."""
    por_clave = defaultdict(list)
    for f in demanda:
        por_clave[f["sku"], f["ubicacion"]].append(f)
    veces = Counter((f["sku"], f["ubicacion"]) for f in inventario)
    salida = {}
    corte = cierre(date.fromisoformat(inventario[0]["fecha_corte"]), demanda, largo)
    for f in inventario:
        clave = (f["sku"], f["ubicacion"])
        if veces[clave] > 1:
            salida[clave] = {"estado": INSUFICIENTES}
        else:
            salida[clave] = evaluar(f, por_clave[clave], corte, largo, margen, ciclo)
    lista = [c for c, r in salida.items() if r["estado"] in ATENCION]
    lista.sort(key=lambda c: (ATENCION.index(salida[c]["estado"]), -salida[c]["faltante"], c))
    for puesto, clave in enumerate(lista, 1):
        salida[clave]["prioridad"] = puesto
    return salida
