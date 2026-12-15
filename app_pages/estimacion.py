"""Planificación según programas parecidos observados en los RUN."""

from html import escape
from math import isclose, isfinite

import pandas as pd
import streamlit as st

from scanner_app.dashboard.charts import TURNOS
from scanner_app.dashboard.estimacion import (
    base_produccion, calcular_estimacion, calcular_pedido,
    informacion_productos, limites_habituales, nombres_claros, opciones_productos,
)
from scanner_app.dashboard.rendimiento import orden_escuadria
from scanner_app.dashboard.ui import encabezado, numero, redondear, seccion, tabla, tarjetas
from scanner_app.db import sesion_lectura
from scanner_app.repository import facts_repo


@st.cache_data(ttl="2m", show_spinner="Cargando los RUN…")
def cargar_datos(escuadria=None):
    with sesion_lectura() as s:
        return facts_repo.load_production(s, escuadria=escuadria, incluir_rechazo=False)


def decimal(valor):
    # Elimina ruido binario del promedio (p. ej. 2,4499999999999997) al presentar.
    if pd.notna(valor):
        valor = float(f"{valor:.15g}")
    return "<0,1" if pd.notna(valor) and valor > 0 and redondear(valor, 1) == 0 else numero(valor, 1)


def runs_texto(cantidad, total):
    return f"{numero(cantidad)} de {numero(total)}"


def rango(minimo, maximo, *, unidades=False):
    formato = numero if unidades else decimal
    if pd.isna(minimo) or pd.isna(maximo):
        return "—"
    return f"{formato(minimo)}–{formato(maximo)}"


def turno_texto(turno):
    return TURNOS.get(turno, "—" if pd.isna(turno) else str(turno))


def fecha_texto(fecha):
    return fecha.strftime("%d-%m-%Y") if pd.notna(fecha) else "—"


def agregar_producto():
    producto = st.session_state["estim-agregar"]
    if producto is not None and producto not in st.session_state["estim-pedido"]:
        st.session_state["estim-pedido"].append(producto)
    st.session_state["estim-agregar"] = None


def quitar_producto(escuadria, producto):
    st.session_state["estim-pedido"].remove(producto)
    borrar_claves_producto(escuadria, producto)


def borrar_claves_producto(escuadria, producto):
    for clave in [f"estim-medida-{escuadria}-{producto}",
                  f"estim-cantidad-{escuadria}-{producto}-unid",
                  f"estim-cantidad-{escuadria}-{producto}-m3"]:
        st.session_state.pop(clave, None)


def cambiar_medida(escuadria, producto, anterior, por_pieza):
    clave = f"estim-medida-{escuadria}-{producto}"
    nueva = st.session_state[clave] or "Unid."
    st.session_state[clave] = nueva
    if nueva == anterior:
        return
    prefijo = f"estim-cantidad-{escuadria}-{producto}"
    disponible = isfinite(por_pieza) and por_pieza > 0
    if nueva == "m³":
        unidades = st.session_state.get(f"{prefijo}-unid", 1000)
        st.session_state[f"{prefijo}-m3"] = float(redondear(unidades * por_pieza, 1)) if disponible else 1.0
    else:
        m3 = st.session_state.get(f"{prefijo}-m3", 1.0)
        st.session_state[f"{prefijo}-unid"] = int(redondear(m3 / por_pieza)) if disponible else 1000


