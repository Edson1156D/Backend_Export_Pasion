"""Reglas compartidas para predecir demanda.

Aquí se definen las columnas que usa el modelo y cómo preparar cada semana.
El entrenamiento y la API usan estas mismas reglas para no calcular cosas distintas.
"""
from __future__ import annotations

import json
import math
import os
from datetime import date
from pathlib import Path
from typing import Any, Iterable

import joblib
import pandas as pd


def directorio_modelo_demanda() -> Path:
    configurado = os.getenv("MODELO_HOME")
    if configurado:
        return Path(configurado).expanduser().resolve()
    return Path(__file__).resolve().parents[2] / "modelo_demanda"


RUTA_MODELO_DEMANDA = directorio_modelo_demanda()
RUTA_MODELO = RUTA_MODELO_DEMANDA / "models" / "modelo_demanda.joblib"
RUTA_METADATOS = RUTA_MODELO_DEMANDA / "models" / "modelo_demanda_seleccion.json"
RUTA_VERSION = RUTA_MODELO_DEMANDA / "models" / "modelo_demanda_version.json"
RUTA_METRICAS = RUTA_MODELO_DEMANDA / "artifacts" / "modelo_demanda_metricas.json"
RUTA_CALIBRACION = RUTA_MODELO_DEMANDA / "artifacts" / "modelo_demanda_calibracion.json"

COLUMNAS_NUMERICAS = [
    "lag_1",
    "lag_2",
    "media_movil_4",
    "semana_anio_sin",
    "semana_anio_cos",
]
COLUMNAS_CATEGORICAS = ["unit_type"]
COLUMNAS_MODELO = COLUMNAS_NUMERICAS + COLUMNAS_CATEGORICAS


def _fecha(valor: str | date) -> date:
    if isinstance(valor, date):
        return valor
    return date.fromisoformat(str(valor)[:10])


def _componentes_por_numero_semana(semana: int) -> tuple[float, float]:
    angulo = 2 * math.pi * semana / 52
    return round(math.sin(angulo), 6), round(math.cos(angulo), 6)


def _componentes_estacionales(fecha: date) -> tuple[float, float]:
    return _componentes_por_numero_semana(int(fecha.isocalendar().week))


def agregar_caracteristicas(dataset: pd.DataFrame) -> pd.DataFrame:
    """Agrega semanas anteriores y estacionalidad, sin mirar la semana objetivo."""
    df = dataset.copy()
    df["semana"] = pd.to_datetime(df["semana"])
    df["unidades"] = pd.to_numeric(df["unidades"], errors="coerce").astype(float)
    df = df.sort_values(["product_id", "semana"]).reset_index(drop=True)

    grupo = df.groupby("product_id", sort=False)["unidades"]
    df["lag_1"] = grupo.shift(1)
    df["lag_2"] = grupo.shift(2)
    df["media_movil_4"] = grupo.transform(
        lambda s: s.shift(1).rolling(4, min_periods=1).mean()
    )

    components = df["semana"].dt.isocalendar()["week"].astype(int).map(
        lambda semana: _componentes_por_numero_semana(int(semana))
    )
    df["semana_anio_sin"] = components.map(lambda par: par[0])
    df["semana_anio_cos"] = components.map(lambda par: par[1])
    return df.dropna(subset=["lag_1", "lag_2"]).reset_index(drop=True)


def caracteristicas_desde_historial(
    *,
    unit_type: str,
    semana_objetivo: str | date,
    historial: Iterable[dict[str, Any]],
) -> pd.DataFrame:
    """Convierte el historial semanal en una fila lista para el modelo."""
    objetivo = _fecha(semana_objetivo)
    filas = [
        {
            "product_id": 0,
            "unit_type": unit_type,
            "semana": _fecha(item["semana"]),
            "unidades": float(item["unidades"]),
            "origen": item.get("origen", "simulado"),
        }
        for item in historial
    ]
    if len(filas) < 2:
        raise ValueError("Se necesitan al menos dos semanas de historial para predecir")

    filas.append(
        {
            "product_id": 0,
            "unit_type": unit_type,
            "semana": objetivo,
            "unidades": float("nan"),
            "origen": "simulado",
        }
    )
    df = agregar_caracteristicas(pd.DataFrame(filas))
    objetivo_df = df[df["semana"] == pd.Timestamp(objetivo)]
    if objetivo_df.empty:
        raise ValueError("El historial no tiene semanas válidas para predecir")

    ultima = objetivo_df.iloc[-1].copy()
    sin_componente, cos_componente = _componentes_estacionales(objetivo)
    ultima["semana_anio_sin"] = sin_componente
    ultima["semana_anio_cos"] = cos_componente
    return ultima[COLUMNAS_MODELO].to_frame().T.reset_index(drop=True)


def version_modelo() -> str:
    if RUTA_VERSION.exists():
        datos = json.loads(RUTA_VERSION.read_text(encoding="utf-8"))
        return str(datos.get("version") or "desconocida")
    return "desconocida"


def probabilidad_modelo() -> float:
    if RUTA_METRICAS.exists():
        datos = json.loads(RUTA_METRICAS.read_text(encoding="utf-8"))
        return round(float(datos.get("probabilidad", 0.0)), 4)
    return 0.0


def intervalo_confianza(valor: float) -> dict[str, object] | None:
    if not RUTA_CALIBRACION.exists():
        return None
    datos = json.loads(RUTA_CALIBRACION.read_text(encoding="utf-8"))
    margen = float(datos.get("margen", 0.0))
    estimado = float(valor)
    return {
        "intervaloInferior": round(max(0.0, estimado - margen), 3),
        "intervaloSuperior": round(estimado + margen, 3),
        "nivelConfianza": round(float(datos.get("nivel", 0.0)), 4),
        "coberturaConfianza": round(float(datos.get("cobertura", 0.0)), 4),
        "metodoConfianza": str(datos.get("metodo", "")),
    }


def cargar_modelo():
    """Carga el archivo del modelo guardado por el entrenamiento."""
    if not RUTA_MODELO.exists():
        raise FileNotFoundError(f"No existe el modelo de demanda en {RUTA_MODELO}")
    return joblib.load(RUTA_MODELO)


def predecir(
    modelo: Any,
    *,
    unit_type: str,
    semana_objetivo: str | date,
    historial: Iterable[dict[str, Any]],
) -> float:
    """Devuelve las unidades estimadas para la semana pedida."""
    entrada = caracteristicas_desde_historial(
        unit_type=unit_type,
        semana_objetivo=semana_objetivo,
        historial=historial,
    )
    valor = float(modelo.predict(entrada)[0])
    valor = max(0.0, valor)
    if unit_type == "UNIDAD":
        valor = float(math.ceil(valor - 1e-9))
    return round(valor, 3)
