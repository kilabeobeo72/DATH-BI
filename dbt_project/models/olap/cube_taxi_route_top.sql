-- Cặp tuyến (điểm đón, điểm trả) theo tháng và cả kỳ (month_label = 'ALL_MONTHS'), phục vụ CB7 & MR5a.
-- Giữ toàn bộ tuyến để đối soát được với Fact; lấy Top N bằng cột xếp hạng.
-- Khóa theo location_key vì tên zone trong lookup có thể trùng nhau.
WITH base AS (
    SELECT
        f.pickup_location_key,
        f.dropoff_location_key,
        d.year_month,
        {{ base_measures() }}
    FROM {{ ref('fact_taxitrip') }} f
    JOIN {{ source('dds', 'dim_date') }} d ON d.date_key = f.pickup_date_key
    JOIN {{ source('dds', 'dim_paymenttype') }} p ON p.payment_type_key = f.payment_type_key
    GROUP BY 1, 2, 3
),

agg AS (
    SELECT
        pickup_location_key,
        dropoff_location_key,
        {{ cube_label('year_month', 'MONTH') }} AS month_label,
        {{ cube_measures() }}
    FROM base
    GROUP BY GROUPING SETS (
        (pickup_location_key, dropoff_location_key, year_month),
        (pickup_location_key, dropoff_location_key)
    )
)

SELECT
    a.month_label,
    a.pickup_location_key,
    pu.zone_name AS pickup_zone,
    pu.borough AS pickup_borough,
    a.dropoff_location_key,
    dr.zone_name AS dropoff_zone,
    dr.borough AS dropoff_borough,
    a.trip_count,
    a.passenger_count,
    a.trip_distance_miles,
    a.trip_duration_minutes,
    a.fare_amount,
    a.tip_amount,
    a.tolls_amount,
    a.congestion_surcharge,
    a.airport_fee,
    a.total_amount,
    a.credit_card_trip_count,
    a.credit_card_fare_amount,
    a.credit_card_tip_amount,
    ROW_NUMBER() OVER (PARTITION BY a.month_label
                       ORDER BY a.trip_count DESC, a.pickup_location_key, a.dropoff_location_key) AS rank_by_trips,
    ROW_NUMBER() OVER (PARTITION BY a.month_label
                       ORDER BY a.total_amount DESC, a.pickup_location_key, a.dropoff_location_key) AS rank_by_revenue
FROM agg a
JOIN {{ source('dds', 'dim_location') }} pu ON pu.location_key = a.pickup_location_key
JOIN {{ source('dds', 'dim_location') }} dr ON dr.location_key = a.dropoff_location_key