def tabla_productos(estimacion, pedidos=None, limitante=None, medidas=None, con_ingreso=False, nombres=None):
    medidas = medidas or {}
    nombres = nombres or {}
    encabezados = ["Producto", "Largo (mm)"]
    if pedidos is not None:
        encabezados.append("Pedido")
    encabezados += ["Saldrían (unid.)", "Rango (unid.)", "Saldrían (m³)", "Rendimiento (%)"]
    con_estado = con_ingreso and pedidos is not None
    if con_estado:
        encabezados.append("Estado")
    filas = []
    vacio = '<span class="estimacion-vacio">—</span>'

    def fila(nombre, datos, *, subtotal=False, producto=False, resumen=False):
        es_producto = not subtotal and not resumen
        nombre_html = escape(str(nombres.get(nombre, nombre) if es_producto else nombre))
        if es_producto:
            nombre_html = f'<span title="{escape(str(nombre), quote=True)}">{nombre_html}</span>'
        if nombre == limitante and getattr(datos, "en_programa", False):
            nombre_html += ' <span class="estimacion-limitante">define el volumen</span>'
        if producto:
            nombre_html = f'<span style="padding-left:24px">{nombre_html}</span>'
        valores = [nombre_html, escape(numero(getattr(datos, "largo_mm", None))),
                   "—" if resumen else escape(numero(datos.unidades)),
                   "—" if resumen else escape(rango(*limites_habituales(datos._asdict(), "unidades", estimacion.runs), unidades=True)),
                   escape(decimal(datos.m3)), escape(decimal(datos.porcentaje))]
        if pedidos is not None:
            pedido = pedidos.get(nombre, 0) if not subtotal and not resumen and getattr(datos, "en_programa", False) else 0
            en_m3 = medidas.get(nombre) == "m³"
            texto = f"{decimal(pedido)} m³" if en_m3 else f"{numero(pedido)} unid."
            valores.insert(2, escape(texto) if pedido else "—")
            if con_estado:
                estado = "—"
                disponible = datos.m3 if en_m3 else datos.unidades
                if pedido > 0 and pd.notna(disponible):
                    cumple = disponible >= pedido or isclose(disponible, pedido)
                    falta = pedido - disponible
                    texto = "▲ Cumple" if cumple else (f"▼ Faltan {decimal(falta)} m³" if en_m3
                                                       else f"▼ Faltan {numero(falta)} unid.")
                    estado = f'<span class="badge {"good" if cumple else "crit"}">{escape(texto)}</span>'
                valores.append(estado)
        valores = [vacio if valor == "—" else f"<strong>{valor}</strong>" if subtotal else valor for valor in valores]
        if nombre == "Total producto" and resumen:
            clase_fila = "estimacion-total"
        elif subtotal:
            clase_fila = "estimacion-grupo"
        elif resumen:
            clase_fila = "estimacion-perdida"
        else:
            clase_fila = "estimacion-buscado" if datos.en_programa else "estimacion-adicional"
        return f'<tr class="{clase_fila}">' + ''.join(f'<td>{valor}</td>' for valor in valores) + '</tr>'

    # Primero los buscados, con subtotales de familia; luego los subproductos.
    programados = estimacion.productos.loc[estimacion.productos.en_programa.astype(bool)]
    for familia in estimacion.familias.itertuples(index=False):
        miembros = programados.loc[programados.familia == familia.familia].sort_values("m3", ascending=False, kind="stable")
        agrupar = len(miembros) >= 2
        if agrupar:
            filas.append(fila(familia.familia, familia, subtotal=True))
        for producto in miembros.itertuples(index=False):
            filas.append(fila(producto.producto, producto, producto=agrupar))
    if estimacion.sale_ademas:
        adicionales = estimacion.sale_ademas
        filas.append(fila("Sale además", pd.Series(adicionales),
                          subtotal=True, resumen=True))
        for producto in estimacion.productos.loc[~estimacion.productos.en_programa.astype(bool)].itertuples(index=False):
            filas.append(fila(producto.producto, producto, producto=True))
    for total in estimacion.resumen.itertuples(index=False):
        filas.append(fila(total.producto, total,
                          subtotal=total.producto == "Total producto", resumen=True))
    clase = " tabla-estimacion-pedido" if pedidos is not None else ""
    if con_estado:
        clase += " tabla-estimacion-estado"
    st.html(f'<div class="table-wrap table-wrap-completa tabla-estimacion{clase}" tabindex="0" role="region" aria-label="Estimación por producto">'
            '<table><thead><tr>' + ''.join(f'<th>{escape(v).replace("(", "<small>(").replace(")", ")</small>")}</th>' for v in encabezados)
            + '</tr></thead><tbody>' + ''.join(filas) + '</tbody></table></div>')


def tabla_runs(runs, nombres):
    filas = []
    for run in runs.itertuples(index=False):
        filas.append({"RUN": numero(run.run_numero), "Fecha": fecha_texto(run.fecha),
                      "Turno": turno_texto(run.turno),
                      "Productos buscados": runs_texto(run.comunes, run.buscados),
                      "Programa parecido": f"{decimal(run.parecido * 100)} %",
                      "Productos": " · ".join(sorted(nombres.get(p, p) for p in run.productos)),
                      "Rendimiento (%)": decimal(run.rendimiento)})
    tabla(pd.DataFrame(filas), completa=True, clase="tabla-estimacion tabla-estimacion-runs")


encabezado("Estimación de producción", "Qué saldría de cada producto, según los RUN anteriores que tuvieron esos productos.")

historico = base_produccion(cargar_datos())
if historico.empty or not historico["escuadria"].notna().any():
    st.info("No hay RUN de producción disponibles para estimar.")
    st.stop()

