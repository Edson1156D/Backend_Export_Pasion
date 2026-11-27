from typing import Sequence, Union

from alembic import op

revision: str = "20261127_0002"
down_revision: Union[str, None] = "20260928_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE inventory_movements AS m
        SET movement_type = 'COMPRA'
        WHERE upper(trim(m.movement_type)) = 'INGRESO'
          AND m.unit_price_usd IS NULL
          AND (
              lower(trim(coalesce(m.reason, ''))) = 'compra a proveedor'
              OR (m.supplier_name IS NOT NULL AND trim(m.supplier_name) <> '')
              OR EXISTS (
                  SELECT 1
                  FROM lots AS l
                  WHERE l.product_id = m.product_id
                    AND l.origin = 'compra'
                    AND l.initial_qty = m.quantity
                    AND abs(extract(epoch FROM (l.received_at - m.created_at))) <= 5
              )
          )
        """
    )


def downgrade() -> None:
    op.execute(
        """
        UPDATE inventory_movements
        SET movement_type = 'INGRESO'
        WHERE upper(trim(movement_type)) = 'COMPRA'
        """
    )
