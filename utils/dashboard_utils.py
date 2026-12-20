"""Datos y cálculos del Dashboard Materiales. Misma lógica que las medidas del Power BI."""
import io

import pandas as pd
import requests

CLUSTERS = ["TOP", "A", "B+", "B-", "C"]
HOJAS = ["Fact_Avance", "Fact_Entregado", "Dim_Material", "Dim_Region", "Dim_Periodo"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]
PORCENTAJES = ["% avance", "% en cluster correcto"]
INDICADORES = [
    "Entregado", "Codificado", "% avance",
    "Codificado en cluster correcto", "% en cluster correcto",
]


def nombre_mes(mes: int) -> str:
    """202601 -> 'ene 26'"""
    return f"{MESES[mes % 100 - 1]} {mes // 100 % 100:02d}"


def descargar(file_id: str) -> bytes:
    respuesta = requests.get(
        f"https://docs.google.com/spreadsheets/d/{file_id}/export?format=xlsx", timeout=120
    )
    respuesta.raise_for_status()
    if not respuesta.content.startswith(b"PK"):
        raise ValueError("Drive no devolvió un Excel. Revise que el archivo esté compartido con el enlace.")
    return respuesta.content


def leer_modelo(contenido: bytes) -> dict:
    """Lee Materiales_Modelo.xlsx y deja avance y entregado con sus nombres de negocio."""
    with pd.ExcelFile(io.BytesIO(contenido), engine="openpyxl") as libro:
        faltan = [h for h in HOJAS if h not in libro.sheet_names]
        if faltan:
            raise ValueError(
                "El archivo no es Materiales_Modelo.xlsx (faltan las hojas "
                f"{', '.join(faltan)}). Genérelo en la página Materiales."
            )
        hojas = {h: libro.parse(h) for h in HOJAS}

    materiales = hojas["Dim_Material"][["Código Material", "Material"]]

    def completar(df):
        df = df.merge(hojas["Dim_Region"], on="DT", how="left").merge(materiales, on="Código Material", how="left")
        return df.rename(columns={"DT": "Distribuidor", "Region": "Región", "cluster": "Cluster"})

    avance = completar(hojas["Fact_Avance"])
    avance["Mes"] = avance["Fecha"].dt.year * 100 + avance["Fecha"].dt.month
    avance["Codificado OK"] = avance["Codificado"].where(avance["COK"] == 1, 0)

    entregado = completar(hojas["Fact_Entregado"])
    entregado["Meses"] = [
        [f.year * 100 + f.month for f in pd.date_range(i.replace(day=1), j, freq="MS")]
        for i, j in zip(entregado["Fecha Inicio"], entregado["Fecha Fin"])
    ]
    return {
        "avance": avance,
        "entregado": entregado,
        "periodos": hojas["Dim_Periodo"].sort_values("Orden")["Periodo"].tolist(),
        "meses": sorted({m for meses in entregado["Meses"] for m in meses}),
    }


