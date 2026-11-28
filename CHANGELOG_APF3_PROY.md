# CHANGELOG APF3 → PROY

Este archivo consolida la tabla de corrección de APF3 y el registro de cambios de PROY exigidos por la consigna. La tabla se reproduce también en el informe final.

## Corrección de APF3

| Observación de retroalimentación | Corrección aplicada en PROY | Evidencia técnica | Estado |
|---|---|---|---|
| Métricas no reproducibles sin respaldo de código. | Scripts modulares de preparación, entrenamiento y evaluación con semilla fija 42, generando el mismo MAE y hash SHA-256. | `modelo_demanda/scripts/modelo_demanda_entrenar.py`, `modelo_demanda/artifacts/modelo_demanda_metricas.json`, `modelo_demanda/models/modelo_demanda_version.json`. | Hecho |
| Variable objetivo contradictoria (unidades vs. soles). | Definición única de demanda semanal por SKU en su unidad física (unidad o kilogramo). | `app/ml/contrato_modelo.py`, `modelo_demanda/data/modelo_demanda_entrada_ejemplo.json`, Anexo B del informe. | Parcial |
| Ausencia de CSV trazable y ficha de coherencia. | Exportación de dataset CSV con columna `origen` y script validador de coherencia. | `modelo_demanda/data/modelo_demanda_dataset.csv`, `modelo_demanda/artifacts/modelo_demanda_validacion.json`: 7/7 criterios y 0/30 registros reales. | Hecho |
| Simulación de datos sin parámetros documentados. | Generador sintético parametrizado con semilla fija y reglas explícitas en código. | `modelo_demanda/scripts/modelo_demanda_preparar_dataset.py`, 312 filas y `modelo_demanda/data/modelo_demanda_resumen.json`. | Hecho |
| Ausencia total de visualizaciones analíticas. | Generación de gráficos EDA, predicho vs. simulado y análisis de residuos. | `modelo_demanda/artifacts/eda_serie_semanal.png`, `modelo_demanda_predicho_vs_real.png`, `modelo_demanda_residuos.png`. | Hecho |
| Importancia de variables sobre campos inexistentes. | Cálculo de importancia por permutación ejecutado sobre el pipeline entrenado. | `modelo_demanda/artifacts/modelo_demanda_importancia.json`, media móvil de 4 semanas = 0.7357. | Hecho |
| Contrato de integración con ruta inexistente. | Alineación del endpoint con la ruta real `POST /api/v1/analitica/modelo/predecir`. | `docs/ENDPOINTS_DISPONIBLES.md`, Swagger `/docs`; captura D1 pendiente de incorporar en el informe. | Parcial |
| Falta de registro (log) persistente de inferencias. | Almacenamiento de entrada, salida, versión, probabilidad y marca temporal por cada consulta. | Migración `20261127_0003_predicciones_log.py`, tabla `predicciones_log`, `app/modelo/predicciones.py`; espejo JSONL ignorado por Git. | Hecho |
| Ausencia de artefacto de modelo exportado. | Serialización del pipeline completo en formato `.joblib` con metadatos de versión y SHA-256. | `modelo_demanda/models/modelo_demanda.joblib`, `modelo_demanda_version.json`. | Hecho |
| Doble contabilización de beneficios operativos. | Atribución de las 14 h/mes de digitación al MVP; el modelo ML se evalúa solo por métricas de demanda y riesgo de stock, sin atribuir quiebres evitados. | Sección 4.2 del informe: 7/30 en riesgo, tiempo técnico simulado y ahorro atribuible no medible. | Hecho |
| Cita desactualizada de normativa de datos personales. | Actualización al Reglamento de la Ley N.° 29733 aprobado por D.S. N.° 016-2024-JUS e incorporación de Ley N.° 31814, D.S. N.° 115-2025-PCM, Ley N.° 30096 y Ley N.° 28015. | Sección 5.5 del informe y Tabla 9 de matriz normativa. | Hecho |
| Tabla comparativa de modelos armada manualmente. | Generación automatizada de tabla de métricas mediante script de evaluación. | `modelo_demanda/artifacts/modelo_demanda_predicciones_test.csv` y campo `metodo_wape` en `modelo_demanda_metricas.json`. | Hecho |

## Cambios APF3 → PROY

### 1. Corrección del modelo base

- Partición cronológica fija: 70 % entrenamiento, 15 % validación y 15 % prueba, con `random_state = 42`.
- Preprocesamiento encapsulado en `Pipeline` de scikit-learn y ajustado solo con el conjunto de entrenamiento.
- Línea base explícita: media histórica y predictor ingenuo.
- Dataset final de 312 filas simuladas con columna `origen`; ficha de coherencia re-ejecutada en código con 7/7 criterios.
- Variable objetivo única: demanda semanal por SKU en su unidad nativa (`UNIDAD` o `KILOGRAMO`).

### 2. Ciclo de mejora y decisión

- Línea de mejora ejecutada: reajuste de hiperparámetros con `TimeSeriesSplit` de tres particiones aplicado solo sobre entrenamiento.
- Espacio de búsqueda: `n_estimators ∈ {160, 240}`, `max_depth ∈ {6, 8, 12}`, `min_samples_leaf ∈ {1, 3, 5}` y `max_features ∈ {sqrt, 1.0}`.
- En validación cruzada, el candidato mejoró MAE de 1.6291 a 1.5389; en el pase final de test empeoró de 1.2878 a 1.3027.
- Decisión final: conservar el modelo corregido `modelo_demanda-87971231c141`, porque el conjunto de prueba tiene 48 filas, el generador incluye ruido y no existe calendario ferial real.

### 3. Integración del modelo al MVP

- Endpoint real: `POST /api/v1/analitica/modelo/predecir`, protegido con JWT y rol `ADMIN`.
- Contrato JSON de entrada y salida documentado en `docs/ENDPOINTS_DISPONIBLES.md` y `app/esquemas/analitica.py`.
- Resultado explicado en la interfaz con intervalo calibrado al 80 % y etiqueta explícita de origen simulado.
- Degradación controlada: validaciones 400/401/403/422/503 y Plan B de promedio móvil manual.

### 4. Trazabilidad y gobierno

- Cada predicción queda registrada en `predicciones_log` con entrada, salida, probabilidad, versión y fecha; el espejo JSONL se ignora en Git.
- Calibración conformal absoluta: margen 1.6063 y cobertura observada 38/48 en el test reservado.
- Indicadores operativos añadidos: riesgo de quiebre (`7/30 = 23.33 %`) y tiempo de consolidación como proxy técnico.
- Política de reentrenamiento y retención documentada en la Sección 5.3 del informe, sujeta a aprobación de la MiPYME.
- Sin registros reales: `0/30` declarados; no se atribuyen ahorros, quiebres evitados ni beneficios monetarios no medidos.

### 5. Estado de la corrección

- Iteración 1: `7/7` criterios de coherencia ejecutados en código.
- Iteración 2: corrección de contrato, logs, calibración y degradación cerrada en backend y frontend local.
- Pendiente externo: captura D1 de Swagger desplegado, acta/captura del Anexo C y credenciales de prueba definitivas.
