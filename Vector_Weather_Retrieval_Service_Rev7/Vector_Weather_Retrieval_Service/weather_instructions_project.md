# Weather Data Pipeline — Especificación

## Fuente de datos recomendada: National Weather Service API (api.weather.gov)

Se recomienda la NWS API porque:

- Es gratuita, no requiere API key y tiene límites de tasa generosos.
- Devuelve texto narrativo no estructurado — ideal para generar embeddings:
  - `GET /alerts/active?area={state}` → alertas meteorológicas activas, cada una con campos de texto libre `description` e `instruction` (ej. "A Flash Flood Warning means...").
  - `GET /gridpoints/{office}/{x},{y}/forecast` → pronóstico multi-día con un string narrativo `detailedForecast` por período (ej. "Sunny, with a high near 78. Northwest wind around 6 mph.").
  - `GET /gridpoints/{office}/{x},{y}/forecast/hourly` → pronósticos narrativos por hora.
- Al no requerir API key, se puede enfocar el esfuerzo en la lógica de harvesting/vectorización/retrieval en lugar de en la autenticación.

**Fuentes alternativas** (si se busca otro tipo de texto no estructurado): los campos `weather` y `alerts` de OpenWeatherMap, o los productos de discusión de texto del NOAA Climate Prediction Center (https://www.cpc.ncep.noaa.gov). Elegir una sola fuente y justificar la elección en el README — no mezclar fuentes salvo que se busque crédito extra por un pipeline multi-fuente.

---

## Parte 1 — Harvest (Ingestión)

Construir un módulo cliente (basado en `massive_client.py`), por ejemplo `weather_client.py`, que:

1. Dado un listado de ubicaciones (ciudad/estado, o pares lat/lon), resuelva cada una a un grid point de NWS vía `GET /points/{lat},{lon}`.
2. Obtenga alertas activas y discusiones de pronóstico para cada ubicación.
3. Normalice cada ítem en un registro de documento con al menos:
   - `id` (clave estable de deduplicación — ej. el campo `id` de la alerta, o un hash de ubicación + `issued_at` para pronósticos)
   - `location` (ciudad/estado o lat/lon)
   - `source_type` (`"alert"` o `"forecast"`)
   - `headline` / `event` (ej. "Flash Flood Warning")
   - `narrative_text` (el texto libre a embeber — `description`, `instruction`, o `detailedForecast`)
   - `issued_at` / `effective_at` (timestamp)
   - `payload` (JSON crudo, para trazabilidad)
   - `synced_at`
4. Escriba estos registros en una nueva tabla de Lakebase, ej. `weather_documents`, siguiendo el mismo patrón de conexión que `lakebase.py` (context manager `get_connection()`, `psycopg2` + `RealDictCursor`).

Agregar un endpoint Flask para disparar esto:

```
POST /weather/sync
Body: {"locations": ["Chicago, IL", "Austin, TX"], "limit": 50}
```

Debe comportarse como `/news/sync`: fetch, normalizar, y hacer upsert en `weather_documents`, retornando un conteo de documentos sincronizados.

---

## Parte 2 — Vectorize (Pipeline de Embeddings)

Construir un script de ingesta en Python (basado en `notebooks/ingest_ticker_news_embeddings.py`, pero como un script/notebook plano usando `psycopg2` — **no usar** `spark.write.jdbc`, que no funciona de forma confiable contra Lakebase en este entorno) que:

1. Lea filas sin embeddings de `weather_documents` vía `psycopg2` (usando el mismo helper `get_connection()` de `lakebase.py`).
2. Fragmente (`chunk`) el `narrative_text` de documentos que superen el tamaño de chunk elegido (reutilizar el patrón de ventana deslizante: `CHUNK_SIZE=800`, `CHUNK_OVERLAP=100`, o justificar valores propios — la mayoría del texto de NWS es corto, así que el chunking puede importar solo para texto combinado de alerta + instrucción).
3. Genere embeddings de cada chunk usando `sentence-transformers/all-MiniLM-L6-v2` (384 dimensiones) — usar el mismo modelo que el pipeline de noticias existente para mantener compatibilidad/consultabilidad con las mismas convenciones de operador de distancia. (Si se elige otro modelo, documentar la dimensionalidad y actualizar el esquema en consecuencia.)
4. Escriba los embeddings en una nueva tabla, ej. `weather_embeddings`:
   ```
   id, document_id (FK a weather_documents.id), chunk_index, chunk_text,
   embedding vector(384), model_name, created_at
   ```
   Escribir vía `psycopg2` — usar `execute_values` (de `psycopg2.extras`) o sentencias `INSERT ... ON CONFLICT` por lotes para un throughput razonable. Convertir el embedding a `%s::vector` en el SQL (pasando el embedding como lista de Python/array stringificado; el adaptador de `psycopg2` + `pgvector` se encarga del cast) en lugar de depender del truco `stringtype=unspecified` de JDBC de Spark, ya que las escrituras JDBC de Spark no están soportadas contra esta instancia de Lakebase.
5. Si se necesita procesamiento distribuido/paralelo para lotes grandes, usar Python plano (ej. `concurrent.futures.ThreadPoolExecutor`) o simplemente hacer batching de los inserts de `psycopg2` — no recurrir a Spark para la ruta de escritura.

Se debe crear la tabla `weather_embeddings` con una columna `vector(384)` apropiada (requiere la extensión `pgvector`, ya habilitada en esta instancia de Lakebase) y un índice adecuado (ej. `CREATE INDEX ... USING hnsw (embedding vector_cosine_ops)` o `ivfflat`) para el rendimiento de retrieval.

---

## Parte 3 — Retrieve (API REST)

Agregar un nuevo endpoint a `app.py`:

```
POST /weather/search
Body: {"query": "risk of flooding near rivers", "top_k": 5}
```

Este endpoint debe:

1. Generar el embedding del query string usando el mismo modelo usado en la ingesta (cargado una sola vez a nivel de módulo/app, no por request).
2. Ejecutar una búsqueda de similitud coseno contra `weather_embeddings` usando el operador `<=>` de `pgvector`, vía `psycopg2`:

```sql
SELECT d.id, d.location, d.headline, d.narrative_text, e.chunk_text,
       1 - (e.embedding <=> %s::vector) AS similarity
FROM weather_embeddings e
JOIN weather_documents d ON d.id = e.document_id
ORDER BY e.embedding <=> %s::vector
LIMIT %s;
```

3. Retornar los `top_k` mejores matches en JSON, cada uno con `location`, `headline`, `chunk_text`, y `similarity` score.

**Casos borde a manejar:** tabla `weather_embeddings` vacía (aún no se sincronizaron datos), query malformado/faltante, límites de `top_k` (acotar a un rango, ej. 1–20).

---

## Entregables

- `weather_client.py` — cliente de la NWS API (o la fuente elegida).
- `app.py` actualizado con `POST /weather/sync` y `POST /weather/search`.
- `lakebase.py` actualizado (o un nuevo módulo) con el DDL/migración para `weather_documents` y `weather_embeddings`.
- Un script de ingesta de embeddings basado en `psycopg2` (`notebooks/ingest_weather_embeddings.py` o equivalente).
- Un `README_WEATHER.md` breve (o una sección en el README principal) explicando:
  - Qué fuente de datos se eligió y por qué.
  - Decisiones de esquema (columnas, parámetros de chunking, modelo/dimensiones de embedding).
  - Cómo correr el pipeline sync → embed → search de punta a punta.
  - Limitaciones conocidas o mejoras a futuro.

---

## Metas adicionales (opcional, crédito extra)

- Agregar una variante `GET /weather/search?query=...` que también retorne un resumen en lenguaje natural generado por LLM de los mejores resultados (RAG básico).
- Deduplicar/hacer upsert por `id` para que re-ejecutar `/weather/sync` no genere filas duplicadas.
- Agregar un Databricks Job programado (o un cron simple) que re-sincronice alertas cada N minutos.
- Combinar dos fuentes de datos (ej. alertas + discusiones de pronóstico) y permitir que el retrieval filtre por `source_type`.
- Agregar un benchmark de `CREATE INDEX ... USING hnsw` comparando la latencia de queries con y sin el índice.
