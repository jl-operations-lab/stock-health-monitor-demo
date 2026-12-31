"""Lectura de los CSV como texto. No interpreta fechas ni cantidades."""

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

SEPARADORES = (",", ";", "\t")
INVISIBLES = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")  # Excel no los admite


class ErrorArchivo(ValueError):
    """El archivo completo no puede usarse. El mensaje está escrito para el usuario."""


@dataclass(frozen=True)
class Tabla:
    nombre: str
    datos: pd.DataFrame  # todo texto, con la línea de origen en la columna `_fila`
    separador: str


def leer_csv(origen: str | Path | bytes, nombre: str) -> Tabla:
    contenido = origen if isinstance(origen, bytes) else Path(origen).read_bytes()
    if b"\x00" in contenido or contenido.startswith(b"PK"):
        raise ErrorArchivo(f"{nombre}: el archivo no es un CSV. Si es de Excel, guárdalo como CSV UTF-8.")
    try:
        texto = contenido.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = contenido.decode("cp1252", errors="replace")
    if not texto.strip():
        raise ErrorArchivo(f"{nombre}: el archivo está vacío.")

    primera = next(linea for linea in texto.splitlines() if linea.strip())
    separador = max(SEPARADORES, key=primera.count)
    lector = csv.reader(io.StringIO(texto, newline=""), delimiter=separador)
    columnas, filas = None, []
    try:
        for campos in lector:
            if not any(c.strip() for c in campos):
                continue
            if columnas is None:
                columnas = [c.strip().lower() for c in campos]
                continue
            if len(campos) != len(columnas):
                raise ErrorArchivo(
                    f"{nombre}, fila {lector.line_num}: tiene {len(campos)} valores y se esperaban "
                    f"{len(columnas)}. Revisa separadores y comillas.")
            for columna, c in zip(columnas, campos, strict=True):
                if INVISIBLES.search(c):
                    raise ErrorArchivo(
                        f"{nombre}, fila {lector.line_num}, columna {columna}: hay un carácter de control invisible. "
                        "Bórralo o vuelve a exportar el archivo.")
            filas.append([lector.line_num, *(c.strip() for c in campos)])
    except csv.Error as e:
        raise ErrorArchivo(f"{nombre}, fila {lector.line_num}: no se pudo leer ({e}).") from e

    repetidas = sorted({c for c in columnas if columnas.count(c) > 1})
    if repetidas:
        raise ErrorArchivo(f"{nombre}: hay columnas repetidas: {', '.join(repetidas)}.")
    if not filas:
        raise ErrorArchivo(f"{nombre}: el archivo tiene encabezado, pero no tiene datos.")
    datos = pd.DataFrame([f[1:] for f in filas], columns=columnas)
    # Una columna `_fila` del usuario no se usa, igual que cualquier otra que no esté en la especificación.
    datos = datos.drop(columns="_fila", errors="ignore")
    datos.insert(0, "_fila", [f[0] for f in filas])
    return Tabla(nombre, datos, separador)
