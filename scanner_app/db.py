"""Acceso a la conexión de base de datos dentro de la app Streamlit.

Solo se usa desde app_pages/*. El resto de scanner_app/ (parsing, ingest,
repository) recibe una conexión/engine SQLAlchemy como parámetro y no depende
de Streamlit, para poder reutilizarse desde scripts/seed_inicial.py.
"""

from contextlib import contextmanager

import streamlit as st
from streamlit.connections import SQLConnection


def get_conn() -> SQLConnection:
    """Conexión cacheada por Streamlit (st.connection ya cachea internamente,
    no envolver en @st.cache_resource)."""
    return st.connection("postgresql", type="sql")


@contextmanager
def sesion_lectura():
    """Presenta fallas de conexión sin exponer detalles de la base al operador."""
    try:
        with get_conn().session as session:
            yield session
    except Exception:
        st.error("No se pudo consultar la información. Revise la conexión e intente actualizar la página.")
        st.stop()
