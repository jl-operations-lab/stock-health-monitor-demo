"""Interfaz de Stock Health Monitor. Presenta resultados; no contiene fórmulas."""

from dataclasses import dataclass
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from stock_health import ErrorArchivo, Parametros, analizar
from stock_health import clasificacion as cl
from stock_health.calculos import AGOTA_ANTES, ALERTAS
from stock_health.exportacion import a_csv, a_excel, red_a_excel, tabla_resultados
from stock_health.red import SIN_ENTERO, YA_SOBRA, ReglasTraslado, planificar, trasladable
from stock_health.resumen import URGENTES, cruce, separar_pequenos

RAIZ = Path(__file__).parent
DEMO, ANOMALIAS, PROPIOS = "Demostración VN2", "Demostración con errores", "Mis archivos"
FUENTE = "Source Sans, sans-serif"
COLORES = {
    cl.SIN_DISPONIBLE: "#dc3c3d", cl.ALTO: "#dc3c3d", cl.MEDIO: "#f18a59", cl.TRANSITO: "#fbb315",
    cl.SOBRESTOCK: "#257de0", cl.SIN_DEMANDA: "#9c9c9c", cl.INSUFICIENTES: "#9c9c9c", cl.NORMAL: "#0aac23",
}
CORTOS = {cl.TRANSITO: "Tránsito", cl.SOBRESTOCK: "Sobrestock", cl.SIN_DEMANDA: "Sin demanda",
          cl.INSUFICIENTES: "Sin datos"}
# De menos a más, con el color de texto que se lee sobre cada tono.
TONOS = [("#cce3fd", "#191919"), ("#9dc8f7", "#191919"), ("#6aabf1", "#191919"), ("#2370cd", "#ffffff"),
         ("#0f4a96", "#ffffff")]
SIGNIFICADO = {
    cl.SIN_DISPONIBLE: "No queda stock sin comprometer en la fecha de corte.",
    cl.ALTO: "Aun contando el tránsito, la cobertura no supera el lead time.",
    cl.MEDIO: "La cobertura supera el lead time, pero no el lead time más el margen.",
    cl.TRANSITO: "Lo disponible no dura más que el lead time; con lo que viene en tránsito, sí.",
    cl.SOBRESTOCK: "La cobertura supera el lead time, el margen y un ciclo de reposición.",
    cl.SIN_DEMANDA: "No hubo ventas en la ventana analizada.",
    cl.INSUFICIENTES: "Faltan datos o tienen errores; no se clasifica.",
    cl.NORMAL: "Ninguna de las condiciones anteriores.",
}
FORMATO = {
    "prioridad": st.column_config.NumberColumn("N.º", help="Orden de atención sugerido", width="small"),
    "sku": st.column_config.TextColumn("SKU", width="small"),
    "descripcion": "Descripción", "categoria": "Categoría", "unidad": "Unidad", "estado": "Situación",
    "motivo": st.column_config.TextColumn("Motivo", width="large"), "accion": "Acción por evaluar",
    "confianza": st.column_config.TextColumn("Confianza", help=(
        "Alta solo significa que el promedio no tiene ninguna de cuatro alertas: demanda intermitente, historia corta, muchos "
        "quiebres o demanda cambiante. No es una probabilidad")),
    "alertas": st.column_config.TextColumn("Alertas", help="Hechos que la situación no muestra", width="medium"),
    "ultimo_registro": st.column_config.DateColumn("Último registro de demanda", format="DD-MM-YYYY"),
    "motivos_confianza": "Por qué la confianza es baja",
    "stock_fisico": st.column_config.NumberColumn("Stock físico", format="localized"),
    "stock_comprometido": st.column_config.NumberColumn("Comprometido", format="localized"),
    "en_transito": st.column_config.NumberColumn("En tránsito", format="localized"),
    "disponible": st.column_config.NumberColumn("Disponible", format="localized"),
    "posicion": st.column_config.NumberColumn("Posición", format="localized"),
    "lead_time_dias": st.column_config.NumberColumn("Lead time (días)", format="localized"),
    "demanda_diaria": st.column_config.NumberColumn("Demanda diaria", format="localized"),
    "cobertura_disponible": st.column_config.NumberColumn("Cobertura disponible (días)", format="localized"),
    "cobertura_posicion": st.column_config.NumberColumn(
        "Cobertura (días)", format="localized", help="Días que dura lo disponible más lo que está en tránsito"),
    "faltante": st.column_config.NumberColumn(
        "Faltante (unid.)", format="localized", help="Unidades hasta cubrir lead time y margen. No es una cantidad de compra"),
    "exceso": st.column_config.NumberColumn("Exceso (unid.)", format="localized"),
    "dias_validos": "Días válidos", "periodos_excluidos": "Períodos sin stock",
    "periodos_completados": "Períodos completados con cero",
    "gravedad": "Tipo", "archivo": "Archivo", "fila": "Fila", "columna": "Columna", "problema": "Problema",
}

FORMATO_ARCHIVOS = """
#### Formato de los archivos

- `inventario.csv`: `sku`, `tienda`, `fecha_corte`, `stock_fisico`, `lead_time_dias`. Opcionales:
  `stock_comprometido`, `en_transito`, `unidad`, `descripcion`, `categoria`.
- `demanda.csv`: `sku`, `tienda`, `fecha`, `cantidad`. Opcional: `sin_stock` (si o no).
- Fechas como DD-MM-AAAA, con el día primero. También se acepta AAAA-MM-DD. Una fila por SKU, tienda y período.
- En lugar de `tienda`, la columna puede llamarse `bodega`, `centro` o `ubicacion`; la pantalla usa el nombre del
  inventario.
"""

# En el teléfono, Streamlit apila las columnas y esconde la barra lateral. Aquí se compacta el inicio y se muestra una pista.
ESTILO = """<style>
@media (min-width: 768px) { .st-key-pista_telefono { display: none; } }
@media (max-width: 640px) {
  [data-testid="stMainBlockContainer"] { padding-top: 3.5rem; }
  [data-testid="stMainBlockContainer"] h1 { font-size: 1.9rem; }
  [class*="st-key-tarjetas"] [data-testid="stHorizontalBlock"] { gap: 0.5rem; }
  [class*="st-key-tarjetas"] [data-testid="stColumn"] { min-width: calc(50% - 0.25rem); flex: 1 1 calc(50% - 0.25rem); }
}
</style>"""

st.set_page_config("Stock Health Monitor", page_icon="📦", layout="wide")


# scope="session": cada persona tiene su propia memoria y se borra al terminar su sesión.
@st.cache_data(show_spinner="Analizando inventario…", max_entries=8, ttl=1800, scope="session")
def ejecutar(inventario: bytes, demanda: bytes, parametros: Parametros):
    return analizar(inventario, demanda, parametros)


@st.cache_data(show_spinner=False, max_entries=8, ttl=1800, scope="session")
def ejecutar_red(_resultado, archivos: tuple, filtros: tuple, parametros: Parametros, reglas: ReglasTraslado):
    """`archivos` y `filtros` identifican el resultado en la memoria; el propio resultado no se compara."""
    return planificar(_resultado, parametros, reglas)


