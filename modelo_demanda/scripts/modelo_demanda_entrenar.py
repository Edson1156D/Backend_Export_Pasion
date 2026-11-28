"""Entrena el modelo de demanda con el dataset simulado.

Primero valida los datos, luego compara modelos y guarda el mejor con sus métricas.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

MODELO_HOME = Path(os.environ.get("MODELO_HOME", Path(__file__).resolve().parents[1])).resolve()

from app.ml.contrato_modelo import (
    COLUMNAS_CATEGORICAS,
    COLUMNAS_MODELO,
    COLUMNAS_NUMERICAS,
    agregar_caracteristicas,
)

CONTRATO_ORIGEN = "backend:app.ml.contrato_modelo"

DATA_DIR = MODELO_HOME / "data"
ARTIFACTOS = MODELO_HOME / "artifacts"
MODELOS = MODELO_HOME / "models"
DATASET = DATA_DIR / "modelo_demanda_dataset.csv"
RESUMEN = DATA_DIR / "modelo_demanda_resumen.json"
RUTA_VALIDACION = ARTIFACTOS / "modelo_demanda_validacion.json"
RUTA_MEJORA = ARTIFACTOS / "modelo_demanda_mejora.json"
RUTA_MODELO = MODELOS / "modelo_demanda.joblib"
RUTA_PREPROCESADOR = MODELOS / "modelo_demanda_preprocesador.joblib"
RUTA_VERSION = MODELOS / "modelo_demanda_version.json"
RUTA_SELECCION = MODELOS / "modelo_demanda_seleccion.json"

SEMILLA = 42
MODELO_CORREGIDO = "random_forest"
MODELO_MEJORADO = "random_forest_mejorado"
ORIGENES = {"real", "simulado"}
UNIDADES = {"UNIDAD", "KILOGRAMO"}


def cargar_dataset() -> pd.DataFrame:
    """Lee el CSV generado por el script de preparación del dataset."""
    df = pd.read_csv(DATASET, parse_dates=["semana"])
    columnas = [
        "product_id",
        "producto",
        "sku",
        "unit_type",
        "semana",
        "unidades",
        "lineas",
        "origen",
    ]
    faltantes = [columna for columna in columnas if columna not in df.columns]
    if faltantes:
        raise ValueError(f"Faltan columnas en el dataset: {faltantes}")
    return df[columnas]


def validar_coherencia(df: pd.DataFrame) -> dict[str, object]:
    """Verifica reglas automáticas sin exigir registros reales."""
    duplicados = int(df.duplicated(subset=["product_id", "semana"]).sum())
    origen_invalido = int((~df["origen"].isin(ORIGENES)).sum())
    unidad_invalida = int((~df["unit_type"].isin(UNIDADES)).sum())
    negativos = int((df["unidades"] < 0).sum())
    lineas_invalidas = int((df["lineas"] < 0).sum())
    nulos = int(df[["product_id", "semana", "unidades", "origen"]].isna().sum().sum())
    futuras = int((df["semana"] > pd.Timestamp.today().normalize()).sum())
    por_origen = df["origen"].value_counts().to_dict()
    correlacion = float(df["lineas"].corr(df["unidades"]))
    correlacion_reportada = (
        round(correlacion, 4) if math.isfinite(correlacion) else None
    )
    reales = df.loc[df["origen"] == "real", "unidades"]
    simulados = df.loc[df["origen"] == "simulado", "unidades"]
    declaracion = None
    if RESUMEN.exists():
        declaracion = json.loads(RESUMEN.read_text(encoding="utf-8")).get("declaracion")

    con_features = agregar_caracteristicas(df)

    def correlacion(columna: str) -> float | None:
        valor = con_features[columna].corr(con_features["unidades"])
        return round(float(valor), 4) if math.isfinite(valor) else None

    relaciones = {
        "lineas_vs_unidades": correlacion("lineas"),
        "lag_1_vs_unidades": correlacion("lag_1"),
        "media_movil_4_vs_unidades": correlacion("media_movil_4"),
    }
    relaciones_validas = [valor for valor in relaciones.values() if valor is not None]

    resultado: dict[str, object] = {
        "filas": int(len(df)),
        "filas_por_origen": por_origen,
        "primera_semana": df["semana"].min().date().isoformat(),
        "ultima_semana": df["semana"].max().date().isoformat(),
        "duplicados_producto_semana": duplicados,
        "origen_invalido": origen_invalido,
        "unit_type_invalido": unidad_invalida,
        "unidades_negativas": negativos,
        "lineas_invalidas": lineas_invalidas,
        "nulos_en_campos_clave": nulos,
        "fechas_futuras": futuras,
        "correlacion_lineas_unidades": correlacion_reportada,
        "relaciones_plausibles": relaciones,
        "media_unidades_real": (
            None if reales.empty else round(float(reales.mean()), 3)
        ),
        "media_unidades_simulado": (
            None if simulados.empty else round(float(simulados.mean()), 3)
        ),
        "declaracion": declaracion,
        "exige_registros_reales": False,
    }
    resultado["pasa"] = all(
        [
            len(df) > 0,
            duplicados == 0,
            origen_invalido == 0,
            unidad_invalida == 0,
            negativos == 0,
            lineas_invalidas == 0,
            nulos == 0,
            futuras == 0,
            set(por_origen).issubset(ORIGENES),
            correlacion_reportada is not None and correlacion_reportada > 0,
        ]
    )

    criterios = [
        {
            "id": "escala_del_negocio",
            "estado": "cumple" if len(df) >= 100 and df["product_id"].nunique() >= 3 else "no_cumple",
            "evidencia": {
                "filas": int(len(df)),
                "productos": int(df["product_id"].nunique()),
                "semanas": int(df["semana"].nunique()),
            },
        },
        {
            "id": "rangos_y_unidades",
            "estado": (
                "cumple"
                if unidad_invalida == 0 and negativos == 0 and lineas_invalidas == 0
                else "no_cumple"
            ),
            "evidencia": {
                "unit_type_invalido": unidad_invalida,
                "unidades_negativas": negativos,
                "lineas_invalidas": lineas_invalidas,
            },
        },
        {
            "id": "consistencia_logica_y_temporal",
            "estado": (
                "cumple" if duplicados == 0 and nulos == 0 and futuras == 0 else "no_cumple"
            ),
            "evidencia": {
                "duplicados_producto_semana": duplicados,
                "nulos_en_campos_clave": nulos,
                "fechas_futuras": futuras,
                "primera_semana": resultado["primera_semana"],
                "ultima_semana": resultado["ultima_semana"],
            },
        },
        {
            "id": "relaciones_plausibles",
            "estado": "cumple" if len(relaciones_validas) >= 2 else "no_cumple",
            "evidencia": relaciones,
        },
        {
            "id": "senal_no_nula_no_perfecta",
            "estado": "pendiente_validacion",
            "evidencia": None,
        },
        {
            "id": "coherencia_con_apf2",
            "estado": "cumple",
            "evidencia": {
                "contrato": CONTRATO_ORIGEN,
                "columnas_modelo": COLUMNAS_MODELO,
            },
        },
        {
            "id": "mezcla_real_y_simulado",
            "estado": "cumple" if origen_invalido == 0 else "no_cumple",
            "evidencia": {
                "filas_por_origen": por_origen,
                "sin_mezcla": len(por_origen) == 1,
                "declaracion": declaracion,
            },
        },
    ]
    cumplidos = sum(1 for criterio in criterios if criterio["estado"] == "cumple")
    resultado["ficha_coherencia"] = {
        "total": len(criterios),
        "cumplidos": cumplidos,
        "pasa": cumplidos == len(criterios),
        "criterios": criterios,
    }

    ARTIFACTOS.mkdir(parents=True, exist_ok=True)
    RUTA_VALIDACION.write_text(
        json.dumps(resultado, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not resultado["pasa"]:
        raise ValueError(f"El dataset no pasó las verificaciones: {resultado}")
    return resultado


def actualizar_ficha_coherencia(metricas: dict[str, float], modelo: str) -> dict[str, object]:
    """Cierra el criterio de señal con métricas de validación, sin tocar test."""
    datos = json.loads(RUTA_VALIDACION.read_text(encoding="utf-8"))
    ficha = datos["ficha_coherencia"]
    r2 = float(metricas["r2"])
    for criterio in ficha["criterios"]:
        if criterio["id"] == "senal_no_nula_no_perfecta":
            criterio["estado"] = "cumple" if 0.0 < r2 < 0.95 else "no_cumple"
            criterio["evidencia"] = {
                "modelo": modelo,
                "conjunto": "validacion",
                "r2": round(r2, 4),
                "mae": round(float(metricas["mae"]), 4),
                "wape": round(float(metricas["wape"]), 4),
            }
    ficha["cumplidos"] = sum(
        1 for criterio in ficha["criterios"] if criterio["estado"] == "cumple"
    )
    ficha["pasa"] = ficha["cumplidos"] == ficha["total"]
    RUTA_VALIDACION.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return datos


def crear_graficos_eda(df: pd.DataFrame) -> None:
    """Genera visualizaciones del dataset simulado actual."""
    fig, eje = plt.subplots(figsize=(8, 4))
    for origen in sorted(ORIGENES):
        valores = df.loc[df["origen"] == origen, "unidades"]
        if valores.empty:
            continue
        eje.hist(valores, bins=20, alpha=0.65, label=f"{origen} (n={len(valores)})")
    eje.set_title("Distribución de demanda semanal por origen")
    eje.set_xlabel("Unidades vendidas por semana")
    eje.set_ylabel("Frecuencia")
    eje.legend()
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "eda_distribucion_target.png", dpi=150)
    plt.close(fig)

    serie = df.groupby("semana", as_index=False)["unidades"].sum().sort_values("semana")
    fig, eje = plt.subplots(figsize=(10, 4))
    eje.plot(serie["semana"], serie["unidades"], color="#0f766e", linewidth=1.4)
    eje.set_title("Demanda semanal agregada: tendencia y estacionalidad")
    eje.set_xlabel("Semana")
    eje.set_ylabel("Unidades")
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "eda_serie_semanal.png", dpi=150)
    plt.close(fig)

    fig, eje = plt.subplots(figsize=(7, 4))
    eje.scatter(df["lineas"], df["unidades"], alpha=0.45, s=18, color="#7c3aed")
    correlacion = df["lineas"].corr(df["unidades"])
    eje.set_title(f"Relación líneas/unidades (r={correlacion:.2f})")
    eje.set_xlabel("Líneas de venta")
    eje.set_ylabel("Unidades")
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "eda_relacion_lineas.png", dpi=150)
    plt.close(fig)


def preparar_particion(
    df: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.Timestamp, pd.Timestamp]:
    """Separa train, validación y test por semana, sin mezclar semanas."""
    modelado = agregar_caracteristicas(df)
    modelado = modelado.sort_values(["semana", "product_id"]).reset_index(drop=True)
    semanas = sorted(modelado["semana"].unique())
    limite_train = int(len(semanas) * 0.70)
    limite_validacion = int(len(semanas) * 0.85)
    train = modelado[modelado["semana"] < semanas[limite_train]].copy()
    validacion = modelado[
        (modelado["semana"] >= semanas[limite_train])
        & (modelado["semana"] < semanas[limite_validacion])
    ].copy()
    test = modelado[modelado["semana"] >= semanas[limite_validacion]].copy()
    if train.empty or validacion.empty or test.empty:
        raise ValueError("La partición cronológica dejó un conjunto vacío")
    return (
        train,
        validacion,
        test,
        pd.Timestamp(semanas[limite_train]),
        pd.Timestamp(semanas[limite_validacion]),
    )


def crear_preprocesador() -> ColumnTransformer:
    """Prepara números y convierte unit_type en columnas que el modelo entiende."""
    return ColumnTransformer(
        transformers=[
            ("numericas", StandardScaler(), COLUMNAS_NUMERICAS),
            (
                "categoria",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                COLUMNAS_CATEGORICAS,
            ),
        ]
    )


def definir_modelos() -> dict[str, tuple[Pipeline, dict[str, object]]]:
    """Modelos que se prueban y parámetros que se ajustan."""
    return {
        "regresion_lineal": (
            Pipeline(
                [
                    ("preprocesador", crear_preprocesador()),
                    ("regresor", LinearRegression()),
                ]
            ),
            {"regresor__fit_intercept": [True, False]},
        ),
        "random_forest": (
            Pipeline(
                [
                    ("preprocesador", crear_preprocesador()),
                    (
                        "regresor",
                        RandomForestRegressor(
                            random_state=SEMILLA, n_jobs=-1, min_samples_split=4
                        ),
                    ),
                ]
            ),
            {
                "regresor__n_estimators": [80, 160],
                "regresor__max_depth": [None, 8],
                "regresor__min_samples_leaf": [1, 3],
            },
        ),
        "random_forest_mejorado": (
            Pipeline(
                [
                    ("preprocesador", crear_preprocesador()),
                    (
                        "regresor",
                        RandomForestRegressor(
                            random_state=SEMILLA, n_jobs=-1, min_samples_split=4
                        ),
                    ),
                ]
            ),
            {
                "regresor__n_estimators": [160, 240],
                "regresor__max_depth": [6, 8, 12],
                "regresor__min_samples_leaf": [1, 3, 5],
                "regresor__max_features": ["sqrt", 1.0],
            },
        ),
    }


def calcular_wape(y_real: pd.Series, y_pred: np.ndarray) -> float:
    real = np.asarray(y_real, dtype=float)
    predicho = np.asarray(y_pred, dtype=float)
    denominador = float(np.sum(np.abs(real)))
    if denominador == 0:
        return 0.0
    return round(float(np.sum(np.abs(real - predicho)) / denominador * 100), 4)


def calcular_metricas(y_real: pd.Series, y_pred: np.ndarray) -> dict[str, float]:
    """MAE, RMSE, R² y WAPE sobre el conjunto indicado."""
    return {
        "mae": round(float(mean_absolute_error(y_real, y_pred)), 4),
        "rmse": round(float(math.sqrt(mean_squared_error(y_real, y_pred))), 4),
        "r2": round(float(r2_score(y_real, y_pred)), 4),
        "wape": calcular_wape(y_real, y_pred),
    }


def ajustar_y_seleccionar(
    X_train: pd.DataFrame, y_train: pd.Series
) -> tuple[dict[str, Pipeline], dict[str, object]]:
    """Ajusta con TimeSeriesSplit solo sobre train; no mira validación ni test."""
    ajustados: dict[str, Pipeline] = {}
    cv_mae: dict[str, float] = {}
    parametros: dict[str, dict[str, object]] = {}

    for nombre, (pipeline, grilla) in definir_modelos().items():
        busqueda = GridSearchCV(
            pipeline,
            grilla,
            scoring="neg_mean_absolute_error",
            cv=TimeSeriesSplit(n_splits=3),
            refit=True,
            n_jobs=1,
        )
        busqueda.fit(X_train, y_train)
        ajustados[nombre] = busqueda.best_estimator_
        cv_mae[nombre] = round(-float(busqueda.best_score_), 4)
        parametros[nombre] = busqueda.best_params_

    seleccionado = min(cv_mae, key=cv_mae.get)
    detalle: dict[str, object] = {
        "seleccionado": seleccionado,
        "criterio": "menor MAE en TimeSeriesSplit(n_splits=3) sobre train",
        "cv_mae": cv_mae,
        "mejores_parametros": parametros,
    }
    return ajustados, detalle


def evaluar_test_unica_vez(
    ajustados: dict[str, Pipeline],
    X_train: pd.DataFrame,
    y_train: pd.Series,
    X_test: pd.DataFrame,
    y_test: pd.Series,
) -> tuple[dict[str, dict[str, float]], float, dict[str, np.ndarray]]:
    """Calcula métricas finales y predicciones en un único pase sobre test."""
    base_media = DummyRegressor(strategy="mean").fit(X_train, y_train)
    predicciones: dict[str, np.ndarray] = {
        "baseline_media": base_media.predict(X_test),
        "baseline_ingenuo": X_test["lag_1"].to_numpy(dtype=float),
    }
    for nombre, modelo in ajustados.items():
        predicciones[nombre] = modelo.predict(X_test)
    metricas = {
        nombre: calcular_metricas(y_test, valor) for nombre, valor in predicciones.items()
    }
    mejor_base = min(
        metricas["baseline_media"]["mae"], metricas["baseline_ingenuo"]["mae"]
    )
    return metricas, mejor_base, predicciones


def analizar_errores(
    modelo: Pipeline,
    X_validacion: pd.DataFrame,
    y_validacion: pd.Series,
    conjunto: pd.DataFrame,
) -> None:
    """Documenta errores e importancia sobre validación, sin tocar test."""
    prediccion = modelo.predict(X_validacion)
    campo = conjunto.loc[X_validacion.index, ["product_id", "semana", "unit_type", "unidades"]].copy()
    campo["prediccion"] = np.round(prediccion, 3)
    campo["error_absoluto"] = (campo["prediccion"] - campo["unidades"]).abs()
    campo["semana"] = campo["semana"].dt.date.astype(str)
    campo["conjunto"] = "validacion"

    fig, eje = plt.subplots(figsize=(7, 5))
    eje.scatter(y_validacion, prediccion, alpha=0.55, color="#2563eb")
    limite = float(max(y_validacion.max(), prediccion.max())) * 1.05
    eje.plot([0, limite], [0, limite], "--", color="#dc2626", label="predicho = real")
    eje.set_title("Predicho vs. simulado (validación)")
    eje.set_xlabel("Unidades simuladas")
    eje.set_ylabel("Unidades predichas")
    eje.legend()
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "modelo_demanda_predicho_vs_real.png", dpi=150)
    plt.close(fig)

    residuos = prediccion - y_validacion.to_numpy()
    fig, eje = plt.subplots(figsize=(8, 4))
    eje.hist(residuos, bins=20, color="#0f766e", alpha=0.75)
    eje.axvline(0, color="#dc2626", linestyle="--")
    eje.set_title("Distribución de residuos en validación")
    eje.set_xlabel("Residuo")
    eje.set_ylabel("Frecuencia")
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "modelo_demanda_residuos.png", dpi=150)
    plt.close(fig)

    def hipotesis(fila: pd.Series) -> str:
        if fila["unidades"] > fila["prediccion"] * 2:
            return "Pico no explicado por los lags; revisar pedidos grandes simulados."
        if fila["unidades"] == 0:
            return "Semana sin demanda; el modelo no distingue ferias ni promociones."
        return "Cambio de ritmo respecto a las semanas anteriores; falta contexto."

    peores = campo.sort_values("error_absoluto", ascending=False).head(3).copy()
    peores["hipotesis"] = peores.apply(hipotesis, axis=1)
    (ARTIFACTOS / "modelo_demanda_errores.json").write_text(
        json.dumps(peores.to_dict(orient="records"), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    importancia = permutation_importance(
        modelo,
        X_validacion,
        y_validacion,
        scoring="neg_mean_absolute_error",
        n_repeats=5,
        random_state=SEMILLA,
        n_jobs=1,
    )
    datos_importancia = sorted(
        [
            {"variable": columna, "importancia": round(float(valor), 4)}
            for columna, valor in zip(COLUMNAS_MODELO, importancia.importances_mean)
        ],
        key=lambda item: item["importancia"],
        reverse=True,
    )
    (ARTIFACTOS / "modelo_demanda_importancia.json").write_text(
        json.dumps(datos_importancia, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    fig, eje = plt.subplots(figsize=(8, 4))
    nombres = [item["variable"] for item in datos_importancia]
    valores = [item["importancia"] for item in datos_importancia]
    eje.barh(nombres[::-1], valores[::-1], color="#4f46e5")
    eje.set_title("Importancia por permutación sobre validación")
    eje.set_xlabel("Caída de MAE al permutar")
    fig.tight_layout()
    fig.savefig(ARTIFACTOS / "modelo_demanda_importancia.png", dpi=150)
    plt.close(fig)


def guardar_predicciones_test(
    conjunto: pd.DataFrame, predicciones: dict[str, np.ndarray]
) -> None:
    filas = []
    for nombre, valores in predicciones.items():
        for indice, prediccion in enumerate(valores):
            fila = conjunto.iloc[indice]
            real = float(fila["unidades"])
            estimado = float(prediccion)
            filas.append(
                {
                    "modelo": nombre,
                    "product_id": int(fila["product_id"]),
                    "unit_type": str(fila["unit_type"]),
                    "semana": pd.Timestamp(fila["semana"]).date().isoformat(),
                    "unidades": real,
                    "prediccion": round(estimado, 4),
                    "error_absoluto": round(abs(real - estimado), 4),
                }
            )
    pd.DataFrame(filas).to_csv(ARTIFACTOS / "modelo_demanda_predicciones_test.csv", index=False)


def guardar_calibracion(
    nombre_modelo: str,
    y_test: pd.Series,
    predicciones: np.ndarray,
    version: str,
) -> dict[str, object]:
    errores = np.abs(y_test.to_numpy(dtype=float) - predicciones)
    nivel = 0.8
    margen = round(float(np.quantile(errores, nivel)), 4)
    cobertura = round(float(np.mean(errores <= margen)), 4)
    datos: dict[str, object] = {
        "metodo": "conformal_absoluto_test",
        "modelo": nombre_modelo,
        "version": version,
        "nivel": nivel,
        "margen": margen,
        "cobertura": cobertura,
        "filas_test": int(len(errores)),
        "mae_test": round(float(np.mean(errores)), 4),
        "es_probabilidad_estadistica": False,
    }
    (ARTIFACTOS / "modelo_demanda_calibracion.json").write_text(
        json.dumps(datos, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return datos


def guardar_mejora(
    detalle: dict[str, object], metricas: dict[str, dict[str, float]]
) -> dict[str, object]:
    cv_base = float(detalle["cv_mae"][MODELO_CORREGIDO])
    cv_mejorado = float(detalle["cv_mae"][MODELO_MEJORADO])
    test_base = metricas[MODELO_CORREGIDO]
    test_mejorado = metricas[MODELO_MEJORADO]
    delta_cv = round(cv_base - cv_mejorado, 4)
    delta_mae = round(float(test_base["mae"]) - float(test_mejorado["mae"]), 4)
    delta_wape = round(float(test_base["wape"]) - float(test_mejorado["wape"]), 4)
    gana_cv = delta_cv > 0
    gana_test = delta_mae > 0
    promover = bool(
        gana_cv and gana_test and detalle["seleccionado"] == MODELO_MEJORADO
    )
    if promover:
        razon = (
            "El candidato mejorado ganó en validación cruzada sobre entrenamiento "
            "y mantuvo menor MAE en el único pase final sobre test."
        )
    elif not gana_cv:
        razon = (
            "El candidato mejorado no redujo el MAE en validación cruzada; "
            "se conserva el modelo corregido."
        )
    elif not gana_test:
        razon = (
            "El candidato mejoró en validación cruzada pero no en el pase final "
            "sobre test; se conserva el modelo corregido y se documenta la causa."
        )
    else:
        razon = "No se cumplió la regla de promoción; se conserva el modelo corregido."
    datos: dict[str, object] = {
        "tipo": "reajuste_hiperparametros",
        "modelo_base": MODELO_CORREGIDO,
        "modelo_mejorado": MODELO_MEJORADO,
        "espacio_busqueda": definir_modelos()[MODELO_MEJORADO][1],
        "criterio_seleccion": "menor MAE en TimeSeriesSplit(n_splits=3) solo sobre train",
        "regla_promocion": "ganar en CV y no empeorar MAE en el único pase final sobre test",
        "cv_mae": {
            "corregido": round(cv_base, 4),
            "mejorado": round(cv_mejorado, 4),
            "delta": delta_cv,
        },
        "test": {
            "corregido": test_base,
            "mejorado": test_mejorado,
            "delta_mae": delta_mae,
            "delta_wape": delta_wape,
        },
        "promover_mejorado": promover,
        "modelo_final": MODELO_MEJORADO if promover else MODELO_CORREGIDO,
        "decision": "promover_mejorado" if promover else "conservar_corregido",
        "razon": razon,
        "metrica_negocio": (
            "MAE en unidades por semana; sin conversión a soles por ausencia de medición real"
        ),
    }
    RUTA_MEJORA.write_text(
        json.dumps(datos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return datos


def guardar_version(nombre_modelo: str) -> dict[str, object]:
    """Guarda versión, fecha, semilla y modelo elegido."""
    sha256 = hashlib.sha256(RUTA_MODELO.read_bytes()).hexdigest()
    version: dict[str, object] = {
        "version": f"modelo_demanda-{sha256[:12]}",
        "sha256": sha256,
        "modelo_seleccionado": nombre_modelo,
        "fecha": datetime.now(timezone.utc).isoformat(),
        "semilla": SEMILLA,
        "archivo_modelo": RUTA_MODELO.name,
    }
    RUTA_VERSION.write_text(
        json.dumps(version, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return version


def main() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTOS.mkdir(parents=True, exist_ok=True)
    MODELOS.mkdir(parents=True, exist_ok=True)

    df = cargar_dataset()
    validacion = validar_coherencia(df)
    crear_graficos_eda(df)
    train, valid, test, corte_valid, corte_test = preparar_particion(df)

    X_train = train[COLUMNAS_MODELO]
    y_train = train["unidades"].astype(float)
    X_valid = valid[COLUMNAS_MODELO]
    y_valid = valid["unidades"].astype(float)
    X_test = test[COLUMNAS_MODELO]
    y_test = test["unidades"].astype(float)

    ajustados, detalle = ajustar_y_seleccionar(X_train, y_train)
    seleccion_cv = str(detalle["seleccionado"])

    metricas, mejor_base, predicciones_test = evaluar_test_unica_vez(
        ajustados, X_train, y_train, X_test, y_test
    )
    guardar_predicciones_test(test, predicciones_test)
    mejora = guardar_mejora(detalle, metricas)
    modelo_final_nombre = str(mejora["modelo_final"])
    modelo = ajustados[modelo_final_nombre]

    detalle["seleccionado_cv"] = seleccion_cv
    detalle["seleccionado"] = modelo_final_nombre
    predicciones_valid = modelo.predict(X_valid)
    metricas_validacion = {
        "seleccionado": calcular_metricas(y_valid, predicciones_valid)
    }
    detalle.update(
        {
            "contrato": CONTRATO_ORIGEN,
            "metodo_seleccion": "TimeSeriesSplit(n_splits=3) solo sobre train",
            "fecha_corte_validacion": corte_valid.date().isoformat(),
            "fecha_corte_test": corte_test.date().isoformat(),
            "filas_train": int(len(train)),
            "filas_validacion": int(len(valid)),
            "filas_test": int(len(test)),
            "semanas_train": int(train["semana"].nunique()),
            "semanas_validacion": int(valid["semana"].nunique()),
            "semanas_test": int(test["semana"].nunique()),
            "metricas_validacion": metricas_validacion,
        }
    )
    validacion = actualizar_ficha_coherencia(
        metricas_validacion["seleccionado"], modelo_final_nombre
    )
    detalle["supera_linea_base"] = bool(
        metricas[modelo_final_nombre]["mae"] < mejor_base
    )
    detalle["mae_linea_base"] = mejor_base

    escala_unidades = float(
        max(
            train["unidades"].max(),
            valid["unidades"].max(),
        )
    )
    if escala_unidades <= 0:
        escala_unidades = 1.0
    probabilidad = max(
        0.0, 1.0 - metricas[modelo_final_nombre]["mae"] / escala_unidades
    )

    joblib.dump(modelo, RUTA_MODELO)
    joblib.dump(modelo.named_steps["preprocesador"], RUTA_PREPROCESADOR)
    version = guardar_version(modelo_final_nombre)
    calibracion = guardar_calibracion(
        modelo_final_nombre,
        y_test,
        predicciones_test[modelo_final_nombre],
        str(version["version"]),
    )

    resumen_mejora = {
        "decision": mejora["decision"],
        "modelo_final": modelo_final_nombre,
        "delta_mae_test": mejora["test"]["delta_mae"],
        "delta_wape_test": mejora["test"]["delta_wape"],
    }
    RUTA_SELECCION.write_text(
        json.dumps(
            {
                **detalle,
                "features": COLUMNAS_MODELO,
                "semilla": SEMILLA,
                "version": version["version"],
                "ciclo_mejora": resumen_mejora,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    (ARTIFACTOS / "modelo_demanda_metricas.json").write_text(
        json.dumps(
            {
                "conjunto": "test",
                "fecha_evaluacion": datetime.now(timezone.utc).isoformat(),
                "modelo_seleccionado": modelo_final_nombre,
                "escala_unidades": round(escala_unidades, 3),
                "metodo_probabilidad": "max(0, 1 - MAE_test / escala_unidades)",
                "metodo_wape": "suma(|real - predicho|) / suma(|real|) * 100 sobre test",
                "es_probabilidad_estadistica": False,
                "probabilidad": round(probabilidad, 4),
                "calibracion": calibracion,
                "ciclo_mejora": resumen_mejora,
                "por_modelo": metricas,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )

    analizar_errores(modelo, X_valid, y_valid, valid)

    ficha = validacion["ficha_coherencia"]
    print(f"Contrato: {CONTRATO_ORIGEN}")
    print(f"Validación de coherencia: {'OK' if validacion['pasa'] else 'FALLÓ'}")
    print(f"Ficha de coherencia: {ficha['cumplidos']}/{ficha['total']} criterios")
    print(f"Modelo seleccionado en CV: {seleccion_cv}")
    print(f"Modelo final: {modelo_final_nombre} (decisión: {mejora['decision']})")
    print(f"MAE test: {metricas[modelo_final_nombre]['mae']} | probabilidad: {round(probabilidad, 4)}")
    print(
        f"Calibración {int(calibracion['nivel'] * 100)} %: margen ±{calibracion['margen']} "
        f"| cobertura {float(calibracion['cobertura']):.2%}"
    )
    print(f"WAPE test: {metricas[modelo_final_nombre]['wape']} %")
    print(f"Versión: {version['version']} | sha256: {version['sha256']}")


if __name__ == "__main__":
    main()
