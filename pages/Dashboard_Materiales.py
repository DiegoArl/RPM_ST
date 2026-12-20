from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from utils.dashboard_utils import (
    INDICADORES,
    PORCENTAJES,
    avance_acumulado,
    descargar,
    filtrar,
    leer_modelo,
    metricas,
    nombre_mes,
    ordenar,
    tabla_jerarquica,
    tabla_libre,
)

st.set_page_config(page_title="Dashboard Materiales", layout="wide")

AZUL, GRIS = "#257DE0", "#8A94A3"
FILTROS = ["Canal", "Periodo", "Mes", "Región", "Distribuidor", "Material"]


def secreto(nombre):
    try:
        return st.secrets.get(nombre)
    except FileNotFoundError:
        return None


@st.cache_data(show_spinner="Cargando datos…", ttl=3600)
def cargar(ruta_local, file_id):
    """RUTA_LOCAL es para probar en la máquina; publicado se usa FILE_ID (Google Drive)."""
    return leer_modelo(Path(ruta_local).read_bytes() if ruta_local else descargar(file_id))


def limpiar_filtros():
    for f in FILTROS:
        st.session_state[f"f_{f}"] = []


titulo, refrescar = st.columns([5, 1], vertical_alignment="center")
titulo.title("Avance codificación materiales POP")
if refrescar.button("Actualizar datos", width="stretch"):
    st.cache_data.clear()
    st.rerun()

ruta_local, file_id = secreto("RUTA_LOCAL"), secreto("FILE_ID")
if not ruta_local and not file_id:
    st.error("Falta configurar FILE_ID (o RUTA_LOCAL para pruebas) en los secrets de Streamlit.")
    st.stop()
try:
    modelo = cargar(ruta_local, file_id)
except Exception as e:
    st.error(f"No se pudo cargar el archivo: {e}")
    st.stop()
if ruta_local:
    st.caption(f"Modo de prueba: leyendo {Path(ruta_local).name} desde esta máquina.")

# ---------------------------------------------------------------- filtros
entregado = modelo["entregado"]
st.session_state.setdefault("f_Canal", ["HORIZONTAL"])


def elegidos(filtro):
    return st.session_state.get(f"f_{filtro}", [])


def valores(columna, segun):
    """Opciones de un filtro, limitadas por la selección de otro."""
    df = entregado[entregado[segun].isin(elegidos(segun))] if elegidos(segun) else entregado
    return sorted(df[columna].dropna().unique())


opciones = {
    "Canal": ["HORIZONTAL", "AMBULATORIO"],
    "Periodo": modelo["periodos"],
    "Mes": modelo["meses"],
    "Región": sorted(entregado["Región"].dropna().unique()),
    "Distribuidor": valores("Distribuidor", "Región"),
    "Material": valores("Material", "Canal"),
}
filtros = {}
for columna, nombre in zip(st.columns(6), FILTROS):
    st.session_state[f"f_{nombre}"] = [v for v in elegidos(nombre) if v in opciones[nombre]]
    filtros[nombre] = columna.multiselect(
        nombre, opciones[nombre], key=f"f_{nombre}", placeholder="Todos",
        format_func=nombre_mes if nombre == "Mes" else str,
    )
st.button("Limpiar filtros", on_click=limpiar_filtros)

avance, entregado = filtrar(modelo, filtros)
if entregado.empty:
    st.warning("No hay entregado para los filtros seleccionados.")
    st.stop()


# ---------------------------------------------------------------- gráficos y tablas
def mostrar_grafico(fig, clave, alto=260, porcentaje_y=False):
    fig.update_layout(
        height=alto, margin=dict(t=10, b=10, l=10, r=40), bargap=0.35,
        legend=dict(orientation="h", y=-0.15, x=0, traceorder="normal"),
    )
    if porcentaje_y:
        fig.update_yaxes(tickformat=".0%", rangemode="tozero")
    st.plotly_chart(fig, width="stretch", key=clave, config={"displayModeBar": False})


def barras(df, categoria, series, formato, clave):
    fig = go.Figure()
    for nombre, color in series:
        fig.add_bar(
            y=df[categoria].astype(str), x=df[nombre], name=nombre, orientation="h", marker_color=color,
            texttemplate="%{x:" + formato + "}", textposition="outside", cliponaxis=False,
            hovertemplate="%{y}<br>" + nombre + ": %{x:" + formato + "}<extra></extra>",
        )
    fig.update_yaxes(autorange="reversed", type="category")
    fig.update_xaxes(visible=False)
    fig.update_layout(showlegend=len(series) > 1)
    mostrar_grafico(fig, clave)


def semaforo(valor):
    if valor != valor:
        return ""
    return ("🟢" if valor >= 0.8 else "🟡" if valor >= 0.5 else "🔴") + f" {valor:.1%}"


def mostrar_jerarquia(tabla, titulo_columna):
    nivel = tabla["Nivel"]
    df = tabla.drop(columns="Nivel").rename(columns={"Nombre": titulo_columna})

    def estilo(fila):
        fuerte = nivel[fila.name] != "detalle"
        return ["font-weight: 700; background-color: rgba(128,128,128,0.12)" if fuerte else ""] * len(fila)

    formato = {c: "{:,.0f}" for c in df.columns if c not in [titulo_columna, "Alerta", *PORCENTAJES]}
    formato.update({c: semaforo for c in PORCENTAJES})
    st.dataframe(
        df.style.format(formato).apply(estilo, axis=1),
        width="stretch", hide_index=True, height=min(36 * (len(df) + 1), 900),
    )
    st.caption("🟢 desde 80%  ·  🟡 desde 50%  ·  🔴 por debajo de 50%")


