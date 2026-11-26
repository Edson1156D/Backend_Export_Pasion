from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modelo.socios_comerciales import SocioComercial
from app.servicios.socios_comerciales import listar


async def listar_socios(db: AsyncSession) -> list[dict]:
    filas = (await db.execute(select(SocioComercial.id, SocioComercial.name, SocioComercial.country).order_by(SocioComercial.id))).all()
    return listar([{"id": f.id, "name": f.name, "country": f.country} for f in filas])
