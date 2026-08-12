# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "5"
# ///
# DBTITLE 1,Import weather client
# Importar el cliente de weather desde el directorio del proyecto
import sys
sys.path.insert(0, '/Workspace/Users/ronaldramir@gmail.com/Vector_Weather_Retrieval_Service')

from weather_client import WeatherClient, extract_narrative_from_alert, extract_narrative_from_forecast
import json

print("✅ Weather client importado correctamente")

# COMMAND ----------

# DBTITLE 1,Test 1: Resolve Grid Point (NWS API)
# Test 1: Verificar que estamos usando NWS API para resolver ubicaciones
# Este endpoint NO viene de OpenStreetMap, viene de api.weather.gov

client = WeatherClient()

# Probar con Seattle
lat, lon = 47.6062, -122.3321
print(f"\n📍 Probando con Seattle: ({lat}, {lon})")
print("=" * 60)

grid = client.resolve_grid_point(lat, lon)

print("\n✅ Grid Point Info (desde api.weather.gov/points):")
print(f"  Ciudad: {grid['city']}")
print(f"  Estado: {grid['state']}")
print(f"  Oficina NWS: {grid['office']}")
print(f"  Grid X: {grid['grid_x']}")
print(f"  Grid Y: {grid['grid_y']}")
print(f"\n  Forecast URL: {grid['forecast_url']}")
print(f"  Hourly Forecast URL: {grid['forecast_hourly_url']}")

print("\n✨ Nota: Esta info viene DIRECTAMENTE de api.weather.gov, NO de OpenStreetMap")

# COMMAND ----------

# DBTITLE 1,Test 2: Fetch Active Alerts (NWS API)
# Test 2: Verificar alertas activas desde api.weather.gov/alerts/active
# Estas alertas incluyen texto narrativo NO ESTRUCTURADO perfecto para embeddings

print("\n🚨 Obteniendo alertas activas (api.weather.gov/alerts/active?area=CA)")
print("=" * 60)

# Probar con California (suele tener alertas)
alerts = client.fetch_alerts(area="CA", limit=3)

if alerts:
    print(f"\n✅ Se encontraron {len(alerts)} alertas en California\n")
    
    for i, alert in enumerate(alerts[:3], 1):
        props = alert.get("properties", {})
        print(f"\n--- Alerta {i} ---")
        print(f"Evento: {props.get('event', 'N/A')}")
        print(f"Headline: {props.get('headline', 'N/A')}")
        print(f"Severity: {props.get('severity', 'N/A')}")
        
        # Extraer el texto narrativo (lo que se va a embedder)
        narrative = extract_narrative_from_alert(alert)
        print(f"\nTexto Narrativo (primeros 300 caracteres):")
        print(narrative[:300] + "..." if len(narrative) > 300 else narrative)
        print()
else:
    print("\n⚠️ No hay alertas activas en California en este momento")
    print("Esto es normal - las alertas solo aparecen cuando hay eventos meteorológicos")
    
print("\n✨ Nota: Estas alertas vienen de api.weather.gov con texto NO ESTRUCTURADO")

# COMMAND ----------

# DBTITLE 1,Test 3: Fetch Detailed Forecast (NWS API)
# Test 3: Verificar pronósticos detallados desde api.weather.gov/gridpoints/.../forecast
# Este endpoint devuelve texto narrativo RICO con 'detailedForecast' para cada periodo

print("\n🌤️ Obteniendo pronóstico detallado para Seattle")
print("=" * 60)

forecast = client.fetch_forecast(47.6062, -122.3321)

props = forecast.get("properties", {})
periods = props.get("periods", [])

print(f"\n✅ Se encontraron {len(periods)} periodos de pronóstico\n")

