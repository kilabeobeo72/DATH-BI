-- ====================================================================
-- 5 PHÉP TOÁN OLAP trên olap.cube_taxi_time_geo + đối soát với dds.fact_taxitrip
-- Người phụ trách: Huỳnh Võ Đại Dương - 23120033
-- Chạy: psql -U bi_admin -d nyc_taxi_dw -f sql/olap/05_olap_operations.sql
-- Quy ước: mỗi truy vấn phải lọc đủ 7 cột chiều, cột không quan tâm lọc ALL_*.
-- ====================================================================

\echo '=== 1. ROLL-UP: Tháng -> Quý -> Năm -> Tổng ==='
SELECT time_level, year_label, quarter_label, month_label, trip_count, total_amount
FROM olap.cube_taxi_time_geo
WHERE service_zone = 'ALL_SERVICE_ZONES' AND borough = 'ALL_BOROUGHS'
  AND vendor_abbreviation = 'ALL_VENDORS' AND payment_type_name = 'ALL_PAYMENT_TYPES'
ORDER BY year_label, quarter_label, month_label;

\echo '=== 2. DRILL-DOWN: Năm 2024 -> các Quý -> các Tháng của Q1 ==='
SELECT time_level, quarter_label, month_label, trip_count, total_amount
FROM olap.cube_taxi_time_geo
WHERE year_label = '2024'
  AND (time_level = 'YEAR'
       OR time_level = 'QUARTER'
       OR (time_level = 'MONTH' AND quarter_label = 'Q1'))
  AND service_zone = 'ALL_SERVICE_ZONES' AND borough = 'ALL_BOROUGHS'
  AND vendor_abbreviation = 'ALL_VENDORS' AND payment_type_name = 'ALL_PAYMENT_TYPES'
ORDER BY quarter_label, month_label;

\echo '=== 3. SLICE: cố định 1 chiều (borough = Manhattan), xem theo năm ==='
SELECT year_label, borough, trip_count, total_amount
FROM olap.cube_taxi_time_geo
WHERE time_level = 'YEAR' AND borough = 'Manhattan'
  AND service_zone = 'ALL_SERVICE_ZONES'
  AND vendor_abbreviation = 'ALL_VENDORS' AND payment_type_name = 'ALL_PAYMENT_TYPES'
ORDER BY year_label;

\echo '=== 4. DICE: khối con nhiều chiều (2024, Q1+Q2, Manhattan+Queens, thẻ+tiền mặt) ==='
SELECT quarter_label, borough, payment_type_name, trip_count, total_amount
FROM olap.cube_taxi_time_geo
WHERE time_level = 'QUARTER' AND year_label = '2024' AND quarter_label IN ('Q1', 'Q2')
  AND borough IN ('Manhattan', 'Queens')
  AND payment_type_name IN ('Thẻ tín dụng', 'Tiền mặt')
  AND service_zone = 'ALL_SERVICE_ZONES' AND vendor_abbreviation = 'ALL_VENDORS'
ORDER BY quarter_label, borough, payment_type_name;

\echo '=== 5. PIVOT: số chuyến theo borough (hàng) x quý 2024 (cột) ==='
SELECT borough,
       COALESCE(SUM(trip_count) FILTER (WHERE quarter_label = 'Q1'), 0) AS q1,
       COALESCE(SUM(trip_count) FILTER (WHERE quarter_label = 'Q2'), 0) AS q2,
       COALESCE(SUM(trip_count) FILTER (WHERE quarter_label = 'Q3'), 0) AS q3,
       COALESCE(SUM(trip_count) FILTER (WHERE quarter_label = 'Q4'), 0) AS q4,
       SUM(trip_count) AS total_2024
FROM olap.cube_taxi_time_geo
WHERE time_level = 'QUARTER' AND year_label = '2024' AND borough <> 'ALL_BOROUGHS'
  AND service_zone = 'ALL_SERVICE_ZONES'
  AND vendor_abbreviation = 'ALL_VENDORS' AND payment_type_name = 'ALL_PAYMENT_TYPES'
GROUP BY borough
ORDER BY total_2024 DESC;

