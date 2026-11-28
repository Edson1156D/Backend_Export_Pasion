from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import DATABASE_URL

MODELO_HOME = Path(os.environ.get("MODELO_HOME", Path(__file__).resolve().parents[1])).resolve()
SALIDA = MODELO_HOME / "artifacts" / "modelo_demanda_indicador_quiebres.json"
CONSULTA = """
SELECT
    count(*) FILTER (WHERE is_active = true) AS activos,
    count(*) FILTER (WHERE is_active = true AND current_stock <= min_stock_alert) AS riesgo
FROM products
"""


async def medir() -> dict[str, object]:
    motor = create_async_engine(DATABASE_URL)
    try:
        async with motor.connect() as conexion:
            fila = (await conexion.execute(text(CONSULTA))).mappings().one()
    finally:
        await motor.dispose()

    activos = int(fila["activos"])
    riesgo = int(fila["riesgo"])
    if activos == 0:
        raise ValueError("No hay productos activos para medir el indicador de quiebres")

    return {
        "indicador": "riesgo_quiebre_stock",
        "definicion": "productos activos con current_stock <= min_stock_alert",
        "fecha_corte": datetime.now(timezone.utc).date().isoformat(),
        "productos_activos": activos,
        "productos_en_riesgo": riesgo,
        "porcentaje_riesgo": round(riesgo / activos * 100, 4),
        "origen_datos": "supabase_products",
        "consulta": " ".join(CONSULTA.split()),
        "linea_base_real": False,
        "es_quiebre_real": False,
        "es_beneficio_atribuible": False,
        "advertencia": (
            "Mide riesgo de quiebre sobre datos de prueba; no cuantifica quiebres ocurridos "
            "ni evitados por el modelo predictivo."
        ),
    }


def main() -> None:
    resultado = asyncio.run(medir())
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    SALIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
