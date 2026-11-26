"""Guarda cada predicción para dejar rastro de lo que respondió el modelo."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from app.ml.contrato_modelo import directorio_modelo_demanda


def ruta_registro() -> Path:
    """Devuelve el archivo donde se anotan las predicciones."""
    return directorio_modelo_demanda() / "artifacts" / "modelo_demanda_predicciones.jsonl"


def registrar_prediccion(
    *,
    entrada: dict[str, Any],
    salida: dict[str, Any],
    probabilidad: float,
    version: str,
    fecha_hora: datetime,
) -> Path:
    """Agrega una línea con entrada, salida, versión y probabilidad."""
    destino = ruta_registro()
    destino.parent.mkdir(parents=True, exist_ok=True)
    registro = {
        "fechaHora": fecha_hora.isoformat(),
        "version": version,
        "probabilidad": probabilidad,
        "entrada": entrada,
        "salida": salida,
    }
    with destino.open("a", encoding="utf-8") as archivo:
        archivo.write(json.dumps(registro, ensure_ascii=False, default=str) + "\n")
    return destino
