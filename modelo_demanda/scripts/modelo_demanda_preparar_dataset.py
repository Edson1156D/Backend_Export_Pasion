"""Genera el dataset simulado del modelo de demanda.

No usa la base de datos: con la misma semilla siempre salen las mismas filas.
"""
from __future__ import annotations

import csv
import json
import math
import os
import random
from datetime import date, timedelta
from pathlib import Path

MODELO_HOME = Path(os.environ.get("MODELO_HOME", Path(__file__).resolve().parents[1])).resolve()
DATA_DIR = MODELO_HOME / "data"
ARCHIVO_DATASET = DATA_DIR / "modelo_demanda_dataset.csv"
ARCHIVO_RESUMEN = DATA_DIR / "modelo_demanda_resumen.json"

SEMILLA = 42
SEMANAS = 52
ULTIMA_SEMANA = date(2026, 11, 23)
DECLARACION = "0/30 registros reales; dataset 100% simulado; sin evidencia de validación MiPYME"
COLUMNAS = [
    "product_id",
    "producto",
    "sku",
    "unit_type",
    "semana",
    "unidades",
    "lineas",
    "origen",
]

PRODUCTOS = [
    {
        "product_id": 1,
        "producto": "Pulsera Amatista 8mm",
        "sku": "PUL-AMAT-8MM",
        "unit_type": "UNIDAD",
        "tamano_pedido": 1.0,
        "fraccion_semanas_sin_venta": 0.0,
        "probabilidad_pico": 0.06,
    },
    {
        "product_id": 2,
        "producto": "Pirita Metálica en Bruto (Kg)",
        "sku": "PIR-BRUTO-KG",
        "unit_type": "KILOGRAMO",
        "tamano_pedido": 2.5,
        "fraccion_semanas_sin_venta": 0.0,
        "probabilidad_pico": 0.06,
    },
    {
        "product_id": 3,
        "producto": "Lote Pirita Exportación",
        "sku": "EXP-PIRITA-LOTE-KG",
        "unit_type": "KILOGRAMO",
        "tamano_pedido": 1.0,
        "fraccion_semanas_sin_venta": 0.0,
        "probabilidad_pico": 0.06,
    },
    {
        "product_id": 4,
        "producto": "Pulsera Minnie Mouse",
        "sku": "PULL-M1N",
        "unit_type": "UNIDAD",
        "tamano_pedido": 3.5,
        "fraccion_semanas_sin_venta": 0.0,
        "probabilidad_pico": 0.06,
    },
    {
        "product_id": 7,
        "producto": "Pulsera Rapunzel",
        "sku": "RAPZL12",
        "unit_type": "UNIDAD",
        "tamano_pedido": 6.0,
        "fraccion_semanas_sin_venta": 0.0,
        "probabilidad_pico": 0.06,
    },
    {
        "product_id": 10,
        "producto": "Pulsera Sol",
        "sku": "PLLS-S",
        "unit_type": "UNIDAD",
        "tamano_pedido": 4.0,
        "fraccion_semanas_sin_venta": 0.3,
        "probabilidad_pico": 0.06,
    },
]


def semanas_del_historial() -> list[date]:
    """Devuelve las 52 semanas del historial, de más antigua a más reciente."""
    return [ULTIMA_SEMANA - timedelta(weeks=i) for i in range(SEMANAS - 1, -1, -1)]


def parametros_fijos() -> dict[str, dict[str, float]]:
    """Parámetros inventados por producto; no vienen de ventas reales."""
    return {
        str(producto["product_id"]): {
            "tamano_pedido": producto["tamano_pedido"],
            "fraccion_semanas_sin_venta": producto["fraccion_semanas_sin_venta"],
            "probabilidad_pico": producto["probabilidad_pico"],
        }
        for producto in PRODUCTOS
    }


def redondear(cantidad: float, unit_type: str) -> float:
    """UNIDAD cuenta enteros; KILOGRAMO guarda dos decimales."""
    if unit_type == "UNIDAD":
        return float(max(0, math.ceil(cantidad - 1e-9)))
    return round(max(0.0, cantidad), 2)


def simular_semana(
    rng: random.Random,
    indice: int,
    parametros: dict[str, float],
    unit_type: str,
) -> tuple[float, int]:
    """Genera una semana con ventas probables y algún pico ocasional."""
    estacionalidad = 1.0 + 0.12 * math.sin(2 * math.pi * indice / 52)
    tendencia = 1.0 + 0.0015 * indice
    probabilidad_venta = min(
        0.95,
        max(0.15, (1 - parametros["fraccion_semanas_sin_venta"]) * estacionalidad),
    )
    if rng.random() > probabilidad_venta:
        return 0.0, 0

    media = parametros["tamano_pedido"] * estacionalidad * tendencia
    desviacion = max(0.25, media * 0.28)
    cantidad = max(0.0, rng.gauss(media, desviacion))
    if rng.random() < parametros["probabilidad_pico"]:
        cantidad *= rng.uniform(1.6, 2.2)
    unidades = redondear(cantidad, unit_type)
    lineas = (
        0
        if unidades <= 0
        else max(1, round(unidades / max(1.0, parametros["tamano_pedido"])))
    )
    return unidades, lineas


def construir_dataset() -> tuple[list[dict[str, object]], dict[str, object]]:
    semanas = semanas_del_historial()
    parametros = parametros_fijos()
    filas: list[dict[str, object]] = []

    for producto in PRODUCTOS:
        producto_id = int(producto["product_id"])
        rng = random.Random(SEMILLA + producto_id * 1000)
        for indice, semana in enumerate(semanas):
            unidades, lineas = simular_semana(
                rng, indice, parametros[str(producto_id)], str(producto["unit_type"])
            )
            filas.append(
                {
                    "product_id": producto_id,
                    "producto": producto["producto"],
                    "sku": producto["sku"],
                    "unit_type": producto["unit_type"],
                    "semana": semana.isoformat(),
                    "unidades": unidades,
                    "lineas": lineas,
                    "origen": "simulado",
                }
            )

    filas.sort(key=lambda fila: (str(fila["semana"]), int(str(fila["product_id"]))))
    resumen: dict[str, object] = {
        "semilla": SEMILLA,
        "semanas_solicitadas": SEMANAS,
        "primera_semana": semanas[0].isoformat(),
        "ultima_semana": semanas[-1].isoformat(),
        "filas_totales": len(filas),
        "filas_por_origen": {"real": 0, "simulado": len(filas)},
        "productos": len(PRODUCTOS),
        "parametros_por_producto": parametros,
        "declaracion": DECLARACION,
        "registros_reales": "0/30",
        "origen_dataset": "100% simulado",
        "validacion_mipyme": "sin evidencia de validación MiPYME",
    }
    return filas, resumen


def guardar(filas: list[dict[str, object]], resumen: dict[str, object]) -> None:
    """Escribe el CSV y el resumen en la carpeta data/."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with ARCHIVO_DATASET.open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=COLUMNAS)
        escritor.writeheader()
        escritor.writerows(filas)
    ARCHIVO_RESUMEN.write_text(
        json.dumps(resumen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main() -> None:
    filas, resumen = construir_dataset()
    guardar(filas, resumen)
    print(f"Dataset modelo de demanda: {resumen['filas_totales']} filas en {ARCHIVO_DATASET}")
    print(f"Origen: {resumen['filas_por_origen']}")
    print(resumen["declaracion"])


if __name__ == "__main__":
    main()