@st.cache_data(show_spinner=False, max_entries=8, ttl=1800, scope="session")
def descargas(_analisis, origen: str, inventario: bytes, demanda: bytes, parametros: Parametros):
    a = _analisis
    return a_csv(a.resultado, a.lugar), a_csv(a.resultado, a.lugar, regional=True), a_excel(
        a.resultado, a.problemas, a.parametros, origen, a.fecha_corte, a.lugar)


@dataclass(frozen=True)
class Lugar:
    """Cómo nombrar en pantalla los lugares del inventario."""
    uno: str
    varios: str
    cuantos: str = "cuántas"
    un: str = "una"
    otro: str = "otra"
    todos: str = "todas las"
    ninguno: str = "Ninguna"

    @property
    def titulo(self):
        return self.uno.capitalize()


LUGARES = {"tienda": Lugar("tienda", "tiendas"), "bodega": Lugar("bodega", "bodegas"),
           "centro": Lugar("centro", "centros", "cuántos", "un", "otro", "todos los", "Ningún"), "ubicacion": Lugar("ubicación", "ubicaciones")}


def numero(valor, decimales=0):
    return "—" if pd.isna(valor) else cl.numero(valor, decimales)


def porcentaje(parte, total):
    return f"{numero(100 * parte / total if total else 0)}%"


def tabla(datos: pd.DataFrame, columnas: list[str], lugar: Lugar, **opciones):
    # Redondear antes permite que el navegador use la coma o el punto decimal de su idioma.
    datos = datos[columnas].round({"demanda_diaria": 2, "cobertura_disponible": 1, "cobertura_posicion": 1,
                                   "faltante": 1, "exceso": 1})
    st.dataframe(datos, column_config=FORMATO | {"ubicacion": lugar.titulo}, hide_index=True, width="stretch", **opciones)


def texto_plano(texto: str) -> str:
    """Muestra tal cual un texto que viene de los archivos, sin interpretar Markdown."""
    return "".join("\\" + c if c in r"\`*_{}[]()#+-.!|<>$~:" else c for c in str(texto))


def barras(datos, categoria, titulo, color, orden, pista):
    base = alt.Chart(datos).encode(
        y=alt.Y(f"{categoria}:N", sort=orden, title=None, axis=alt.Axis(labelLimit=190, ticks=False, domain=False)),
        # El 40% extra deja lugar para la etiqueta de la barra más larga.
        x=alt.X("cantidad:Q", title=titulo, axis=None,
                scale=alt.Scale(domain=[0, 1.4 * float(datos["cantidad"].max())], nice=False)),
        tooltip=pista)
    marcas = base.mark_bar(size=18, cornerRadiusEnd=4).encode(color=color)
    etiquetas = base.mark_text(align="left", dx=6, color="#191919", fontSize=13).encode(text="etiqueta:N")
    return (marcas + etiquetas).properties(height=34 * len(datos) + 10).configure(font=FUENTE).configure_view(
        stroke=None).configure_axis(labelFontSize=13, labelColor="#191919")


def elegir_datos():
    """Barra lateral. Devuelve origen, archivos y parámetros, o detiene la página si faltan archivos."""
    with st.sidebar:
        st.header("Datos")
        origen = st.radio("Origen", [DEMO, ANOMALIAS, PROPIOS], label_visibility="collapsed")
        dias = 7
        if origen == PROPIOS:
            st.warning("**No subas información confidencial.** En la demo pública, tus archivos viajan a servidores de "
                       "Streamlit en Estados Unidos.")
            inv = st.file_uploader("inventario.csv", type="csv")
            dem = st.file_uploader("demanda.csv", type="csv")
            st.markdown("¿No tienes archivos a mano? Descarga estos y súbelos:")
            ejemplos("barra")
            st.caption("La aplicación no escribe tus archivos en disco: quedan en la memoria de tu sesión mientras la página "
                       "siga abierta, y un tiempo más después de cerrarla.")
            dias = {"Semanal": 7, "Diaria": 1}[st.radio("Frecuencia de la demanda", ["Semanal", "Diaria"])]
        st.header("Criterios")
        margen = st.number_input("Margen de seguridad (días)", 0, 180, 7,
                                 help="Días adicionales al lead time antes de considerar suficiente el stock.")
        ciclo = st.number_input("Ciclo de reposición (días)", 0, 365, 30,
                                help="Cada cuánto se repone. Sirve para señalar posible sobrestock.")
    parametros = Parametros(dias, int(margen), int(ciclo))
    if origen == PROPIOS:
        if not (inv and dem):
            st.info("Sube los dos archivos en la barra lateral. Ahí mismo puedes descargar un ejemplo de cada uno.")
            st.markdown(FORMATO_ARCHIVOS)
            st.stop()
        return origen, inv.getvalue(), dem.getvalue(), parametros
    carpeta = RAIZ / "datos" / ("demo" if origen == DEMO else "anomalias")
    return origen, (carpeta / "inventario.csv").read_bytes(), (carpeta / "demanda.csv").read_bytes(), parametros


def ejemplos(clave):
    """`clave` distingue los botones cuando aparecen en más de un lugar de la página."""
    with st.container(key=f"ejemplos_{clave}"):
        for nombre in ("inventario", "demanda"):
            st.download_button(f"Ejemplo de {nombre}.csv", (RAIZ / f"datos/ejemplo/{nombre}.csv").read_bytes(),
                               f"{nombre}_ejemplo.csv", "text/csv", key=f"{clave}_{nombre}")


def aviso_origen(origen, a):
    corte = f"Corte: {a.fecha_corte:%d-%m-%Y}."
    if origen == PROPIOS:
        st.caption(f"Archivos propios. {corte}")
        return
    extra = " Incluye 8 errores sintéticos." if origen == ANOMALIAS else ""
    st.caption(f"**Datos de demostración, VN2 (CC BY 4.0).** {corte} Ventas reales de un minorista anónimo; el stock, "
               f"el tránsito y el lead time son de un escenario, no inventario observado.{extra}")


