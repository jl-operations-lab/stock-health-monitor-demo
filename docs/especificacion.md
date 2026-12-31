# Especificación funcional

Versión 1.4, del 30 de diciembre de 2026. La 1.1 amplió el alcance con la Vista de red; la 1.2 incorpora las correcciones de la primera auditoría externa la 1.3, las de la segunda, y la 1.4, las de la tercera.

La aplicación compara cuántos días dura el inventario con cuántos tarda la reposición, y asigna a cada SKU en cada tienda un solo estado con su motivo. El resultado es un riesgo estimado: no predice la fecha de quiebre ni emite órdenes de compra o de traslado.

## Archivos de entrada

Ambos archivos se unen por `sku` y `tienda`. En lugar de `tienda`, la columna puede llamarse `bodega`, `centro` o `ubicacion`; la pantalla y las descargas usan el nombre del inventario. Un archivo con dos de esas columnas se rechaza. Todas las cantidades de un SKU deben estar en la misma unidad; si la columna `unidad` muestra lo contrario, se avisa y ese SKU no se suma entre tiendas.

**`inventario.csv`**: una fila por SKU y tienda, con una única fecha de corte para todo el archivo.

| Columna | Obligatoria | Definición |
| --- | --- | --- |
| `sku`, `tienda` | Sí | Identificadores de texto; conservan los ceros iniciales |
| `fecha_corte` | Sí | Fecha del conteo, al cierre del día, en formato DD-MM-AAAA; también se acepta AAAA-MM-DD |
| `stock_fisico` | Sí | Unidades presentes en la tienda, 0 o más |
| `lead_time_dias` | Sí | Días corridos entre pedir y tener disponible, mayor que 0 |
| `stock_comprometido` | No | Unidades ya prometidas; puede superar al stock físico si incluye pedidos pendientes de entregar, y entonces se alerta. Si falta la columna, se asume 0 y se avisa |
| `en_transito` | No | Unidades pedidas que llegarán dentro del lead time; si falta la columna, se asume 0 y se avisa |
| `unidad` | No | Unidad de medida; se usa para no mezclar cantidades de un mismo SKU |
| `descripcion`, `categoria` | No | Solo para mostrar y filtrar |

**`demanda.csv`**: una fila por SKU, tienda y período.

| Columna | Obligatoria | Definición |
| --- | --- | --- |
| `sku`, `tienda` | Sí | Igual que en inventario |
| `fecha` | Sí | Día, o primer día de la semana, en los mismos formatos |
| `cantidad` | Sí | Unidades vendidas o consumidas, 0 o más |
| `sin_stock` | No | Verdadero si faltó stock en ese período |

El usuario indica si la demanda es diaria o semanal. Un período ausente posterior al primer registro del SKU cuenta como demanda cero, y la aplicación informa cuántos completó.

### Qué ocurre con los errores

| Problema | Efecto |
| --- | --- |
| Falta una columna obligatoria, el archivo está vacío o hay más de una fecha de corte | Se rechaza el archivo |
| SKU y tienda repetidos en inventario, o período repetido en demanda | Ese SKU queda en «Datos insuficientes»; no se suma ni se elige una fila |
| Lead time vacío, cero, negativo o no numérico | Ese SKU queda en «Datos insuficientes» |
| Stock o demanda vacíos, negativos, no numéricos o sobre 1.000.000.000; lead time sobre 3.650 días | Ese SKU queda en «Datos insuficientes» |
| Demanda posterior a la fecha de corte | Se ignora y se informa; tampoco se usa para deducir en qué día empiezan las semanas |
| Distintas unidades de medida para un SKU, o vacía solo en algunas tiendas | Cada tienda se clasifica; el SKU queda fuera de la Vista de red y se avisa. Se decide con todas las filas del archivo, antes de quitar repetidas, y no cambia al filtrar |
| Caracteres de control invisibles | Se rechaza el archivo y se indica fila y columna |
| SKU con demanda pero sin inventario | Se lista aparte, sin clasificar |

Cada mensaje indica archivo, fila, columna y problema.

## Fórmulas

