from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String, Text

from app.bd.base import Base


class MovimientoInventario(Base):
    __tablename__ = "inventory_movements"

    id = Column(Integer, primary_key=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="RESTRICT"), nullable=False)
    responsable_id = Column(Integer, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    movement_type = Column(String(30), nullable=False)
    quantity = Column(Numeric(12, 2), nullable=False)
    reason = Column(Text)
    unit_sold_price = Column(Numeric(12, 2))
    unit_cost_price = Column(Numeric(12, 2))
    waste_type = Column(String(100))
    sale_group_id = Column(Integer, ForeignKey("sales.id", ondelete="RESTRICT"))
    supplier_name = Column(String(255))
    folio = Column(String(50))
    unit_price_usd = Column(Numeric(12, 2))
    exchange_rate = Column(Numeric(10, 4))
    created_at = Column(DateTime(timezone=True), nullable=False)
