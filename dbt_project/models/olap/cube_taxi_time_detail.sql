-- CB1, CB2, MR5b: ROLLUP(năm, tháng, ngày) x CUBE(giờ, quận, nhà cung cấp), tách theo đón/trả.
-- LUÔN lọc event_type ('PICKUP' hoặc 'DROPOFF'), nếu không mỗi chuyến bị đếm 2 lần.
-- Phân tích doanh thu dùng PICKUP. Các cột chiều còn lại lọc giá trị cụ thể hoặc ALL_*.
WITH events AS (
    SELECT 'PICKUP' AS event_type, pickup_date_key AS date_key, pickup_time_key AS time_key,
           pickup_location_key AS location_key, vendor_key, trip_count, passenger_count, total_amount
    FROM {{ ref('fact_taxitrip') }}
    UNION ALL
    SELECT 'DROPOFF', dropoff_date_key, dropoff_time_key,
           dropoff_location_key, vendor_key, trip_count, passenger_count, total_amount
    FROM {{ ref('fact_taxitrip') }}
),

base AS (
    SELECT
        e.event_type,
        d.year_number,
        d.year_month,
        d.full_date,
        LPAD(t.hour_24::TEXT, 2, '0') AS hour_of_day,
        l.borough,
        v.vendor_abbreviation,
        SUM(e.trip_count)::BIGINT      AS trip_count,
        SUM(e.passenger_count)::BIGINT AS passenger_count,
        SUM(e.total_amount)            AS total_amount
    FROM events e
    JOIN {{ source('dds', 'dim_date') }} d ON d.date_key = e.date_key
    JOIN {{ source('dds', 'dim_time') }} t ON t.time_key = e.time_key
    JOIN {{ source('dds', 'dim_location') }} l ON l.location_key = e.location_key
    JOIN {{ source('dds', 'dim_vendor') }} v ON v.vendor_key = e.vendor_key
    GROUP BY 1, 2, 3, 4, 5, 6, 7
)

SELECT
    event_type,
    CASE
        WHEN GROUPING(year_number) = 1 THEN 'ALL'
        WHEN GROUPING(year_month) = 1 THEN 'YEAR'
        WHEN GROUPING(full_date) = 1 THEN 'MONTH'
        ELSE 'DAY'
    END AS time_level,
    {{ cube_label('year_number', 'YEAR') }} AS year_label,
    {{ cube_label('year_month', 'MONTH') }} AS month_label,
    {{ cube_label('full_date', 'DAY') }} AS date_label,
    {{ cube_label('hour_of_day', 'HOUR') }} AS hour_label,
    {{ cube_label('borough', 'BOROUGH') }} AS borough,
    {{ cube_label('vendor_abbreviation', 'VENDOR') }} AS vendor_abbreviation,
    SUM(trip_count) AS trip_count,
    SUM(passenger_count) AS passenger_count,
    SUM(total_amount) AS total_amount
FROM base
GROUP BY
    event_type,
    ROLLUP (year_number, year_month, full_date),
    CUBE (hour_of_day, borough, vendor_abbreviation)
