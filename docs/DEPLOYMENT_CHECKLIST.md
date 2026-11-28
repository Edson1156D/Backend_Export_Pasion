# Checklist de despliegue

## Antes de desplegar

- [ ] Usar Python 3.12+ y ejecutar `pip install -r requirements.txt`.
- [ ] Configurar `DATABASE_URL` únicamente mediante variables de entorno o un gestor de secretos; nunca incluirla en el repositorio.
- [ ] Generar un `SECRET_KEY` nuevo y privado para el entorno.
- [ ] Confirmar `JWT_ALGORITHM` y `JWT_EXPIRE_MINUTES`.
- [ ] Definir `CORS_ORIGINS` con los orígenes exactos del frontend, sin usar comodines.
- [ ] Confirmar que `.env` y cualquier archivo con secretos quedan fuera del artefacto y del control de versiones.
- [ ] Definir `MODELO_HOME=./modelo_demanda` y verificar que `modelo_demanda/models/modelo_demanda.joblib` exista en el repo desplegado.
- [x] Migración `20261127_0003` aplicada: tabla `predicciones_log` creada y verificada el 2026-11-27.
- [ ] Confirmar que `modelo_demanda/artifacts/modelo_demanda_predicciones.jsonl` es escribible; el JSONL es espejo local y la BD es el registro principal.
- [x] Artefacto `modelo_demanda/artifacts/modelo_demanda_calibracion.json` generado con nivel `0.8`, margen `1.6063` y cobertura `38/48`.
- [ ] Revisar una copia de seguridad antes de ejecutar `alembic upgrade head`.
- [ ] Ejecutar las migraciones desde una versión conocida y verificar su estado.
- [ ] Ejecutar `python -m scripts.verificar_consistencia` después de migrar.
- [ ] Ejecutar `pytest` en CI o en el entorno de validación.
- [x] Matriz funcional y Plan B de degradación documentados en la Sección 4.1 y el Anexo D.

## Supabase y pooler

- [ ] Usar el pooler de sesión de Supabase (puerto `5432`) con la URL `postgresql+asyncpg://...` cuando se requieran transacciones normales.
- [ ] Si se usa el pooler transaccional (puerto `6543`), configurar el engine con `statement_cache_size=0` y validar Alembic y concurrencia en ese entorno.
- [ ] No pegar URLs con contraseña en issues, logs, documentación ni comandos compartidos.
- [ ] Verificar que la red del servicio permite conectarse al host de Supabase.
- [ ] Confirmar backups y un procedimiento probado de restauración.

## Arranque y operación

- [ ] Ejecutar `alembic upgrade head` antes de iniciar la nueva versión.
- [ ] Iniciar con un servidor ASGI, por ejemplo: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- [ ] Exponer HTTPS mediante el proxy o balanceador de la plataforma.
- [ ] Configurar reinicio automático y un número adecuado de workers según la capacidad de la base de datos.
- [ ] Recoger logs sin cuerpos de requests, tokens ni contraseñas.
- [ ] Vigilar respuestas 5xx, latencia, conexiones agotadas y fallos de migración.

## Smoke test posterior

- [ ] Abrir `/docs` y `/openapi.json`.
- [ ] Iniciar sesión con una cuenta de prueba de cada rol.
- [ ] Verificar que CORS permite al frontend autorizado y rechaza orígenes no autorizados.
- [ ] Crear o consultar un producto de prueba según el entorno.
- [ ] Ejecutar `python -m scripts.verificar_consistencia`.

## Plataforma elegida

- [ ] Frontend: Vercel con Node 20.9+ y `NEXT_PUBLIC_API_URL=https://<backend-render>/api/v1` definida antes del build.
- [ ] Backend: Render con Python 3.12, build `pip install -r requirements.txt` y start `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
- [ ] Render: un worker inicialmente, porque la caché de pronósticos es por proceso.
- [ ] Render: `CORS_ORIGINS` solo con el dominio exacto de Vercel; cambiar la URL del API requiere redeploy del frontend.
- [ ] Base de datos: Supabase con pooler de sesión y `DATABASE_URL` como secreto de Render.
- [ ] Crear un usuario `ADMIN` real en la BD desplegada: no existe seed humano y `sistema@internal.invalid` no es usable.
