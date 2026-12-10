import streamlit as st

from scanner_app.dashboard.ui import marca, pestanas
from scanner_app.sync_ui import ejecutar_sync

st.set_page_config(page_title="Indicadores de Trozado | Glover", page_icon=":material/precision_manufacturing:", layout="wide")
marca()
ejecutar_sync(automatico=True)

paginas = {"Indicadores": [
    st.Page("app_pages/dashboard.py", title="Inicio", default=True),
    st.Page("app_pages/rendimiento_mensual.py", title="Rendimiento Mensual"),
    st.Page("app_pages/indice_rendimiento.py", title="Índice de Rendimiento"),
], "Datos": [
    st.Page("app_pages/tabla_maestra.py", title="Tabla Maestra"),
    st.Page("app_pages/cargas.py", title="Integridad de datos y carga"),
]}

navegacion = st.navigation(paginas, position="hidden")
pestanas(paginas, navegacion)
navegacion.run()
