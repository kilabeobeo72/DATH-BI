-- ====================================================================
-- 5 PHÉP TOÁN OLAP gắn với yêu cầu đề bài + đối soát với dds.fact_taxitrip
-- Người phụ trách: Huỳnh Võ Đại Dương - 23120033
-- Chạy: psql -U bi_admin -d nyc_taxi_dw -f sql/olap/05_olap_operations.sql
-- Đổi thời điểm phân tích: thêm -v year=2024 -v month=2024-05 -v day=2024-05-15 -v hour=08
-- ====================================================================
\if :{?year}
\else
  \set year 2024
\endif
\if :{?month}
\else
  \set month 2024-01
\endif
\if :{?day}
\else
  \set day 2024-01-15
\endif
\if :{?hour}
\else
  \set hour 08
\endif

\echo '=== 1. ROLL-UP (CB1): chuyến và hành khách theo ngày -> tháng -> năm ==='
-- Vì sao: CB1 yêu cầu tổng hợp dần lên theo phân cấp thời gian.
SELECT time_level, year_label, month_label, date_label, trip_count, passenger_count
FROM olap.cube_taxi_time_detail
WHERE event_type = 'PICKUP' AND year_label = :'year'
  AND (time_level IN ('YEAR', 'MONTH') OR (time_level = 'DAY' AND month_label = :'month'))
  AND hour_label = 'ALL_HOURS' AND borough = 'ALL_BOROUGHS' AND vendor_abbreviation = 'ALL_VENDORS'
ORDER BY month_label, date_label;

\echo '=== 2. DRILL-DOWN (CB2): doanh thu quận x nhà cung cấp, năm -> tháng -> ngày -> giờ ==='
-- Vì sao: CB2 cần đi từ mức năm xuống đúng một thời điểm cụ thể.
SELECT time_level, date_label, month_label, hour_label, borough, vendor_abbreviation, total_amount
FROM olap.cube_taxi_time_detail
WHERE event_type = 'PICKUP' AND year_label = :'year'
  AND borough <> 'ALL_BOROUGHS' AND vendor_abbreviation <> 'ALL_VENDORS'
  AND (   (time_level = 'YEAR' AND hour_label = 'ALL_HOURS')
       OR (time_level = 'MONTH' AND month_label = :'month' AND hour_label = 'ALL_HOURS')
       OR (time_level = 'DAY' AND date_label = :'day' AND hour_label IN ('ALL_HOURS', :'hour')))
ORDER BY borough, vendor_abbreviation,
         array_position(ARRAY['YEAR','MONTH','DAY'], time_level), hour_label DESC;

\echo '=== 3. SLICE (CB3): cố định 1 tháng, xem hình thức thanh toán theo quận ==='
-- Vì sao: CB3 xét từng tháng, tức cắt khối tại một giá trị của chiều thời gian.
SELECT month_label, borough, payment_type_name, trip_count
FROM olap.cube_taxi_time_geo
WHERE time_level = 'MONTH' AND month_label = :'month'
  AND borough <> 'ALL_BOROUGHS' AND payment_type_name <> 'ALL_PAYMENT_TYPES'
  AND service_zone = 'ALL_SERVICE_ZONES' AND vendor_abbreviation = 'ALL_VENDORS'
ORDER BY borough, trip_count DESC;

\echo '=== 4. DICE (CB4): đón và trả giờ cao điểm, Thứ Hai-Thứ Sáu, Manhattan + Queens ==='
-- Vì sao: CB4 chọn khối con bằng nhiều giá trị trên nhiều chiều cùng lúc.
SELECT event_type, borough, hour_label, SUM(trip_count) AS trip_count
FROM olap.cube_taxi_time_slot
WHERE year_label = :'year' AND month_of_year = RIGHT(:'month', 2)
  AND LEFT(day_of_week, 1) IN ('1', '2', '3', '4', '5')
  AND hour_label IN ('07', '08', '09', '16', '17', '18', '19')
  AND borough IN ('Manhattan', 'Queens')
GROUP BY event_type, borough, hour_label
ORDER BY event_type, borough, hour_label;

\echo '=== 5. PIVOT (MR5b): doanh thu quận (hàng) x tháng trong năm (cột) ==='
-- Vì sao: MR5b yêu cầu bảng quận qua các tháng, nên xoay chiều tháng thành cột.
SELECT string_agg(format('SUM(total_amount) FILTER (WHERE RIGHT(month_label, 2) = %L) AS t%s',
                         lpad(n::text, 2, '0'), n), ', ' ORDER BY n) AS month_columns
