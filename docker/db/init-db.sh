#!/bin/sh
# Creates the databases and least-privilege roles. Runs on the first start of the postgres
# container (docker-entrypoint-initdb.d) and in CI against the service container.
#
#   idp_owner   owns the `idp` schema and runs the Alembic migrations (DDL)
#   idp_app     the app and the worker: DML on the idp tables only (grants are in the migration)
#   acct_mock   owns the `acct` schema in the `mocks` database (mock accounting system)
# No role can read another service's database or schema.
set -eu

: "${IDP_OWNER_PASSWORD:?}" "${IDP_APP_PASSWORD:?}" "${ACCT_MOCK_DB_PASSWORD:?}"

psql_admin() { psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$@"; }

create_db() {
  psql_admin -d postgres -tc "SELECT 1 FROM pg_database WHERE datname = '$1'" | grep -q 1 \
    || psql_admin -d postgres -c "CREATE DATABASE \"$1\""
  psql_admin -d "$1" -c "REVOKE ALL ON DATABASE \"$1\" FROM PUBLIC" \
    -c "REVOKE ALL ON SCHEMA public FROM PUBLIC"
}

psql_admin -d postgres \
  -v owner_pw="$IDP_OWNER_PASSWORD" -v app_pw="$IDP_APP_PASSWORD" -v acct_pw="$ACCT_MOCK_DB_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE idp_owner LOGIN PASSWORD %L', :'owner_pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'idp_owner') \gexec
SELECT format('CREATE ROLE idp_app LOGIN PASSWORD %L', :'app_pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'idp_app') \gexec
SELECT format('CREATE ROLE acct_mock LOGIN PASSWORD %L', :'acct_pw')
  WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'acct_mock') \gexec
SQL

for db in idp ${IDP_EXTRA_DATABASES:-}; do
  create_db "$db"
  psql_admin -d "$db" \
    -c "GRANT CONNECT ON DATABASE \"$db\" TO idp_owner, idp_app" \
    -c "CREATE SCHEMA IF NOT EXISTS idp AUTHORIZATION idp_owner" \
    -c "GRANT USAGE ON SCHEMA idp TO idp_app" \
    -c "ALTER ROLE idp_owner IN DATABASE \"$db\" SET search_path = idp" \
    -c "ALTER ROLE idp_app IN DATABASE \"$db\" SET search_path = idp" \
    -c "ALTER ROLE idp_app SET statement_timeout = '30s'"
done

for db in mocks ${MOCKS_EXTRA_DATABASES:-}; do
  create_db "$db"
  psql_admin -d "$db" \
    -c "GRANT CONNECT ON DATABASE \"$db\" TO acct_mock" \
    -c "CREATE SCHEMA IF NOT EXISTS acct AUTHORIZATION acct_mock" \
    -c "ALTER ROLE acct_mock IN DATABASE \"$db\" SET search_path = acct"
done
