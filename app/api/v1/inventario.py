from datetime import datetime, timezone
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.user import obtener_usuario_por_id
from app.bd.session import get_db
from app.core.seguridad import requiere_roles
from app.esquemas.inventario import (
    CompraCrear,
    CompraOut,
    EntradaCrear,
    EntradaOut,
    LoteOut,
    MermaCrear,
    MermaOut,
    ProveedorOut,
)
from app.modelo.lotes import Lote
from app.modelo.movimientos import MovimientoInventario as Mov
from app.modelo.productos import Producto
from app.modelo.proveedores import Proveedor
from app.modelo.usuarios import Usuario
from app.servicios import inventario_reglas as reglas
from app.servicios.inventario import consumir_lotes, ingresar_lote
from app.servicios.inventario_listas import a_compras, a_entradas, a_mermas

router = APIRouter(tags=["inventario"])
admin_o_taller = Depends(requiere_roles("ADMIN", "TALLER"))

MAX_FILAS = 5000
_REGLAS = (reglas.ReglaInventario,)


# --------------------------------------------------------------------------- lecturas

async def _leer(db: AsyncSession, tipos_bd: tuple[str, ...]) -> list[dict]:
    """Movimientos de los tipos pedidos, del más reciente al más antiguo."""
    consulta = (
        select(
            Mov.id, Mov.product_id, Mov.movement_type, Mov.quantity, Mov.created_at,
            Mov.reason, Mov.unit_sold_price, Mov.unit_cost_price, Mov.waste_type,
            Mov.sale_group_id, Mov.folio, Mov.supplier_name, Mov.unit_price_usd,
            Mov.exchange_rate,
            Usuario.full_name.label("responsable"),
            Producto.name.label("producto"),
            Producto.sku,
            Producto.unit_type,
        )
        .select_from(Mov)
        .outerjoin(Usuario, Usuario.id == Mov.responsable_id)
        .outerjoin(Producto, Producto.id == Mov.product_id)
        .where(func.upper(func.trim(Mov.movement_type)).in_(tipos_bd))
        .order_by(Mov.created_at.desc(), Mov.id.desc())
        .limit(MAX_FILAS)
    )
    return [fila._asdict() for fila in (await db.execute(consulta)).all()]


@router.get("/mermas", response_model=list[MermaOut], response_model_exclude_none=True, dependencies=[admin_o_taller])
async def listar_mermas(db: AsyncSession = Depends(get_db)):
    return a_mermas(await _leer(db, ("MERMA",)))


@router.get("/entradas", response_model=list[EntradaOut], dependencies=[admin_o_taller])
async def listar_entradas(db: AsyncSession = Depends(get_db)):
    proveedores = (await db.execute(select(Proveedor))).scalars().all()
    nombres = {p.name.strip().lower(): p.id for p in proveedores}
    return a_entradas(await _leer(db, ("ENTRADA", "INGRESO")), nombres)


@router.get("/compras", response_model=list[CompraOut], dependencies=[Depends(requiere_roles("ADMIN"))])
async def listar_compras(db: AsyncSession = Depends(get_db)):
    proveedores = (await db.execute(select(Proveedor))).scalars().all()
    nombres = {p.name.strip().lower(): p.id for p in proveedores}
    return a_compras(await _leer(db, ("COMPRA",)), nombres)


def _lote_publico(fila) -> dict:
    return {
        "id": fila.id,
        "productId": fila.product_id,
        "codigo": fila.code,
        "origen": fila.origin,
        "cantidadInicial": float(fila.initial_qty),
        "cantidadDisponible": float(fila.available_qty),
        "costoUnitarioSoles": float(fila.unit_cost_pen),
        "proveedor": (
            {"id": fila.proveedor_id, "name": fila.proveedor_nombre}
            if fila.proveedor_id is not None else None
        ),
        "responsable": fila.responsable or "Sistema",
        "fechaIngreso": fila.received_at,
    }


_LOTE_CAMPOS = (
    Lote.id, Lote.product_id, Lote.code, Lote.origin, Lote.initial_qty,
    Lote.available_qty, Lote.unit_cost_pen, Lote.received_at,
    Usuario.full_name.label("responsable"),
    Proveedor.id.label("proveedor_id"),
    Proveedor.name.label("proveedor_nombre"),
)


