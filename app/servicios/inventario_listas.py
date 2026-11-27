from app.servicios.movimientos_mapeo import armar_movimiento

MOTIVO_SIN_ESPECIFICAR = "Sin especificar"


def a_mermas(filas: list[dict]) -> list[dict]:
    mermas = []
    for fila in filas:
        mov = armar_movimiento(fila)
        if mov["movementType"] != "merma":
            continue
        mermas.append({
            "id": mov["id"],
            "productId": mov["productId"],
            "quantity": abs(mov["quantity"]),
            "motivo": mov["wasteType"] or MOTIVO_SIN_ESPECIFICAR,
            "detalle": mov["reason"],
            "responsable": mov["responsable"],
            "createdAt": mov["createdAt"],
        })
    return mermas


def _a_ingresos(
    filas: list[dict],
    proveedores_por_nombre: dict[str, int] | None,
    tipo: str,
) -> list[dict]:
    nombres = proveedores_por_nombre or {}
    ingresos = []
    for fila in filas:
        mov = armar_movimiento(fila)
        if mov["movementType"] != tipo:
            continue
        nombre = (mov.get("proveedor") or "").strip().lower()
        ingresos.append({
            "id": mov["id"],
            "productId": mov["productId"],
            "quantity": mov["quantity"],
            "createdAt": mov["createdAt"],
            "proveedorId": nombres.get(nombre),
            "responsable": mov["responsable"],
        })
    return ingresos


def a_entradas(filas: list[dict], proveedores_por_nombre: dict[str, int] | None = None) -> list[dict]:
    return _a_ingresos(filas, proveedores_por_nombre, "entrada")


def a_compras(filas: list[dict], proveedores_por_nombre: dict[str, int] | None = None) -> list[dict]:
    return _a_ingresos(filas, proveedores_por_nombre, "compra")
