"""Salida de Materiales como modelo (hechos + dimensiones).

Aplica las mismas reglas de negocio que Scripts/material.py (rango por periodo,
COK por cluster, cruce con lo entregado), pero sin materializar los meses en cero.
Ver docs/MATERIALES.md.
"""
import io
import re

import pandas as pd

from Scripts.material import cuota_materiales, separar_cluster_material

CLUSTERS = ["TOP", "A", "B+", "B-", "C"]
LLAVE_ENTREGA = ["DT", "Canal", "Periodo", "Código Material"]
SIN_CLIENTE = "SIN CLIENTE"      # codificado que el DNM trae sin cliente
SIN_CODIFICAR = "SIN CODIFICAR"  # fila en cero: entregado sin codificado ese mes
GRANO_AVANCE = ["Fecha", "Canal", "Periodo", "DT", "Código Material", "cluster", "COK"]
COLUMNAS_COMPATIBLE = [
    "llave_cliente", "Nombre Region", "Nombre Cliente HML", "Código Material",
    "Nombre Material", "nom_vendedor", "cluster", "Fecha", "Codificado", "Canal",
    "Periodo", "COK", "DT", "Codigo", "Entregado", "Region",
]


def _codigo(serie):
    return serie.astype(str).str.strip().str.replace(r"\.0$", "", regex=True)


def _columnas_mes(df):
    return [c for c in df.columns if re.fullmatch(r"\d{4}-\d{2}", str(c))]


def _preparar_dnm(df, canal):
    df = df.rename(columns={"Nombre Cliente HML": "DT"})
    df["Código Material"] = _codigo(df["Código Material"])
    df["cluster"] = df["cluster"].where(df["cluster"].isin(CLUSTERS), "C")
    df["Canal"] = canal
    for c in ["llave_cliente", "nom_vendedor"]:
        vacio = df[c].isna() | df[c].astype(str).str.lower().isin(["", "na", "nan"])
        df[c] = df[c].astype(str).mask(vacio, SIN_CLIENTE if c == "llave_cliente" else "SIN VENDEDOR")
    return df


def _codificado_largo(df):
    """Ancho -> largo, descartando vacíos y ceros antes de agrupar."""
    fijas = ["Canal", "DT", "Código Material", "cluster", "llave_cliente", "nom_vendedor"]
    partes = []
    for mes in _columnas_mes(df):
        valor = pd.to_numeric(df[mes], errors="coerce")
        con_dato = valor.notna() & (valor != 0)
        parte = df.loc[con_dato, fijas].copy()
        parte["Fecha"] = pd.Timestamp(f"{mes}-01")
        parte["Codificado"] = valor[con_dato]
        partes.append(parte)
    largo = pd.concat(partes, ignore_index=True)
    return largo.groupby(fijas + ["Fecha"], as_index=False, dropna=False)["Codificado"].sum()


def _marcar_cok(df, df_materiales):
    cok, _ = separar_cluster_material(df_materiales)
    cok = cok[["Código Material", "cluster", "Periodo"]].copy()
    cok["Código Material"] = _codigo(cok["Código Material"])
    cok = cok.drop_duplicates().assign(COK=1)
    df = df.merge(cok, on=["Código Material", "cluster", "Periodo"], how="left")
    df["COK"] = df["COK"].fillna(0).astype(int)
    return df


def _tabla_entregado(mat):
    ent = cuota_materiales(
        mat["df_cuota_amb"], mat["df_cuota_hor"], mat["df_region"], mat["df_materiales"]
    ).rename(columns={"Codigo": "Código Material"})
    ent["Código Material"] = _codigo(ent["Código Material"])
    ent["Entregado"] = pd.to_numeric(ent["Entregado"])
    for c in ["Fecha Inicio", "Fecha Fin"]:
        ent[c] = pd.to_datetime(ent[c])
    return ent[LLAVE_ENTREGA + ["Region", "Fecha Inicio", "Fecha Fin", "Entregado"]]


def _control(largo, detalle, mat):
    """Codificado del DNM que no llega al dashboard, con su motivo."""
    rangos = mat["df_materiales"][["Canal", "Código Material", "Fecha Inicio", "Fecha Fin"]].copy()
    rangos["Código Material"] = _codigo(rangos["Código Material"])

    base = largo.reset_index(names="id")
    cruce = base[["id", "Fecha", "Canal", "Código Material"]].merge(rangos, on=["Canal", "Código Material"])
    en_rango = cruce.loc[cruce["Fecha"].between(cruce["Fecha Inicio"], cruce["Fecha Fin"]), "id"]

    base = base[~base["id"].isin(detalle["id"])].copy()
    base["Motivo"] = "Sin entregado para ese DT y periodo"
    base.loc[~base["id"].isin(en_rango), "Motivo"] = "Fuera del rango de fechas del material"
    base.loc[~base["id"].isin(cruce["id"]), "Motivo"] = "Material sin maestra"

    return (
        base.groupby(["Motivo", "Canal", "DT", "Código Material", "Fecha"], as_index=False, dropna=False)["Codificado"]
        .sum()
    )


