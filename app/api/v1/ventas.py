import uuid
from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.user import obtener_usuario_por_id
from app.bd.session import get_db
from app.core.seguridad import obtener_usuario_actual, requiere_rol, requiere_roles
from app.esquemas.ventas import VentaCrear, VentaOut
from app.modelo.movimientos import MovimientoInventario as Mov
from app.modelo.productos import Producto
from app.modelo.usuarios import Usuario
from app.modelo.ventas import DetalleVenta, Venta
from app.servicios import ventas_reglas as reglas
from app.servicios.inventario import consumir_lotes
from app.servicios.ventas_agrupar import agrupar_ventas

router = APIRouter(tags=["ventas"])

# Se leen todos los tipos de venta y agrupar_ventas descarta las exportaciones.
TIPOS_VENTA_BD = ("VENTA", "VENTA_MAYORISTA", "VENTA_MINORISTA")
MAX_LINEAS = 5000      # las más recientes; una venta en el corte podría salir incompleta


async def _leer_ventas(db: AsyncSession, usuario_id: int | None = None) -> list[dict]:
    consulta = (
        select(
            Mov.id, Mov.product_id, Mov.movement_type, Mov.quantity, Mov.created_at,
            Mov.reason, Mov.unit_sold_price, Mov.unit_cost_price, Mov.waste_type,
            Mov.sale_group_id, Mov.folio, Mov.supplier_name, Mov.unit_price_usd,
            Mov.exchange_rate,
            Venta.id.label("sale_id"),
            Usuario.full_name.label("responsable"),
            Producto.name.label("producto"),
            Producto.sku,
            Producto.unit_type,
            Producto.sale_price.label("precio_lista"),
        )
        .select_from(Mov)
        .outerjoin(Usuario, Usuario.id == Mov.responsable_id)
        .outerjoin(Producto, Producto.id == Mov.product_id)
        .outerjoin(Venta, Venta.id == Mov.sale_group_id)
        .where(func.upper(func.trim(Mov.movement_type)).in_(TIPOS_VENTA_BD))
    )
    if usuario_id is not None:
        consulta = consulta.where(Mov.responsable_id == usuario_id)

    consulta = consulta.order_by(Mov.created_at.desc(), Mov.id.desc()).limit(MAX_LINEAS)
    filas = (await db.execute(consulta)).all()
    return agrupar_ventas([fila._asdict() for fila in filas])


@router.get(
    "/ventas", response_model=list[VentaOut], response_model_exclude_none=True,
    dependencies=[Depends(requiere_rol("ADMIN"))],
)
async def listar_ventas(db: AsyncSession = Depends(get_db)):
    """Todas las ventas (solo admin), de la más reciente a la más antigua."""
    return await _leer_ventas(db)


@router.get("/ventas/mias", response_model=list[VentaOut], response_model_exclude_none=True)
async def listar_mis_ventas(actual: dict = Depends(obtener_usuario_actual), db: AsyncSession = Depends(get_db)):
    """Las ventas registradas por el usuario autenticado (la usa el vendedor)."""
    return await _leer_ventas(db, usuario_id=actual.get("id"))


@router.post("/ventas", response_model=VentaOut, response_model_exclude_none=True, status_code=201)
async def registrar_venta(
    datos: VentaCrear,
    actual: dict = Depends(requiere_roles("ADMIN", "VENDEDOR")),
    db: AsyncSession = Depends(get_db),
):
    """Registra una venta del POS: guarda la boleta y sus snapshots, consume lotes FIFO y escribe una línea por producto."""
    try:
        pedido = reglas.validar_items([(i.productId, i.quantity) for i in datos.items])

        consulta_productos = select(Producto).where(Producto.id.in_(list(pedido))).with_for_update()
        encontrados = (await db.execute(consulta_productos)).scalars().all()
        productos = {p.id: p for p in encontrados}
        inexistentes = sorted(set(pedido) - set(productos))
        if inexistentes:
            raise reglas.ReglaVenta(422, f"El producto {inexistentes[0]} no existe")

        for product_id, cantidad in pedido.items():
            p = productos[product_id]
            reglas.validar_producto(
                nombre=p.name, unit_type=p.unit_type, activo=p.is_active is not False, cantidad=cantidad
            )

        total = round(sum(float(productos[pid].sale_price) * c for pid, c in pedido.items()), 2)
        pago = reglas.validar_pago(
            tipo_venta=datos.tipoVenta, metodo_pago=datos.metodoPago, pago_con=datos.pagoCon, total=total
        )

    except reglas.ReglaVenta as error:
        raise HTTPException(status_code=error.codigo, detail=error.mensaje)

    costos = {product_id: producto.cost_price for product_id, producto in productos.items()}
    ahora = datetime.now(timezone.utc)
    motivo = reglas.codificar_reason(pago["canal"], pago["metodo"], pago["pago_con"])

    venta = Venta(
        folio=f"TMP-{uuid.uuid4().hex}",
        sale_type=pago["canal"],
        payment_method=pago["metodo"],
        subtotal=Decimal(str(total)),
        total=Decimal(str(total)),
        paid_with=None if pago["pago_con"] is None else Decimal(str(pago["pago_con"])),
        change_amount=None if pago["vuelto"] is None else Decimal(str(pago["vuelto"])),
        responsable_id=actual["id"],
        created_at=ahora,
    )
    db.add(venta)
    await db.flush()
    venta.folio = reglas.generar_folio(venta.id)

    db.add_all(
        DetalleVenta(
            sale_id=venta.id,
            product_id=product_id,
            name=productos[product_id].name,
            sku=productos[product_id].sku,
            unit_type=productos[product_id].unit_type,
            unit_price=productos[product_id].sale_price,
            quantity=Decimal(str(round(cantidad, 2))),
        )
        for product_id, cantidad in pedido.items()
    )

    movimientos = [
        Mov(
            product_id=product_id,
            responsable_id=actual["id"],
            movement_type=reglas.TIPO_MOVIMIENTO_POS,
            quantity=-Decimal(str(round(cantidad, 2))),
            reason=motivo,
            created_at=ahora,
            unit_sold_price=productos[product_id].sale_price,
            unit_cost_price=costos[product_id],
            sale_group_id=venta.id,
            folio=venta.folio,
            exchange_rate=Decimal("1"),
        )
        for product_id, cantidad in pedido.items()
    ]
    db.add_all(movimientos)
    try:
        for product_id, cantidad in pedido.items():
            await consumir_lotes(db, product_id=product_id, cantidad=Decimal(str(round(cantidad, 2))))
        await db.flush()
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="No se pudo registrar la venta; inténtalo de nuevo")

    usuario = await obtener_usuario_por_id(db, actual["id"])
    filas = [
        {
            "id": m.id, "sale_id": venta.id, "product_id": m.product_id,
            "movement_type": m.movement_type, "quantity": m.quantity,
            "created_at": ahora, "reason": m.reason, "unit_sold_price": m.unit_sold_price,
            "unit_cost_price": m.unit_cost_price, "waste_type": None, "sale_group_id": venta.id,
            "folio": venta.folio, "exchange_rate": Decimal("1"), "unit_price_usd": None,
            "responsable": usuario.full_name if usuario else None,
            "producto": productos[m.product_id].name, "sku": productos[m.product_id].sku,
            "unit_type": productos[m.product_id].unit_type, "precio_lista": productos[m.product_id].sale_price,
        }
        for m in movimientos
    ]
    return agrupar_ventas(filas)[0]
