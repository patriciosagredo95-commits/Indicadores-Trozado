import streamlit as st

from scanner_app.dashboard.ui import marca
from scanner_app.sync_ui import ejecutar_sync

st.set_page_config(page_title="Indicadores de Trozado | Glover", page_icon=":material/precision_manufacturing:", layout="wide")
marca()
ejecutar_sync(automatico=True)

paginas = {"Indicadores": [
    st.Page("app_pages/dashboard.py", title="Dashboard", icon=":material/dashboard:", default=True),
    st.Page("app_pages/rendimiento_mensual.py", title="Rendimiento Mensual", icon=":material/insights:"),
    st.Page("app_pages/indice_rendimiento.py", title="Índice de Rendimiento", icon=":material/timeline:"),
], "Datos": [
    st.Page("app_pages/tabla_maestra.py", title="Tabla Maestra", icon=":material/table_view:"),
    st.Page("app_pages/cargas.py", title="Cargas", icon=":material/sync:"),
]}

navegacion = st.navigation(paginas)
navegacion.run()