\echo '=== ĐỐI SOÁT: từng phép toán so với tính trực tiếp từ Fact (diff phải = 0) ==='
WITH f AS (
    SELECT d.year_number::TEXT AS y, d.quarter_name::TEXT AS q, d.year_month::TEXT AS m,
           l.borough, p.payment_type_name AS pay, f.trip_count, f.total_amount
    FROM dds.fact_taxitrip f
    JOIN dds.dim_date d ON d.date_key = f.pickup_date_key
    JOIN dds.dim_location l ON l.location_key = f.pickup_location_key
    JOIN dds.dim_paymenttype p ON p.payment_type_key = f.payment_type_key
),
c AS (
    SELECT * FROM olap.cube_taxi_time_geo
    WHERE service_zone = 'ALL_SERVICE_ZONES' AND vendor_abbreviation = 'ALL_VENDORS'
),
checks (operation, fact_trips, cube_trips, fact_amount, cube_amount) AS (
    SELECT 'ROLL-UP',
           (SELECT SUM(trip_count) FROM f),
           (SELECT SUM(trip_count) FROM c WHERE time_level = 'ALL' AND borough = 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES'),
           (SELECT SUM(total_amount) FROM f),
           (SELECT SUM(total_amount) FROM c WHERE time_level = 'ALL' AND borough = 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES')
    UNION ALL
    SELECT 'DRILL-DOWN',
           (SELECT SUM(trip_count) FROM f WHERE y = '2024' AND q = 'Q1'),
           (SELECT SUM(trip_count) FROM c WHERE time_level = 'MONTH' AND year_label = '2024' AND quarter_label = 'Q1' AND borough = 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES'),
           (SELECT SUM(total_amount) FROM f WHERE y = '2024' AND q = 'Q1'),
           (SELECT SUM(total_amount) FROM c WHERE time_level = 'MONTH' AND year_label = '2024' AND quarter_label = 'Q1' AND borough = 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES')
    UNION ALL
    SELECT 'SLICE',
           (SELECT SUM(trip_count) FROM f WHERE borough = 'Manhattan'),
           (SELECT SUM(trip_count) FROM c WHERE time_level = 'YEAR' AND borough = 'Manhattan' AND payment_type_name = 'ALL_PAYMENT_TYPES'),
           (SELECT SUM(total_amount) FROM f WHERE borough = 'Manhattan'),
           (SELECT SUM(total_amount) FROM c WHERE time_level = 'YEAR' AND borough = 'Manhattan' AND payment_type_name = 'ALL_PAYMENT_TYPES')
    UNION ALL
    SELECT 'DICE',
           (SELECT SUM(trip_count) FROM f WHERE y = '2024' AND q IN ('Q1','Q2') AND borough IN ('Manhattan','Queens') AND pay IN ('Thẻ tín dụng','Tiền mặt')),
           (SELECT SUM(trip_count) FROM c WHERE time_level = 'QUARTER' AND year_label = '2024' AND quarter_label IN ('Q1','Q2') AND borough IN ('Manhattan','Queens') AND payment_type_name IN ('Thẻ tín dụng','Tiền mặt')),
           (SELECT SUM(total_amount) FROM f WHERE y = '2024' AND q IN ('Q1','Q2') AND borough IN ('Manhattan','Queens') AND pay IN ('Thẻ tín dụng','Tiền mặt')),
           (SELECT SUM(total_amount) FROM c WHERE time_level = 'QUARTER' AND year_label = '2024' AND quarter_label IN ('Q1','Q2') AND borough IN ('Manhattan','Queens') AND payment_type_name IN ('Thẻ tín dụng','Tiền mặt'))
    UNION ALL
    SELECT 'PIVOT',
           (SELECT SUM(trip_count) FROM f WHERE y = '2024'),
           (SELECT SUM(trip_count) FROM c WHERE time_level = 'QUARTER' AND year_label = '2024' AND borough <> 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES'),
           (SELECT SUM(total_amount) FROM f WHERE y = '2024'),
           (SELECT SUM(total_amount) FROM c WHERE time_level = 'QUARTER' AND year_label = '2024' AND borough <> 'ALL_BOROUGHS' AND payment_type_name = 'ALL_PAYMENT_TYPES')
)
SELECT operation, fact_trips, cube_trips,
       COALESCE(fact_trips, 0) - COALESCE(cube_trips, 0) AS diff_trips,
       COALESCE(fact_amount, 0) - COALESCE(cube_amount, 0) AS diff_amount
FROM checks;
