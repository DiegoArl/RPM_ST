import streamlit as st
from Scripts.salidas import df_a_excel
from Scripts.carga import leer_archivo_materiales, leer_archivo_materiales_datanest
from Scripts.material import procesar_flujo_materiales_datanest
from Scripts.material_modelo import construir_compatible, construir_modelo, modelo_a_excel

MIME_EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SALIDAS = ["materiales_modelo", "materiales_modelo_excel", "materiales_compatible_excel", "materiales_excel"]

st.header("Materiales")


def limpiar_salidas():
    for clave in SALIDAS:
        st.session_state.pop(clave, None)


def cargar(etiqueta, clave_widget, clave_datos, lector, mensaje):
    """Lee el archivo solo cuando cambia, no en cada interacción con la página."""
    archivo = st.file_uploader(etiqueta, type=["xlsx"], key=clave_widget)
    clave_id = f"{clave_datos}_id"

    if archivo is None:
        if st.session_state.pop(clave_id, None) is not None:
            st.session_state.pop(clave_datos, None)
            limpiar_salidas()
        return

    if st.session_state.get(clave_id) != archivo.file_id:
        st.session_state.pop(clave_datos, None)
        limpiar_salidas()
        try:
            st.session_state[clave_datos] = lector(archivo)
            st.session_state[clave_id] = archivo.file_id
        except Exception as e:
            st.error(f"No se pudo leer el archivo: {e}")
            return

    st.success(mensaje)


cargar("Subir Base Datanest", "codificacion_file", "codificacion_raw",
       leer_archivo_materiales_datanest, "Base Datanest cargada correctamente")
cargar("Subir Materiales", "materiales_file", "materiales_raw",
       leer_archivo_materiales, "Materiales cargados correctamente")

listo = all(k in st.session_state for k in ["codificacion_raw", "materiales_raw"])

if not listo:
    st.warning("Faltan archivos por cargar")

if st.button("Procesar archivos", disabled=not listo):
    limpiar_salidas()
    dnm = st.session_state["codificacion_raw"]
    mat = st.session_state["materiales_raw"]
    try:
        with st.spinner("Procesando…"):
            modelo = construir_modelo(dnm, mat)
            compatible = construir_compatible(dnm, mat, modelo)
            st.session_state["materiales_modelo_excel"] = modelo_a_excel(modelo)
            st.session_state["materiales_compatible_excel"] = modelo_a_excel({"Resultado": compatible})
            st.session_state["materiales_modelo"] = modelo
    except Exception as e:
        limpiar_salidas()
        st.error(f"Error procesando los archivos. Verifique el formato o cambie de archivo. Detalle: {e}")
        st.stop()

if "materiales_modelo" not in st.session_state or not listo:
    st.stop()

modelo = st.session_state["materiales_modelo"]
avance, entregado, control = modelo["Fact_Avance"], modelo["Fact_Entregado"], modelo["Control"]

st.subheader("Materiales Procesados")
c1, c2, c3 = st.columns(3)
c1.metric("Codificado", f"{avance['Codificado'].sum():,.0f}")
c2.metric("Entregado", f"{entregado['Entregado'].sum():,.0f}")
c3.metric("Filas para el dashboard", f"{len(avance) + len(entregado):,}")

with st.expander(f"Control: codificado que no entra al reporte ({len(control)} casos)"):
    st.dataframe(control, hide_index=True)

st.download_button(
    "Descargar modelo (nuevo)",
    data=st.session_state["materiales_modelo_excel"],
    file_name="Materiales_Modelo.xlsx",
    mime=MIME_EXCEL,
)
st.download_button(
    "Descargar para el Power BI actual",
    data=st.session_state["materiales_compatible_excel"],
    file_name="Materiales_Procesado.xlsx",
    mime=MIME_EXCEL,
    help="Mismas columnas que antes, con cliente y vendedor, sin las filas en cero que sobraban.",
)

with st.expander("Formato anterior (completo)"):
    st.caption("Una fila por cliente y mes, incluidos los ceros. Puede tardar más de un minuto.")
    if st.button("Generar formato anterior"):
        with st.spinner("Generando…"):
            st.session_state["materiales_excel"] = df_a_excel(
                procesar_flujo_materiales_datanest(
                    st.session_state["codificacion_raw"], st.session_state["materiales_raw"]
                )
            )
    if "materiales_excel" in st.session_state:
        st.download_button(
            "Descargar formato anterior",
            data=st.session_state["materiales_excel"],
            file_name="Materiales_Procesado_completo.xlsx",
            mime=MIME_EXCEL,
        )
