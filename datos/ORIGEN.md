# Origen de los datos

## `demo/`

Adaptación de **VN2 Inventory Planning Challenge**, v1.0.1, de Nicolas Vandeput (SupChains).
DOI: [10.5281/zenodo.23265416](https://doi.org/10.5281/zenodo.23265416).
Licencia de los datos: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).

| Dato | Naturaleza |
| --- | --- |
| Ventas semanales (`cantidad`) | Reales, de un minorista anónimo |
| Marca `sin_stock` | Real; según la fuente, algunas marcas pueden ser erróneas |
| `categoria` | Real; código anonimizado del departamento (`Department`) |
| `stock_fisico` y `en_transito` | Escenario inicial de la competencia, no inventario observado |
| `lead_time_dias` = 14 | Regla de la competencia |
| `stock_comprometido` = 0 y `unidad` | Supuestos de este proyecto |

VN2 no entrega nombres ni descripciones de productos; por eso no hay columna `descripcion`.

Cambios realizados: se tomaron las últimas 26 semanas hasta el 14 de abril de 2024, se pasó de columnas
semanales a filas, se sumaron las dos llegadas en tránsito y se tradujeron los nombres de las columnas.

## `ejemplo/`

Archivos que la aplicación ofrece para descargar: 4 SKU en 10 tiendas de `demo/`, sin alterar datos. Solo cambia el
formato: fechas DD-MM-AAAA y punto y coma como separador.

## `anomalias/`

Muestra de 40 filas de `demo/` con 8 errores **sintéticos**, elegida con semilla fija.
`anomalias_inyectadas.csv` indica cuáles son.

Para regenerar todo: `python scripts/preparar_demo.py`
