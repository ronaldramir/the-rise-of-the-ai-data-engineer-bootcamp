# Databricks notebook source
import urllib.request

hosts = [
    "https://api.open-meteo.com/v1/forecast?latitude=0&longitude=0",
    "https://geocoding-api.open-meteo.com/v1/search?name=test",
    "https://air-quality-api.open-meteo.com/v1/air-quality?latitude=0&longitude=0",
    "https://en.wikipedia.org",
]

for url in hosts:
    try:
        resp = urllib.request.urlopen(url, timeout=10)
        print(f"OK  ({resp.status}) {url}")
    except Exception as e:
        print(f"FAIL {url} -> {e}")

# COMMAND ----------

import urllib.request

req = urllib.request.Request(
    "https://en.wikipedia.org/api/rest_v1/page/summary/Austin,_Texas",
    headers={"User-Agent": "CapstoneTripPlanner/1.0 (contact: ronaldramir@gmail.com)"},
)
resp = urllib.request.urlopen(req, timeout=10)
print(resp.status, resp.read()[:200])