| Símbolo | Cálculo | Unidad |
| --- | --- | --- |
| Demanda diaria, `d` | Unidades de los períodos válidos ÷ días de esos períodos | unidades/día |
| Stock disponible, `D` | `stock_fisico` − `stock_comprometido` | unidades |
| Posición, `P` | `D` + `en_transito` | unidades |
| Cobertura disponible | `D` ÷ `d` | días |
| Cobertura con tránsito | `P` ÷ `d` | días |
| Faltante hasta el margen | máximo entre 0 y `d` × (`L` + `S`) − `P` | unidades |
| Exceso estimado | máximo entre 0 y `P` − `d` × (`L` + `S` + `R`) | unidades |

- **Períodos válidos:** los de los últimos 91 días hasta el corte, sin los marcados `sin_stock`. Con demanda semanal son 13 semanas completas.
- **`L`:** lead time del SKU, en días.
- **`S`:** margen de seguridad, 7 días por defecto.
- **`R`:** ciclo de reposición, 30 días por defecto.

`S` y `R` son parámetros globales y visibles, que el usuario puede cambiar. `S` es un criterio operativo y no un nivel de servicio estadístico.

## Estados

Se aplica la primera regla que se cumpla, en este orden. Las comparaciones usan valores sin redondear.

| Orden | Estado | Regla | Acción que convendría evaluar |
| --- | --- | --- | --- |
| 1 | Datos insuficientes | Error de datos, sin registros de demanda o menos de 28 días válidos | Completar o corregir los datos indicados |
| 2 | Sin demanda reciente | `d` = 0 | Si queda stock, revisar si el producto está obsoleto |
| 3 | Sin disponible | `D` ≤ 0 | Confirmar el stock y las recepciones pendientes |
| 4 | Riesgo alto | `P` ≤ `d` × `L` | Revisar reposición urgente o alternativas de abastecimiento |
| 5 | Riesgo medio | `P` ≤ `d` × (`L` + `S`) | Revisar si corresponde reponer ahora |
| 6 | Depende del tránsito | `D` ≤ `d` × `L` | Confirmar la fecha de llegada de lo pedido |
| 7 | Posible sobrestock | `P` > `d` × (`L` + `S` + `R`) | Revisar próximos pedidos y la vigencia de la demanda |
| 8 | Normal | Ninguna de las anteriores | Sin acción |

«Sin disponible» es una condición observada en el archivo. Si `stock_fisico` es 0 se muestra como quiebre observado; si hay stock físico, como stock totalmente comprometido. Los estados 4 a 6 son siempre riesgo estimado.

### Prioridad

La lista de atención muestra primero «Sin disponible», luego «Riesgo alto», «Riesgo medio» y «Depende del tránsito». Dentro de cada estado ordena por mayor faltante en unidades. «Posible sobrestock» y «Datos insuficientes» tienen listas propias.

El faltante sirve para ordenar y no es una cantidad de compra.

### Confianza

La confianza acompaña al estado sin modificarlo. «Alta» solo significa que el promedio no cumple ninguna de las cuatro condiciones siguientes; no es una probabilidad ni está calibrada estadísticamente. Es baja si se cumple alguna condición, y la aplicación muestra cuál:

- **Demanda intermitente:** semanas válidas ÷ semanas con venta es 1,32 o más.
- **Historia corta:** menos de 91 días desde el primer registro.
- **Muchos quiebres:** más del 25% de los períodos se excluyó por falta de stock.
- **Demanda cambiante:** la demanda diaria de los últimos 28 días supera 1,5 veces la de los días anteriores de la ventana, o es menor que dos tercios de ella.

## Casos especiales y limitaciones

- **Producto nuevo:** con menos de 28 días válidos no se clasifica; entre 28 y 91 días se clasifica con confianza baja.
- **Producto obsoleto:** la aplicación solo señala falta de demanda reciente. Declararlo obsoleto es decisión del usuario.
- **Estacionalidad:** no se corrige. Antes de una temporada alta la cobertura puede estar sobrestimada.
- **Tránsito:** se supone que llega dentro del lead time. Si se atrasa, el riesgo real es mayor.
- **Períodos sin stock:** al excluirlos se supone que los demás son representativos. Si los quiebres coincidieron con alzas de demanda, el promedio queda corto. Es una estimación condicionada, no la demanda real recuperada.
- **Prioridad:** ordenar por unidades favorece a los productos de alto volumen. Ponderar por criticidad, margen o valor queda como mejora futura.
- **Ventas y demanda:** sin la columna `sin_stock`, los quiebres pasados reducen el promedio y pueden ocultar riesgo. La aplicación lo advierte.

