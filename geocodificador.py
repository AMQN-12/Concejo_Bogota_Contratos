"""
Geocodifica la columna Direccion de compilado_csv.csv (Nominatim / OpenStreetMap).
- Guarda CSV con lat/lon (y X, Y = lon, lat en WGS84).
- Si hay geopandas, exporta GeoPackage con todos los atributos.
  (Shapefile .shp recorta nombres y textos; GPKG se recomienda para Detalle largo.)
"""
from __future__ import annotations

import sys
import time
import traceback
from pathlib import Path

import pandas as pd
from geopy.exc import GeocoderServiceError, GeocoderTimedOut
from geopy.geocoders import Nominatim

# --- Ajusta rutas y comportamiento aquí ---
RUTA_CSV = r"C:\datos_contratos\compilado_csv.csv"
# True = escribe de nuevo en RUTA_CSV; False = genera RUTA_CSV con sufijo _geocodificado
SOBREESCRIBIR_MISMO_ARCHIVO = False
COLUMNA_DIRECCION = "Direccion"
# Nominatim: máx. ~1 petición/seg. (Términos de uso)
PAUSA_ENTRE_CONSULTAS_SEC = 1.0
timeout_geocode = 15

# Reintentos ante timeout / rate limit
MAX_REINTENTOS = 3
BACKOFF_INICIAL_SEC = 2.0
# Rango permitido (Bogotá): latitud 3.0 a 5.0, longitud -75.0 a -73.5
LAT_MIN = 3.0
LAT_MAX = 5.0
LON_MIN = -75.0
LON_MAX = -73.5


def _ruta_salida_csv(entrada: str, sobrescribir: bool) -> Path:
    p = Path(entrada)
    if sobrescribir:
        return p
    return p.parent / f"{p.stem}_geocodificado{p.suffix}"


def _cargar_csv(ruta: Path) -> pd.DataFrame:
    for enc in ("utf-8", "utf-8-sig", "latin-1", "cp1252"):
        try:
            return pd.read_csv(ruta, sep=";", encoding=enc, dtype=str, low_memory=False)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(ruta, sep=";", encoding_errors="replace", dtype=str, low_memory=False)


def _geocodificar_fila(
    geolocator: Nominatim,
    direccion: str,
) -> tuple[float | None, float | None, str | None]:
    d = (direccion or "").strip()
    if not d or d.lower().startswith("vacío") or d.startswith("Error:"):
        return None, None, "dirección vacía o no válida"

    for intento in range(MAX_REINTENTOS):
        try:
            # Contexto explícito para Bogotá / CO ayuda a Nominatim
            busqueda = d if "bogot" in d.lower() or "colombia" in d.lower() else f"{d}, Colombia"
            loc = geolocator.geocode(
                busqueda,
                timeout=timeout_geocode,
                addressdetails=True,
            )
            if loc:
                lat = float(loc.latitude)
                lon = float(loc.longitude)
                if LAT_MIN <= lat <= LAT_MAX and LON_MIN <= lon <= LON_MAX:
                    return lat, lon, None
                return None, None, "resultado fuera del rango lat/lon"
            return None, None, "sin resultados en Nominatim"
        except (GeocoderTimedOut, GeocoderServiceError) as e:
            if intento == MAX_REINTENTOS - 1:
                return None, None, f"error: {e}"
            time.sleep(BACKOFF_INICIAL_SEC * (2**intento))
        except Exception as e:
            return None, None, f"error: {e}"

    return None, None, "error: reintentos agotados"


def main() -> int:
    ruta = Path(RUTA_CSV)
    if not ruta.is_file():
        print(f"No existe el archivo: {ruta}", file=sys.stderr)
        return 1

    salida = _ruta_salida_csv(str(ruta), SOBREESCRIBIR_MISMO_ARCHIVO)
    df = _cargar_csv(ruta)

    if COLUMNA_DIRECCION not in df.columns:
        print(
            f"Falta la columna «{COLUMNA_DIRECCION}». Columnas: {list(df.columns)}",
            file=sys.stderr,
        )
        return 1

    geolocator = Nominatim(
        user_agent="geocodificador_bogota_contratos/1.0 (uso educativo)",
    )

    if "lat" not in df.columns:
        df["lat"] = pd.NA
    if "lon" not in df.columns:
        df["lon"] = pd.NA
    if "geocode_error" not in df.columns:
        df["geocode_error"] = pd.NA

    n = len(df)
    for i in range(n):
        # Reanudar: si ya hay lat/lon, no repetir
        if pd.notna(df.at[i, "lat"]) and pd.notna(df.at[i, "lon"]):
            continue

        dir_val = df.at[i, COLUMNA_DIRECCION] if COLUMNA_DIRECCION in df.columns else ""
        lat, lon, err = _geocodificar_fila(geolocator, str(dir_val) if pd.notna(dir_val) else "")

        if lat is not None and lon is not None:
            df.at[i, "lat"] = lat
            df.at[i, "lon"] = lon
            df.at[i, "geocode_error"] = pd.NA
        else:
            df.at[i, "lat"] = pd.NA
            df.at[i, "lon"] = pd.NA
            if err:
                df.at[i, "geocode_error"] = err

        if (i + 1) % 25 == 0 or (i + 1) == n:
            print(f"Progreso: {i + 1}/{n}")
        # Nominatim: no más de 1 petición/seg. en uso intensivo
        time.sleep(PAUSA_ENTRE_CONSULTAS_SEC)

    # X/Y en WGS84: X=longitud, Y=latitud (útil en SIG)
    df["X"] = pd.to_numeric(df["lon"], errors="coerce")
    df["Y"] = pd.to_numeric(df["lat"], errors="coerce")

    df.to_csv(salida, sep=";", index=False, encoding="utf-8-sig")
    print(f"CSV guardado: {salida}")

    # GeoPackage: conserva atributos largos (p. ej. Detalle) mejor que .shp
    try:
        import geopandas as gpd
        from shapely.geometry import Point
    except ImportError:
        print(
            "geopandas/shapely no instalados; solo se generó el CSV. "
            "Instala con: pip install geopandas",
        )
        return 0

    geom = [
        Point(float(row["lon"]), float(row["lat"]))
        if pd.notna(row["lon"]) and pd.notna(row["lat"])
        else None
        for _, row in df.iterrows()
    ]
    gdf = gpd.GeoDataFrame(df, geometry=geom, crs="EPSG:4326")
    gpkg = salida.with_suffix(".gpkg")
    # Sólo filas con geometría válida (GPKG acepta null geometry en muchos visores, pero sólido: subset)
    gdf_valid = gdf[gdf.geometry.notna()].copy()
    if gdf_valid.empty:
        print("Ninguna fila con coordenadas; no se generó GPKG.")
        return 0
    gdf_valid.to_file(gpkg, driver="GPKG", layer="contratos_direcciones")
    print(f"GeoPackage: {gpkg} ({len(gdf_valid)} puntos)")

    # Shapefile opcional: trunca textos; descomentar si lo necesitas en legacy .shp
    # shp = salida.with_suffix(".shp")
    # gdf_valid.to_file(shp, driver="ESRI Shapefile", encoding="utf-8")

    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrumpido por el usuario.", file=sys.stderr)
        raise SystemExit(130) from None
    except Exception:
        traceback.print_exc()
        raise SystemExit(1) from None
