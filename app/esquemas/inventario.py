from datetime import datetime

from pydantic import BaseModel


class MermaOut(BaseModel):
    id: int
    productId: int
    quantity: float
    motivo: str
    detalle: str | None = None
    responsable: str
    createdAt: datetime


class ProveedorOut(BaseModel):
    id: int
    name: str


class EntradaOut(BaseModel):
    id: int
    productId: int
    quantity: float
    createdAt: datetime
    proveedorId: int | None = None
    responsable: str


class CompraOut(EntradaOut):
    pass


class LoteOut(BaseModel):
    id: int
    productId: int
    codigo: str | None = None
    origen: str
    cantidadInicial: float
    cantidadDisponible: float
    costoUnitarioSoles: float
    proveedor: ProveedorOut | None = None
    responsable: str
    fechaIngreso: datetime


class EntradaCrear(BaseModel):
    productId: int
    quantity: float
    notas: str | None = None


class CompraCrear(BaseModel):
    productId: int
    quantity: float
    proveedorId: int | None = None
    costoUnitarioSoles: float | None = None
    notas: str | None = None


class MermaCrear(BaseModel):
    productId: int
    quantity: float
    motivo: str
    detalle: str | None = None