## Ejemplos

Todos usan `L` = 14, `S` = 7 y `R` = 30. Salvo indicación, la demanda es 910 unidades en 91 días, es decir, 10 por día. Los límites quedan en 140, 210 y 510 unidades.

| Caso | Físico | Comprometido | Tránsito | Cobertura disponible / con tránsito | Estado |
| --- | --- | --- | --- | --- | --- |
| A | 100 | 20 | 0 | 8 / 8 días | Riesgo alto |
| B, límite exacto | 140 | 0 | 0 | 14 / 14 días | Riesgo alto |
| C | 200 | 20 | 0 | 18 / 18 días | Riesgo medio |
| D | 120 | 0 | 200 | 12 / 32 días | Depende del tránsito |
| E | 300 | 0 | 0 | 30 / 30 días | Normal |
| F, límite exacto | 510 | 0 | 0 | 51 / 51 días | Normal |
| G | 800 | 0 | 0 | 80 / 80 días | Posible sobrestock, exceso de 290 |
| H | 40 | 40 | 100 | 0 / 10 días | Sin disponible, totalmente comprometido |
| I, sin ventas en 91 días | 50 | 0 | 0 | No aplica | Sin demanda reciente |
| J, lead time vacío | 300 | 0 | 0 | No aplica | Datos insuficientes |
| K, 455 unidades y 3 de 13 semanas sin stock | 60 | 0 | 0 | 9,2 / 9,2 días | Riesgo alto |

En K se divide por 70 días válidos: 6,5 unidades por día. Dividir por 91 daría 5,0 y una cobertura de 12 días, más optimista.

### Alertas

El estado es uno solo y puede ocultar otros hechos. Se muestran aparte, sin modificar el estado ni la prioridad.

| Alerta | Regla | Ejemplo |
| --- | --- | --- |
| Puede agotarse antes de que llegue el tránsito | Hay tránsito, `d` > 0 y 0 < `D` ≤ `d` × `L` | `d` = 1, `D` = 1 y 20 unidades que llegan en 14 días: es «Riesgo medio», pero puede haber casi dos semanas sin stock |
| Stock físico en 0 | `stock_fisico` = 0 | Un SKU sin ventas y sin stock queda en «Sin demanda reciente» |
| Comprometido mayor que el stock físico | `stock_comprometido` > `stock_fisico` | 30 comprometidas y 10 físicas: 20 son pedidos pendientes |
| Sin registros de demanda en las últimas 4 semanas | El último período registrado terminó 28 días o más antes del último período completo | Un único registro de hace meses; los ceros siguientes son supuestos |

La primera usa el peor caso admitido, que el tránsito llegue al final del lead time, porque el archivo no trae fechas de llegada.

## Contraste con VN2

Las reglas ordenan el riesgo en la dirección correcta, pero no predicen quiebres con precisión. Se aplicaron a las 599 combinaciones y se compararon con las pérdidas de venta simuladas de las dos semanas siguientes, usando ventas reales y el stock del escenario.

| Estado | Combinaciones | Con pérdida de venta | Proporción |
| --- | --- | --- | --- |
| Riesgo alto | 152 | 64 | 42% |
| Riesgo medio | 223 | 72 | 32% |
| Depende del tránsito | 53 | 13 | 25% |
| Normal | 145 | 22 | 15% |
| Posible sobrestock | 23 | 7 | 30% |
| Sin demanda reciente | 3 | 0 | 0% |
| **Total** | **599** | **178** | **30%** |

- Los tres estados de riesgo reúnen 149 de las 178 pérdidas, el 84%, pero marcan al 71% de las combinaciones. Por eso la vista ejecutiva debe mostrar una lista priorizada y no solo un conteo.
- Entre los 50 primeros casos de riesgo alto, ordenar por faltante reúne el 22,5% de las unidades perdidas; ordenar por menor cobertura, el 16,5%.
- Los 23 posibles sobrestocks tienen demanda intermitente, y 7 perdieron ventas. Ese estado debe leerse como una revisión y nunca como una orden de reducir stock.