def filtrar(modelo: dict, filtros: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """filtros: {columna: lista de valores}. Lista vacía = todos."""
    avance, entregado = modelo["avance"], modelo["entregado"]
    for columna, valores in filtros.items():
        if not valores:
            continue
        avance = avance[avance[columna].isin(valores)]
        if columna == "Mes":
            # Entregado vigente en alguno de los meses elegidos
            vigentes = entregado["Meses"].map(lambda meses: [m for m in meses if m in valores])
            entregado = entregado.assign(Meses=vigentes)[vigentes.map(len) > 0]
        else:
            entregado = entregado[entregado[columna].isin(valores)]
    return avance, entregado


def _alerta(fila) -> str:
    if fila["Entregado"] > 0 and fila["Codificado"] <= 0:
        return "○ Sin codificar"
    if fila["Entregado"] > 0 and fila["Codificado"] > fila["Entregado"]:
        return "▲ Sobre 100%"
    return ""


def metricas(avance: pd.DataFrame, entregado: pd.DataFrame, por: list[str]) -> pd.DataFrame:
    """Indicadores agrupados por las columnas indicadas (lista vacía = total general)."""
    total = not por
    por = por or ["_"]
    if total:
        avance, entregado = avance.assign(_=0), entregado.assign(_=0)
    if "Mes" in por:
        entregado = entregado.explode("Meses").rename(columns={"Meses": "Mes"})
        entregado["Mes"] = entregado["Mes"].astype("int64")

    # Lo entregado no tiene cluster: se repite completo en cada uno
    claves = [c for c in por if c != "Cluster"]
    if claves:
        ent = entregado.groupby(claves, as_index=False)["Entregado"].sum()
    else:
        ent = pd.DataFrame({"Entregado": [entregado["Entregado"].sum()]})
    if "Cluster" in por:
        ent = ent.merge(pd.DataFrame({"Cluster": CLUSTERS}), how="cross")

    cod = avance.groupby(por, as_index=False)[["Codificado", "Codificado OK"]].sum()
    if "Cluster" not in por:
        clusters = avance.pivot_table(index=por, columns="Cluster", values="Codificado", aggfunc="sum", fill_value=0)
        cod = cod.merge(clusters.reindex(columns=CLUSTERS, fill_value=0).reset_index(), on=por, how="left")

    df = ent.merge(cod, on=por, how="outer")
    numeros = df.columns.difference(por)
    df[numeros] = df[numeros].astype(float).fillna(0)
    df = df.rename(columns={"Codificado OK": "Codificado en cluster correcto"})
    base = df["Entregado"].where(df["Entregado"] > 0)
    df["% avance"] = df["Codificado"] / base
    df["% en cluster correcto"] = df["Codificado en cluster correcto"] / base
    df["Alerta"] = [_alerta(f) for f in df.to_dict("records")]
    return df.drop(columns="_") if total else df


def avance_acumulado(avance: pd.DataFrame, entregado: pd.DataFrame) -> pd.DataFrame:
    """Por mes: codificado y % acumulado sobre lo entregado de los periodos ya iniciados."""
    if avance.empty or entregado.empty:
        return pd.DataFrame(columns=["Mes", "Codificado", "% acumulado"])
    meses = sorted(m for m in {m for lista in entregado["Meses"] for m in lista} if m <= avance["Mes"].max())
    inicio = entregado["Meses"].map(min)
    filas = []
    for mes in meses:
        base = entregado.loc[inicio <= mes, "Entregado"].sum()
        filas.append({
            "Mes": mes,
            "Codificado": avance.loc[avance["Mes"] == mes, "Codificado"].sum(),
            "% acumulado": avance.loc[avance["Mes"] <= mes, "Codificado"].sum() / base if base else None,
        })
    return pd.DataFrame(filas)


def ordenar(df: pd.DataFrame, columna: str, modelo: dict) -> pd.DataFrame:
    """Periodo y Cluster en su orden de negocio; el resto, alfabético o numérico."""
    orden = {"Periodo": modelo["periodos"], "Cluster": CLUSTERS}.get(columna)
    clave = (lambda s: s.map({v: i for i, v in enumerate(orden)})) if orden else None
    return df.sort_values(columna, key=clave, kind="stable")


def tabla_jerarquica(avance, entregado, grupo, detalle, modelo, recientes_primero=False):
    """Una fila por grupo con su total, seguida de su detalle, y el total general al final."""
    grupos = metricas(avance, entregado, [grupo])
    if recientes_primero:
        grupos = ordenar(grupos, grupo, modelo).iloc[::-1]
    else:
        grupos = grupos.sort_values("% avance", ascending=False)
    filas = metricas(avance, entregado, [grupo, detalle]).sort_values("% avance", ascending=False)

    partes = []
    for _, g in grupos.iterrows():
        partes.append(g.to_frame().T.assign(Nombre=g[grupo], Nivel="grupo"))
        hijos = filas[filas[grupo] == g[grupo]]
        partes.append(hijos.assign(Nombre="\u2003\u2003" + hijos[detalle].astype(str), Nivel="detalle"))
    partes.append(metricas(avance, entregado, []).assign(Nombre="Total", Nivel="total"))
    tabla = pd.concat(partes, ignore_index=True)
    numeros = INDICADORES + CLUSTERS
    tabla[numeros] = tabla[numeros].astype(float)
    return tabla[["Nombre", *INDICADORES, *CLUSTERS, "Alerta", "Nivel"]]


def tabla_libre(avance, entregado, filas, columna, indicadores, modelo):
    """Tabla de Explorar. Los totales se recalculan; no son la suma de los porcentajes."""
    def texto(df):
        return df.assign(Mes=df["Mes"].map(nombre_mes)) if "Mes" in df.columns else df

    base = metricas(avance, entregado, filas)
    for f in reversed(filas):
        base = ordenar(base, f, modelo)
    if columna is None:
        tabla = texto(base)[filas + indicadores]
        total = metricas(avance, entregado, [])[indicadores]
    else:
        valores = ordenar(metricas(avance, entregado, [columna]), columna, modelo)
        detalle = metricas(avance, entregado, filas + [columna])
        tabla, total = base[filas].copy(), pd.DataFrame(index=[0])
        for v in valores[columna]:
            etiqueta = nombre_mes(v) if columna == "Mes" else str(v)
            parte = detalle.loc[detalle[columna] == v, filas + indicadores]
            nombres = {i: f"{etiqueta} | {i}" for i in indicadores}
            tabla = tabla.merge(parte.rename(columns=nombres), on=filas, how="left")
            for i, n in nombres.items():
                total[n] = valores.loc[valores[columna] == v, i].iloc[0]
        nombres = {i: f"Total | {i}" for i in indicadores}
        tabla = texto(tabla.merge(base[filas + indicadores].rename(columns=nombres), on=filas, how="left"))
        general = metricas(avance, entregado, [])
        for i, n in nombres.items():
            total[n] = general[i].iloc[0]
    for n, f in enumerate(filas):
        total[f] = "Total" if n == 0 else ""
    tabla = pd.concat([tabla, total[tabla.columns]], ignore_index=True)
    valores = tabla.columns.difference(filas)
    tabla[valores] = tabla[valores].astype(float)
    return tabla
