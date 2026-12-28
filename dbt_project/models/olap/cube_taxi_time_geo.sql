-- ROLLUP(năm, quý, tháng) x CUBE(service_zone, borough, vendor, payment). Địa lý theo điểm ĐÓN.
-- Mỗi bảng chứa nhiều mức tổng hợp: khi truy vấn PHẢI lọc đủ mọi cột chiều (giá trị cụ thể hoặc ALL_*).
WITH base AS (
    SELECT
        d.year_number,
        d.quarter_name,
        d.year_month,
        l.service_zone,
        l.borough,
        v.vendor_abbreviation,
        p.payment_type_name,
        {{ base_measures() }}
    FROM {{ ref('fact_taxitrip') }} f
    JOIN {{ source('dds', 'dim_date') }} d ON d.date_key = f.pickup_date_key
    JOIN {{ source('dds', 'dim_location') }} l ON l.location_key = f.pickup_location_key
    JOIN {{ source('dds', 'dim_vendor') }} v ON v.vendor_key = f.vendor_key
    JOIN {{ source('dds', 'dim_paymenttype') }} p ON p.payment_type_key = f.payment_type_key
    GROUP BY 1, 2, 3, 4, 5, 6, 7
)

SELECT
    CASE
        WHEN GROUPING(year_number) = 1 THEN 'ALL'
        WHEN GROUPING(quarter_name) = 1 THEN 'YEAR'
        WHEN GROUPING(year_month) = 1 THEN 'QUARTER'
        ELSE 'MONTH'
    END AS time_level,
    {{ cube_label('year_number', 'YEAR') }} AS year_label,
    {{ cube_label('quarter_name', 'QUARTER') }} AS quarter_label,
    {{ cube_label('year_month', 'MONTH') }} AS month_label,
    {{ cube_label('service_zone', 'SERVICE_ZONE') }} AS service_zone,
    {{ cube_label('borough', 'BOROUGH') }} AS borough,
    {{ cube_label('vendor_abbreviation', 'VENDOR') }} AS vendor_abbreviation,
    {{ cube_label('payment_type_name', 'PAYMENT_TYPE') }} AS payment_type_name,
    GROUPING(year_number, quarter_name, year_month,
             service_zone, borough, vendor_abbreviation, payment_type_name) AS grouping_id,
    {{ cube_measures() }}
FROM base
GROUP BY
    ROLLUP (year_number, quarter_name, year_month),
    CUBE (service_zone, borough, vendor_abbreviation, payment_type_name)
