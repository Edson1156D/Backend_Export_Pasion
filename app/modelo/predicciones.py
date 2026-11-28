from sqlalchemy import Column, Date, DateTime, Index, Integer, JSON, Numeric, String
from sqlalchemy.dialects.postgresql import JSONB

from app.bd.base import Base


class RegistroPrediccion(Base):
    __tablename__ = "predicciones_log"
    __table_args__ = (Index("ix_predicciones_log_created_at", "created_at"),)

    id = Column(Integer, primary_key=True)
    created_at = Column(DateTime(timezone=True), nullable=False)
    product_id = Column(Integer, nullable=False)
    unit_type = Column(String(10), nullable=False)
    semana_objetivo = Column(Date, nullable=False)
    unidades_predichas = Column(Numeric(12, 2), nullable=False)
    probabilidad = Column(Numeric(8, 4), nullable=False)
    version = Column(String(100), nullable=False)
    origen = Column(String(20), nullable=False)
    entrada = Column(JSONB().with_variant(JSON(), "sqlite"), nullable=False)
    salida = Column(JSONB().with_variant(JSON(), "sqlite"), nullable=False)
