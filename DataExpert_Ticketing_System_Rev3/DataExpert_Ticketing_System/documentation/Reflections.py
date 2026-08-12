# Databricks notebook source
# DBTITLE 1,Project Reflections
# MAGIC %md
# MAGIC # 🎯 DataExpert Ticketing System - Project Reflections
# MAGIC
# MAGIC **Project:** DataExpert Ticketing System  
# MAGIC **Author:** ronaldramir@gmail.com  
# MAGIC **Date:** August 5, 2026  
# MAGIC **Bootcamp:** DataExpert Day 1 Homework
# MAGIC
# MAGIC ---
# MAGIC
# MAGIC This document contains reflections on the development experience, architectural decisions, and future improvements for the DataExpert Ticketing System built with Lakebase Postgres and Databricks Apps.

# COMMAND ----------

# DBTITLE 1,Question 1: What was the most difficult part?
# MAGIC %md
# MAGIC ## 1️⃣ What was the most difficult part?
# MAGIC
# MAGIC The most challenging part was that initially I didn't consider securing the username and password credentials used to read from the tickets and messages tables. When I later configured them as Databricks Secrets to prevent exposing credentials when sharing the code, the app crashed and I encountered numerous issues that required debugging with Genie. This was probably the most difficult part of the project.

# COMMAND ----------

# DBTITLE 1,Question 2: How is Lakebase different from traditional analytics tables?
# MAGIC %md
# MAGIC ## 2️⃣ How is Lakebase different from storing this data in a traditional analytics table?
# MAGIC
# MAGIC From what I understand, Lakebase is essentially a transactional database that operates in real-time and provides low latency. This is particularly beneficial when you need constant read and write operations. Traditional analytics tables, on the other hand, are built primarily for running long, heavy queries that scan millions of rows to compute trends and generate aggregates and reports. Analytics work is typically managed in Unity Catalog rather than Lakebase Postgres. Traditional analytics tables weren't designed to operate in environments requiring frequent transactions or high-volume queries—that's the key difference.

# COMMAND ----------

# DBTITLE 1,Question 3: What feature would you add next?
# MAGIC %md
# MAGIC ## 3️⃣ What feature would you add next?
# MAGIC
# MAGIC The feature I would add next is an authentication system to verify user credentials before accessing the application. This would ensure that only authenticated users can create tickets, delete them, add messages, and change ticket statuses. Implementing this authentication layer would be the next logical step to make the application more secure and production-ready.

# COMMAND ----------

