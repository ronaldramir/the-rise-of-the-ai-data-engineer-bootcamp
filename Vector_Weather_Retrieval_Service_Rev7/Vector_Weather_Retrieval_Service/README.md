# Weather Retrieval Service

Servicio de búsqueda vectorial de datos meteorológicos usando embeddings semánticos. Implementa un pipeline completo de ingestión → vectorización → retrieval sobre datos narrativos del National Weather Service.

## 📊 Fuente de Datos

**National Weather Service API (api.weather.gov)**

### ¿Por qué NWS API?

Elegimos la API del National Weather Service por las siguientes razones:

* **Gratuita y sin autenticación** - No requiere API key, permitiendo enfocarnos en la lógica de harvesting/vectorización/retrieval en lugar de gestión de credenciales
* **Texto narrativo rico y no estructurado** - Ideal para generar embeddings:
  * **Alertas meteorológicas** (`/alerts/active?area={state}`) con campos `description` e `instruction` en texto libre (ej. "A Flash Flood Warning means...")
  * **Pronósticos detallados** (`/gridpoints/{office}/{x},{y}/forecast`) con narrativas multi-día en `detailedForecast` (ej. "Sunny, with a high near 78. Northwest wind around 6 mph.")
* **Cobertura completa de EE.UU.** - Datos confiables y actualizados del gobierno federal
* **Rate limits generosos** - Permite experimentación sin preocupaciones
* **Sin restricciones de uso** - API pública diseñada para aplicaciones de terceros

### Endpoints utilizados

```
GET /points/{lat},{lon}              → Resolución de coordenadas a grid points
GET /alerts/active?area={state}      → Alertas meteorológicas activas
GET /gridpoints/{office}/{x},{y}/forecast → Pronósticos narrativos detallados
```

## 🏗️ Arquitectura

### Pipeline de 3 Etapas

```
┌────────────────────────────────────────┐      ┌─────────────┐
│   Harvest + Vectorize (Auto)        │  →   │  Retrieve   │
│ (NWS API → Docs → Embeddings)      │      │ (Cosine)    │
└────────────────────────────────────────┘      └─────────────┘
     ↓                                              ↓
  weather_documents +   weather_embeddings    Vector Search API
```

### Esquema de Base de Datos (Lakebase Postgres)

#### Tabla: `weather_documents`

Almacena los datos crudos sincronizados desde NWS API.

```sql
CREATE TABLE weather_documents (
    id TEXT PRIMARY KEY,              -- Hash SHA-256 estable para deduplicación
    location TEXT NOT NULL,           -- "Seattle, WA" o "41.8781, -87.6298"
    source_type TEXT NOT NULL,        -- 'alert' | 'forecast'
    headline TEXT,                    -- "Flash Flood Warning" | "Today"
    narrative_text TEXT NOT NULL,     -- Texto completo para embeddings
    issued_at TIMESTAMPTZ NOT NULL,   -- Timestamp de emisión del documento
    payload JSONB,                    -- JSON crudo de NWS API (trazabilidad)
    synced_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Índices para consultas comunes
CREATE INDEX idx_weather_documents_location ON weather_documents(location);
CREATE INDEX idx_weather_documents_source_type ON weather_documents(source_type);
CREATE INDEX idx_weather_documents_issued_at ON weather_documents(issued_at DESC);
```

**Estrategia de deduplicación:**
* `id` se genera como `SHA-256(location|source_type|issued_at|headline)[:32]`
* Garantiza que re-sincronizaciones no creen duplicados
* Los upserts usan `ON CONFLICT (id) DO UPDATE`
* **💡 Mejora potencial:** Para forecasts, considerar derivar `issued_at` desde `properties.updated` del response de NWS en lugar de usar `NOW()`, para generar IDs más estables y evitar duplicados en re-syncs del mismo forecast

#### Tabla: `weather_embeddings`