def vista_ejecutiva(a, r, lugar):
    total, cuenta = len(r), r["estado"].value_counts().reindex(cl.ESTADOS, fill_value=0)
    urgentes = cuenta[URGENTES].sum()
    evaluados = total - cuenta[cl.INSUFICIENTES]
    if not evaluados:
        st.error("Ningún SKU pudo evaluarse. Revisa los problemas de datos en la vista operacional.")
    elif urgentes:
        st.subheader(f"{numero(urgentes)} de {numero(total)} combinaciones de SKU y {lugar.uno} "
                     "están sin disponible o en riesgo alto")
    else:
        st.subheader("Ningún SKU evaluado está sin disponible o en riesgo alto")

    tarjetas = [
        ("Sin disponible", cuenta[cl.SIN_DISPONIBLE], SIGNIFICADO[cl.SIN_DISPONIBLE]),
        ("Riesgo alto", cuenta[cl.ALTO], SIGNIFICADO[cl.ALTO]),
        ("Medio o en tránsito", cuenta[cl.MEDIO] + cuenta[cl.TRANSITO],
         f"{SIGNIFICADO[cl.MEDIO]} {SIGNIFICADO[cl.TRANSITO]}"),
        ("Posible sobrestock", cuenta[cl.SOBRESTOCK], SIGNIFICADO[cl.SOBRESTOCK]),
        ("Datos insuficientes", cuenta[cl.INSUFICIENTES], SIGNIFICADO[cl.INSUFICIENTES]),
    ]
    columnas_tarjetas = st.container(key="tarjetas_ejecutiva").columns(5)
    for columna, (nombre, valor, ayuda) in zip(columnas_tarjetas, tarjetas, strict=True):
        columna.metric(nombre, numero(valor), porcentaje(valor, total), delta_color="off", delta_arrow="off",
                       help=ayuda, border=True)

    izquierda, derecha = st.columns(2, gap="large")
    with izquierda:
        st.markdown("#### Situación general")
        d = cuenta[cuenta > 0].rename_axis("estado").reset_index(name="cantidad")
        d["etiqueta"] = [f"{numero(c)} ({porcentaje(c, total)})" for c in d["cantidad"]]
        d["significado"] = d["estado"].map(SIGNIFICADO)
        color = alt.Color("estado:N", legend=None, scale=alt.Scale(domain=list(COLORES), range=list(COLORES.values())))
        st.altair_chart(barras(d, "estado", "Combinaciones", color, cl.ESTADOS, [
            alt.Tooltip("estado", title="Situación"), alt.Tooltip("etiqueta", title="Combinaciones"),
            alt.Tooltip("significado", title="Significado")]), width="stretch", theme=None)
    with derecha:
        st.markdown("#### Acciones por evaluar")
        st.markdown("\n".join(f"- **{estado}:** {cl.ACCIONES[estado][0].lower()}{cl.ACCIONES[estado][1:]}."
                              for estado in cl.ESTADOS if estado != cl.NORMAL and cuenta[estado]))
        alertas = [(x, int(r["alertas"].str.contains(x, regex=False).sum())) for x in ALERTAS]
        if any(n for _, n in alertas):
            st.markdown("**Otras alertas**\n" + "\n".join(
                f"- {numero(n)} con {x}." if x != AGOTA_ANTES else
                f"- {numero(n)} con stock que {x}, si llega recién al final del lead time." for x, n in alertas if n))

    if r["ubicacion"].nunique() > 1:
        cruce_sku(r, lugar)
        cruce_grupos(r, "ubicacion", lugar.uno, lugar.varios)
    elif r["categoria"].nunique() > 1:
        cruce_grupos(r, "categoria", "categoría", "categorías")

    st.markdown("#### Qué atender primero")
    cola = r[r["prioridad"].notna()].sort_values("prioridad")
    if cola.empty:
        st.write("No hay SKU en los estados de atención.")
    else:
        columnas = ["prioridad", "sku", "ubicacion", "estado", "cobertura_posicion", "lead_time_dias", "faltante",
                    "confianza"]
        tabla(cola.head(10), columnas, lugar)
        st.caption(f"Primeros {min(10, len(cola))} de {numero(len(cola))}. Se ordenan por estado y luego por unidades "
                   "que faltan para cubrir lead time y margen. El faltante no es una cantidad de compra.")
    excesos = r[r["estado"] == cl.SOBRESTOCK].sort_values(["exceso", "sku"], ascending=[False, True])
    if len(excesos):
        with st.expander(f"Posible sobrestock: {numero(len(excesos))}"):
            tabla(excesos.head(10), ["sku", "ubicacion", "cobertura_posicion", "exceso", "confianza", "accion"], lugar)
            st.caption("Una cobertura alta con demanda irregular no prueba sobrestock. Revisa antes de reducir pedidos.")

    informacion_faltante(a, r, evaluados)


def con_calor(valores: pd.DataFrame, intensidad: pd.DataFrame, formato):
    """Pinta las columnas de situación: más oscuro es más casos. Normal queda sin color. `intensidad` va de 0 a 1."""
    def estilos(_):
        css = pd.DataFrame("", index=valores.index, columns=valores.columns)
        for columna in intensidad:
            for fila, x in intensidad[columna].items():
                if x > 0:
                    fondo, texto = TONOS[min(int(x * len(TONOS)), len(TONOS) - 1)]
                    css.loc[fila, columna] = f"background-color: {fondo}; color: {texto}"
                else:
                    css.loc[fila, columna] = "color: #767676"
        return css
    return valores.style.apply(estilos, axis=None).format(formato)


def columnas_situacion(estados):
    return {e: st.column_config.Column(CORTOS.get(e, e), help=f"{e}. {SIGNIFICADO[e]}") for e in estados}


def tabla_sku(r, t, lugar, **opciones):
    """Cuántas tiendas tiene cada SKU en cada situación. `t` viene de `cruce`."""
    estados = [e for e in cl.ESTADOS if t[e].any()]
    alertas = [e for e in estados if e != cl.NORMAL]
    if (r["descripcion"] != "").any():
        t = t.assign(descripcion=t["sku"].map(r.groupby("sku")["descripcion"].max()))
    v = t[["sku", *[c for c in ("descripcion",) if c in t], *estados, "total", "faltante"]]
    formato = {**dict.fromkeys([*estados, "total"], numero), "faltante": lambda x: numero(x, 1)}
    st.dataframe(con_calor(v, v[alertas] / max(v[alertas].max().max(), 5), formato), hide_index=True, width="stretch",
                 column_config=columnas_situacion(estados) | {
                     "sku": "SKU", "descripcion": "Descripción", "total": f"Total {lugar.varios}",
                     "faltante": st.column_config.Column("Faltante (unid.)", help=(
                         "Suma de los casos sin disponible o en riesgo alto. No es una cantidad de compra. Queda vacío si el SKU "
                         "tiene distintas unidades de medida"))}, **opciones)


def cruce_sku(r, lugar):
    st.markdown(f"#### ¿En {lugar.cuantos} {lugar.varios} está cada SKU en cada situación?")
    t = cruce(r, "sku")
    urgentes = t[t["urgentes"] > 0]
    if urgentes.empty:
        st.write("Ningún SKU está sin disponible o en riesgo alto.")
        return
    tabla_sku(r, urgentes.head(10), lugar)
    st.caption(f"Cada número cuenta {lugar.varios}. Un SKU tiene una sola situación en cada {lugar.uno}, pero puede "
               f"faltar en un lugar y sobrar en otro. Se muestran {min(10, len(urgentes))} de los "
               f"{numero(len(urgentes))} SKU con algún caso sin disponible o en riesgo alto; otros "
               f"{numero(len(t) - len(urgentes))} no tienen ninguno.")


