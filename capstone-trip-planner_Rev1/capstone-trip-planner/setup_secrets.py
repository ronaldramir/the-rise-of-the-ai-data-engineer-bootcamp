"""
One-time setup script: creates the "database" Databricks secret scope (if
needed) and stores the Lakebase Postgres connection URL used by
mcp_server/lakebase.py and dashboard/lakebase.py.

Uses its own secret KEY ("lakebase-url-capstone"), distinct from
weather-mcp-server's "lakebase-url" key, even though both projects share
the same "database" scope - so running this script does NOT overwrite the
Lakebase secret weather-mcp-server depends on. This lets the two projects
point at separate Lakebase Postgres instances if you want data isolation;
if you'd rather share one instance between them, just paste the same URL
here that you used for weather-mcp-server.

Run this from a Databricks notebook (e.g. a cell with `%sh python setup_secrets.py`,
or import and call main() directly) - it needs a Databricks auth context
(WorkspaceClient()), so it will not work from a plain local shell without a
configured Databricks CLI profile. Never commit the resulting secret value
anywhere.
"""

import getpass

from databricks.sdk import WorkspaceClient
from databricks.sdk.service import workspace

SCOPE = "database"
KEY = "lakebase-url-capstone"


def main() -> None:
    w = WorkspaceClient()

    existing_scopes = {s.name for s in w.secrets.list_scopes()}
    if SCOPE not in existing_scopes:
        w.secrets.create_scope(scope=SCOPE)
        print(f"Created secret scope: {SCOPE}")
    else:
        print(f"Secret scope already exists: {SCOPE}")

    lakebase_url = getpass.getpass(
        "Paste your Lakebase Postgres connection URL "
        "(postgresql://role:password@host:5432/databricks_postgres?sslmode=require): "
    )
    w.secrets.put_secret(scope=SCOPE, key=KEY, string_value=lakebase_url)
    print(f"Stored secret: {SCOPE}/{KEY}")

    w.secrets.put_acl(scope=SCOPE, principal="users", permission=workspace.AclPermission.READ)
    print(f"Granted READ on scope {SCOPE!r} to all workspace users.")


if __name__ == "__main__":
    main()