resumen, distribuidores, materiales, explorar = st.tabs(["Resumen", "Distribuidores", "Materiales", "Explorar"])

with resumen:
    total = metricas(avance, entregado, []).iloc[0]
    por_material = metricas(avance, entregado, ["Material"])
    sin_codificar = por_material[(por_material["Entregado"] > 0) & (por_material["Codificado"] <= 0)]

    def porcentaje(valor):
        return "–" if valor != valor else f"{valor:.1%}"

    tarjetas = st.columns(5)
    tarjetas[0].metric("Entregado", f"{total['Entregado']:,.0f}", border=True)
    tarjetas[1].metric("Codificado", f"{total['Codificado']:,.0f}", border=True)
    tarjetas[2].metric("% avance", porcentaje(total["% avance"]), border=True)
    tarjetas[3].metric("% en cluster correcto", porcentaje(total["% en cluster correcto"]), border=True)
    tarjetas[4].metric("Entregado sin codificar", f"{sin_codificar['Entregado'].sum():,.0f}", border=True,
                       help="Entregado de los materiales que no tienen nada codificado.")

    ambos = [("% avance", AZUL), ("% en cluster correcto", GRIS)]
    izq, der = st.columns(2)
    with izq.container(border=True):
        st.markdown("**Avance por periodo**")
        barras(ordenar(metricas(avance, entregado, ["Periodo"]), "Periodo", modelo), "Periodo", ambos, ".1%", "g_periodo")
    with der.container(border=True):
        st.markdown("**Avance por región**")
        barras(metricas(avance, entregado, ["Región"]).sort_values("% avance", ascending=False),
               "Región", ambos, ".1%", "g_region")

    mensual = avance_acumulado(avance, entregado)
    meses = mensual["Mes"].map(nombre_mes)
    izq, der = st.columns(2)
    with izq.container(border=True):
        st.markdown("**Codificado por mes**")
        fig = go.Figure(go.Bar(x=meses, y=mensual["Codificado"], marker_color=AZUL,
                               hovertemplate="%{x}<br>Codificado: %{y:,.0f}<extra></extra>"))
        fig.update_xaxes(type="category")
        fig.update_yaxes(tickformat=",.0f")
        mostrar_grafico(fig, "g_mes")
    with der.container(border=True):
        st.markdown("**% avance acumulado**")
        fig = go.Figure(go.Scatter(x=meses, y=mensual["% acumulado"], mode="lines+markers",
                                   line=dict(color=AZUL, width=2), marker=dict(size=8),
                                   hovertemplate="%{x}<br>Acumulado: %{y:.1%}<extra></extra>"))
        fig.update_xaxes(type="category")
        mostrar_grafico(fig, "g_acumulado", porcentaje_y=True)

    izq, der = st.columns(2)
    with izq.container(border=True):
        st.markdown("**Codificado por cluster**")
        barras(ordenar(metricas(avance, entregado, ["Cluster"]), "Cluster", modelo), "Cluster",
               [("Codificado", AZUL)], ",.0f", "g_cluster")
    with der.container(border=True):
        st.markdown("**Materiales entregados sin codificación**")
        if sin_codificar.empty:
            st.success("Todos los materiales tienen codificación.")
        else:
            barras(sin_codificar.sort_values("Entregado", ascending=False), "Material",
                   [("Entregado", AZUL)], ",.0f", "g_sin")

with distribuidores:
    mostrar_jerarquia(tabla_jerarquica(avance, entregado, "Región", "Distribuidor", modelo), "Región / Distribuidor")

with materiales:
    mostrar_jerarquia(
        tabla_jerarquica(avance, entregado, "Periodo", "Material", modelo, recientes_primero=True),
        "Periodo / Material",
    )

with explorar:
    c1, c2, c3 = st.columns([2, 1, 2])
    filas = c1.multiselect("1. Ver por (filas)", ["Región", "Distribuidor", "Material", "Periodo", "Mes", "Canal", "Cluster"],
                           default=["Región", "Distribuidor"], key="x_filas")
    columna = c2.selectbox("2. Comparar por (columnas)", ["Periodo", "Cluster", "Mes", "Canal", "Región", "Sin comparar"],
                           key="x_columna")
    indicadores = c3.multiselect("3. Indicador", INDICADORES, default=["Entregado", "% avance"], key="x_indicadores")
    if not filas or not indicadores:
        st.info("Elige al menos una fila y un indicador.")
    else:
        columna = None if columna == "Sin comparar" or columna in filas else columna
        tabla = tabla_libre(avance, entregado, filas, columna, indicadores, modelo)
        formato = {c: "{:.1%}" if c.split(" | ")[-1] in PORCENTAJES else "{:,.0f}" for c in tabla.columns if c not in filas}
        st.dataframe(tabla.style.format(formato, na_rep=""), width="stretch", hide_index=True,
                     height=min(36 * (len(tabla) + 1), 700))
        st.download_button("Descargar tabla", tabla.to_csv(index=False).encode("utf-8-sig"),
                           "Materiales_Explorar.csv", "text/csv")
        if "Cluster" in filas or columna == "Cluster":
            st.caption("Lo entregado no tiene cluster: se repite el total en cada uno.")
