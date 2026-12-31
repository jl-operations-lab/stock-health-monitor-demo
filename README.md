# Stock Health Monitor

Aplicación para detectar riesgo de quiebre y posible sobrestock a partir de dos archivos CSV: inventario y demanda.

**[Abrir la demo](https://stock-health-monitor.streamlit.app)**, sin instalar nada. Si lleva horas sin visitas, muestra un botón para
activarla y tarda un poco en abrir.

![Vista ejecutiva con los datos de demostración](docs/imagenes/vista-ejecutiva.png)

**Estado: MVP revisado.** El cálculo y la interfaz están implementados y probados.

**Cómo se revisó.** Claude hizo la especificación, el código y los cálculos de control. El 30-12-2026, ChatGPT auditó cuatro
versiones con cálculos propios. Las tres primeras tenían errores, que se corrigieron con pruebas de regresión. La cuarta
quedó apta: reprodujo los estados, los movimientos y las cifras de red de la demo. Después se agregaron los archivos de
ejemplo, el aviso de confidencialidad y los ajustes para teléfono; las fórmulas no cambiaron.

Dos observaciones quedaron aceptadas porque no afectan estados ni traslados:

- El orden de las tablas resumen usa faltantes redondeados a seis decimales, así que puede haber empates entre valores casi
  iguales.
- Cada cantidad pasa por un número de coma flotante al leerse. Dentro del máximo y los seis decimales admitidos no se pierde
  precisión.

La revisión no incluyó pruebas de carga, de uso simultáneo ni de despliegue público.

## Ejecutar la aplicación

Requiere Python 3.12 o superior. En Windows, abre PowerShell en la carpeta del repositorio:

```
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m streamlit run app.py --server.address localhost
```

No hace falta activar el entorno: los comandos usan directamente el Python de `.venv`. En Linux o macOS, crea el entorno
con `python3 -m venv .venv` y reemplaza `.venv\Scripts\python` por `.venv/bin/python`.

El navegador se abre solo en `http://localhost:8501`, con los datos de demostración cargados. La consola casi no muestra
mensajes; para cerrar la aplicación, pulsa Ctrl+C en ella. La opción `--server.address localhost` evita que otros equipos
de la red puedan abrirla.

- **Vista ejecutiva:** situación general, acciones por evaluar, cruces por SKU y por tienda, casos prioritarios e información faltante.
- **Vista de red:** necesidad neta por SKU para quien compra, y traslados entre tiendas con pocos
  movimientos para quien planifica. Solo afirma que son la menor cantidad posible cuando lo demuestra; en casos grandes puede
  ser una aproximación.
- **Vista operacional:** resumen por SKU, detalle por tienda con su cálculo y demanda, tabla con filtros, problemas de datos y descargas en Excel y CSV.
- **Método y datos:** lógica explicada con un ejemplo paso a paso, límites, origen de los datos y formato de los archivos.

Para usar archivos propios, elige "Mis archivos" en la barra lateral; ahí también se descarga un ejemplo de cada uno. Cada
archivo puede pesar hasta 10 MB, límite pensado para una demo pública con poca memoria. En tu equipo puedes subirlo agregando
`--server.maxUploadSize 50` al comando. Los archivos se procesan donde corre la aplicación, que no
los escribe en disco. Quedan en la memoria de la sesión, separada de la de otros usuarios, mientras la página siga abierta y
un tiempo más después de cerrarla; no hay un plazo exacto de borrado. En una demo pública, no subas información confidencial.

![Vista de red](docs/imagenes/vista-red.png)

![Vista operacional](docs/imagenes/vista-operacional.png)

## Contenido

| Ruta | Qué es |
| --- | --- |
| [`docs/especificacion.md`](docs/especificacion.md) | Archivos de entrada, fórmulas, estados y ejemplos |
| `app.py` | Interfaz en Streamlit |
| `stock_health/` | Ingesta, validación, cálculos, clasificación y exportación |
| [`datos/`](datos/ORIGEN.md) | Demostración basada en VN2 y su origen |
| `tests/test_*auditoria.py` | Pruebas de los errores que encontraron las auditorías externas |
| `tests/casos/` | Entradas y resultados esperados, escritos a mano |
| `tests/oraculo.py`, `tests/oraculo_red.py` | Cálculos de control, separados de la aplicación |

## Ejecutar las pruebas

Con el entorno ya creado, en Windows:

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## Usar el cálculo desde Python

```python
from stock_health import Parametros, analizar

analisis = analizar("datos/demo/inventario.csv", "datos/demo/demanda.csv", Parametros(dias_periodo=7))
print(analisis.resultado[["prioridad", "sku", "ubicacion", "estado", "motivo"]].sort_values("prioridad"))
print(analisis.problemas)
```

En los resultados, la tienda, bodega o centro siempre está en la columna `ubicacion`.

## Reglas de desarrollo

- Solo la interfaz importa Streamlit; las fórmulas viven en `stock_health/`.
- La aplicación no importa los cálculos de control de `tests/`. Si un caso esperado parece incorrecto, se
  discute antes de cambiarlo.

## Limitaciones

Los estados son estimaciones según reglas, no predicciones de quiebre. No se corrige la estacionalidad ni se
emiten órdenes de compra ni de traslado. El contraste con ventas posteriores usa una sola fecha, un minorista y stock de
escenario, así que no demuestra desempeño general. El detalle está en la especificación.

## Licencia

Código bajo [MIT](LICENSE). Los datos de `datos/` derivan de VN2 y se distribuyen bajo CC BY 4.0.
