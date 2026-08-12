# Weather Retrieval Service - Databricks App Deployment

Guía completa para desplegar el Weather Retrieval Service como una **Databricks App**.

## 📋 Requisitos Previos

✅ Ya completados en este proyecto:
1. ✅ Lakebase instance creada (`weather-sync-db`)
2. ✅ Rol con password authentication (`weather_app`)
3. ✅ Secret almacenado: `weather-database/lakebase-url`
4. ✅ Tablas creadas: `weather_documents`, `weather_embeddings`
5. ✅ Archivos de código: `app.py`, `lakebase.py`, `weather_client.py`, `ingest_weather_embeddings.py`
6. ✅ Configuración: `app.yaml`, `requirements.txt`

## 🚀 Pasos de Deployment

### 1. Crear Git Folder en Databricks

**Opción A: Si tienes el proyecto en GitHub/GitLab (Recomendado para producción)**

1. En Databricks workspace, ir a **Workspace** (sidebar izquierdo)
2. Click en **Create** > **Git folder** (o **Repos** > **Add Repo** en UIs antiguas)
3. Pegar la URL del repositorio Git
4. Elegir nombre del folder (ej: `Vector_Weather_Retrieval_Service`)
5. Click **Create Git folder**
6. Databricks clonará el repo directamente en tu workspace

**Opción B: Si NO tienes Git (Solo para desarrollo/pruebas)**

Si el proyecto solo existe en tu workspace (no en Git), puedes usar ese folder directamente, pero:
- ⚠️ NO es recomendado para producción
- No tendrás versionamiento
- Los cambios solo existen en tu workspace

### 2. Crear la Databricks App

1. En el sidebar, ir a **Compute** > **Apps** (o buscar "Apps" en la barra de búsqueda)
2. Click **Create app**
3. Elegir **Custom** (o "From scratch")
4. Dar nombre a la app: `weather-retrieval-service`

### 3. Configurar Source Code

1. Cuando te pida la ubicación del código:
   - Seleccionar **Workspace files** / **Git folder**
   - Navegar al folder creado en el paso 1 (que contiene `app.py` y `app.yaml`)

2. Databricks automáticamente:
   - ✅ Lee `app.yaml` para saber cómo iniciar la app (`python app.py`)
   - ✅ Carga las variables de entorno definidas en `app.yaml`:
     - `LAKEBASE_SECRET_SCOPE = "weather-database"`
     - `LAKEBASE_SECRET_KEY = "lakebase-url"`
   - ✅ Instala dependencias desde `requirements.txt`

### 4. Deploy

1. Click **Deploy** (o **Create and deploy**)
2. Databricks construirá e iniciará la app usando el contenido del Git folder
3. ⏳ Esperar a que el deployment termine (puede tomar 2-5 minutos en el primer deploy)
4. Una vez completado, verás el estado **Running** y una URL de la app

### 5. Verificar que Funciona

1. **Health Check:**
   ```bash
   curl https://<tu-app-url>/healthz
   ```
   
   Deberías ver:
   ```json
   {
     "status": "healthy",
     "database": "connected"
   }
   ```

2. **Sync Weather Data:**
   ```bash
   curl -X POST https://<tu-app-url>/weather/sync \
     -H "Content-Type: application/json" \
     -d '{
       "locations": [
         {"lat": 47.6062, "lon": -122.3321, "city": "Seattle", "state": "WA"}
       ]
     }'
   ```

3. **Generar Embeddings:**
   Ejecutar desde un notebook conectado al mismo cluster:
   ```python
   %sh python ingest_weather_embeddings.py --limit 100
   ```

4. **Buscar Weather Data:**
   ```bash
   curl -X POST https://<tu-app-url>/weather/search \
     -H "Content-Type: application/json" \
     -d '{
       "query": "risk of flooding",
       "top_k": 5
     }'
   ```

## 🔄 Actualizar la App

### Si usas Git Folder:

1. Hacer commits/push de cambios al repositorio Git
2. En Databricks, ir al **Git folder** > Click **Pull** (botón en la UI)
3. En la página de **Apps**, click **Deploy** de nuevo
4. Databricks redeployará con los cambios actualizados

### Si NO usas Git:

1. Editar archivos directamente en el workspace
2. En la página de **Apps**, click **Deploy** de nuevo

## 📊 Endpoints Disponibles

| Endpoint | Método | Descripción |
|----------|--------|-------------|
| `/healthz` | GET | Health check + verificación de DB |
| `/weather/sync` | POST | Fetch weather data de NWS API → upsert a `weather_documents` |
| `/weather/search` | POST | Vector search sobre `weather_embeddings` |

## 🔍 Troubleshooting

### Error: "Cannot access secret weather-database/lakebase-url"

**Causa:** La app no puede leer el secret.

**Solución:**
1. Verificar que el secret existe:
   ```python
   from databricks.sdk import WorkspaceClient
   w = WorkspaceClient()
   secret = w.secrets.get_secret(scope="weather-database", key="lakebase-url")
   print("Secret found!")
   ```

2. Verificar permisos del scope:
   - El usuario que corre la app necesita READ access al scope `weather-database`

### Error: "Module not found" o "Import error"

**Causa:** Falta una dependencia en `requirements.txt`.

**Solución:**
1. Agregar la dependencia faltante a `requirements.txt`
2. Redeploy la app (Databricks reinstalará todas las dependencias)

### Error: "Connection refused" a Lakebase

**Causa:** Lakebase instance apagada o URL incorrecta.

**Solución:**
1. Verificar que la Lakebase instance está **Running** en la UI de Catalog > Lakebase
2. Si está pausada, click **Start**
3. Verificar que el connection URL en el secret es correcto

### App se queda en "Deploying" por mucho tiempo

**Causa normal:** El primer deploy instala todas las dependencias (torch, sentence-transformers son pesados).

**Solución:**
- Esperar pacientemente (puede tomar 5-10 minutos)
- Si después de 15 minutos sigue así, revisar los logs de la app en la UI

## 📝 Notas Importantes

1. **SQL Warehouse NO es necesario** - La app usa psycopg2 para conectarse directamente a Lakebase

2. **Modelo de embeddings se carga al inicio** - La primera vez que la app arranca, descargará el modelo `sentence-transformers/all-MiniLM-L6-v2` (~80MB). Esto puede tomar 1-2 minutos.

3. **Rate limiting de NWS API** - El National Weather Service tiene rate limits. Si obtienes errores 429, espera antes de reintentar.

4. **Embeddings pipeline es separado** - El script `ingest_weather_embeddings.py` debe ejecutarse manualmente o via Job scheduled. No es parte de la app web.

5. **Secrets son read-only en runtime** - La app solo LEE secrets, no los crea ni modifica.

## 🎯 Siguiente Paso

Una vez que la app esté deployada y funcionando:

**Automatizar el embeddings pipeline:**
- Crear un Databricks Job que ejecute `ingest_weather_embeddings.py` diariamente
- Así los embeddings se mantienen actualizados automáticamente

---

**¿Preguntas?** Revisa el proyecto de referencia: `databricks-lakebase-app-day-2/README.md`
