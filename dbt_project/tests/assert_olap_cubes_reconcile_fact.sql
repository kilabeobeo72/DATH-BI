-- Tổng của mỗi cube (dòng tổng chung) phải khớp Fact. Trả về dòng nào là FAIL.
WITH fact AS (
    SELECT COALESCE(SUM(trip_count), 0) AS trips, COALESCE(SUM(total_amount), 0) AS amount
    FROM {{ ref('fact_taxitrip') }}
),

cubes AS (
    SELECT 'time_geo' AS cube_name, COALESCE(SUM(trip_count), 0) AS trips, COALESCE(SUM(total_amount), 0) AS amount
    FROM {{ ref('cube_taxi_time_geo') }}
    WHERE time_level = 'ALL' AND service_zone = 'ALL_SERVICE_ZONES' AND borough = 'ALL_BOROUGHS'
      AND vendor_abbreviation = 'ALL_VENDORS' AND payment_type_name = 'ALL_PAYMENT_TYPES'

    UNION ALL
    SELECT 'service_profile', COALESCE(SUM(trip_count), 0), COALESCE(SUM(total_amount), 0)
    FROM {{ ref('cube_taxi_service_profile') }}
    WHERE grouping_id = 63

    UNION ALL
    SELECT 'route_top', COALESCE(SUM(trip_count), 0), COALESCE(SUM(total_amount), 0)
    FROM {{ ref('cube_taxi_route_top') }}
    WHERE month_label = 'ALL_MONTHS'
)

SELECT c.cube_name, c.trips, f.trips AS fact_trips, c.amount, f.amount AS fact_amount
FROM cubes c
CROSS JOIN fact f
WHERE c.trips <> f.trips OR c.amount <> f.amount