FROM generate_series(1, 12) n \gset
SELECT borough, :month_columns, SUM(total_amount) AS total_year
FROM olap.cube_taxi_time_detail
WHERE event_type = 'PICKUP' AND time_level = 'MONTH' AND year_label = :'year'
  AND hour_label = 'ALL_HOURS' AND borough <> 'ALL_BOROUGHS' AND vendor_abbreviation = 'ALL_VENDORS'
GROUP BY borough
ORDER BY total_year DESC;

\echo '=== MR5b (tiếp): xu hướng doanh thu theo giờ trong ngày của từng quận ==='
SELECT borough, hour_label, total_amount
FROM olap.cube_taxi_time_detail
WHERE event_type = 'PICKUP' AND time_level = 'YEAR' AND year_label = :'year'
  AND hour_label <> 'ALL_HOURS' AND borough <> 'ALL_BOROUGHS' AND vendor_abbreviation = 'ALL_VENDORS'
ORDER BY borough, hour_label;

\echo '=== ĐỐI SOÁT: cube so với tính trực tiếp từ Fact (diff phải = 0) ==='
WITH f AS (
    SELECT d.year_number::TEXT AS y, d.year_month::TEXT AS m, d.day_number_of_week AS dow,
           t.hour_24 AS h, l.borough, x.trip_count, x.total_amount
    FROM dds.fact_taxitrip x
    JOIN dds.dim_date d ON d.date_key = x.pickup_date_key
    JOIN dds.dim_time t ON t.time_key = x.pickup_time_key
    JOIN dds.dim_location l ON l.location_key = x.pickup_location_key
),
checks (operation, fact_value, cube_value) AS (
    SELECT '1 ROLL-UP (số chuyến năm)',
           (SELECT SUM(trip_count) FROM f WHERE y = :'year')::NUMERIC,
           (SELECT SUM(trip_count) FROM olap.cube_taxi_time_detail
             WHERE event_type = 'PICKUP' AND time_level = 'DAY' AND year_label = :'year'
               AND hour_label = 'ALL_HOURS' AND borough = 'ALL_BOROUGHS' AND vendor_abbreviation = 'ALL_VENDORS')
    UNION ALL
    SELECT '2 DRILL-DOWN (doanh thu đúng ngày, giờ)',
           (SELECT SUM(x.total_amount) FROM dds.fact_taxitrip x
             JOIN dds.dim_date d ON d.date_key = x.pickup_date_key
             JOIN dds.dim_time t ON t.time_key = x.pickup_time_key
             WHERE d.full_date = :'day'::DATE AND t.hour_24 = :'hour'::INT),
           (SELECT SUM(total_amount) FROM olap.cube_taxi_time_detail
             WHERE event_type = 'PICKUP' AND time_level = 'DAY' AND date_label = :'day' AND hour_label = :'hour'
               AND borough <> 'ALL_BOROUGHS' AND vendor_abbreviation <> 'ALL_VENDORS')
    UNION ALL
    SELECT '3 SLICE (số chuyến tháng)',
           (SELECT SUM(trip_count) FROM f WHERE m = :'month'),
           (SELECT SUM(trip_count) FROM olap.cube_taxi_time_geo
             WHERE time_level = 'MONTH' AND month_label = :'month' AND borough <> 'ALL_BOROUGHS'
               AND payment_type_name <> 'ALL_PAYMENT_TYPES'
               AND service_zone = 'ALL_SERVICE_ZONES' AND vendor_abbreviation = 'ALL_VENDORS')
    UNION ALL
    SELECT '4 DICE (chuyến đón)',
           (SELECT SUM(trip_count) FROM f WHERE m = :'year' || '-' || RIGHT(:'month', 2)
              AND dow <= 5 AND h IN (7, 8, 9, 16, 17, 18, 19) AND borough IN ('Manhattan', 'Queens')),
           (SELECT SUM(trip_count) FROM olap.cube_taxi_time_slot
             WHERE event_type = 'PICKUP' AND year_label = :'year' AND month_of_year = RIGHT(:'month', 2)
               AND LEFT(day_of_week, 1) IN ('1', '2', '3', '4', '5')
               AND hour_label IN ('07', '08', '09', '16', '17', '18', '19')
               AND borough IN ('Manhattan', 'Queens'))
    UNION ALL
    SELECT '5 PIVOT (doanh thu năm)',
           (SELECT SUM(total_amount) FROM f WHERE y = :'year'),
           (SELECT SUM(total_amount) FROM olap.cube_taxi_time_detail
             WHERE event_type = 'PICKUP' AND time_level = 'MONTH' AND year_label = :'year'
               AND hour_label = 'ALL_HOURS' AND borough <> 'ALL_BOROUGHS' AND vendor_abbreviation = 'ALL_VENDORS')
)
SELECT operation, fact_value, cube_value, COALESCE(fact_value, 0) - COALESCE(cube_value, 0) AS diff
FROM checks
ORDER BY operation;
