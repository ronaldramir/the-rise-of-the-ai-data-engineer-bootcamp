# Databricks notebook source
import requests
requests.get("https://api.open-meteo.com/v1/forecast?latitude=30.27&longitude=-97.74&current=temperature_2m").json()