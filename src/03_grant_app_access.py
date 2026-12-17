# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · Grant the review app access to the data
# MAGIC
# MAGIC Looks up the app's service principal and grants it read access to the schema and photo volume,
# MAGIC plus write access to the overrides table. Run once after the app is deployed.

# COMMAND ----------

dbutils.widgets.text("catalog", "main")
dbutils.widgets.text("schema", "trade_marketing_display")
dbutils.widgets.text("app_name", "display-scoring-review")
CATALOG, SCHEMA, APP = (dbutils.widgets.get(k) for k in ("catalog", "schema", "app_name"))
FQ = f"{CATALOG}.{SCHEMA}"

from databricks.sdk import WorkspaceClient
sp = WorkspaceClient().apps.get(APP).service_principal_client_id
print("App service principal:", sp)

for stmt in [
    f"GRANT USE CATALOG ON CATALOG {CATALOG} TO `{sp}`",
    f"GRANT USE SCHEMA, SELECT ON SCHEMA {FQ} TO `{sp}`",
    f"GRANT MODIFY ON TABLE {FQ}.score_overrides TO `{sp}`",
    f"GRANT READ VOLUME ON VOLUME {FQ}.display_photos TO `{sp}`",
]:
    spark.sql(stmt)
    print("OK:", stmt)