def cruce_grupos(r, por, uno, varios):
    st.markdown(f"#### ¿Cómo está cada {uno}?")
    principales, resto = separar_pequenos(cruce(r, por))
    if len(resto):
        fila = resto.sum(numeric_only=True).to_dict() | {por: f"Otras {numero(len(resto))} {varios}"}
        if uno == "centro":
            fila[por] = f"Otros {numero(len(resto))} {varios}"
        principales = pd.concat([principales, pd.DataFrame([fila])], ignore_index=True)
    estados = [e for e in cl.ESTADOS if principales[e].any()]
    parte = principales[estados].div(principales["total"], axis=0)
    v = principales[[por, *estados, "total"]].astype(object)
    for e in estados:
        v[e] = [f"{numero(c)} ({numero(100 * p)}%)" if c else "0"
                for c, p in zip(principales[e], parte[e], strict=True)]
    v[por] = [g or f"Sin {uno}" for g in v[por]]
    st.dataframe(con_calor(v, parte.drop(columns=cl.NORMAL, errors="ignore"), {"total": numero}), hide_index=True, width="stretch",
                 column_config=columnas_situacion(estados) | {
                     por: st.column_config.Column(uno.capitalize(), width=130), "total": "Total"})
    nota = "Cantidad de SKU en cada situación y su porcentaje del total de la fila."
    if len(resto):
        nota += (f" La última fila agrupa {varios} de {numero(resto['total'].min())} a {numero(resto['total'].max())} "
                 "SKU y suma sus casos.")
    st.caption(nota)


def informacion_faltante(a, r, evaluados):
    st.markdown("#### Qué información falta")
    puntos = []
    insuficientes = int((r["estado"] == cl.INSUFICIENTES).sum())
    if insuficientes:
        puntos.append(f"**{numero(insuficientes)} sin clasificar** por errores o poca historia. El detalle está en la "
                      "vista operacional.")
    baja = r[r["confianza"] == "baja"]
    if len(baja):
        causa = baja["motivos_confianza"].str.split("; ").explode().value_counts()
        puntos.append(f"**{porcentaje(len(baja), evaluados)} de los evaluados tiene confianza baja.** Causa más "
                      f"frecuente: {causa.index[0]}, en {numero(causa.iloc[0])} casos.")
    generales = a.problemas[(a.problemas["gravedad"] == "aviso") & (a.problemas["sku"] == "")]
    puntos += [f"{p.archivo}, `{p.columna}`: {texto_plano(p.problema)}." for p in generales.itertuples()]
    huerfanos = int(((a.problemas["gravedad"] == "aviso") & (a.problemas["archivo"] == "demanda")
                     & (a.problemas["sku"] != "")).sum())
    unidades = r.loc[r["unidad_inconsistente"], "sku"].nunique()
    if unidades:
        puntos.append(f"**{numero(unidades)} SKU con distintas unidades de medida.** No se suman ni entran en la Vista de "
                      "red. El detalle está en la vista operacional.")
    if huerfanos:
        puntos.append(f"{numero(huerfanos)} SKU tienen demanda, pero no están en el inventario.")
    puntos.append("La estacionalidad no se corrige y las fechas de llegada del tránsito no se conocen.")
    st.markdown("\n".join(f"- {p}" for p in puntos))


