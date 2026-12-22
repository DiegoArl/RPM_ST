import pandas as pd
import re
from openpyxl.utils import get_column_letter

def leer_archivo(archivo):
    nombre = archivo.name.lower()

    if nombre.endswith(".csv"):
        return pd.read_csv(archivo, low_memory=False, dtype=str)
    elif nombre.endswith((".xlsx", ".xls")):
        return pd.read_excel(archivo, dtype=str)
    
    else:
        raise ValueError("Formato no soportado")
    

def combinar_normalizar(a, b):

    meses = {
        "ene":"01","feb":"02","mar":"03","abr":"04","may":"05","jun":"06",
        "jul":"07","ago":"08","set":"09","sep":"09","oct":"10",
        "nov":"11","dic":"12"
    }

    if pd.isna(a) and pd.isna(b):
        return None
    if pd.isna(a):
        return str(b)
    if pd.isna(b):
        return str(a)

    a_str = str(a).strip()
    b_str = str(b).strip()

    if b_str in meses and re.fullmatch(r"\d{4}", a_str):
        return f"{a_str}-{meses[b_str]}"

    return f"{a_str}-{b_str}"

def procesar_hoja_doble_header(df_raw):

    h1 = df_raw.iloc[0]
    h2 = df_raw.iloc[1]

    headers_final = [
        combinar_normalizar(a, b)
        for a, b in zip(h1, h2)
    ]

    df = df_raw.iloc[2:].reset_index(drop=True)
    df.columns = headers_final

    if "Total general" in df.columns:
        df = df.drop(columns=["Total general"])

    primera_col = df.columns[0]

    df = df[
        df[primera_col].astype(str).str.lower() != "total general"
    ]

    return df

def leer_excel_hojas(archivo, hojas, doble_header=None):

    if doble_header is None:
        doble_header = []

    archivo.seek(0)
    xls = pd.read_excel(archivo, sheet_name=None, header=None)

    resultados = {}

    for hoja, nombre_variable in hojas.items():

        df_raw = xls[hoja]

        if hoja in doble_header:
            df = procesar_hoja_doble_header(df_raw)
        else:
            df = df_raw.iloc[1:].reset_index(drop=True)
            df.columns = df_raw.iloc[0]

            if "Total general" in df.columns:
                df = df.drop(columns=["Total general"])

            primera_col = df.columns[0]

            df = df[
                df[primera_col].astype(str).str.lower() != "total general"
            ]

        resultados[nombre_variable] = df

    return resultados

def leer_archivo_encuesta(archivo):

    hojas = {
        'Ventas': 'df_Ventas',
        'Cuotas': 'df_Cuotas',
        'Encuesta': 'df_Encuesta',
        'Relación': 'df_Relacion',
        'CambioRUC': 'df_CambioRUC'
    }

    return leer_excel_hojas(
        archivo,
        hojas,
        doble_header=['Ventas']
    )

def leer_archivo_rpm(archivo):

    hojas = {
        'Ventas': 'df_Ventas',
        'Cobertura': 'df_Cobertura'
    }

    return leer_excel_hojas(
        archivo,
        hojas,
        doble_header=['Ventas', 'Cobertura']
    )

def limpiar_espacios(df):
    """Quita espacios al inicio y al final, y deja uno solo entre palabras."""

    def limpiar(valor):
        return " ".join(valor.split()) if isinstance(valor, str) else valor

    df = df.rename(columns=limpiar)
    for columna in df.columns:
        if not pd.api.types.is_numeric_dtype(df[columna]):
            df[columna] = df[columna].map(limpiar)
    return df

def _celda(df, columna, indice, filas_encabezado):
    """Referencia de Excel (p. ej. D15) de una celda leída con leer_excel_hojas."""
    return f"{get_column_letter(df.columns.get_loc(columna) + 1)}{indice + filas_encabezado + 1}"

def _convertir(df, hoja, columnas, tipo, filas_encabezado, errores):
    """Convierte columnas a número o fecha. Las celdas que no se pueden convertir
    se anotan en errores con su ubicación; las vacías quedan vacías."""
    for columna in columnas:
        if columna not in df.columns:
            errores.append(f"Hoja '{hoja}': falta la columna '{columna}'")
            continue
        valores = df[columna].replace(r'^\s*$', None, regex=True)
        if tipo in ('número', 'código'):
            convertidos = pd.to_numeric(valores, errors='coerce')
        else:
            convertidos = pd.to_datetime(valores, errors='coerce', format='ISO8601')
            texto = valores.map(lambda v: isinstance(v, str))
            convertidos[texto] = pd.to_datetime(valores[texto], errors='coerce', format='%d/%m/%Y')
        malos = valores.notna() & convertidos.isna()
        if tipo == 'código':
            malos |= convertidos.notna() & (convertidos % 1 != 0)
            convertidos = convertidos.where(~malos).astype('Int64')
        esperado = {'número': 'un número', 'código': 'un código numérico', 'fecha': 'una fecha'}[tipo]
        for indice, valor in valores[malos].items():
            celda = _celda(df, columna, indice, filas_encabezado)
            errores.append(f"Hoja '{hoja}', celda {celda} ({columna}): '{valor}' no es {esperado}")
        df[columna] = convertidos

def _revisar(errores, archivo):
    if errores:
        lista = "\n".join(f"- {e}" for e in errores[:15])
        resto = f"\n- … y {len(errores) - 15} más" if len(errores) > 15 else ""
        raise ValueError(f"Corrija estas celdas de {archivo} y vuelva a subirlo:\n{lista}{resto}")

def leer_archivo_materiales_datanest(archivo):
    
    hojas = {
        'BD-HORZ': 'df_so_hor',
        'BD-AMB': 'df_so_amb'
    }

    resultados = leer_excel_hojas(
        archivo,
        hojas,
        doble_header=['BD-HORZ', 'BD-AMB']
    )
    resultados = {nombre: limpiar_espacios(df) for nombre, df in resultados.items()}

    errores = []
    for hoja, nombre in hojas.items():
        df = resultados[nombre]
        meses = [c for c in df.columns if re.fullmatch(r'\d{4}-\d{2}', str(c))]
        _convertir(df, hoja, meses, 'número', 2, errores)
        _convertir(df, hoja, ['Código Material'], 'código', 2, errores)
    _revisar(errores, 'la Base Datanest')
    return resultados

def leer_archivo_materiales(archivo):
    
    hojas = {
        'Materiales - HOR': 'df_cuota_hor',
        'Materiales - AMB': 'df_cuota_amb',
        'Material - Periodo': 'df_materiales',
        'Region': 'df_region'
    }

    resultados = leer_excel_hojas(
        archivo,
        hojas
    )
    resultados = {nombre: limpiar_espacios(df) for nombre, df in resultados.items()}

    # "TOP, A" -> "TOP,A": el cluster se separa por comas para calcular el COK
    df_mat = resultados['df_materiales']
    df_mat['cluster'] = df_mat['cluster'].str.replace(r'\s*,\s*', ',', regex=True)

    errores = []
    for hoja, nombre in [('Materiales - HOR', 'df_cuota_hor'), ('Materiales - AMB', 'df_cuota_amb')]:
        _convertir(resultados[nombre], hoja, ['Codigo'], 'código', 1, errores)
        _convertir(resultados[nombre], hoja, ['Entregado'], 'número', 1, errores)
    _convertir(df_mat, 'Material - Periodo', ['Código Material'], 'código', 1, errores)
    _convertir(df_mat, 'Material - Periodo', ['Fecha Inicio', 'Fecha Fin'], 'fecha', 1, errores)
    _revisar(errores, 'Materiales')
    return resultados