@router.get("/lotes", response_model=list[LoteOut], dependencies=[admin_o_taller])
async def listar_lotes(
    product_id: int | None = Query(default=None),
    origen: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    consulta = (
        select(*_LOTE_CAMPOS)
        .select_from(Lote)
        .outerjoin(Usuario, Usuario.id == Lote.responsable_id)
        .outerjoin(Proveedor, Proveedor.id == Lote.supplier_id)
    )
    if product_id is not None:
        consulta = consulta.where(Lote.product_id == product_id)
    if origen is not None:
        consulta = consulta.where(Lote.origin == origen)
    filas = (await db.execute(consulta.order_by(Lote.received_at.desc(), Lote.id.desc()))).all()
    return [_lote_publico(fila) for fila in filas]


@router.get("/lotes/producto/{producto_id}", response_model=list[LoteOut], dependencies=[admin_o_taller])
async def listar_lotes_de_producto(producto_id: int, db: AsyncSession = Depends(get_db)):
    consulta = (
        select(*_LOTE_CAMPOS)
        .select_from(Lote)
        .outerjoin(Usuario, Usuario.id == Lote.responsable_id)
        .outerjoin(Proveedor, Proveedor.id == Lote.supplier_id)
        .where(Lote.product_id == producto_id)
        .order_by(Lote.received_at, Lote.id)
    )
    filas = (await db.execute(consulta)).all()
    return [_lote_publico(fila) for fila in filas]


@router.get("/proveedores", response_model=list[ProveedorOut], dependencies=[admin_o_taller])
async def listar_proveedores(db: AsyncSession = Depends(get_db)):
    filas = (await db.execute(select(Proveedor.id, Proveedor.name).order_by(Proveedor.id))).all()
    return [{"id": fila.id, "name": fila.name} for fila in filas]


# ------------------------------------------------------------------------- escrituras

async def _producto(db: AsyncSession, producto_id: int, *, bloquear: bool = False) -> Producto:
    consulta = select(Producto).where(Producto.id == producto_id)
    if bloquear:
        consulta = consulta.with_for_update()      # serializa compras: el costo promedio depende del stock
    producto = (await db.execute(consulta)).scalar_one_or_none()
    if producto is None:
        raise HTTPException(status_code=404, detail="Producto no encontrado")
    return producto


def _nuevo_ingreso(actual: dict, producto: Producto, cantidad: float, notas: str | None,
                   costo: float | None, supplier_name: str | None = None,
                   tipo: str = "INGRESO") -> Mov:
    return Mov(
        product_id=producto.id,
        responsable_id=actual["id"],
        movement_type=tipo,
        quantity=Decimal(str(cantidad)),
        reason=notas,
        created_at=datetime.now(timezone.utc),
        unit_cost_price=None if costo is None else Decimal(str(costo)),
        exchange_rate=Decimal("1"),
        supplier_name=supplier_name,
    )


async def _guardar(db: AsyncSession, mov: Mov) -> None:
    db.add(mov)
    try:
        await db.flush()       # asigna el id
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(status_code=409, detail="No se pudo registrar el movimiento; inténtalo de nuevo")


async def _fila(db: AsyncSession, actual: dict, mov: Mov, producto: Producto) -> dict:
    usuario = await obtener_usuario_por_id(db, actual["id"])
    return {
        "id": mov.id, "product_id": mov.product_id, "movement_type": mov.movement_type,
        "quantity": mov.quantity, "created_at": mov.created_at, "reason": mov.reason,
        "unit_sold_price": None, "unit_cost_price": mov.unit_cost_price, "waste_type": mov.waste_type,
        "sale_group_id": mov.sale_group_id, "folio": mov.folio,
        "supplier_name": mov.supplier_name, "unit_price_usd": mov.unit_price_usd,
        "exchange_rate": mov.exchange_rate,
        "responsable": usuario.full_name if usuario else None,
        "producto": producto.name, "sku": producto.sku, "unit_type": producto.unit_type,
    }


@router.post("/entradas", response_model=EntradaOut, status_code=201)
async def registrar_entrada(
    datos: EntradaCrear,
    actual: dict = admin_o_taller,
    db: AsyncSession = Depends(get_db),
):
    """Ingreso de producción del taller: suma stock y NO altera el costo promedio."""
    producto = await _producto(db, datos.productId)
    try:
        cantidad = reglas.validar_cantidad(datos.quantity, nombre=producto.name, unit_type=producto.unit_type)
        reglas.validar_producto_activo(nombre=producto.name, activo=producto.is_active is not False)
        notas = reglas.validar_texto_opcional(datos.notas, "Las notas")
    except _REGLAS as error:
        raise HTTPException(status_code=error.codigo, detail=error.mensaje)

    await ingresar_lote(
        db, product_id=producto.id, cantidad=Decimal(str(cantidad)),
        origen="entrada", responsable_id=actual["id"],
    )
    mov = _nuevo_ingreso(actual, producto, cantidad, notas, costo=None)
    await _guardar(db, mov)
    return a_entradas([await _fila(db, actual, mov, producto)])[0]


@router.post("/compras", response_model=CompraOut, status_code=201)
async def registrar_compra(
    datos: CompraCrear,
    actual: dict = Depends(requiere_roles("ADMIN")),
    db: AsyncSession = Depends(get_db),
):
    """Compra a proveedor: suma stock y recalcula el costo promedio ponderado."""
    producto = await _producto(db, datos.productId, bloquear=True)
    proveedor = None
    if datos.proveedorId is not None:
        proveedor = await db.get(Proveedor, datos.proveedorId)
        if proveedor is None:
            raise HTTPException(status_code=422, detail="Proveedor no encontrado")
    try:
        cantidad = reglas.validar_cantidad(datos.quantity, nombre=producto.name, unit_type=producto.unit_type)
        reglas.validar_producto_activo(nombre=producto.name, activo=producto.is_active is not False)
        costo = reglas.validar_costo(datos.costoUnitarioSoles) if datos.costoUnitarioSoles is not None else None
        if costo is None and float(producto.current_stock or 0) <= 0:
            raise reglas.ReglaInventario(400, "El costo de compra es obligatorio cuando el producto aún no tiene stock")
        notas = reglas.validar_texto_opcional(datos.notas, "Las notas")
    except _REGLAS as error:
        raise HTTPException(status_code=error.codigo, detail=error.mensaje)

    lote = await ingresar_lote(
        db, product_id=producto.id, cantidad=Decimal(str(cantidad)),
        origen="compra", responsable_id=actual["id"],
        costo_unitario_soles=costo, supplier_id=proveedor.id if proveedor else None,
    )
    mov = _nuevo_ingreso(
        actual, producto, cantidad, notas, costo,
        supplier_name=proveedor.name if proveedor else None,
        tipo="COMPRA",
    )
    await _guardar(db, mov)
    resultado = a_compras([await _fila(db, actual, mov, producto)])[0]
    resultado["proveedorId"] = lote.supplier_id
    return resultado


@router.post("/mermas", response_model=MermaOut, response_model_exclude_none=True, status_code=201)
async def registrar_merma(
    datos: MermaCrear,
    actual: dict = admin_o_taller,
    db: AsyncSession = Depends(get_db),
):
    """Descarte de producto: consume lotes FIFO y no puede superar el stock disponible."""
    producto = await _producto(db, datos.productId)
    try:
        cantidad = reglas.validar_cantidad(datos.quantity, nombre=producto.name, unit_type=producto.unit_type)
        motivo = reglas.validar_motivo(datos.motivo)
        detalle = reglas.validar_texto_opcional(datos.detalle, "El detalle")
    except _REGLAS as error:
        raise HTTPException(status_code=error.codigo, detail=error.mensaje)

    costo_actual = producto.cost_price
    await consumir_lotes(db, product_id=producto.id, cantidad=Decimal(str(cantidad)))
    mov = Mov(
        product_id=producto.id,
        responsable_id=actual["id"],
        movement_type="MERMA",
        quantity=-Decimal(str(cantidad)),
        reason=detalle,
        created_at=datetime.now(timezone.utc),
        unit_cost_price=costo_actual,
        waste_type=motivo,
        exchange_rate=Decimal("1"),
    )
    await _guardar(db, mov)
    return a_mermas([await _fila(db, actual, mov, producto)])[0]