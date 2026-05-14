"""
Extrae direcciones de páginas (contenido vía JS/AJAX) y guarda en el mismo Excel.

Estructura del Excel (como lo tienes):
  - Fila 1: encabezados → pandas los usa como nombres de columna (read_excel por defecto).
  - Fila 2 en adelante: datos; la primera fila de datos es df.iloc[0] (= fila 2 en Excel).
  - Enlaces en columna J → índice 9 en iloc (A=0, …, J=9).
  - Columna "Direccion": se crea al final del DataFrame si no existe y ahí se escribe.

Lotes grandes (~500 filas): guardado intermedio en disco, progreso en consola y pausa
opcional entre URLs para aliviar carga en el servidor.
"""
from __future__ import annotations

import time
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
from webdriver_manager.chrome import ChromeDriverManager
import pandas as pd

# Prueba: cambia la ruta al Excel definitivo (p. ej. ~500 filas de datos).
ARCHIVO = r"C:\datos_contratos\compilado.xlsx"
# Columna J en Excel = índice 9 (0-based)
URL_COL_INDEX = 9
PLACE_ELEMENT_ID = (
    "fdsObjectOfTheContract_tblDetail_trRowPlaceOfWorks_tdCell2_spnspnPlaceOfWorks"
)
WAIT_SECONDS = 600
# Tras escribir esta cantidad de celdas "Direccion", guarda el .xlsx (por si corta luz / error).
GUARDAR_CADA_N_ESCRITURAS = 25
# Pausa en segundos entre una URL y la siguiente (0 = sin pausa; 0.5–2 suele bastar en lotes).
PAUSA_ENTRE_URLS_SEC = 0.75


def _guardar_excel(df: pd.DataFrame) -> None:
    df.to_excel(ARCHIVO, index=False, engine="openpyxl")


def main() -> None:
    df = pd.read_excel(ARCHIVO, engine="openpyxl")

    # Nueva columna al final del libro
    if "Direccion" not in df.columns:
        df["Direccion"] = ""

    options = webdriver.ChromeOptions()
    options.add_argument("--disable-gpu")
    # options.add_argument("--headless=new")  # opcional: sin ventana visible

    driver = webdriver.Chrome(
        service=Service(ChromeDriverManager().install()),
        options=options,
    )
    wait = WebDriverWait(driver, WAIT_SECONDS)
    escrituras_desde_guardado = 0
    total_filas = len(df)

    try:
        # i=0 → primera fila de datos → fila 2 en Excel (fila 1 son encabezados)
        for i in range(total_filas):
            fila_excel = i + 2
            progreso = f"{i + 1}/{total_filas}"
            url = df.iloc[i, URL_COL_INDEX]

            if pd.isna(url) or str(url).strip() == "":
                continue

            url = str(url).strip()

            try:
                driver.get(url)

                try:
                    elemento = wait.until(
                        EC.visibility_of_element_located((By.ID, PLACE_ELEMENT_ID))
                    )
                    direccion = (elemento.text or "").strip()
                    if not direccion:
                        direccion = "Vacío (elemento sin texto)"
                except (TimeoutException, NoSuchElementException):
                    direccion = "No encontrado"

                df.at[i, "Direccion"] = direccion
                escrituras_desde_guardado += 1
                preview = direccion[:60] + "…" if len(direccion) > 60 else direccion
                print(f"[{progreso}] Excel fila {fila_excel} OK — {preview}")

            except Exception as e:
                print(f"[{progreso}] Error Excel fila {fila_excel}: {e}")
                df.at[i, "Direccion"] = f"Error: {e}"
                escrituras_desde_guardado += 1

            if escrituras_desde_guardado >= GUARDAR_CADA_N_ESCRITURAS:
                _guardar_excel(df)
                print(
                    f"  → Guardado intermedio ({GUARDAR_CADA_N_ESCRITURAS} filas procesadas)"
                )
                escrituras_desde_guardado = 0

            if PAUSA_ENTRE_URLS_SEC > 0:
                time.sleep(PAUSA_ENTRE_URLS_SEC)

    finally:
        driver.quit()
        _guardar_excel(df)
        print("Proceso terminado (última versión guardada en el Excel)")


if __name__ == "__main__":
    main()
