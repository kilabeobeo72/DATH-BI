-- CB4: đón/trả theo khung giờ, thứ trong tuần, tháng trong năm. CUBE(tháng, thứ, giờ, quận) theo từng năm.
-- LUÔN lọc event_type và year_label; các cột còn lại lọc giá trị cụ thể hoặc ALL_*.
WITH events AS (
    SELECT 'PICKUP' AS event_type, pickup_date_key AS date_key, pickup_time_key AS time_key,
           pickup_location_key AS location_key, trip_count, passenger_count
    FROM {{ ref('fact_taxitrip') }}
    UNION ALL
    SELECT 'DROPOFF', dropoff_date_key, dropoff_time_key,
           dropoff_location_key, trip_count, passenger_count
    FROM {{ ref('fact_taxitrip') }}
),

base AS (
    SELECT
        e.event_type,
        d.year_number::TEXT AS year_label,
        LPAD(d.month_number::TEXT, 2, '0') AS month_of_year,
        d.day_number_of_week || '-' || d.day_name_of_week AS day_of_week,
        LPAD(t.hour_24::TEXT, 2, '0') AS hour_of_day,
        l.borough,
        SUM(e.trip_count)::BIGINT      AS trip_count,
        SUM(e.passenger_count)::BIGINT AS passenger_count
    FROM events e
    JOIN {{ source('dds', 'dim_date') }} d ON d.date_key = e.date_key
    JOIN {{ source('dds', 'dim_time') }} t ON t.time_key = e.time_key
    JOIN {{ source('dds', 'dim_location') }} l ON l.location_key = e.location_key
    GROUP BY 1, 2, 3, 4, 5, 6
)

SELECT
    event_type,
    year_label,
    {{ cube_label('month_of_year', 'MONTH') }} AS month_of_year,
    {{ cube_label('day_of_week', 'DAY_OF_WEEK', 'DAYS_OF_WEEK') }} AS day_of_week,
    {{ cube_label('hour_of_day', 'HOUR') }} AS hour_label,
    {{ cube_label('borough', 'BOROUGH') }} AS borough,
    SUM(trip_count) AS trip_count,
    SUM(passenger_count) AS passenger_count
FROM base
GROUP BY event_type, year_label, CUBE (month_of_year, day_of_week, hour_of_day, borough)