conteos = historico.groupby("escuadria")["run_id"].nunique()
escuadrias = sorted(conteos.index, key=orden_escuadria)
predeterminada = max(escuadrias, key=lambda e: conteos.loc[e])
with seccion("Ingreso"):
    with st.container(key="estim-ingreso-panel"):
        col_escuadria, col_volumen = st.columns(2, vertical_alignment="top")
        with col_escuadria:
            escuadria = st.selectbox("Escuadría", escuadrias, index=escuadrias.index(predeterminada), key="estim-escuadria")
        with col_volumen:
            volumen_ingreso = st.number_input(
                "Volumen de ingreso (m³)", value=None, min_value=0.1, step=1.0, format="%.1f",
                key="estim-volumen", placeholder="Opcional",
                help="Déjelo vacío para calcular el volumen que necesita el pedido.")
            st.caption("Vacío: se calcula el volumen que necesita el pedido.")
datos = base_produccion(cargar_datos(escuadria))
if datos.empty:
    st.info("No hay RUN de producción disponibles para esta escuadría.")
    st.stop()
informacion = informacion_productos(datos)
frecuencias = informacion["runs"]
nombres = nombres_claros(informacion, escuadria)
opciones = opciones_productos(informacion, escuadria, nombres)
if st.session_state.get("estim-contexto") != escuadria:
    anterior = st.session_state.get("estim-contexto")
    for producto in st.session_state.get("estim-pedido", []):
        borrar_claves_producto(anterior, producto)
    st.session_state["estim-pedido"] = []
    st.session_state["estim-agregar"] = None
    st.session_state["estim-contexto"] = escuadria
programa = st.session_state["estim-pedido"]
# La muestra no depende del volumen; también respalda la conversión de los controles.
estimacion = calcular_estimacion(datos, programa) if programa else None
por_pieza = estimacion.productos.set_index("producto")["m3_por_pieza"].to_dict() if programa else {}
pedidos, medidas = {}, {}
with seccion("Pedido"):
    with st.container(key="estim-pedido-panel"):
        anchos = [5.5, 2.2, 1.6, .5]
        if programa:
            with st.container(key="estim-pedido-cabecera"):
                columnas = st.columns(anchos, vertical_alignment="center")
                columnas[0].html('<span class="estim-pedido-columna">Producto</span>')
                columnas[1].html('<span class="estim-pedido-columna estim-pedido-cantidad">Cantidad</span>')
        else:
            st.caption("Agregue los productos del pedido y las cantidades que necesita.")
        for indice, nombre in enumerate(programa):
            claro = nombres[nombre]
            clave_medida = f"estim-medida-{escuadria}-{nombre}"
            medida = st.session_state.get(clave_medida) or "Unid."
            prefijo = f"estim-cantidad-{escuadria}-{nombre}"
            # Mantiene la cantidad oculta al alternar entre controles int y float.
            for sufijo in ["unid", "m3"]:
                clave = f"{prefijo}-{sufijo}"
                if clave in st.session_state:
                    st.session_state[clave] = st.session_state[clave]
            with st.container(key=f"estim-pedido-fila-{indice}"):
                columnas = st.columns(anchos, vertical_alignment="center")
                with columnas[0]:
                    st.html(f'<div class="estim-pedido-producto"><strong>{escape(claro)}</strong>'
                            f'<span class="estim-pedido-codigo">{escape(nombre)}</span></div>')
                with columnas[1]:
                    if medida == "m³":
                        pedidos[nombre] = st.number_input(
                            f"Cantidad de {claro} (m³)", min_value=0.0, value=1.0, step=0.5,
                            format="%.1f", label_visibility="collapsed", key=f"{prefijo}-m3")
                    else:
                        pedidos[nombre] = st.number_input(
                            f"Cantidad de {claro} (unidades)", min_value=0, value=1000, step=500,
                            label_visibility="collapsed", key=f"{prefijo}-unid",
                            help="Con cantidad 0 el producto igual se programa, pero no define el volumen." if indice == 0 else None)
                with columnas[2]:
                    medidas[nombre] = st.segmented_control(
                        f"Medida de {claro}", ["Unid.", "m³"], default="Unid.", selection_mode="single",
                        label_visibility="collapsed", key=clave_medida, on_change=cambiar_medida,
                        args=(escuadria, nombre, medida, por_pieza.get(nombre, float("nan")))) or "Unid."
                with columnas[-1]:
                    st.button(":material/close:", type="tertiary", help="Quitar del pedido",
                              key=f"estim-quitar-{escuadria}-{nombre}",
                              on_click=quitar_producto, args=(escuadria, nombre))
        disponibles = [p for p in opciones if p not in programa]
        if disponibles:
            st.selectbox("Agregar producto", disponibles, index=None, key="estim-agregar",
                         placeholder="Buscar producto para agregar…", on_change=agregar_producto,
                         format_func=lambda p: f"{nombres[p]} · {numero(frecuencias.loc[p])} RUN")
        if programa:
            resumen = [f"{numero(len(programa))} {'producto' if len(programa) == 1 else 'productos'}"]
            unidades = sum(c for p, c in pedidos.items() if medidas[p] == "Unid.")
            m3 = sum(c for p, c in pedidos.items() if medidas[p] == "m³")
            if unidades > 0:
                resumen.append(f"{numero(unidades)} {'unidad' if unidades == 1 else 'unidades'}")
            if m3 > 0:
                resumen.append(f"{decimal(m3)} m³")
            st.caption(" · ".join(resumen))