Es una sola fecha y un solo minorista, con stock de escenario. Estos porcentajes no deben presentarse como desempeño general de la herramienta.

## Cruces de la interfaz

Un SKU tiene una sola situación en cada tienda, pero puede faltar en una y sobrar en otra. Los cruces cuentan esas combinaciones.

- **SKU por situación:** cuántas tiendas tiene cada SKU en cada situación. Se ordena por casos sin disponible o en riesgo alto y luego por el faltante de esos casos. La vista ejecutiva muestra los 10 primeros con al menos un caso.
- **Tienda por situación:** cantidad de SKU y porcentaje del total de la tienda. Se muestran hasta 10 tiendas con 4 o más SKU; el resto se suma en una fila.
- **Una sola tienda:** se omiten ambos cruces y, si hay categorías, se muestra categoría por situación.

## Vista de red

Separa lo que se resuelve moviendo stock entre tiendas de lo que falta en toda la red. Las tiendas en «Datos insuficientes» quedan fuera y se informa cuántas son. Con un filtro de tiendas, la red son las tiendas elegidas.

| Concepto | Cálculo, por SKU |
| --- | --- |
| Objetivo de la tienda | `d` × (`L` + `S`) |
| Falta en la tienda | máximo entre 0 y objetivo − `P`, redondeado hacia arriba |
| Puede ceder | mínimo entre `D` − `d` × `L` y `P` − objetivo − `d` × resguardo, redondeado hacia abajo, 0 o más |
| Trasladable | mínimo entre la suma de lo que falta y la suma de lo que se puede ceder |
| Necesidad neta | máximo entre 0 y suma de objetivos − suma de `P`, redondeado hacia arriba |
| Tope sin sobrestock | máximo entre 0 y suma de `d` × (`L` + `S` + `R`) − suma de `P`, redondeado hacia abajo |
| Protegidas en el origen | mínimo entre lo que falta y la suma de `P` − objetivo de cada tienda con más que su objetivo, redondeada hacia abajo en cada una; menos lo trasladable |
| Efecto de redondeo | lo que falta − trasladable − necesidad neta − protegidas |

- **Regla de origen:** el origen conserva su objetivo y cubre su lead time con stock en mano, para no pasar a depender del tránsito. El usuario puede quitar la segunda condición o agregar días de resguardo. El resultado es sensible: en la demo se trasladan 29 unidades con la regla inicial, 59 sin exigir stock en mano y 3 con 30 días más de resguardo.
- **Protegidas y redondeo:** las protegidas existen en otra tienda, contando el tránsito, pero la regla de origen no permite cederlas. El efecto de redondeo no son unidades existentes: sin redondear y sin regla de origen, lo que falta es exactamente lo trasladable más la necesidad neta, así que todo lo que no es protección viene de exigir unidades enteras por tienda. Dos tiendas vacías con objetivo de 0,231 suman 2 faltantes, pero la red necesita 0,462, que se cubre con 1.
- **Rango de compra:** la vista distingue tres casos. «Hay rango» significa que alguna cantidad, incluido 0, cubre lo que falta sin pasar el límite. «Ya hay sobrestock» significa que la red supera el límite hoy: su tope es 0 porque no cabe comprar más, pero no comprar no elimina el exceso. «Ninguna cantidad entera» se explica a continuación.
- **Ninguna cantidad entera:** si la necesidad neta supera el tope, ninguna cantidad entera cubre lo que falta sin pasar el límite de sobrestock. Ocurre con muy poca demanda y la vista lo advierte. Con objetivo de 0,231 y límite de 0,560, comprar 1 unidad pasa el límite.
- **Reparto cuando no alcanza:** cada unidad va a la tienda con menor porcentaje de su objetivo cubierto. Si comparten lead time y margen, equivale a igualar días de cobertura; hoy el margen es global. Una tienda sin demanda tiene objetivo 0 y solo le puede faltar lo ya comprometido por sobre su stock: eso se cubre primero. Los porcentajes se comparan como fracciones exactas y los empates siguen el orden de la tienda como texto.
- **Movimiento:** un SKU que va de una tienda a otra. Se busca el menor número que traslada todo lo trasladable con ese reparto.
- **Cuándo se afirma que es el mínimo:** si el plan iguala una cota que ninguna solución puede bajar, o si se revisaron todas las combinaciones (hasta 12 tiendas entre orígenes y destinos). En otro caso se presenta como aproximación.
- **Pares de tiendas:** se cuentan aparte, porque un viaje puede llevar varios SKU. Entre planes de igual largo se prefieren pares ya usados, sin garantizar el mínimo de pares.
- **Fuera de alcance:** stock en bodega central, distancias, costos, plazos, mínimos de compra y unidades fraccionadas.

