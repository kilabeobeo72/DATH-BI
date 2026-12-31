-- ====================================================================
-- Index tối ưu hiệu năng truy vấn Fact / Quarantine / OLAP & Role Read-Only
-- Hợp nhất bởi: Đào Trung Kiên (23120055) + Thạch Ý (23120411)
-- ====================================================================

-- 1. Index cho bảng dds.fact_taxitrip (phục vụ incremental delete+insert, OLAP Cube, Power BI & Copilot)
CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_batch_id
    ON dds.fact_taxitrip (batch_id);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_source_file
    ON dds.fact_taxitrip (source_file);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_date
    ON dds.fact_taxitrip (pickup_date_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_dropoff_date
    ON dds.fact_taxitrip (dropoff_date_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_time
    ON dds.fact_taxitrip (pickup_time_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_loc
    ON dds.fact_taxitrip (pickup_location_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_dropoff_loc
    ON dds.fact_taxitrip (dropoff_location_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_payment_type
    ON dds.fact_taxitrip (payment_type_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_vendor
    ON dds.fact_taxitrip (vendor_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_rate_code
    ON dds.fact_taxitrip (rate_code_key);

-- Index tổng hợp phục vụ CB1/CB4/MR1/MR3/MR5 & OLAP Rollup theo Ngày + Điểm đón
CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pu_date_loc
    ON dds.fact_taxitrip (pickup_date_key, pickup_location_key);

-- 2. Index cho ctrl.quarantine_log (phục vụ đối soát theo batch_id & source_file)
CREATE INDEX IF NOT EXISTS idx_quarantine_log_batch_id
    ON ctrl.quarantine_log (batch_id);

CREATE INDEX IF NOT EXISTS idx_quarantine_log_source_file
    ON ctrl.quarantine_log (source_file);

-- 3. Tạo role Read-Only (bi_readonly) cho Chatbot BI (Bonus B) - Chỉ được quyền SELECT trên dds & olap
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_readonly') THEN
        CREATE ROLE bi_readonly
            WITH LOGIN PASSWORD 'bi_readonly_2026'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    ELSE
        ALTER ROLE bi_readonly
            WITH LOGIN PASSWORD 'bi_readonly_2026'
            NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;
    END IF;
END
$$;

-- Khóa chặt schema nội bộ & ép chế độ chỉ đọc + timeout ở mức role DB
ALTER ROLE bi_readonly SET default_transaction_read_only = on;
ALTER ROLE bi_readonly SET statement_timeout = '15000';

GRANT CONNECT ON DATABASE nyc_taxi_dw TO bi_readonly;
REVOKE ALL ON SCHEMA public, ctrl, stage FROM bi_readonly;
REVOKE ALL ON ALL TABLES IN SCHEMA public, ctrl, stage FROM bi_readonly;

-- Chỉ cho phép USAGE + SELECT trên dds và olap
GRANT USAGE ON SCHEMA dds, olap TO bi_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA dds, olap TO bi_readonly;

-- Tự động cấp SELECT cho các bảng mới do dbt/ML tạo sau này trong dds và olap
ALTER DEFAULT PRIVILEGES IN SCHEMA dds GRANT SELECT ON TABLES TO bi_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA olap GRANT SELECT ON TABLES TO bi_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE bi_admin IN SCHEMA dds GRANT SELECT ON TABLES TO bi_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE bi_admin IN SCHEMA olap GRANT SELECT ON TABLES TO bi_readonly;