if not programa:
    st.stop()

con_cantidades = any(c > 0 for c in pedidos.values())
if volumen_ingreso is None and not con_cantidades:
    st.info("Ingrese el volumen de ingreso o la cantidad de al menos un producto.")
    st.stop()

if not estimacion.runs:
    st.warning("Ningún RUN de esta escuadría tuvo al menos la mitad de los productos elegidos.")
    with seccion("RUN más cercanos"):
        tabla_runs(estimacion.runs_cercanos, nombres)
    st.stop()

if estimacion.parcial:
    st.warning(f"Ningún RUN tuvo todos los productos elegidos: se usaron {estimacion.runs} RUN que tuvieron al menos la mitad.")

necesario = calcular_pedido(estimacion, pedidos, medidas, nombres=nombres) if con_cantidades else None
if necesario:
    for advertencia in necesario.advertencia.splitlines():
        st.warning(advertencia)
    if necesario.volumen is None and volumen_ingreso is None:
        st.stop()
volumen = volumen_ingreso if volumen_ingreso is not None else necesario.volumen
estimacion = calcular_estimacion(datos, programa, volumen)

items = []
if volumen_ingreso is not None:
    items.append(dict(etiqueta="Volumen de ingreso", valor=decimal(volumen_ingreso), unidad="m³"))
if necesario:
    nota, estado = "Sin datos para calcular el volumen del pedido.", "neutral"
    if necesario.volumen is not None:
        nota = f"lo define {nombres[necesario.producto_limitante]}"
        if necesario.maximo is not None:
            nota += f"; rango habitual {rango(necesario.minimo, necesario.maximo)} m³"
        else:
            nota += "; puede ser mayor"
        if volumen_ingreso is not None:
            diferencia = volumen_ingreso - necesario.volumen
            alcanza = diferencia >= 0 or isclose(volumen_ingreso, necesario.volumen)
            alcance = (f"Alcanza: sobran {decimal(max(0, diferencia))} m³ de ingreso" if alcanza
                       else f"Faltan {decimal(-diferencia)} m³ de ingreso")
            nota, estado = f"{alcance} · {nota}", "good" if alcanza else "crit"
    items.append(dict(etiqueta="Ingreso necesario para el pedido",
                      valor=decimal(necesario.volumen), unidad="m³", nota=nota, estado=estado))
producto, perdida = list(estimacion.resumen.itertuples(index=False))
limites_producto = limites_habituales(producto._asdict(), "m3", estimacion.runs)
limites_rendimiento = [limite / volumen * 100 for limite in limites_producto]
items.extend([
    dict(etiqueta="Rendimiento", valor=decimal(producto.porcentaje), unidad="%",
         nota=f"rango habitual {rango(*limites_rendimiento)} %"),
    dict(etiqueta="Producto estimado", valor=decimal(producto.m3), unidad="m³",
         nota=f"rango habitual {rango(*limites_producto)} m³"),
    dict(etiqueta="Pérdida estimada", valor=decimal(perdida.m3), unidad="m³",
         nota=f"{decimal(perdida.porcentaje)} % · rango habitual {rango(*limites_habituales(perdida._asdict(), 'm3', estimacion.runs))} m³"),
])
tarjetas(items)
with seccion(f"Lo que sale con {decimal(volumen)} m³ de ingreso"):
    tabla_productos(estimacion, pedidos if con_cantidades else None,
                    necesario.producto_limitante if necesario else None, medidas,
                    con_ingreso=volumen_ingreso is not None, nombres=nombres)