def vista_operacional(a, r, origen, archivos, lugar):
    resumen_por_sku(a, r, lugar)

    st.markdown(f"#### Todas las combinaciones de SKU y {lugar.uno}")
    c1, c2, c3 = st.columns([2, 1, 1])
    estados = c1.multiselect("Situación", cl.ESTADOS, placeholder="Todas")
    confianza = c2.selectbox("Confianza", ["Todas", "alta", "baja"])
    hay_descripcion = (r["descripcion"] != "").any()
    buscado = c3.text_input("Buscar SKU o descripción" if hay_descripcion else "Buscar SKU").strip().lower()
    v = r
    if estados:
        v = v[v["estado"].isin(estados)]
    if confianza != "Todas":
        v = v[v["confianza"] == confianza]
    if buscado:
        v = v[v["sku"].str.lower().str.contains(buscado, regex=False)
              | v["descripcion"].str.lower().str.contains(buscado, regex=False)]
    v = tabla_resultados(v)
    opcionales = [c for c in ("descripcion", "categoria") if (r[c] != "").any()]
    columnas = ["prioridad", "sku", "ubicacion", *opcionales, "estado", "confianza", "alertas",
                "disponible", "en_transito", "demanda_diaria", "cobertura_disponible", "cobertura_posicion",
                "lead_time_dias", "faltante", "exceso", "motivo"]
    st.caption(f"{numero(len(v))} de {numero(len(a.resultado))} combinaciones")
    tabla(v, columnas, lugar, height=380)

    csv, regional, excel = descargas(a, origen, *archivos, a.parametros)
    c1, c2, c3 = st.columns(3)
    c1.download_button("Descargar todo en Excel", excel, "stock_health.xlsx", width="stretch",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    c2.download_button("Descargar todo en CSV", csv, "stock_health.csv", "text/csv", width="stretch",
                       help="Separado por comas y con punto decimal")
    c3.download_button("Descargar CSV para Excel en Chile", regional, "stock_health_chile.csv", "text/csv", width="stretch",
                       help="Separado por punto y coma y con coma decimal")
    st.caption("Las descargas incluyen todas las combinaciones, sin aplicar los filtros.")

    st.markdown("#### Problemas de datos")
    if a.problemas.empty:
        st.write("No se encontraron problemas en los archivos.")
    else:
        tabla(a.problemas, list(a.problemas.columns), lugar)


def resumen_por_sku(a, r, lugar):
    """Tabla de todos los SKU, luego un SKU en cada lugar y luego el cálculo de una combinación."""
    t = cruce(r, "sku")
    st.markdown("#### Resumen por SKU")
    st.caption(f"Cada número cuenta {lugar.varios} en esa situación. {numero(len(t))} SKU, primero los que tienen más "
               "casos sin disponible o en riesgo alto.")
    tabla_sku(r, t, lugar, height=300)

    c1, c2 = st.columns(2)
    sku = c1.selectbox("SKU", list(t["sku"]))
    suyos = tabla_resultados(r[r["sku"] == sku])
    estados = dict(zip(suyos["ubicacion"], suyos["estado"], strict=True))
    if len(suyos) > 1:
        st.markdown(f"**SKU {texto_plano(sku)} en sus {numero(len(suyos))} {lugar.varios}.** "
                    f"Tiene una sola situación en cada {lugar.uno}.")
        tabla(suyos, ["ubicacion", "estado", "disponible", "en_transito", "demanda_diaria", "cobertura_posicion",
                      "lead_time_dias", "faltante", "exceso", "confianza"], lugar, height=min(38 + 35 * len(suyos), 300))
    donde = c2.selectbox(lugar.titulo, list(estados), format_func=lambda u: f"{u} · {estados[u]}")
    detalle(a, suyos[suyos["ubicacion"] == donde].iloc[0], lugar)


def detalle(a, f, lugar):
    p = a.parametros
    st.markdown(f"#### Cálculo del SKU {texto_plano(f['sku'])} en {lugar.uno} {texto_plano(f['ubicacion'])}")
    st.markdown(f"**{f['estado']}.** {texto_plano(f['motivo'])}.")
    st.markdown(f"Por evaluar: {f['accion'][0].lower()}{f['accion'][1:]}.")
    if f["estado"] == cl.INSUFICIENTES:
        return
    if f["confianza"] == "baja":
        st.markdown(f"Confianza baja: {f['motivos_confianza']}.")
    if f["alertas"]:
        st.markdown(f"Alertas: {f['alertas']}. Último registro de demanda: {f['ultimo_registro']:%d-%m-%Y}.")
    izquierda, derecha = st.columns(2, gap="large")
    d, plazo = f["demanda_diaria"], f["lead_time_dias"]
    limite, tope = plazo + p.margen_dias, plazo + p.margen_dias + p.ciclo_dias
    pasos = [
        ("Disponible", f"{numero(f['stock_fisico'], 1)} − {numero(f['stock_comprometido'], 1)}",
         f"{numero(f['disponible'], 1)} unid."),
        ("Posición", f"{numero(f['disponible'], 1)} + {numero(f['en_transito'], 1)} en tránsito",
         f"{numero(f['posicion'], 1)} unid."),
        ("Demanda diaria", f"Promedio de {numero(f['dias_validos'])} días válidos", f"{numero(d, 2)} al día"),
        ("Cobertura disponible", "Disponible ÷ demanda diaria", f"{numero(f['cobertura_disponible'], 1)} días"),
        ("Cobertura con tránsito", "Posición ÷ demanda diaria", f"{numero(f['cobertura_posicion'], 1)} días"),
        ("Riesgo alto, hasta", "Lead time, inclusive", f"{numero(plazo, 1)} días"),
        ("Riesgo medio, hasta", f"Lead time + {p.margen_dias}, inclusive", f"{numero(limite, 1)} días"),
        ("Posible sobrestock, sobre", f"Lead time + {p.margen_dias} + {p.ciclo_dias}", f"{numero(tope, 1)} días"),
    ]
    with izquierda:
        st.dataframe(pd.DataFrame(pasos, columns=["Indicador", "Cálculo", "Valor"]), hide_index=True, width="stretch")
    with derecha:
        grafico_demanda(a, (f["sku"], f["ubicacion"]))


def grafico_demanda(a, clave):
    largo = a.parametros.dias_periodo
    h = a.demanda[(a.demanda["sku"] == clave[0]) & (a.demanda["ubicacion"] == clave[1])]
    h = h[h["fecha"] > a.fecha_corte - pd.Timedelta(days=182)]
    unidad = "semana" if largo == 7 else "día"
    if h.empty:
        st.write("No hay registros de demanda en los últimos 182 días.")
        return
    marcas = alt.Chart(h[~h["sin_stock"]]).mark_bar(color="#257de0", size=10 if largo == 7 else 2).encode(
        x=alt.X("fecha:T", title=None, axis=alt.Axis(format="%d-%m-%Y", grid=False, labelAngle=0, tickCount=4)),
        y=alt.Y("cantidad:Q", title=f"Unidades por {unidad}", axis=alt.Axis(tickMinStep=1, gridColor="#e7e7e7")),
        tooltip=[alt.Tooltip("fecha:T", title="Desde", format="%d-%m-%Y"), alt.Tooltip("cantidad", title="Unidades")])
    quiebres = alt.Chart(h[h["sin_stock"]].assign(base=0)).mark_point(
        shape="triangle-up", filled=True, size=70, color="#dc3c3d", opacity=1).encode(
        x="fecha:T", y="base:Q", tooltip=[alt.Tooltip("fecha:T", title="Sin stock desde", format="%d-%m-%Y"),
                                          alt.Tooltip("cantidad", title="Unidades vendidas")])
    st.markdown(f"Demanda por {unidad}, últimos 182 días")
    st.altair_chart((marcas + quiebres).properties(height=250).configure(font=FUENTE).configure_view(stroke=None),
                    width="stretch", theme=None)
    if h["sin_stock"].any():
        st.caption("▲ Período marcado sin stock; no entra en el promedio.")


def vista_red(a, r, origen, archivos, filtros, lugar):
    p, uno, varios = a.parametros, lugar.uno, lugar.varios
    if r["ubicacion"].nunique() < 2:
        st.info(f"Esta vista compara {varios} entre sí. Los datos o el filtro actual no incluyen más de {lugar.un}.")
        return
    st.markdown(f"Compara cada SKU en {lugar.todos} {varios} a la vez, para separar lo que se resuelve moviendo stock de lo "
                f"que no. El objetivo de cada {uno} es cubrir su lead time más {p.margen_dias} días de margen.")
    c1, c2 = st.columns([3, 1])
    con_transito = c1.radio(
        f"Antes de ceder unidades, cada {uno} de origen conserva", [False, True],
        format_func=lambda x: "Su objetivo, contando lo que viene en tránsito" if x else
        "Su objetivo, y además stock en mano para todo su lead time")
    resguardo = c2.number_input("Resguardo adicional (días)", 0, 180, 0,
                                help="Días de demanda que el origen conserva por sobre su objetivo.")
    reglas = ReglasTraslado(int(resguardo), not con_transito)
    red = ejecutar_red(r, archivos, filtros, p, reglas)
    s = red.por_sku
    if red.excluidos:
        st.warning(f"{numero(len(red.excluidos))} SKU quedan fuera porque en el inventario su unidad de medida no es la misma en "
                   f"{lugar.todos} {varios}, estén o no en el filtro: {texto_plano(', '.join(red.excluidos[:10]))}{'…' if len(red.excluidos) > 10 else ''}. "
                   "Corrige la columna unidad para compararlos.")
    if s.empty:
        st.info("No hay SKU que se puedan comparar en la red.")
        return
    faltan, traslado, neta, protegido, redondeo = (
        int(s[c].sum()) for c in ("faltan", "traslado", "necesidad_neta", "protegido", "redondeo"))
    if not faltan:
        st.subheader(f"{lugar.ninguno} {uno} está bajo su objetivo")
    else:
        st.subheader(f"Faltan {numero(faltan)} unidades: {porcentaje(traslado, faltan)} se puede trasladar y "
                     f"{porcentaje(neta, faltan)} no está en la red")
    tarjetas = [
        ("Faltan", faltan, faltan, f"Suma de lo que le falta a cada {uno} para llegar a su objetivo."),
        ("Planner: trasladar", traslado, faltan, "Unidades que sobran en un lugar y faltan en otro."),
        ("Necesidad neta", neta, faltan, "Para el buyer: lo que faltaría aun si todo el stock y el tránsito se juntaran."),
        ("Protegidas", protegido, faltan, (
            f"Otra {uno}" if lugar.un == "una" else f"Otro {uno}") + " las tiene por sobre su objetivo, contando el tránsito, "
         "pero la regla de origen no permite cederlas."),
        ("Redondeo", redondeo, faltan, ("No son unidades existentes. Aparecen porque lo que falta y lo que sobra "
         f"se redondea a unidades enteras en cada {uno}.")),
    ]
    columnas_tarjetas = st.container(key="tarjetas_red").columns(5)
    for columna, (nombre, valor, total, ayuda) in zip(columnas_tarjetas, tarjetas, strict=True):
        columna.metric(nombre, numero(valor), porcentaje(valor, total) if total else None, delta_color="off",
                       delta_arrow="off", help=ayuda, border=True)
    if protegido + redondeo:
        st.caption(f"La necesidad neta es el mínimo para la red como un todo. Si no se mueve nada más y cada {uno} se completa "
                   f"con unidades enteras, harían falta {numero(faltan - traslado)}: las {numero(neta)} más "
                   f"{numero(protegido)} protegidas y {numero(redondeo)} por redondeo.")
    if s["sku"].map(r.groupby("sku")["unidad"].first()).nunique() > 1:
        st.caption("Los totales suman SKU con distintas unidades de medida. Úsalos solo como referencia.")
    excluidas = int((r["estado"] == cl.INSUFICIENTES).sum())
    if excluidas:
        st.caption(f"Quedan fuera {numero(excluidas)} combinaciones con datos insuficientes; su stock no se cuenta.")

    para_buyer(s, varios)
    para_planner(red, lugar)

    st.markdown("#### ¿Cuánto depende el resultado de la regla de origen?")
    dias = [0, 7, 14, 30]
    nombres = {True: "Objetivo y lead time con stock en mano", False: "Objetivo contando el tránsito"}
    st.dataframe(pd.DataFrame([
        {"El origen conserva": nombres[x], **{f"+{d} días": trasladable(r, p, ReglasTraslado(d, x)) for d in dias}}
        for x in (True, False)]),
        hide_index=True, width="stretch")
    st.caption("Unidades trasladables según la regla y los días de resguardo adicional. Si cambian mucho, la decisión "
               "depende más de cuánto riesgo acepta el origen que del cálculo.")

    c1, _ = st.columns([1, 2])
    c1.download_button("Descargar la red en Excel", red_a_excel(
        red, p, reglas, origen, a.fecha_corte, {
            lugar.titulo if f[0] == "ubicacion" else "Categoría": f[1:] for f in filtros}), "stock_health_red.xlsx",
        width="stretch", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def para_buyer(s, varios):
    st.markdown("#### Para el buyer: ¿qué falta o sobra en toda la red?")
    v = s[(s["faltan"] > 0) | (s["exceso_red"] > 0)]
    sin_entero, ya_sobra = (int((s["rango_compra"] == x).sum()) for x in (SIN_ENTERO, YA_SOBRA))
    if v.empty:
        st.write("Ningún SKU tiene faltante ni posible sobrestock de red.")
        return
    st.dataframe(
        v[["sku", "lectura", "necesidad_neta", "tope_sin_sobrestock", "rango_compra", "cobertura_red", "exceso_red", "faltan",
           "protegido", "redondeo", "lugares_con_faltante", "lugares"]].round({"cobertura_red": 1, "exceso_red": 1}),
        hide_index=True, width="stretch", height=min(38 + 35 * len(v), 380), column_config={
            "sku": "SKU", "lectura": st.column_config.TextColumn("Por evaluar", width="medium"),
            "necesidad_neta": st.column_config.NumberColumn(
                "Necesidad neta", format="localized", help="Mínimo que falta aun juntando toda la red"),
            "tope_sin_sobrestock": st.column_config.NumberColumn(
                "Tope sin sobrestock", format="localized",
                help="Máximo de unidades enteras que la red podría recibir sin quedar con posible sobrestock"),
            "rango_compra": st.column_config.TextColumn(
                "Rango de compra", help="Si existe una cantidad entre la necesidad neta y el tope que evite ambos problemas"),
            "cobertura_red": st.column_config.NumberColumn(
                "Cobertura de red (días)", format="localized", help="Stock y tránsito de toda la red ÷ su demanda"),
            "exceso_red": st.column_config.NumberColumn("Exceso de red", format="localized"),
            "faltan": st.column_config.NumberColumn(f"Faltan en {varios}", format="localized"),
            "protegido": st.column_config.NumberColumn("Protegidas", format="localized"),
            "redondeo": st.column_config.NumberColumn("Redondeo", format="localized"),
            "lugares_con_faltante": st.column_config.NumberColumn(f"{varios.capitalize()} con faltante"),
            "lugares": st.column_config.NumberColumn(f"Total {varios}")})
    st.caption(f"{numero(len(v))} de {numero(len(s))} SKU; los demás no tienen faltante ni exceso. Comprar entre la "
               "necesidad neta y el tope evita ambos problemas en la red como un todo, cuando ese rango existe. No es una orden de compra: no considera "
               "stock en bodega central, mínimos, costos ni cambios futuros de la demanda.")
    if ya_sobra:
        st.caption(f"{numero(ya_sobra)} SKU ya superan el límite de sobrestock en la red: su tope de 0 indica que no cabe comprar "
                   "más, no que el exceso se evite.")
    if sin_entero:
        st.warning(f"En {numero(sin_entero)} SKU el tope es menor que la necesidad neta: venden tan poco que ninguna cantidad "
                   "entera cubre lo que falta sin pasar el límite de sobrestock. Hay que elegir cuál de los dos aceptar.")


def para_planner(red, lugar):
    uno, varios = lugar.uno, lugar.varios
    st.markdown("#### Para el planner: ¿qué se puede trasladar?")
    t, s = red.traslados, red.por_sku
    t = t.sort_values(["desde", "hacia"], key=lambda c: c.str.zfill(12), kind="stable", ignore_index=True)
    if t.empty:
        st.write("Con esta regla no hay unidades para trasladar.")
        return
    pares = len(t[["desde", "hacia"]].drop_duplicates())
    con_traslado = s[s["traslado"] > 0]
    demostrados = int(con_traslado["minimo_demostrado"].sum())
    st.markdown(f"**{numero(len(t))} movimientos para trasladar {numero(t['unidades'].sum())} unidades.** " + (
        "Es la menor cantidad posible para mover todo lo trasladable con este reparto."
        if demostrados == len(con_traslado) else
        f"Es la menor cantidad posible en {numero(demostrados)} de {numero(len(con_traslado))} SKU; en los demás es una "
        "aproximación y podría existir un plan más corto."))
    v = pd.DataFrame({
        "desde": t["desde"], "hacia": t["hacia"], "sku": t["sku"], "unidades": t["unidades"],
        "origen": [f"{numero(x, 1)} → {numero(y, 1)}" if pd.notna(x) else "sin demanda" for x, y in
                   zip(t["cobertura_desde_antes"], t["cobertura_desde_despues"], strict=True)],
        "destino": [f"{numero(x, 1)} → {numero(y, 1)}" if pd.notna(x) else "sin demanda" for x, y in
                    zip(t["cobertura_hacia_antes"], t["cobertura_hacia_despues"], strict=True)]})
    st.dataframe(v, hide_index=True, width="stretch", height=min(38 + 35 * len(v), 380), column_config={
        "desde": f"Desde {uno}", "hacia": f"Hacia {uno}", "sku": "SKU",
        "unidades": st.column_config.NumberColumn("Unidades", format="localized"),
        "origen": st.column_config.TextColumn("Cobertura del origen (días)", help="Antes y después de los traslados"),
        "destino": st.column_config.TextColumn("Cobertura del destino (días)", help="Antes y después de los traslados")})
    st.caption(f"Un movimiento es un SKU que va de {lugar.un} {uno} a {lugar.otro}. "
               f"Usan {numero(pares)} pares de {varios} distintos; un mismo viaje puede llevar varios SKU. Los pares se "
               "cuentan, pero no se asegura que sean los menos posibles. Si no alcanza para todos, se reparte para que "
               "queden con un porcentaje parecido de su objetivo. Lo ya comprometido en un lugar sin demanda va primero.")


def regla_visual():
    """Zonas de la cobertura con los criterios del ejemplo."""
    zonas = pd.DataFrame([
        (0, 14, cl.ALTO, "Hasta 14 días"), (14, 21, cl.MEDIO, "Más de 14 y hasta 21 días"),
        (21, 51, cl.NORMAL, "Más de 21 y hasta 51 días"), (51, 65, cl.SOBRESTOCK, "Más de 51 días"),
    ], columns=["desde", "hasta", "estado", "rango"])
    zonas["centro"], zonas["y"] = (zonas["desde"] + zonas["hasta"]) / 2, 0
    zonas["texto"] = zonas["estado"].str.replace(" ", "\n", n=1)
    x = alt.X("desde:Q", axis=None, scale=alt.Scale(domain=[0, 65], nice=False))
    base = alt.Chart(zonas)
    barras_zona = base.mark_rect(stroke="#ffffff", strokeWidth=2).encode(
        x=x, x2="hasta:Q", y=alt.value(32), y2=alt.value(52), tooltip=[
            alt.Tooltip("estado", title="Situación"), alt.Tooltip("rango", title="Cobertura con tránsito")],
        color=alt.Color("estado:N", legend=None, scale=alt.Scale(domain=list(COLORES), range=list(COLORES.values()))))
    nombres = base.mark_text(fontSize=12, lineHeight=14, lineBreak="\n", color="#191919", baseline="top").encode(
        x=alt.X("centro:Q"), y=alt.value(74), text="texto:N")
    limites = alt.Chart(zonas.iloc[1:]).mark_text(fontSize=12, color="#666666", baseline="top").encode(
        x="desde:Q", y=alt.value(56), text="desde:Q")
    ejemplo = alt.Chart(pd.DataFrame({"x": [20], "t": ["Ejemplo: 20 días"]}))
    marca = ejemplo.mark_rule(color="#191919", strokeWidth=2).encode(x="x:Q", y=alt.value(20), y2=alt.value(55))
    nota = ejemplo.mark_text(fontSize=13, fontWeight="bold", color="#191919").encode(
        x="x:Q", y=alt.value(10), text="t:N")
    st.altair_chart((barras_zona + nombres + limites + marca + nota).properties(height=106).configure(
        font=FUENTE).configure_view(stroke=None), width="stretch", theme=None)
    st.caption("Días de cobertura, contando el tránsito, y situación que corresponde en cada tramo.")


def filas(encabezado, datos):
    """Tabla de texto que se lee completa, sin columnas cortadas."""
    st.table(pd.DataFrame(datos, columns=encabezado).set_index(encabezado[0]))


def vista_metodo(a):
    p = a.parametros
    st.markdown("""
#### La idea

Cada SKU en cada tienda se revisa con una pregunta: **¿lo que tengo y lo que viene en camino dura más que lo que demora en
llegar un pedido nuevo?** Si no alcanza, hay riesgo de quiebre. Si dura demasiado, puede haber sobrestock. Son reglas fijas:
con los mismos datos dan siempre el mismo resultado.

#### Un ejemplo, paso a paso

Una tienda tiene 40 unidades de un producto, 10 de ellas ya comprometidas con clientes. Vienen 10 más en camino. Vendió 182
unidades en los últimos 91 días y un pedido nuevo demora 14 días en llegar.
""")
    filas(["Paso", "Cálculo", "Resultado"], [
        ("1 · ¿Cuánto vende por día?", "182 unidades ÷ 91 días", "2 por día"),
        ("2 · ¿Cuánto puede usar hoy?", "40 en stock − 10 comprometidas", "30 disponibles"),
        ("3 · ¿Con cuánto cuenta en total?", "30 disponibles + 10 en tránsito", "40 unidades"),
        ("4 · ¿Cuántos días dura?", "40 unidades ÷ 2 por día", "20 días de cobertura"),
        ("5 · ¿Cuánto debería durar?", "14 días de lead time + 7 de margen", "21 días, o 42 unidades"),
        ("6 · ¿Cuánto falta?", "42 − 40", "2 unidades"),
    ])
    st.markdown("Resultado: **Riesgo medio**. Alcanza hasta que llegue un pedido hecho hoy, pero sin completar el margen de "
                "seguridad.")
    regla_visual()
    st.markdown(f"""
- **Demanda por día:** es el promedio de los últimos {p.ventana_dias} días. Los períodos marcados sin stock no cuentan, porque
  una tienda vacía no vende aunque haya demanda. Se quitan sus días y también sus ventas. Si en el ejemplo hubo
  14 días sin stock en los que se vendieron 5 unidades, el cálculo es (182 − 5) ÷ (91 − 14) = 2,3 por día. Esto supone que los
  días con stock representan a los demás; si faltó justo en una temporada alta, el promedio queda corto.
- **Margen de seguridad:** días extra por si algo se atrasa. Ahora está en {p.margen_dias}.
- **Ciclo de reposición:** cada cuánto se repone. Sobre lead time, margen y ciclo, el stock se considera posible sobrestock.
  Ahora está en {p.ciclo_dias}; en el ejemplo se usa 30, y el límite queda en 14 + 7 + 30 = 51 días.

#### Las ocho situaciones

Las preguntas se hacen en este orden y **la primera respuesta afirmativa decide**. Por eso cada SKU tiene una sola situación
en cada tienda.
""")
    filas(["Pregunta", "Situación", "Acción por evaluar"], [
        (f"{n} · {pregunta}", estado, cl.ACCIONES[estado]) for n, (pregunta, estado) in enumerate([
            ("¿Faltan datos, tienen errores o hay menos de 28 días útiles?", cl.INSUFICIENTES),
            (f"¿No vendió nada en los últimos {p.ventana_dias} días?", cl.SIN_DEMANDA),
            ("¿No queda nada disponible hoy?", cl.SIN_DISPONIBLE),
            ("¿Dura lo mismo o menos que el lead time, aun contando el tránsito?", cl.ALTO),
            ("¿Dura más que el lead time, pero no más que lead time y margen juntos?", cl.MEDIO),
            ("¿Lo disponible hoy, sin contar el tránsito, dura lo mismo o menos que el lead time?", cl.TRANSITO),
            ("¿Dura más que lead time, margen y ciclo juntos?", cl.SOBRESTOCK),
            ("Ninguna de las anteriores", cl.NORMAL)], 1)])
    st.markdown("""
**Alertas.** Como la situación es una sola, puede ocultar otros hechos, que se muestran aparte sin cambiarla: el stock de hoy
puede agotarse antes de que llegue el tránsito, el stock físico está en 0, hay más unidades comprometidas que stock físico, o
el SKU no tiene registros de demanda en las últimas 4 semanas. La primera importa mucho: con 1 unidad en mano, venta de 1 por
día y 20 unidades que llegan en 14 días, la cobertura es de 21 días, pero la tienda puede pasar casi dos semanas vacía.

**Confianza baja** no cambia la situación; avisa que el promedio puede engañar. **Confianza alta** solo quiere decir que no se
cumplió ninguna de estas cuatro condiciones; no es una probabilidad de acertar. Es baja si el producto se vende solo de vez en
cuando, tiene menos de 91 días de historia, pasó más del 25% del tiempo sin stock o su venta cambió mucho en el último mes.

#### Cómo funciona la Vista de red

La misma falta puede tener dos soluciones: mover unidades que sobran en otra tienda o comprar. Ejemplo con un producto que
vende 1 unidad por día en cada tienda, sin tránsito, y con un objetivo de 14 + 7 = 21 días, o sea, 21 unidades:
""")
    filas(["Tienda", "Tiene", "Le falta", "Puede ceder", "Traslado", "Queda con"], [
        ("Norte", "3", "18", "0", "recibe 7", "10 días"),
        ("Centro", "8", "13", "0", "recibe 2", "10 días"),
        ("Sur", "30", "0", "9", "entrega 9", "21 días"),
        ("Toda la red", "41", "31", "9", "2 movimientos", "faltan 22"),
    ])
    st.markdown("""
1. **Cuánto puede ceder el origen.** Sur conserva sus 21 unidades y ofrece las 9 restantes. Además debe cubrir su lead time
   con stock en mano, para no quedar dependiendo de un pedido en camino. Esta regla se puede cambiar en la vista.
2. **A quién se le entrega.** Faltan 31 y solo hay 9, así que se reparte: cada unidad va a la tienda con menor porcentaje de
   su objetivo cubierto. Norte y Centro terminan iguales, con 10 días.
3. **Cuántos movimientos.** Un movimiento es un SKU que va de una tienda a otra. Se busca el plan con menos movimientos que
   traslada todo lo posible con ese reparto. La vista solo lo llama "la menor cantidad posible" cuando pudo demostrarlo.
4. **Qué queda para el buyer.** La red necesita 63 unidades y tiene 41. La **necesidad neta** es 22: no se resuelve moviendo
   stock.

Lo que falta en las tiendas suele ser más que lo trasladable y la necesidad neta juntos. La diferencia se muestra en dos partes:

- **Protegidas en el origen:** otra tienda las tiene por sobre su objetivo, contando el tránsito, pero la regla del paso 1 no
  permite cederlas. Con otra regla, se podrían mover.
- **Efecto de redondeo:** no son unidades que existan. Si dos tiendas vacías necesitan 0,2 unidades cada una, a cada una le
  falta 1 entera, 2 en total; pero la red como un todo necesita 0,4, que se cubre con 1.

Con productos de muy poca venta puede no haber ninguna cantidad entera que cubra lo que falta sin pasar el límite de
sobrestock. En ese caso el tope queda bajo la necesidad neta y la vista lo advierte. Si la red ya tiene sobrestock, el tope es
0 porque no cabe comprar más, pero el exceso sigue ahí.

#### Qué no hace
""")
    filas(["No hace esto", "Qué significa para ti"], [
        ("Predecir quiebres", ("Señala riesgo según promedios. En VN2, con los criterios iniciales, las situaciones de riesgo "
         "reunieron el 84% de las pérdidas de venta simuladas, pero marcaron al 71% de las combinaciones. Es una sola fecha "
         "y un solo minorista.")),
        ("Anticipar temporadas o promociones", ("Usa ventas pasadas. Antes de una temporada alta, la cobertura real será menor "
         "que la calculada.")),
        ("Dar órdenes de compra", ("La necesidad neta y el tope son referencias por evaluar. No incluyen mínimos, precios ni "
         "stock en bodega central.")),
        ("Dar órdenes de traslado", ("No conoce distancias, costos, plazos ni capacidad. Un traslado de una unidad puede no "
         "convenir.")),
        ("Verificar lo que viene en camino", ("No conoce fechas de llegada: supone que el tránsito llega dentro del lead time. "
         "Alerta si lo disponible puede agotarse antes; si además se atrasa, el riesgo es mayor.")),
        ("Conocer ventas perdidas", "Si hubo quiebres y el archivo no los marca, la demanda parece menor de lo que es."),
    ])
    st.markdown("""
#### Datos de demostración

Adaptación de [VN2 Inventory Planning Challenge](https://doi.org/10.5281/zenodo.23265416), de Nicolas Vandeput
(SupChains), con licencia CC BY 4.0. Las ventas y las marcas de falta de stock son reales. El stock inicial, el tránsito
y el lead time de 14 días pertenecen al escenario de la competencia. Los SKU, las tiendas y las categorías son códigos
anonimizados; la fuente no entrega descripciones.
""")
    st.markdown(FORMATO_ARCHIVOS)
    ejemplos("metodo")
    st.caption("Los ejemplos son una parte de la demostración, separada por punto y coma. También se aceptan archivos "
               "separados por comas.")
    st.markdown("#### Estado de la revisión")
    st.markdown("El cálculo pasa pruebas automáticas y coincide con un cálculo de control. ChatGPT auditó cuatro "
                "versiones el 30-12-2026 con cálculos propios. Las tres primeras tenían errores, que se corrigieron; la "
                "cuarta quedó apta. La revisión no incluyó pruebas de carga ni de despliegue público.")


def main():
    st.html(ESTILO)
    st.title("Stock Health Monitor")
    st.markdown("Encuentra productos con riesgo de quiebre o posible sobrestock en cada tienda, a partir de dos archivos CSV.")
    with st.container(key="pista_telefono"):
        st.markdown("Para usar tus archivos, cambiar criterios o filtrar, toca **»** arriba a la izquierda.")
    origen, inventario, demanda, parametros = elegir_datos()
    try:
        a = ejecutar(inventario, demanda, parametros)
    except ErrorArchivo as e:
        st.error(texto_plano(e))
        st.markdown(FORMATO_ARCHIVOS)
        st.stop()
    aviso_origen(origen, a)
    r, lugar = a.resultado, LUGARES[a.lugar]
    dimensiones = {c: t for c, t in (("ubicacion", lugar.varios.capitalize()), ("categoria", "Categorías")) if r[c].nunique() > 1}
    if dimensiones:
        st.sidebar.header("Filtros")
    filtros = []
    for columna, titulo in dimensiones.items():
        valores = sorted((v for v in a.resultado[columna].unique() if v), key=lambda x: (len(x), x))
        if elegidos := st.sidebar.multiselect(titulo, valores, placeholder="Todos" if titulo == "Centros" else "Todas"):
            r = r[r[columna].isin(elegidos)]
            filtros.append((columna, *elegidos))
    ejecutiva, de_red, operacional, metodo = st.tabs(
        ["Vista ejecutiva", "Vista de red", "Vista operacional", "Método y datos"])
    for pestana, mostrar in (
            (ejecutiva, lambda: vista_ejecutiva(a, r, lugar)),
            (de_red, lambda: vista_red(a, r, origen, (inventario, demanda), tuple(filtros), lugar)),
            (operacional, lambda: vista_operacional(a, r, origen, (inventario, demanda), lugar))):
        with pestana:
            if r.empty:
                st.info("Ningún SKU cumple todos los filtros a la vez. Quita alguno en la barra lateral.")
            else:
                mostrar()
    with metodo:
        vista_metodo(a)


main()
