import streamlit as st
import pandas as pd
import re

st.set_page_config(page_title="Clasificador PAGOFACIL", layout="wide")
st.title("📄 Clasificador de conceptos - PAGOFACIL")

# -----------------------------
# Parseo robusto del extracto
# -----------------------------
def parsear_extracto(texto):
    lineas = texto.strip().split("\n")
    datos = []
    fecha_pago = None
    td_validos = {"GC", "P0", "PX", "$B"}

    for linea in lineas:
        # Detectar fecha de pago
        if "Fecha pago" in linea:
            match_pago = re.search(r"Fecha pago\s+(\d{2}/\d{2}/\d{2})", linea)
            if match_pago:
                fecha_pago = match_pago.group(1)

        partes = linea.strip().split()
        if len(partes) < 3:
            continue

        td = partes[0].strip()
        if td not in td_validos:
            continue

        # Último token debe ser importe
        importe_raw = partes[-1]
        if not re.match(r"^[\d\.\,]+-?$", importe_raw):
            continue

        # Convertir importe
        importe_str = importe_raw.replace(".", "").replace(",", ".")
        signo = -1 if "-" in importe_str else 1
        importe_str = importe_str.replace("-", "")
        try:
            importe = signo * float(importe_str)
        except ValueError:
            continue

        # Concepto: palabra previa al número de documento (>= 6 dígitos)
        concepto = ""
        for i in range(1, len(partes) - 1):
            if partes[i].isdigit() and len(partes[i]) >= 6:
                concepto = partes[i - 1].upper()
                break
        if not concepto:
            concepto = partes[-2].upper()

        # Limpiar concepto
        concepto = re.sub(r"\b(CYBA|INTE|PINTE|PX|GC|P0|B|S)\b", "", concepto).strip()

        # Forzar BRUTO si Td == PX
        if td == "PX":
            concepto = "BRUTO"

        datos.append({
            "Fecha": fecha_pago,
            "Td": td,
            "Concepto": concepto,
            "Importe": importe
        })

    return pd.DataFrame(datos, columns=["Fecha", "Td", "Concepto", "Importe"])

# -----------------------------
# Extraer importe total declarado
# -----------------------------
def extraer_importe_total(texto):
    match = re.search(r"Total a depositar\s+([\d\.\,]+)", texto)
    if match:
        importe_str = match.group(1).replace(".", "").replace(",", ".")
        try:
            return float(importe_str)
        except ValueError:
            return None
    return None

# -----------------------------
# Clasificación con diccionario + reglas especiales
# -----------------------------
def clasificar_conceptos(df, diccionario):
    # Filtrado específico para TD $B:
    # Conservar solo aquellos que contengan SIRTAC, FEDERAL o PAMPA,
    # aunque también digan "RETENCION IB". El resto de $B se excluyen.
    mask_b = (df["Td"] == "$B")
    mask_permitidos_b = df["Concepto"].str.contains(r"(SIRTAC|FEDERAL|PAMPA)", case=False, na=False)
    df = df[~mask_b | (mask_b & mask_permitidos_b)]

    # Merge con diccionario de patrones exactos
    df = df.merge(diccionario, how="left", left_on="Concepto", right_on="Patron")

    # Reglas especiales
    df["Categoria"] = df["Categoria"]
    df.loc[(df["Concepto"] == "IVA") & (df["Td"] == "GC"), "Categoria"] = "GASTOS BANCARIOS"
    df.loc[(df["Concepto"] == "BANCARIOS") & (df["Td"] == "GC"), "Categoria"] = "GASTOS BANCARIOS"
    df.loc[(df["Td"] == "$B"), "Categoria"] = "IIBB"

    # Si existe la línea global "Retencion IB", descartar desglosadas (solo fuera de $B permitido)
    # Mantener SIRTAC/FEDERAL/PAMPA ya filtrados arriba.
    df = df[~((df["Concepto"].str.contains("RETENCION IB", case=False, na=False)) & (df["Td"] != "$B"))]

    # Completar categoría
    df["Categoria"] = df["Categoria"].fillna("SIN CLASIFICAR")

    # Limpiar columnas extra del merge
    if "Patron" in df.columns:
        df = df.drop(columns=["Patron"])

    return df

# -----------------------------
# Interfaz Streamlit
# -----------------------------
archivo = st.file_uploader("Subí el extracto de PAGOFACIL (.txt)", type=["txt"])

if archivo:
    texto = archivo.read().decode("utf-8")
    importe_total = extraer_importe_total(texto)
    df = parsear_extracto(texto)

    if df.empty:
        st.error("No se pudieron parsear transacciones. Revisá el formato del archivo.")
    else:
        diccionario = pd.read_csv("diccionario_pagofacil.csv")
        df = clasificar_conceptos(df, diccionario)

        st.subheader("Transacciones clasificadas")
        st.dataframe(df, use_container_width=True)

        # Resumen ordenado
        resumen = df.groupby("Categoria", as_index=False)["Importe"].sum()
        orden = ["INGRESOS", "COMISIONES", "IVA", "GASTOS BANCARIOS", "IIBB"]
        resumen["orden"] = resumen["Categoria"].apply(lambda x: orden.index(x) if x in orden else len(orden))
        resumen = resumen.sort_values("orden").drop(columns="orden")

        st.subheader("Resumen por categoría (ordenado)")
        st.dataframe(resumen, use_container_width=True)

        if importe_total:
            suma_desglosada = df["Importe"].sum()
            diferencia = round(importe_total - suma_desglosada, 2)

            st.markdown(f"**Fecha de pago:** {df['Fecha'].iloc[0]}")
            st.markdown(f"**Importe total declarado:** ${importe_total:,.2f}")
            st.markdown(f"**Suma de transacciones clasificadas:** ${suma_desglosada:,.2f}")
            st.markdown(f"**Diferencia:** ${diferencia:,.2f}")
        else:
            st.warning("No se pudo extraer el importe total del archivo.")

        # Descarga de resumen
        csv = resumen.to_csv(index=False).encode("utf-8")
        st.download_button(
            label="Descargar resumen como CSV",
            data=csv,
            file_name="resumen_pagofacil.csv",
            mime="text/csv"
        )