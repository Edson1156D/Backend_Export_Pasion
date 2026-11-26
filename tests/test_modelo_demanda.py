from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.api.deps import get_db
from app.api.v1 import analisis
from app.core.seguridad import crear_token
from app.ml.contrato_modelo import COLUMNAS_MODELO, caracteristicas_desde_historial, predecir
from app.ml.suficiencia import TIPOS_VENTA, inicio_de_semana
from app.servicios.dashboard_calculos import crear_linea
from app.main import app
from fastapi.testclient import TestClient

SEMANAS = 52


def semanas_del_historial(hoy: date) -> list[date]:
    ultima = inicio_de_semana(hoy)
    return [ultima - timedelta(weeks=i) for i in range(SEMANAS - 1, -1, -1)]


def es_vendible(producto: SimpleNamespace, unidades: Decimal) -> bool:
    return (
        bool(producto.is_active)
        and Decimal(str(producto.sale_price)) > 0
        and Decimal(str(unidades)) > 0
    )


class ModeloFalso:
    def predict(self, entrada):
        return np.full(len(entrada), 2.4)


def test_tipos_venta_incluyen_valor_real_del_ledger():
    assert "VENTA" in TIPOS_VENTA


def test_crear_linea_convierte_salida_negativa_en_demanda_positiva():
    linea = crear_linea(
        mov_id=1,
        sale_group_id=None,
        product_id=1,
        nombre="Piedra",
        sku="P-1",
        fecha=pd.Timestamp("2026-10-01").to_pydatetime().replace(tzinfo=None),
        cantidad=-3,
        precio_unit=10,
        costo_unit=4,
        tasa=None,
        precio_lista=None,
        costo_lista=None,
    )
    assert linea.cantidad == 3
    assert linea.total == 30


def test_crear_linea_acepta_sale_group_id_numerico():
    linea = crear_linea(
        mov_id=2,
        sale_group_id=17,
        product_id=1,
        nombre="Piedra",
        sku="P-1",
        fecha=pd.Timestamp("2026-10-01").to_pydatetime().replace(tzinfo=None),
        cantidad=2,
        precio_unit=10,
        costo_unit=4,
        tasa=None,
        precio_lista=None,
        costo_lista=None,
    )
    assert linea.venta_id == "17"


def test_caracteristicas_no_usan_la_semana_objetivo():
    entrada = caracteristicas_desde_historial(
        unit_type="UNIDAD",
        semana_objetivo="2026-10-19",
        historial=[
            {"semana": "2026-09-28", "unidades": 1},
            {"semana": "2026-10-05", "unidades": 2},
            {"semana": "2026-10-12", "unidades": 5},
        ],
    )
    assert list(entrada.columns) == COLUMNAS_MODELO
    assert float(entrada.loc[0, "lag_1"]) == 5
    assert float(entrada.loc[0, "lag_2"]) == 2


def test_predecir_redondea_unidades_enteras():
    valor = predecir(
        ModeloFalso(),
        unit_type="UNIDAD",
        semana_objetivo="2026-10-19",
        historial=[
            {"semana": "2026-09-28", "unidades": 1},
            {"semana": "2026-10-05", "unidades": 2},
            {"semana": "2026-10-12", "unidades": 5},
        ],
    )
    assert valor == 3.0


def test_endpoint_modelo_predecir_con_token_admin(monkeypatch):
    monkeypatch.setattr(analisis, "cargar_modelo", lambda: ModeloFalso())
    monkeypatch.setattr(analisis, "probabilidad_modelo", lambda: 0.9)
    monkeypatch.setattr(analisis, "version_modelo", lambda: "modelo_demanda-test")
    monkeypatch.setattr(analisis, "registrar_prediccion", lambda **_: None)
    token = crear_token({"id": "1", "role": "ADMIN"})
    payload = {
        "productId": 1,
        "unitType": "UNIDAD",
        "semanaObjetivo": "2026-10-19",
        "historialSemanas": [
            {"semana": "2026-10-05", "unidades": 2},
            {"semana": "2026-10-12", "unidades": 5},
        ],
    }
    with TestClient(app) as cliente:
        respuesta = cliente.post(
            "/api/v1/analitica/modelo/predecir",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
    assert respuesta.status_code == 200
    datos = respuesta.json()
    assert datos["unidadesPredichas"] == 3.0
    assert datos["probabilidad"] == 0.9
    assert datos["version"] == "modelo_demanda-test"
    assert datos["origen"] == "modelo"
    assert datos["fechaHora"]


def test_endpoints_analitica_responden_con_token_admin(monkeypatch):
    async def sin_filas(db, *args, **kwargs):
        return []

    async def sin_datos(db, *args, **kwargs):
        return []

    def falso_db():
        yield object()

    monkeypatch.setattr(analisis, "ventas_semanales", sin_filas)
    monkeypatch.setattr(analisis, "movimientos_recientes", sin_datos)
    monkeypatch.setattr(analisis, "obtener_pronosticos", sin_datos)
    monkeypatch.setattr(analisis, "leer_productos_stock", sin_datos)
    monkeypatch.setattr(analisis, "evaluar", lambda filas, hoy: [])
    monkeypatch.setattr(analisis, "listos_para_pronosticar", lambda evaluaciones: [])
    monkeypatch.setattr(analisis, "mensaje_resumen", lambda evaluaciones: "Sin datos suficientes")
    monkeypatch.setattr(analisis, "detectar", lambda *args, **kwargs: [])
    monkeypatch.setattr(analisis, "ordenar_por_urgencia", lambda recomendaciones: [])

    token = crear_token({"id": "1", "role": "ADMIN"})
    rutas = (
        "/api/v1/analitica/demanda/semanal",
        "/api/v1/analitica/demanda/suficiencia",
        "/api/v1/analitica/demanda/pronostico",
        "/api/v1/analitica/reposicion",
        "/api/v1/analitica/anomalias",
    )
    app.dependency_overrides[get_db] = falso_db
    try:
        with TestClient(app) as cliente:
            for ruta in rutas:
                respuesta = cliente.get(ruta, headers={"Authorization": f"Bearer {token}"})
                assert respuesta.status_code == 200, respuesta.text
    finally:
        app.dependency_overrides.pop(get_db, None)


def test_seed_rechaza_producto_inactivo_o_sin_precio():
    producto = SimpleNamespace(is_active=False, sale_price=Decimal("25.00"))
    assert es_vendible(producto, Decimal("2.00")) is False

    producto = SimpleNamespace(is_active=True, sale_price=Decimal("0.00"))
    assert es_vendible(producto, Decimal("2.00")) is False


def test_seed_rechaza_semana_sin_unidades():
    producto = SimpleNamespace(is_active=True, sale_price=Decimal("25.00"))
    assert es_vendible(producto, Decimal("0.00")) is False
    assert es_vendible(producto, Decimal("1.50")) is True


def test_historial_incluye_la_semana_en_curso():
    semanas = semanas_del_historial(date(2026, 11, 26))
    assert len(semanas) == SEMANAS
    assert semanas[0] == date(2025, 12, 1)
    assert semanas[-1] == date(2026, 11, 23)
