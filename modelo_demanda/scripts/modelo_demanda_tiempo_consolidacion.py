from __future__ import annotations

import csv
import json
import math
import os
import statistics
import time
from datetime import datetime, timezone
from pathlib import Path

MODELO_HOME = Path(os.environ.get("MODELO_HOME", Path(__file__).resolve().parents[1])).resolve()
ENTRADA = MODELO_HOME / "data" / "modelo_demanda_dataset.csv"
SALIDA = MODELO_HOME / "artifacts" / "modelo_demanda_tiempo_consolidacion.json"
REPETICIONES = 10


def consolidar(ruta: Path) -> dict[tuple[str, str], dict[str, float]]:
    agrupado: dict[tuple[str, str], dict[str, float]] = {}
    with ruta.open("r", encoding="utf-8", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            clave = (fila["product_id"], fila["semana"])
            grupo = agrupado.setdefault(clave, {"unidades": 0.0, "lineas": 0.0})
            grupo["unidades"] += float(fila["unidades"])
            grupo["lineas"] += float(fila["lineas"])
    return agrupado


def medir(ruta: Path) -> tuple[list[float], dict[tuple[str, str], dict[str, float]]]:
    tiempos: list[float] = []
    resultado: dict[tuple[str, str], dict[str, float]] = {}
    for _ in range(REPETICIONES):
        inicio = time.perf_counter()
        resultado = consolidar(ruta)
        tiempos.append(time.perf_counter() - inicio)
    return tiempos, resultado


def main() -> None:
    tiempos, agrupado = medir(ENTRADA)
    ordenados = sorted(tiempos)
    indice_p95 = max(0, math.ceil(0.95 * len(ordenados)) - 1)
    with ENTRADA.open("r", encoding="utf-8", newline="") as archivo:
        filas = list(csv.DictReader(archivo))

    salida = {
        "indicador": "tiempo_consolidacion_tecnica",
        "definicion": "segundos para agrupar el dataset simulado de demanda por producto y semana",
        "archivo_entrada": "modelo_demanda/data/modelo_demanda_dataset.csv",
        "fecha_medicion": datetime.now(timezone.utc).isoformat(),
        "filas_totales": len(filas),
        "filas_simuladas": sum(1 for fila in filas if fila["origen"] == "simulado"),
        "grupos_producto_semana": len(agrupado),
        "repeticiones": REPETICIONES,
        "mediana_segundos": round(statistics.median(tiempos), 6),
        "p95_segundos": round(ordenados[indice_p95], 6),
        "origen_datos": "dataset_simulado",
        "es_tiempo_operativo_real": False,
        "es_ahorro_atribuible": False,
        "advertencia": (
            "Mide el procesamiento del prototipo sobre datos simulados; no sustituye la medicion "
            "de horas reales de consolidacion de la MiPYME ni cuantifica ahorro."
        ),
    }
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(salida, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
