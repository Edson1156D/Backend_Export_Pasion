import asyncio
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import numpy as np
import pandas as pd

from app.api.deps import get_db
from app.api.v1 import analisis
from app.core.seguridad import crear_token
from app.ml import contrato_modelo
from app.ml.contrato_modelo import (
    COLUMNAS_MODELO,
    caracteristicas_desde_historial,
    intervalo_confianza,
    predecir,
)
from app.ml.registro_predicciones import registrar_prediccion_bd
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


class SesionFalsa:
    def __init__(self):
        self.agregados = []
        self.confirmado = False
        self.refrescado = False

    def add(self, registro):
        self.agregados.append(registro)

    async def commit(self):
        self.confirmado = True

    async def refresh(self, registro):
        self.refrescado = True


def test_registrar_prediccion_bd_guarda_campos():
    sesion = SesionFalsa()
    fecha = datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc)
    entrada = {
        "productId": 2,
        "unitType": "KILOGRAMO",
        "semanaObjetivo": "2026-11-30",
        "historialSemanas": [
            {"semana": "2026-11-16", "unidades": 1.2, "origen": "simulado"},
            {"semana": "2026-11-23", "unidades": 1.4, "origen": "simulado"},
        ],
    }
    salida = {"unidadesPredichas": 1.5, "modelo": "modelo_demanda.joblib"}

    registro = asyncio.run(
        registrar_prediccion_bd(
            sesion,
            entrada=entrada,
            salida=salida,
            probabilidad=0.9141,
            version="modelo_demanda-test",
            fecha_hora=fecha,
        )
    )

    assert len(sesion.agregados) == 1
    assert sesion.confirmado
    assert sesion.refrescado
    assert registro.created_at == fecha
    assert registro.product_id == 2
    assert registro.unit_type == "KILOGRAMO"
    assert registro.semana_objetivo == date(2026, 11, 30)
    assert float(registro.unidades_predichas) == 1.5
    assert float(registro.probabilidad) == 0.9141
    assert registro.version == "modelo_demanda-test"
    assert registro.origen == "modelo"
    assert registro.entrada == entrada
    assert registro.salida == salida


def test_intervalo_confianza_usa_margen_calibrado(tmp_path, monkeypatch):
    ruta = tmp_path / "calibracion.json"
    ruta.write_text(
        '{"metodo":"conformal_absoluto_test","nivel":0.8,"cobertura":0.7917,"margen":1.6063}\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(contrato_modelo, "RUTA_CALIBRACION", ruta)

    datos = intervalo_confianza(3.0)

    assert datos["intervaloInferior"] == 1.394
    assert datos["intervaloSuperior"] == 4.606
    assert datos["nivelConfianza"] == 0.8
    assert datos["coberturaConfianza"] == 0.7917
    assert datos["metodoConfianza"] == "conformal_absoluto_test"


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
    monkeypatch.setattr(
        analisis,
        "intervalo_confianza",
        lambda _: {
            "intervaloInferior": 1.394,
            "intervaloSuperior": 4.606,
            "nivelConfianza": 0.8,
            "coberturaConfianza": 0.7917,
            "metodoConfianza": "conformal_absoluto_test",
        },
    )
    monkeypatch.setattr(analisis, "registrar_prediccion", lambda **_: None)
    registros_bd = []

    async def registrar_bd_falso(db, **datos):
        registros_bd.append(datos)
        return None

    monkeypatch.setattr(analisis, "registrar_prediccion_bd", registrar_bd_falso)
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
    assert datos["intervaloInferior"] == 1.394
    assert datos["intervaloSuperior"] == 4.606
    assert datos["nivelConfianza"] == 0.8
    assert datos["metodoConfianza"] == "conformal_absoluto_test"
    assert len(registros_bd) == 1
    assert registros_bd[0]["version"] == "modelo_demanda-test"
    assert registros_bd[0]["origen"] == "modelo"
    assert registros_bd[0]["entrada"]["productId"] == 1
    assert registros_bd[0]["salida"]["unidadesPredichas"] == 3.0
    assert registros_bd[0]["salida"]["intervaloSuperior"] == 4.606


def test_endpoint_modelo_predecir_rechaza_sin_token():
    with TestClient(app) as cliente:
        respuesta = cliente.post(
            "/api/v1/analitica/modelo/predecir",
            json={"productId": 1},
        )
    assert respuesta.status_code == 401


def test_endpoint_modelo_predecir_rechaza_rol_no_admin():
    token = crear_token({"id": "1", "role": "USER"})
    with TestClient(app) as cliente:
        respuesta = cliente.post(
            "/api/v1/analitica/modelo/predecir",
            headers={"Authorization": f"Bearer {token}"},
            json={"productId": 1},
        )
    assert respuesta.status_code == 403


def test_endpoint_modelo_predecir_valida_tipo_unidad():
    token = crear_token({"id": "1", "role": "ADMIN"})
    payload = {
        "productId": 1,
        "unitType": "LITRO",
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
    assert respuesta.status_code == 422


def test_endpoint_modelo_predecir_rechaza_historial_corto(monkeypatch):
    monkeypatch.setattr(analisis, "cargar_modelo", lambda: ModeloFalso())
    token = crear_token({"id": "1", "role": "ADMIN"})
    payload = {
        "productId": 1,
        "unitType": "UNIDAD",
        "semanaObjetivo": "2026-10-19",
        "historialSemanas": [{"semana": "2026-10-12", "unidades": 5}],
    }
    with TestClient(app) as cliente:
        respuesta = cliente.post(
            "/api/v1/analitica/modelo/predecir",
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
    assert respuesta.status_code == 400


def test_endpoint_modelo_predecir_falla_si_no_hay_modelo(monkeypatch):
    def sin_modelo():
        raise FileNotFoundError("modelo_demanda.joblib")

    monkeypatch.setattr(analisis, "cargar_modelo", sin_modelo)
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
    assert respuesta.status_code == 503


def test_endpoint_modelo_predecir_continua_si_falla_log_bd(monkeypatch):
    monkeypatch.setattr(analisis, "cargar_modelo", lambda: ModeloFalso())
    monkeypatch.setattr(analisis, "probabilidad_modelo", lambda: 0.9)
    monkeypatch.setattr(analisis, "version_modelo", lambda: "modelo_demanda-test")
    monkeypatch.setattr(analisis, "intervalo_confianza", lambda _: None)
    monkeypatch.setattr(analisis, "registrar_prediccion", lambda **_: None)

    async def registrar_bd_que_falla(db, **datos):
        raise RuntimeError("BD no disponible")

    monkeypatch.setattr(analisis, "registrar_prediccion_bd", registrar_bd_que_falla)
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
    assert respuesta.json()["unidadesPredichas"] == 3.0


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
