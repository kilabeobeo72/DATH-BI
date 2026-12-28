{# Nhãn cho 1 cột trong CUBE/ROLLUP: GROUPING = 1 là dòng tổng (ALL_*), NULL/'Unknown' là UNKNOWN_* #}
{% macro cube_label(column, name, plural=none) -%}
    CASE
        WHEN GROUPING({{ column }}) = 1 THEN 'ALL_{{ plural or name ~ "S" }}'
        ELSE COALESCE(NULLIF({{ column }}::TEXT, 'Unknown'), 'UNKNOWN_{{ name }}')
    END
{%- endmacro %}

{# Cộng lại các độ đo từ CTE base. Chỉ giữ độ đo cộng được; trung bình/tỷ lệ tính ở tầng báo cáo. #}
{% macro cube_measures() -%}
    {%- for m in ['trip_count', 'passenger_count', 'trip_distance_miles', 'trip_duration_minutes',
                  'fare_amount', 'tip_amount', 'tolls_amount', 'congestion_surcharge', 'airport_fee',
                  'total_amount', 'credit_card_trip_count', 'credit_card_fare_amount',
                  'credit_card_tip_amount'] %}
    SUM({{ m }}) AS {{ m }}{{ "," if not loop.last }}
    {%- endfor %}
{%- endmacro %}

{# Gộp fact về mức hạt mịn nhất trước khi CUBE, tránh quét lại hàng chục triệu dòng #}
{% macro base_measures() -%}
    SUM(f.trip_count)::BIGINT          AS trip_count,
    SUM(f.passenger_count)::BIGINT     AS passenger_count,
    SUM(f.trip_distance_miles)         AS trip_distance_miles,
    SUM(f.trip_duration_minutes)       AS trip_duration_minutes,
    SUM(f.fare_amount)                 AS fare_amount,
    SUM(f.tip_amount)                  AS tip_amount,
    SUM(f.tolls_amount)                AS tolls_amount,
    SUM(f.congestion_surcharge)        AS congestion_surcharge,
    SUM(f.airport_fee)                 AS airport_fee,
    SUM(f.total_amount)                AS total_amount,
    COALESCE(SUM(f.trip_count) FILTER (WHERE p.payment_type_id = 1), 0)::BIGINT AS credit_card_trip_count,
    COALESCE(SUM(f.fare_amount) FILTER (WHERE p.payment_type_id = 1), 0)        AS credit_card_fare_amount,
    COALESCE(SUM(f.tip_amount) FILTER (WHERE p.payment_type_id = 1), 0)         AS credit_card_tip_amount
{%- endmacro %}
