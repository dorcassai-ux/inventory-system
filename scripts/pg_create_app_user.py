"""
Create PostgreSQL app role + database using safe parameterization (no shell quoting).
Called from setup_lan_deployment.bat with env: PGHOST PGPORT PG_SUPERUSER PG_SUPERPASS
PG_DB_USER PG_DB_PASS PG_DB_NAME
"""
import os
import sys

import psycopg2
from psycopg2 import sql


def main() -> int:
    host = os.environ.get("PGHOST", "127.0.0.1")
    port = os.environ.get("PGPORT", "5432")
    superuser = os.environ.get("PG_SUPERUSER", "postgres")
    superpass = os.environ.get("PG_SUPERPASS") or os.environ.get("PGPASSWORD", "")
    db_user = os.environ.get("PG_DB_USER", "inventory_user")
    db_pass = os.environ.get("PG_DB_PASS", "")
    db_name = os.environ.get("PG_DB_NAME", "inventory_db")

    if not superpass:
        print("ERROR: PG_SUPERPASS or PGPASSWORD is required.", file=sys.stderr)
        return 1
    if not db_pass:
        print("ERROR: PG_DB_PASS is required.", file=sys.stderr)
        return 1

    conn = psycopg2.connect(
        host=host,
        port=port,
        user=superuser,
        password=superpass,
        dbname="postgres",
    )
    conn.autocommit = True
    cur = conn.cursor()

    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (db_user,))
    if cur.fetchone():
        cur.execute(
            sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(db_user),
                sql.Literal(db_pass),
            )
        )
    else:
        cur.execute(
            sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(
                sql.Identifier(db_user),
                sql.Literal(db_pass),
            )
        )

    cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (db_name,))
    if not cur.fetchone():
        cur.execute(
            sql.SQL("CREATE DATABASE {} OWNER {}").format(
                sql.Identifier(db_name),
                sql.Identifier(db_user),
            )
        )

    cur.execute(
        sql.SQL("GRANT ALL PRIVILEGES ON DATABASE {} TO {}").format(
            sql.Identifier(db_name),
            sql.Identifier(db_user),
        )
    )

    cur.close()
    conn.close()

    # Prove password matches what we set (catches pg_hba / policy issues early).
    try:
        v = psycopg2.connect(
            host=host,
            port=port,
            user=db_user,
            password=db_pass,
            dbname=db_name,
        )
        v.close()
    except psycopg2.Error as exc:
        print(f"ERROR: App user login test failed: {exc}", file=sys.stderr)
        return 1

    print("PostgreSQL app user and database are ready (login verified).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