En la demo faltan 1.298 unidades: 29 se pueden trasladar con 21 movimientos, 1.141 son necesidad neta, 30 están protegidas en el origen y 98 son efecto de redondeo.

| Ejemplo, con `d` = 1 y objetivo de 21 | Norte | Centro | Sur | Resultado |
| --- | --- | --- | --- | --- |
| Se resuelve moviendo | 6 | – | 60 | Sur entrega 15 |
| Solo comprando | 6 | – | 11 | Necesidad neta de 25 |
| No alcanza para todos | 3 | 8 | 30 | Norte recibe 7 y Centro 2; ambos quedan con 10 días |
| Sur tiene 16 en mano y 24 en tránsito | 6 | – | 40 | Sur entrega 2, no 15 |

## Precisiones para implementar

- **Períodos diarios:** se cuentan hacia atrás desde la fecha de corte, inclusive. Las fechas posteriores se ignoran.
- **Períodos semanales:** todas las semanas del archivo deben empezar el mismo día. La ventana termina con la última semana completa hasta el corte y los días sobrantes no se usan.
- **Inicio de la historia:** es el primer registro del SKU y tienda en `demanda.csv`, aunque su cantidad sea cero.
- **Valores de `sin_stock`:** se aceptan `si`, `sí`, `true`, `1` y `no`, `false`, `0` o vacío, sin distinguir mayúsculas.
- **Columnas opcionales:** si la columna existe, un valor vacío, negativo o no numérico deja al SKU en «Datos insuficientes».
- **Categorías escritas de distinta forma:** se unifican si solo difieren en mayúsculas, tildes o espacios. La ñ se conserva. Se muestra la forma más usada o, si empatan, la primera del archivo, y se avisa cuáles se unificaron. SKU, tiendas y descripciones no se modifican.
- **Fechas inválidas:** en demanda, dejan al SKU en «Datos insuficientes»; en `fecha_corte`, rechazan el archivo.
- **Números:** se aceptan `1234` y `12.5`. Si el archivo usa punto y coma, también `12,5`; en ese caso `1.234` se rechaza por ambiguo.
- **Demanda que termina antes del corte:** los períodos que faltan cuentan como cero y la aplicación lo advierte.
- **Demanda intermitente en datos diarios:** se agrupa en semanas contadas hacia atrás desde el corte.
- **Sin demanda reciente:** no se informa confianza, porque no hay demanda que evaluar.
- **Empates de prioridad:** se ordenan por `sku` y luego por `tienda`, como texto.
- **Precisión:** la única aproximación es la de lectura. Cada valor se interpreta como decimal, se revisan su signo y su máximo, y recién entonces se deja con 6 decimales. Desde ahí, la suma de las ventas, los estados, la prioridad, la confianza, los faltantes, los excesos, la Vista de red y el reparto se calculan con números enteros exactos, sin tolerancias, hasta el máximo admitido. Los resultados se convierten a decimales comunes solo al final, para mostrarlos y descargarlos. Por eso, para cada SKU, lo que falta es siempre trasladable + necesidad neta + protegidas + redondeo, y ninguno es negativo. Como consecuencia, si a una tienda le falta 1,0000001, necesita 2 unidades enteras.
- **Columnas que no están en la especificación:** se ignoran, aunque su nombre coincida con uno interno.
- **Descargas:** ningún texto se escribe como fórmula. El CSV se ofrece con coma y punto decimal, y con punto y coma y coma decimal para Excel en Chile. La descarga de la red registra todos los filtros aplicados.
- **Comparaciones:** se hacen en unidades y con valores exactos. El redondeo a uno o dos decimales es solo para mostrar.
