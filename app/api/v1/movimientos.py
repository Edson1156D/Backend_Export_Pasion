from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bd.session import get_db
from app.core.seguridad import requiere_rol
from app.esquemas.movimientos import MovimientoOut
from app.modelo.movimientos import MovimientoInventario as Mov
from app.modelo.productos import Producto
from app.modelo.usuarios import Usuario
from app.modelo.ventas import Venta
from app.servicios.movimientos_mapeo import armar_movimiento

# Solo el admin ve el historial completo de movimientos.
router = APIRouter(tags=["movimientos"], dependencies=[Depends(requiere_rol("ADMIN"))])


@router.get("/movimientos", response_model=list[MovimientoOut], response_model_exclude_none=True)
async def listar_movimientos(
    limite: int = Query(2000, ge=1, le=5000),
    db: AsyncSession = Depends(get_db),
):
    """Historial de movimientos, del más reciente al más antiguo (hasta `limite`)."""
    consulta = (
        select(
            Mov.id, Mov.product_id, Mov.movement_type, Mov.quantity, Mov.created_at,
            Mov.reason, Mov.unit_sold_price, Mov.unit_cost_price, Mov.waste_type,
            Mov.sale_group_id, Mov.folio, Mov.supplier_name, Mov.unit_price_usd,
            Mov.exchange_rate,
            Venta.sale_type.label("sale_type"),
            Venta.folio.label("sale_folio"),
            Usuario.full_name.label("responsable"),
            Producto.name.label("producto"),
            Producto.sku,
            Producto.unit_type,
        )
        .select_from(Mov)
        .outerjoin(Usuario, Usuario.id == Mov.responsable_id)
        .outerjoin(Producto, Producto.id == Mov.product_id)
        .outerjoin(Venta, Venta.id == Mov.sale_group_id)
    )
    consulta = consulta.order_by(Mov.created_at.desc(), Mov.id.desc()).limit(limite)
    filas = (await db.execute(consulta)).all()
    resultado = []
    for fila in filas:
        datos = fila._asdict()
        movimiento = armar_movimiento(datos)
        if datos.get("sale_folio"):
            movimiento["folio"] = datos["sale_folio"]
        if datos.get("sale_type"):
            movimiento["tipoVenta"] = str(datos["sale_type"]).strip().capitalize()
        resultado.append(movimiento)
    return resultado
