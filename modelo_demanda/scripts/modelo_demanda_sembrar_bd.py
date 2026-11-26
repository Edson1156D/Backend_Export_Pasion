"""Siembra en `eip` las operaciones simuladas de modelo de demanda con folio `SIM-MODELO-DEMANDA-*`.

Se ejecuta desde la raíz del backend:

    python -m scripts.modelo_demanda_sembrar_bd
    python -m scripts.modelo_demanda_sembrar_bd --verificar
    python -m scripts.modelo_demanda_sembrar_bd --limpiar

Solo siembra filas vendibles: producto activo, precio de venta mayor que cero y
unidades mayores que cero. Las semanas sin demanda siguen en el dataset para el
modelo, pero no generan ventas ni movimientos.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import delete, func, select

from app.bd.session import AsyncSessionLocal, engine
from app.modelo.movimientos import MovimientoInventario
from app.modelo.productos import Producto
from app.modelo.usuarios import Usuario
from app.ml.suficiencia import PREFIJO_SIMULADO
from app.modelo.ventas import DetalleVenta, Venta
from app.servicios.ventas_reglas import codificar_reason

RAIZ = Path(__file__).resolve().parents[1]
DATASET = RAIZ / "data" / "modelo_demanda_dataset.csv"
PREFIJO = PREFIJO_SIMULADO
ZONA = ZoneInfo("America/Lima")


def es_vendible(producto, unidades: Decimal) -> bool:
    return (
        unidades > 0
        and producto.is_active is True
        and producto.sale_price is not None
        and producto.sale_price > 0
    )


def _folio(fila: pd.Series) -> str:
    semana = date.fromisoformat(str(fila["semana"])[:10])
    return f"{PREFIJO}{semana:%Y%m%d}-P{int(fila['product_id']):02d}"


def _creado(fila: pd.Series) -> datetime:
    dia = date.fromisoformat(str(fila["semana"])[:10])
    return datetime.combine(dia, time(hour=12), tzinfo=ZONA).astimezone(timezone.utc)


async def _responsable_id(db) -> int:
    sistema = await db.scalar(select(Usuario.id).where(Usuario.full_name == "Sistema"))
    return int(sistema) if sistema is not None else 1


async def verificar() -> dict[str, int]:
    async with AsyncSessionLocal() as db:
        return {
            "ventas": int(
                await db.scalar(
                    select(func.count()).select_from(Venta).where(Venta.folio.like(f"{PREFIJO}%"))
                )
            ),
            "movimientos": int(
                await db.scalar(
                    select(func.count())
                    .select_from(MovimientoInventario)
                    .where(MovimientoInventario.folio.like(f"{PREFIJO}%"))
                )
            ),
        }


async def limpiar() -> dict[str, int]:
    async with AsyncSessionLocal() as db:
        ids = select(Venta.id).where(Venta.folio.like(f"{PREFIJO}%"))
        movimientos = await db.execute(
            delete(MovimientoInventario).where(MovimientoInventario.folio.like(f"{PREFIJO}%"))
        )
        items = await db.execute(delete(DetalleVenta).where(DetalleVenta.sale_id.in_(ids)))
        ventas = await db.execute(delete(Venta).where(Venta.folio.like(f"{PREFIJO}%")))
        await db.commit()
    return {
        "movimientos_borrados": movimientos.rowcount or 0,
        "items_borrados": items.rowcount or 0,
        "ventas_borradas": ventas.rowcount or 0,
    }


async def sembrar() -> dict[str, int]:
    df = pd.read_csv(DATASET, dtype={"semana": str})
    simuladas = df[df["origen"] == "simulado"].copy()
    simuladas["folio"] = simuladas.apply(_folio, axis=1)

    async with AsyncSessionLocal() as db:
        responsable_id = await _responsable_id(db)
        productos = {
            p.id: p
            for p in (await db.scalars(select(Producto))).all()
        }
        existentes = set(
            (await db.scalars(select(Venta.folio).where(Venta.folio.like(f"{PREFIJO}%")))).all()
        )
        motivo = codificar_reason("feria", "efectivo", None)

        insertadas = 0
        omitidas = 0
        sin_producto = 0
        sin_unidades = 0
        no_vendibles = 0

        for fila in simuladas.to_dict("records"):
            folio = str(fila["folio"])
            if folio in existentes:
                omitidas += 1
                continue

            unidades = Decimal(str(round(float(fila["unidades"]), 2)))
            if unidades <= 0:
                sin_unidades += 1
                continue

            producto = productos.get(int(fila["product_id"]))
            if producto is None:
                sin_producto += 1
                continue
            if not es_vendible(producto, unidades):
                no_vendibles += 1
                continue

            precio = Decimal(str(producto.sale_price)).quantize(Decimal("0.01"))
            costo = Decimal(str(producto.cost_price or 0)).quantize(Decimal("0.01"))
            total = (unidades * precio).quantize(Decimal("0.01"))
            creado = _creado(fila)

            venta = Venta(
                folio=folio,
                sale_type="feria",
                payment_method="efectivo",
                subtotal=total,
                total=total,
                responsable_id=responsable_id,
                created_at=creado,
            )
            db.add(venta)
            await db.flush()

            db.add(
                DetalleVenta(
                    sale_id=venta.id,
                    product_id=producto.id,
                    name=producto.name[:150],
                    sku=producto.sku[:50],
                    unit_type=producto.unit_type,
                    unit_price=precio,
                    quantity=unidades,
                )
            )
            db.add(
                MovimientoInventario(
                    product_id=producto.id,
                    responsable_id=responsable_id,
                    movement_type="VENTA",
                    quantity=-unidades,
                    reason=motivo,
                    unit_sold_price=precio,
                    unit_cost_price=costo,
                    sale_group_id=venta.id,
                    folio=folio,
                    exchange_rate=Decimal("1"),
                    created_at=creado,
                )
            )
            existentes.add(folio)
            insertadas += 1

        await db.commit()

    return {
        "simuladas_en_csv": len(simuladas),
        "insertadas": insertadas,
        "omitidas": omitidas,
        "sin_producto": sin_producto,
        "sin_unidades": sin_unidades,
        "no_vendibles": no_vendibles,
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description="Seed modelo de demanda en la BD local eip")
    parser.add_argument("--verificar", action="store_true", help="solo cuenta las filas sembradas")
    parser.add_argument("--limpiar", action="store_true", help="borra solo las filas SIM-MODELO-DEMANDA-*")
    args = parser.parse_args()

    try:
        if args.limpiar:
            resultado = await limpiar()
        elif args.verificar:
            resultado = await verificar()
        else:
            resultado = await sembrar()
            resultado["despues"] = await verificar()
    finally:
        await engine.dispose()

    print(json.dumps(resultado, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
