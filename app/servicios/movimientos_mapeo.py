import unicodedata
from datetime import datetime

_TIPO_BASE = {
    "VENTA": "venta",
    "VENTA_MAYORISTA": "venta",
    "VENTA_MINORISTA": "venta",
    "MERMA": "merma",
    "INGRESO": "entrada",
    "COMPRA": "compra",
    "TRANSFERENCIA": "transferencia",
}
_ETIQUETA_VENTA = {"VENTA": "Venta", "VENTA_MAYORISTA": "Mayorista", "VENTA_MINORISTA": "Minorista"}


def _normalizar(texto: str | None) -> str:
    sin_tildes = unicodedata.normalize("NFD", (texto or "").strip())
    return "".join(c for c in sin_tildes if unicodedata.category(c) != "Mn").upper()


def _numero(valor) -> float | None:
    return None if valor is None else float(valor)


def _texto(valor: str | None) -> str | None:
    limpio = (valor or "").strip()
    return limpio or None


def _entero(valor) -> int | None:
    if valor is None or valor == "":
        return None
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def tipo_para_front(movement_type: str | None, unit_price_usd=None) -> str:
    tipo = _normalizar(movement_type)
    base = _TIPO_BASE.get(tipo)
    if base is None:
        return tipo.lower()
    en_dolares = _numero(unit_price_usd) is not None
    if base == "venta":
        return "exportacion" if en_dolares else "venta"
    if base == "entrada":
        return "importacion" if en_dolares else "entrada"
    return base


def armar_movimiento(fila: dict) -> dict:
    precio_usd = _numero(fila.get("unit_price_usd"))
    tasa = _numero(fila.get("exchange_rate"))
    tipo_bd = _normalizar(fila.get("movement_type"))
    tipo = tipo_para_front(fila.get("movement_type"), precio_usd)
    en_dolares = precio_usd is not None
    tiene_tasa = en_dolares and tasa is not None and tasa > 0

    precio = _numero(fila.get("unit_sold_price"))
    precio_soles = precio * tasa if (precio is not None and tiene_tasa) else precio

    sale_group_id = _entero(fila.get("sale_group_id"))
    creado: datetime = fila["created_at"]
    return {
        "id": fila["id"],
        "productId": fila["product_id"],
        "responsable": _texto(fila.get("responsable")) or "Sistema",
        "movementType": tipo,
        "quantity": float(fila["quantity"]),
        "createdAt": creado.isoformat(),
        "productName": _texto(fila.get("producto")) or f"Producto {fila['product_id']}",
        "sku": _texto(fila.get("sku")) or "",
        "unitType": _normalizar(fila.get("unit_type")) or "UNIDAD",
        "reason": _texto(fila.get("reason")),
        "unitSoldPrice": None if precio_soles is None else round(precio_soles, 2),
        "unitCostPrice": _numero(fila.get("unit_cost_price")),
        "wasteType": _texto(fila.get("waste_type")),
        "saleGroupId": sale_group_id,
        "proveedor": _texto(fila.get("supplier_name")),
        "folio": _texto(fila.get("folio")) or (str(sale_group_id) if sale_group_id is not None else None),
        "unitPriceUSD": precio_usd,
        "tipoCambio": tasa if tiene_tasa else None,
        "tipoVenta": _ETIQUETA_VENTA.get(tipo_bd),
    }
