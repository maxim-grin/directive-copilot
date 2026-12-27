-- Idempotent: safe to run before pg_restore and on a live server.
-- NOLOGIN only in CREATE ROLE: an ALTER ROLE ... NOLOGIN would lock Grafana out.
-- LOGIN and the password are set by hand from Vault, and a restore drops them.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'metrics_reader') THEN
    CREATE ROLE metrics_reader NOLOGIN;
  END IF;
END $$;
ALTER ROLE metrics_reader SET default_transaction_read_only = on;
ALTER ROLE metrics_reader SET statement_timeout = '10s';
