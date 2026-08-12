# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "5"
# ///
# DBTITLE 1,Import lakebase module
# Importar el módulo lakebase desde el proyecto
import sys
sys.path.insert(0, '/Workspace/Users/ronaldramir@gmail.com/Vector_Weather_Retrieval_Service')

import lakebase

print("✅ Lakebase module importado correctamente")

# COMMAND ----------

# DBTITLE 1,Check current table counts
# Ver el estado actual de las tablas antes del reset
print("📊 Estado Actual de las Tablas")
print("=" * 60)

with lakebase.get_connection() as conn:
    # Count documents
    doc_result = lakebase.run_query(
        conn,
        "SELECT COUNT(*) as count FROM weather_documents",
        fetch_one=True
    )
    doc_count = doc_result["count"] if doc_result else 0
    
    # Count embeddings
    embed_result = lakebase.run_query(
        conn,
        "SELECT COUNT(*) as count FROM weather_embeddings",
        fetch_one=True
    )
    embed_count = embed_result["count"] if embed_result else 0
    
    print(f"\nweather_documents: {doc_count} documentos")
    print(f"weather_embeddings: {embed_count} embeddings")
    print(f"\nTotal a eliminar: {doc_count + embed_count} filas")

# COMMAND ----------

# DBTITLE 1,TRUNCATE tables (reset to empty)
# Resetear las tablas (vaciar todas las filas)
print("\n🗑️ Reseteando Tablas...")
print("=" * 60)

with lakebase.get_connection() as conn:
    # IMPORTANTE: Truncate embeddings primero por la foreign key constraint
    print("\n1. Vaciando weather_embeddings...")
    lakebase.run_write(
        conn,
        "TRUNCATE TABLE weather_embeddings CASCADE",
        []
    )
    print("✅ weather_embeddings vaciada")
    
    # Ahora truncate documents
    print("\n2. Vaciando weather_documents...")
    lakebase.run_write(
        conn,
        "TRUNCATE TABLE weather_documents CASCADE",
        []
    )
    print("✅ weather_documents vaciada")

print("\n✨ Tablas reseteadas exitosamente")

# COMMAND ----------

# DBTITLE 1,Verify tables are empty
# Verificar que las tablas quedaron vacías
print("\n🔍 Verificando Estado Final")
print("=" * 60)

with lakebase.get_connection() as conn:
    # Count documents
    doc_result = lakebase.run_query(
        conn,
        "SELECT COUNT(*) as count FROM weather_documents",
        fetch_one=True
    )
    doc_count = doc_result["count"] if doc_result else 0
    
    # Count embeddings
    embed_result = lakebase.run_query(
        conn,
        "SELECT COUNT(*) as count FROM weather_embeddings",
        fetch_one=True
    )
    embed_count = embed_result["count"] if embed_result else 0
    
    print(f"\nweather_documents: {doc_count} documentos")
    print(f"weather_embeddings: {embed_count} embeddings")
    
    if doc_count == 0 and embed_count == 0:
        print("\n✅ ¡PERFECTO! Ambas tablas están vacías")
        print("\nYa puedes hacer Sync Weather Data en la app para empezar desde 0")
    else:
        print("\n⚠️ ADVERTENCIA: Las tablas no están completamente vacías")

# COMMAND ----------

# DBTITLE 1,Next steps
# MAGIC %md
# MAGIC # 🎯 Próximos Pasos
# MAGIC
# MAGIC ## ✅ Tablas Reseteadas Exitosamente
# MAGIC
# MAGIC Tus tablas `weather_documents` y `weather_embeddings` están ahora completamente vacías.
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## 🚀 ¿Qué sigue?
# MAGIC
# MAGIC 1. **Ir a la app** `/ml/apps/ronaldramir@gmail.com-weather_vector_retrieval_service`
# MAGIC 2. **Hacer Sync** con las ubicaciones que desees:
# MAGIC    - Seattle, WA
# MAGIC    - Portland, OR
# MAGIC    - Miami, FL
# MAGIC    - Chicago, IL
# MAGIC    - etc.
# MAGIC 3. **Los embeddings se generan automáticamente** ✨
# MAGIC 4. **Puedes buscar inmediatamente** en Weather Search
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## 💡 Ventajas del Nuevo Flujo
# MAGIC
# MAGIC ✅ **Un solo botón** - Sync genera documentos + embeddings automáticamente  
# MAGIC ✅ **Datos del NWS API** - Alertas activas + pronósticos detallados con texto narrativo rico  
# MAGIC ✅ **Búsqueda inmediata** - Embeddings listos para usar después del sync  
# MAGIC ✅ **Sin scripts manuales** - Ya no necesitas ejecutar `ingest_weather_embeddings.py`