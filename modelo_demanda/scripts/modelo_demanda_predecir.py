"""Predice unidades con el modelo ya entrenado.

Lee la entrada (por defecto desde data/) y deja el resultado en artifacts/.
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import joblib

MODELO_HOME = Path(os.environ.get("MODELO_HOME", Path(__file__).resolve().parents[1])).resolve()

from app.ml.contrato_modelo import (
    COLUMNAS_MODELO,
    predecir as predecir_contrato,
)

CONTRATO_ORIGEN = "backend:app.ml.contrato_modelo"

DATA_DIR = MODELO_HOME / "data"
ARTIFACTOS = MODELO_HOME / "artifacts"
MODELOS = MODELO_HOME / "models"
RUTA_MODELO = MODELOS / "modelo_demanda.joblib"
RUTA_VERSION = MODELOS / "modelo_demanda_version.json"
RUTA_METRICAS = ARTIFACTOS / "modelo_demanda_metricas.json"
ENTRADA_PREDETERMINADA = DATA_DIR / "modelo_demanda_entrada_ejemplo.json"
SALIDA = ARTIFACTOS / "modelo_demanda_prediccion_script.json"


def cargar_modelo(ruta: Path) -> object:
    """Carga el archivo del modelo indicado por MODELO_HOME."""
    if not ruta.exists():
        raise FileNotFoundError(f"No existe el modelo de demanda en {ruta}")
    return joblib.load(ruta)


def leer_json(ruta: Path) -> dict[str, object]:
    """Lee un JSON si existe; si no, devuelve un diccionario vacío."""
    if not ruta.exists():
        return {}
    return json.loads(ruta.read_text(encoding="utf-8"))


def main() -> None:
    """Genera la predicción de ejemplo y guarda la salida."""
    parser = argparse.ArgumentParser(description="Predicción de ejemplo del modelo de demanda")
    parser.add_argument("--entrada", default=str(ENTRADA_PREDETERMINADA))
    args = parser.parse_args()

    datos = json.loads(Path(args.entrada).read_text(encoding="utf-8"))
    modelo = cargar_modelo(RUTA_MODELO)
    unidades = predecir_contrato(
        modelo,
        unit_type=datos["unitType"],
        semana_objetivo=datos["semanaObjetivo"],
        historial=datos["historialSemanas"],
    )

    version = leer_json(RUTA_VERSION)
    metricas = leer_json(RUTA_METRICAS)
    salida = {
        "productId": datos["productId"],
        "unitType": datos["unitType"],
        "semanaObjetivo": datos["semanaObjetivo"],
        "unidadesPredichas": unidades,
        "probabilidad": metricas.get("probabilidad"),
        "version": version.get("version"),
        "fechaHora": datetime.now(timezone.utc).isoformat(),
        "modelo": RUTA_MODELO.name,
        "sha256": version.get("sha256"),
        "contrato": CONTRATO_ORIGEN,
        "features": COLUMNAS_MODELO,
    }
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(salida, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
