# app.py — Dashboard de precios agrarios (MIDAGRI/SISAP) · streamlit run app.py
import json, datetime, unicodedata
import pandas as pd
import streamlit as st
import plotly.express as px

st.set_page_config(page_title="Precios Agrarios · Perú", page_icon="🥔", layout="wide")
HOY = pd.Timestamp(datetime.date.today())

def sin_tildes(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")

@st.cache_data(ttl=300)
def cargar(ruta="snapshot.json"):
    doc = json.load(open(ruta, encoding="utf-8"))
    filas = [{"region": s["region"], "mercado": s["mercado"], "variedad": s["variedad"],
              "familia": sin_tildes(s["variedad"].split()[0].lower()),
              "fecha": p["fecha"], "precio_kg": p["precio_kg"]}
             for s in doc["series"] for p in s["puntos"]]
    df = pd.DataFrame(filas)
    df["fecha"] = pd.to_datetime(df["fecha"])
    return df, doc.get("generatedAt", "")

df, gen = cargar()
if df.empty:
    st.warning("snapshot.json vacío: corre primero ingesta.py"); st.stop()

st.sidebar.title("Filtros")
familia = st.sidebar.selectbox("Producto (familia)", sorted(df.familia.unique()))
dff = df[df.familia == familia]
variedades = st.sidebar.multiselect("Variedades", sorted(dff.variedad.unique()),
                                    default=sorted(dff.variedad.unique())[:4])
regiones = st.sidebar.multiselect("Regiones", sorted(dff.region.unique()),
                                  default=sorted(dff.region.unique()))
rango = st.sidebar.date_input("Rango de fechas", [dff.fecha.min().date(), dff.fecha.max().date()])
if len(rango) == 2:
    dff = dff[(dff.fecha >= pd.Timestamp(rango[0])) & (dff.fecha <= pd.Timestamp(rango[1]))]
if variedades: dff = dff[dff.variedad.isin(variedades)]
if regiones:   dff = dff[dff.region.isin(regiones)]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Regiones con datos", df.region.nunique())
c2.metric("Variedades", df.variedad.nunique())
c3.metric("Último dato", df.fecha.max().strftime("%d/%m/%Y"))
c4.metric("Actualizado", gen[:10])
st.caption("Fuente: MIDAGRI/SISAP (AgroChatea) · cifras referenciales, no oficiales.")

tab1, tab2, tab3 = st.tabs(["📈 Evolución", "🗺️ Comparador por región", "🩺 Frescura"])

with tab1:
    if dff.empty:
        st.info("Sin datos para los filtros elegidos.")
    elif dff.fecha.nunique() == 1:
        st.caption("Aún hay una sola fecha acumulada: se muestra como comparación. "
                   "Las líneas de evolución aparecerán al acumular más días.")
        fig = px.bar(dff, x="variedad", y="precio_kg", color="region", barmode="group",
                     labels={"precio_kg": "S/ por kg", "variedad": ""},
                     title=f"{familia.capitalize()} — precio del {dff.fecha.max():%d/%m/%Y}")
        st.plotly_chart(fig, use_container_width=True)
    else:
        fig = px.line(dff, x="fecha", y="precio_kg", color="variedad",
                      facet_col="region", facet_col_wrap=3, markers=True,
                      labels={"precio_kg": "S/ por kg", "fecha": ""},
                      title=f"{familia.capitalize()} — evolución por región")
        fig.update_layout(height=280 * (1 + dff.region.nunique() // 3), legend_title="")
        st.plotly_chart(fig, use_container_width=True)
    st.download_button("⬇️ Descargar CSV", dff.to_csv(index=False).encode("utf-8"),
                       f"{familia}.csv", "text/csv")

with tab2:
    var = st.selectbox("Variedad a comparar", sorted(dff.variedad.unique()) or ["—"])
    ult = (df[(df.familia == familia) & (df.variedad == var)]
           .sort_values("fecha").groupby("region", as_index=False).last())
    ult["días"] = (HOY - ult.fecha).dt.days
    ult = ult.sort_values("precio_kg")
    if ult.empty:
        st.info("Sin datos para esa variedad.")
    else:
        fig = px.bar(ult, x="precio_kg", y="region", orientation="h", color="precio_kg",
                     color_continuous_scale="RdYlGn_r",
                     labels={"precio_kg": "S/ por kg (último)", "region": ""},
                     title=f"{var} — último precio por región")
        fig.update_layout(height=25 * len(ult) + 150, coloraxis_showscale=False)
        st.plotly_chart(fig, use_container_width=True)
        st.dataframe(ult[["region", "mercado", "fecha", "precio_kg", "días"]], use_container_width=True)

with tab3:
    fres = df.groupby("region", as_index=False).agg(último=("fecha", "max"),
                                                    variedades=("variedad", "nunique"))
    fres["días"] = (HOY - fres.último).dt.days
    fres["estado"] = pd.cut(fres.días, [-1, 3, 7, 9999],
                            labels=["🟢 al día", "🟡 retrasado", "🔴 sin reporte"])
    st.dataframe(fres.sort_values("días"), use_container_width=True)
    st.caption("Los mercados reportan con 1–2 días de retraso y no publican fines de semana. "
               "APURIMAC y CUSCO no tienen datos en el origen (SISAP).")