-- Reconciliation snapshot for the move PC -> VPS (README, "Two copies"). Same output on both = same data.
--   docker compose exec -T db psql -U bar -d bar -X -A -t -q -f - < deploy/snapshot.sql > snapshot-<host>.txt
-- Then: diff snapshot-pc.txt snapshot-vps.txt   (must print nothing)
\set ON_ERROR_STOP 1
set timezone = 'UTC'; -- timestamps are hashed as text: the same zone on both sides
select 'alembic ' || version_num from alembic_version;
select 'max_id stock_movements ' || coalesce(max(id), 0) from stock_movements;
select 'last stock_documents ' || coalesce(max(created_at)::text, '-') from stock_documents; -- ids are uuids
select 'sales_imports ' || status || ' ' || count(*) from sales_imports group by status order by status;
select 'balances ' || count(*) || ' ' || md5(coalesce(string_agg(product_id || ':' || location_id || ':' || qty_base, ','
  order by product_id, location_id), '')) from stock_balances;
select 'balance_mismatches ' || count(*) from (
  select b.product_id from stock_balances b
  left join stock_movements m on m.product_id = b.product_id and m.location_id = b.location_id
  group by b.product_id, b.location_id, b.qty_base having b.qty_base <> coalesce(sum(m.delta_base), 0)) x;
-- every table: row count and a hash of all its rows
select format('select %L || '' '' || count(*) || '' '' || md5(coalesce(string_agg(t::text, %L order by t::text), %L)) from %I t',
  'table ' || tablename, E'\n', '', tablename)
from pg_tables where schemaname = 'public' order by tablename
\gexec