def construir_modelo(dnm, mat):
    """Devuelve un dict {nombre de hoja: DataFrame}."""
    largo = pd.concat(
        [
            _codificado_largo(_preparar_dnm(dnm["df_so_hor"], "HORIZONTAL")),
            _codificado_largo(_preparar_dnm(dnm["df_so_amb"], "AMBULATORIO")),
        ],
        ignore_index=True,
    )
    entregado = _tabla_entregado(mat)

    detalle = largo.reset_index(names="id").merge(
        entregado[LLAVE_ENTREGA + ["Fecha Inicio", "Fecha Fin"]],
        on=["DT", "Canal", "Código Material"],
    )
    detalle = detalle[detalle["Fecha"].between(detalle["Fecha Inicio"], detalle["Fecha Fin"])]
    detalle = _marcar_cok(detalle, mat["df_materiales"])

    avance = detalle.groupby(GRANO_AVANCE, as_index=False)["Codificado"].sum()

    materiales = mat["df_materiales"][["Código Material", "Nombre Material", "Material"]].copy()
    materiales["Código Material"] = _codigo(materiales["Código Material"])
    periodos = (
        mat["df_materiales"].groupby("Periodo", as_index=False)["Fecha Inicio"].min()
        .sort_values("Fecha Inicio")[["Periodo"]]
    )
    periodos["Orden"] = range(1, len(periodos) + 1)

    modelo = {
        "Fact_Avance": avance,
        "Fact_Entregado": entregado.drop(columns="Region"),
        "Dim_Material": materiales.drop_duplicates("Código Material"),
        "Dim_Region": mat["df_region"][["DT", "Region"]].dropna(subset=["DT"]).drop_duplicates("DT"),
        "Dim_Periodo": periodos,
        "Dim_Canal": pd.DataFrame({"Canal": ["HORIZONTAL", "AMBULATORIO"]}),
        "Detalle_Cliente": detalle[GRANO_AVANCE + ["llave_cliente", "nom_vendedor", "Codificado"]],
        "Control": _control(largo, detalle, mat),
    }
    for nombre, df in modelo.items():
        if "Código Material" in df.columns:
            modelo[nombre] = df.assign(**{"Código Material": pd.to_numeric(df["Código Material"])})
    return modelo


def construir_compatible(dnm, mat, modelo):
    """Mismas 16 columnas del Excel actual, con cliente y vendedor, sin los ceros de más.

    Donde no hay codificado deja una sola fila en cero por DT/canal/material/periodo/mes/
    cluster, para que las medidas actuales den lo mismo.
    """
    llave = ["DT", "Canal", "Código Material"]
    entregado = modelo["Fact_Entregado"].merge(modelo["Dim_Region"], on="DT", how="left")

    meses = entregado[["Fecha Inicio", "Fecha Fin"]].drop_duplicates()
    meses["Fecha"] = [
        list(pd.date_range(i.replace(day=1), f.replace(day=1), freq="MS"))
        for i, f in zip(meses["Fecha Inicio"], meses["Fecha Fin"])
    ]
    esperado = entregado.merge(meses.explode("Fecha"), on=["Fecha Inicio", "Fecha Fin"])
    esperado["Fecha"] = pd.to_datetime(esperado["Fecha"])

    partes = []
    for hoja, canal in [("df_so_hor", "HORIZONTAL"), ("df_so_amb", "AMBULATORIO")]:
        ancho = _preparar_dnm(dnm[hoja], canal)
        combos = ancho[llave + ["cluster"]].drop_duplicates()
        combos["Código Material"] = pd.to_numeric(combos["Código Material"])
        fechas = pd.DataFrame({"Fecha": pd.to_datetime(_columnas_mes(ancho), format="%Y-%m")})
        partes.append(combos.merge(fechas, how="cross"))

    df = esperado.merge(pd.concat(partes), on=llave + ["Fecha"], how="left")
    df["Código Material"] = df["Código Material"].astype(str)
    df = _marcar_cok(df, mat["df_materiales"])
    df["Código Material"] = pd.to_numeric(df["Código Material"])
    df = df.merge(modelo["Detalle_Cliente"], on=GRANO_AVANCE, how="left")
    df["Codificado"] = df["Codificado"].fillna(0)
    for c in ["llave_cliente", "nom_vendedor"]:
        df[c] = df[c].fillna(SIN_CODIFICAR)

    df = df.merge(modelo["Dim_Material"][["Código Material", "Nombre Material"]], on="Código Material", how="left")
    df["Nombre Region"] = df["Region"]
    df["Nombre Cliente HML"] = df["DT"]
    df["Codigo"] = df["Código Material"]
    return df[COLUMNAS_COMPATIBLE]


def modelo_a_excel(hojas):
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="xlsxwriter", datetime_format="yyyy-mm-dd") as writer:
        for nombre, df in hojas.items():
            df.to_excel(writer, index=False, sheet_name=nombre)
    buffer.seek(0)
    return buffer