Almacena los chunks vectorizados para búsqueda semántica.

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE weather_embeddings (
    id SERIAL PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES weather_documents(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    chunk_text TEXT NOT NULL,
    embedding vector(384) NOT NULL,   -- Vector de 384 dimensiones
    model_name TEXT NOT NULL DEFAULT 'sentence-transformers/all-MiniLM-L6-v2',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE(document_id, chunk_index)
);

-- Índice HNSW para búsqueda vectorial eficiente
CREATE INDEX idx_weather_embeddings_vector 
    ON weather_embeddings USING hnsw (embedding vector_cosine_ops);
```

**Decisiones de diseño:**

* **Modelo de embeddings:** `sentence-transformers/all-MiniLM-L6-v2`
  * Dimensionalidad: **384**
  * Rápido y eficiente para búsqueda semántica
  * Balance óptimo entre calidad y velocidad
  * ~80MB de tamaño del modelo

* **Chunking:** Ventana deslizante (sliding window)
  * `CHUNK_SIZE = 800` caracteres
  * `CHUNK_OVERLAP = 100` caracteres
  * **Justificación:** La mayoría del texto de NWS es corto (~200-600 chars), pero alertas combinadas (description + instruction) pueden superar 1000 chars. El overlap preserva contexto en límites de chunk.

* **Índice vectorial:** HNSW (Hierarchical Navigable Small World)
  * Operador: `vector_cosine_ops` (similitud coseno)
  * Búsquedas rápidas incluso con miles de embeddings
  * Trade-off: construcción lenta, búsqueda ultra-rápida

* **Estrategia de escritura: psycopg2 directo (NO Spark JDBC)**
  * **⚠️ Restricción de plataforma (cohort constraint):** Esta instancia de Lakebase **no soporta escrituras vía Spark JDBC** (`spark.write.jdbc`)
  * **Única solución viable:** Uso exclusivo de `psycopg2` con conexiones directas a Postgres
  * Escrituras batch usan `psycopg2.extras.execute_values` para throughput eficiente
  * Cast explícito de embeddings: `%s::vector` en lugar del truco JDBC `stringtype=unspecified`
  * **Resultado:** Pipeline completamente funcional sin depender de Spark para I/O a Lakebase
  * Esta decisión está **dictada por las capacidades del cohort actual de Lakebase**, no es una elección arquitectural

### Generación de Embeddings: Automática por Defecto

El proyecto **genera embeddings automáticamente** durante la sincronización. Adicionalmente, ofrece un script batch opcional para casos especiales:

#### 1. **Automático (Predeterminado)** - Integrado en `/weather/sync`

* **Comportamiento:** Cada vez que `/weather/sync` inserta un nuevo documento, **automáticamente genera sus embeddings**
* **Cómo funciona:**
  1. Upsert en `weather_documents`
  2. `app.py` inmediatamente genera embeddings para ese documento
  3. Escribe los chunks + embeddings a `weather_embeddings`
* **Ventaja:** Zero-lag — los documentos son **searchables inmediatamente** después del sync
* **Trade-off:** Añade ~1-2 segundos por documento a la latencia del endpoint
* **Caso de uso:** **Flujo de producción estándar** — sincronizaciones regulares (<50 docs)

#### 2. **Batch (Script Opcional)** - `ingest_weather_embeddings.py`

* **Cuándo usar:** Backfilling masivo, re-embedding con nuevo modelo, o procesamiento diferido
* **Cómo funciona:**
  1. Lee documentos sin embeddings (`LEFT JOIN ... IS NULL`)
  2. Procesa en batches (default: 100 documentos)
  3. Escribe embeddings usando `execute_values` batch insert
* **Ventaja:** Más eficiente para volúmenes grandes (cientos o miles de documentos)
* **Caso de uso:** Migraciones, cambio de modelo de embeddings, o backfills históricos

**⚠️ Nota:** El script batch es **opcional** — el flujo estándar de `/weather/sync` ya incluye embeddings automáticos.

## 🚀 Uso del Pipeline

### Prerrequisitos

1. **Lakebase Postgres instance** configurada y corriendo
2. **Secret** almacenado: `weather-database/lakebase-url`
3. **Dependencias instaladas** (ver `requirements.txt`)

### Pipeline End-to-End

#### **Paso 1: Harvest - Sincronizar datos de NWS**

```bash
# Endpoint REST
POST https://<app-url>/weather/sync
Content-Type: application/json

{
  "locations": [
    {"lat": 47.6062, "lon": -122.3321, "city": "Seattle", "state": "WA"},
    {"lat": 41.8781, "lon": -87.6298, "city": "Chicago", "state": "IL"},
    {"city": "Austin", "state": "TX"}  // Auto-geocoding si falta lat/lon
  ],
  "include_alerts": true,
  "include_forecasts": true,
  "limit": 50
}
```

**Respuesta:**
```json
{
  "synced": 24,
  "documents": [
    {"id": "a3f4...", "location": "Seattle, WA", "source_type": "alert", "headline": "Wind Advisory"},
    {"id": "b8c2...", "location": "Seattle, WA", "source_type": "forecast", "headline": "Tonight"}
  ]
}
```

**Qué hace este paso:**
* Resuelve coordenadas (geocoding si es necesario)
* Convierte lat/lon a NWS grid points
* Fetch alertas activas por estado
* Fetch pronósticos narrativos por ubicación
* Upsert en `weather_documents` (deduplica por ID)
* **✅ Auto-genera embeddings inmediatamente** (los documentos son searchables al instante)

#### **Paso 2 (OPCIONAL): Vectorize - Backfilling masivo**

**⚠️ Este paso es OPCIONAL** - `/weather/sync` ya generó embeddings automáticamente. Solo usa este script para backfilling histórico o re-embedding con nuevo modelo.

```bash
# Desde un notebook o terminal con acceso a Lakebase
python ingest_weather_embeddings.py --batch-size 100 --limit 500
```

**Parámetros:**
* `--batch-size`: Documentos a procesar por lote (default: 100)
* `--limit`: Máximo de documentos a procesar (default: todos los pendientes)

**Salida:**
```
2026-01-08 14:23:15 [INFO] Loading embedding model: sentence-transformers/all-MiniLM-L6-v2
2026-01-08 14:23:18 [INFO] Model loaded (dimension: 384)
2026-01-08 14:23:18 [INFO] Fetching documents without embeddings (limit: 500)
2026-01-08 14:23:19 [INFO] Found 127 documents to process
2026-01-08 14:23:19 [INFO] Processing batch 1 (100 documents)
2026-01-08 14:23:35 [INFO] Inserted 318 embedding rows
2026-01-08 14:23:35 [INFO] Processing batch 2 (27 documents)
2026-01-08 14:23:38 [INFO] Inserted 89 embedding rows
2026-01-08 14:23:38 [INFO] Processing complete: {'documents_processed': 127, 'embeddings_created': 407, 'elapsed_seconds': 20.4}
```

**Qué hace este paso:**
* Lee documentos sin embeddings desde `weather_documents`
* Fragmenta `narrative_text` en chunks (800/100)
* Genera embeddings con `all-MiniLM-L6-v2`
* Inserta en `weather_embeddings` con batch upserts

#### **Paso 3: Retrieve - Búsqueda vectorial**

```bash
POST https://<app-url>/weather/search
Content-Type: application/json

{
  "query": "risk of flooding near rivers",
  "top_k": 5
}
```

**Respuesta:**
```json
{
  "results": [
    {
      "document_id": "a3f4e892...",
      "location": "Seattle, WA",
      "headline": "Flash Flood Warning",
      "chunk_text": "A Flash Flood Warning means flooding is imminent or occurring. Move to higher ground immediately. Do not attempt to cross flooded roads...",
      "similarity": 0.8234
    },
    {
      "document_id": "b8c2d...",
      "location": "Portland, OR",
      "headline": "Flood Watch",
      "chunk_text": "Rivers in the area may rise rapidly due to heavy rainfall. Monitor local conditions and be prepared to evacuate...",
      "similarity": 0.7891
    }
  ],
  "query_time_ms": 12.3
}
```

**Qué hace este paso:**
* Genera embedding del query con el mismo modelo
* Ejecuta búsqueda coseno: `ORDER BY embedding <=> query_vector`
* Índice HNSW acelera la búsqueda
* Retorna top_k matches con metadata del documento

### Ejemplo Completo: Caso de Uso

```python
import requests

BASE_URL = "https://your-app.databricks.com"

# 1. Sincronizar datos para la costa oeste (embeddings auto-generados)
response = requests.post(f"{BASE_URL}/weather/sync", json={
    "locations": [
        {"city": "Seattle", "state": "WA"},
        {"city": "Portland", "state": "OR"},
        {"city": "San Francisco", "state": "CA"}
    ]
})
print(f"Synced {response.json()['synced']} documents")
print(f"Embeddings generated: {response.json()['embeddings_generated']}")

# 2. Buscar condiciones peligrosas (documentos ya son searchables)
response = requests.post(f"{BASE_URL}/weather/search", json={
    "query": "dangerous driving conditions ice snow",
    "top_k": 3
})

for result in response.json()["results"]:
    print(f"{result['location']}: {result['headline']} (similarity: {result['similarity']:.3f})")
```

## 📡 API Endpoints

### `GET /healthz`

Health check del servicio y base de datos.

**Respuesta:**
```json
{"status": "healthy", "database": "connected"}
```

### `GET /stats`

Estadísticas de la base de datos.

**Respuesta:**
```json
{"documents": 324, "embeddings": 1129}
```

### `POST /weather/sync`

Sincroniza datos del NWS API.

**Body:**
```json
{
  "locations": [{"lat": 47.6062, "lon": -122.3321}],
  "include_alerts": true,
  "include_forecasts": true,
  "limit": 50
}
```

**Códigos de respuesta:**
* `200` - Sincronización exitosa
* `400` - Body inválido o falta `locations`
* `500` - Error de API o base de datos

### `POST /weather/search`

Búsqueda vectorial semántica.

**Body:**
```json
{"query": "severe thunderstorms", "top_k": 5}
```

**Parámetros:**
* `query` (requerido): Texto de búsqueda
* `top_k` (opcional): Número de resultados (default: 5, max: 20)

**Códigos de respuesta:**
* `200` - Búsqueda exitosa
* `400` - Falta `query` o `top_k` inválido
* `500` - Error de base de datos o modelo

## 🔧 Deployment

Ver [`DEPLOYMENT.md`](DEPLOYMENT.md) para instrucciones completas de deployment como Databricks App.

**Resumen:**
1. Crear Git folder en Databricks workspace
2. Crear Databricks App apuntando al folder
3. Databricks automáticamente:
   * Lee `app.yaml` para configuración
   * Instala dependencias de `requirements.txt`
   * Carga variables de entorno (secrets)
   * Inicia Flask app con `python app.py`

## ⚠️ Limitaciones Conocidas

### Cobertura geográfica
* **Solo EE.UU.** - La NWS API solo cubre territorio estadounidense
* Coordenadas fuera de EE.UU. fallarán en el paso de resolución de grid point
* **Solución potencial:** Integrar APIs internacionales (OpenWeatherMap, MeteoAlarm EU)

### Pipeline de embeddings
* **Modo automático activado por defecto:** `/weather/sync` genera embeddings on-the-fly — los documentos son searchables inmediatamente
* **Script batch opcional:** `ingest_weather_embeddings.py` disponible para backfilling masivo, re-embedding con nuevo modelo, o migraciones
* **Nota:** El modo automático añade latencia (~1-2 seg/doc). Para sincronizaciones masivas (>100 docs), considerar deshabilitar auto-embedding en `app.py` y usar el script batch con un Databricks Job programado

### Capacidades de búsqueda
* **Sin filtros temporales** - No se puede limitar búsqueda a "últimas 24 horas"
* **Sin filtros geográficos** - No se puede restringir a "solo Seattle"
* **Solución potencial:** Agregar parámetros `location_filter` y `date_range` al endpoint `/weather/search`

### Rendimiento
* **Carga inicial del modelo** - Primera request toma ~2 minutos mientras descarga `all-MiniLM-L6-v2`
* **Búsquedas con tabla vacía** - Retorna array vacío sin error explícito
* El índice HNSW se construye en tiempo de creación (lento para inserts masivos)

### Rate limiting
* **NWS API tiene límites** - Exceso de requests puede resultar en HTTP 429
* Sin implementación de rate limiting local
* **Solución:** Agregar retry con backoff exponencial en `weather_client.py`

## 🚀 Mejoras Futuras

### Prioridad Alta
1. ~~**Job programado** para embeddings automáticos~~ ✅ **COMPLETADO** (ver `scheduled_weather_sync`)
2. ~~**Filtros en búsqueda** (ubicación, fecha, tipo de fuente)~~ ✅ **LOCATION FILTER COMPLETADO**
3. **Paginación** en endpoint de búsqueda
4. ~~**RAG básico** - Endpoint que retorne resumen LLM de resultados~~ ✅ **COMPLETADO** (LLM summary con Foundation Model)

### Prioridad Media
5. **Multi-fuente** - Agregar OpenWeatherMap o Climate Prediction Center
6. **Métricas** - Latencia de queries, tasa de sincronización
7. **Cache** - Cachear embeddings de queries frecuentes
8. **UI mejorada** - Dashboard con mapas y visualizaciones

### Prioridad Baja
9. **Benchmarks de índices** - Comparar HNSW vs IVFFlat
10. **Modelos alternativos** - Probar `intfloat/e5-small-v2` o `BAAI/bge-small-en-v1.5`
11. **Chunking semántico** - Dividir por oraciones en lugar de caracteres
12. **Deduplicación avanzada** - Detectar alertas sustancialmente similares


## ⭐ Funcionalidades Extra - Créditos Extra

Este proyecto implementa **8 funcionalidades adicionales** más allá de los requerimientos core:

✅ **1. RAG con LLM Summary** - Foundation Model integration (`databricks-meta-llama-3-3-70b-instruct`)  
✅ **2. Location Filtering** - Búsqueda refinada por ubicación geográfica  
✅ **3. UI Web Mejorada** - Two-column responsive design con AI summary sticky  
✅ **4. Job Programado** - Sincronización automática diaria (`scheduled_weather_sync`)  
✅ **5. Embeddings On-the-Fly** - Generación automática durante sync (zero-lag)  
✅ **6. Databricks App Deployment** - Production-ready con `app.yaml` y secrets  
✅ **7. Geocoding Automático** - City/state → lat/lon con Census Bureau API  
✅ **8. Suite de Notebooks** - 4 notebooks de utilidades (Setup, Testing, Reset, Sync)  

**📄 Ver detalles completos en:** [`EXTRA_FEATURES.md`](EXTRA_FEATURES.md)

---

## 📚 Referencias

* **NWS API Docs:** https://www.weather.gov/documentation/services-web-api
* **pgvector:** https://github.com/pgvector/pgvector
* **Sentence Transformers:** https://www.sbert.net/
* **Lakebase Postgres:** https://docs.databricks.com/en/lakebase/index.html

## 📄 Licencia

Proyecto educativo - Databricks Lakebase Weather Pipeline.

---

**Versión:** 1.0  
**Última actualización:** Enero 2026  
**Autor:** Ronald Ramir