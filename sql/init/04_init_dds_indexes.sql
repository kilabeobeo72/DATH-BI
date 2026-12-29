-- ==========================================================
-- Index tối ưu hiệu năng truy vấn Fact / OLAP & Role Read-Only
-- (Thành viên 1 - Đào Trung Kiên)
-- ==========================================================

-- 1. Index cho bảng dds.fact_taxitrip (phục vụ incremental delete+insert, OLAP Cube & Power BI)
CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_batch_id
    ON dds.fact_taxitrip (batch_id);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_source_file
    ON dds.fact_taxitrip (source_file);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_date
    ON dds.fact_taxitrip (pickup_date_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_time
    ON dds.fact_taxitrip (pickup_time_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_pickup_loc
    ON dds.fact_taxitrip (pickup_location_key);

CREATE INDEX IF NOT EXISTS idx_fact_taxitrip_dropoff_loc
    ON dds.fact_taxitrip (dropoff_location_key);

-- 2. Index cho ctrl.quarantine_log (phục vụ đối soát theo batch_id & source_file)
CREATE INDEX IF NOT EXISTS idx_quarantine_log_batch_id
    ON ctrl.quarantine_log (batch_id);

CREATE INDEX IF NOT EXISTS idx_quarantine_log_source_file
    ON ctrl.quarantine_log (source_file);

-- 3. Tạo role Read-Only (bi_readonly) cho Chatbot BI (Bonus B) - Chỉ được quyền SELECT trên dds & olap
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bi_readonly') THEN
        CREATE ROLE bi_readonly WITH LOGIN PASSWORD 'bi_readonly_2026';
    END IF;
END
$$;

GRANT CONNECT ON DATABASE nyc_taxi_dw TO bi_readonly;
GRANT USAGE ON SCHEMA dds, olap TO bi_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA dds, olap TO bi_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA dds, olap GRANT SELECT ON TABLES TO bi_readonly;
