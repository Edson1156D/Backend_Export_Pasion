"""Guarda cada predicción para dejar rastro de lo que respondió el modelo."""
from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ml.contrato_modelo import directorio_modelo_demanda
from app.modelo.predicciones import RegistroPrediccion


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


async def registrar_prediccion_bd(
    db: AsyncSession,
    *,
    entrada: dict[str, Any],
    salida: dict[str, Any],
    probabilidad: float,
    version: str,
    fecha_hora: datetime,
    origen: str = "modelo",
) -> RegistroPrediccion:
    registro = RegistroPrediccion(
        created_at=fecha_hora,
        product_id=int(entrada["productId"]),
        unit_type=str(entrada["unitType"]),
        semana_objetivo=date.fromisoformat(str(entrada["semanaObjetivo"])),
        unidades_predichas=float(salida["unidadesPredichas"]),
        probabilidad=float(probabilidad),
        version=version,
        origen=origen,
        entrada=entrada,
        salida=salida,
    )
    db.add(registro)
    await db.commit()
    await db.refresh(registro)
    return registro
