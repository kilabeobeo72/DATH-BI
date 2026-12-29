-- CUBE 6 chiều mô tả dịch vụ (64 mức tổng hợp). Khung giờ lấy theo giờ ĐÓN.
-- Khi truy vấn PHẢI lọc đủ cả 6 cột chiều (giá trị cụ thể hoặc ALL_*).
WITH base AS (
    SELECT
        r.rate_code_name,
        r.rate_type,
        g.passenger_group_name,
        b.distance_band_name,
        t.time_of_day,
        t.peak_hour_category,
        {{ base_measures() }}
    FROM {{ ref('fact_taxitrip') }} f
    JOIN {{ source('dds', 'dim_ratecode') }} r ON r.rate_code_key = f.rate_code_key
    JOIN {{ source('dds', 'dim_passengergroup') }} g ON g.passenger_group_key = f.passenger_group_key
    JOIN {{ source('dds', 'dim_distanceband') }} b ON b.distance_band_key = f.distance_band_key
    JOIN {{ source('dds', 'dim_time') }} t ON t.time_key = f.pickup_time_key
    JOIN {{ source('dds', 'dim_paymenttype') }} p ON p.payment_type_key = f.payment_type_key
    GROUP BY 1, 2, 3, 4, 5, 6
)

SELECT
    {{ cube_label('rate_code_name', 'RATE_CODE') }} AS rate_code_name,
    {{ cube_label('rate_type', 'RATE_TYPE') }} AS rate_type,
    {{ cube_label('passenger_group_name', 'PASSENGER_GROUP') }} AS passenger_group_name,
    {{ cube_label('distance_band_name', 'DISTANCE_BAND') }} AS distance_band_name,
    {{ cube_label('time_of_day', 'TIME_OF_DAY', 'TIMES_OF_DAY') }} AS time_of_day,
    {{ cube_label('peak_hour_category', 'PEAK_HOUR', 'PEAK_HOURS') }} AS peak_hour_category,
    GROUPING(rate_code_name, rate_type, passenger_group_name,
             distance_band_name, time_of_day, peak_hour_category) AS grouping_id,
    {{ cube_measures() }}
FROM base
GROUP BY CUBE (rate_code_name, rate_type, passenger_group_name,
               distance_band_name, time_of_day, peak_hour_category)