# Mostrar los primeros 3 periodos
for period in periods[:3]:
    name = period.get("name", "")
    temp = period.get("temperature", "")
    temp_unit = period.get("temperatureUnit", "")
    short = period.get("shortForecast", "")
    detailed = period.get("detailedForecast", "")
    
    print(f"\n--- {name} ---")
    print(f"Temperatura: {temp}°{temp_unit}")
    print(f"Resumen: {short}")
    print(f"\nPronóstico Detallado (texto narrativo NO ESTRUCTURADO):")
    print(f"{detailed}")
    print()

# Extraer todo el texto narrativo (lo que se va a embedder)
narrative = extract_narrative_from_forecast(forecast)
print(f"\n📝 Texto narrativo completo extraido: {len(narrative)} caracteres")
print(f"\nPrimeros 500 caracteres del narrativo combinado:")
print(narrative[:500] + "..." if len(narrative) > 500 else narrative)

print("\n\n✨ Nota: Este pronóstico viene de api.weather.gov con texto NARRATIVO RICO")

# COMMAND ----------

# DBTITLE 1,Test 4: Fetch Hourly Forecast (NWS API)
# Test 4: Verificar pronósticos horarios desde api.weather.gov/gridpoints/.../forecast/hourly
# Este endpoint devuelve pronósticos hora por hora con texto narrativo

print("\n⏰ Obteniendo pronóstico horario para Seattle")
print("=" * 60)

hourly = client.fetch_hourly_forecast(47.6062, -122.3321)

props = hourly.get("properties", {})
periods = props.get("periods", [])

print(f"\n✅ Se encontraron {len(periods)} periodos horarios\n")

# Mostrar las próximas 6 horas
for period in periods[:6]:
    start_time = period.get("startTime", "")
    temp = period.get("temperature", "")
    temp_unit = period.get("temperatureUnit", "")
    short = period.get("shortForecast", "")
    wind_speed = period.get("windSpeed", "")
    wind_dir = period.get("windDirection", "")
    
    print(f"{start_time[:16]}: {temp}°{temp_unit} - {short} (Viento: {wind_speed} {wind_dir})")

print("\n\n✨ Nota: Estos pronósticos horarios también vienen de api.weather.gov")

# COMMAND ----------

# DBTITLE 1,Resumen: OpenStreetMap vs NWS API
# MAGIC %md
# MAGIC # 📊 Resumen: ¿Quién provee qué datos?
# MAGIC
# MAGIC ## 🗺️ OpenStreetMap (Nominatim)
# MAGIC **Único uso**: Convertir nombres de ciudades a coordenadas  
# MAGIC - Entrada: `"Seattle, WA"`  
# MAGIC - Salida: `(47.6062, -122.3321)`  
# MAGIC - **NO provee información meteorológica**
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## ☁️ National Weather Service API (api.weather.gov)
# MAGIC **Provee TODA la información meteorológica**:
# MAGIC
# MAGIC ### 1. Grid Points (`/points/{lat},{lon}`)
# MAGIC - Resuelve coordenadas a grid del NWS
# MAGIC - Devuelve URLs para pronósticos
# MAGIC
# MAGIC ### 2. Alertas Activas (`/alerts/active?area={state}`)
# MAGIC - Texto narrativo NO ESTRUCTURADO
# MAGIC - Campos: `description`, `instruction`, `headline`
# MAGIC - **Perfecto para embeddings**
# MAGIC
# MAGIC ### 3. Pronósticos Detallados (`/gridpoints/{office}/{x},{y}/forecast`)
# MAGIC - Texto narrativo RICO por periodo
# MAGIC - Campo: `detailedForecast`
# MAGIC - **Perfecto para embeddings**
# MAGIC
# MAGIC ### 4. Pronósticos Horarios (`/gridpoints/{office}/{x},{y}/forecast/hourly`)
# MAGIC - Pronósticos hora por hora
# MAGIC - Texto narrativo por cada hora
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC ## ✅ Conclusión
# MAGIC Tu proyecto **YA ESTÁ USANDO CORRECTAMENTE** el National Weather Service API para toda la información meteorológica. OpenStreetMap solo se usa como un paso intermedio opcional para convertir nombres de ciudades a coordenadas.