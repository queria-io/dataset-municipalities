{# 緯度経度を求める所在地の一覧（int_tsukuba_geocode が geocoder に渡す）。
   所在地に緯度経度が無い一覧の所在地を 1 つずつにする。駐輪場は所在地を「;」でつないでいるので、最初の 1 つを引く。
   Python のモデルは ephemeral のモデルを ref できないので、表にする #}
{{ config(materialized='table') }}

SELECT DISTINCT split_part(full_address, ';', 1) AS address
FROM (
    SELECT full_address FROM {{ ref('stg_tsukuba_care_service') }}
    UNION ALL SELECT full_address FROM {{ ref('stg_tsukuba_parking') }}
    UNION ALL SELECT full_address FROM {{ ref('stg_tsukuba_bicycle_parking') }}
    UNION ALL SELECT full_address FROM {{ ref('stg_tsukuba_educational_institution') }}
    UNION ALL SELECT full_address FROM {{ ref('stg_tsukuba_polling_place') }}
    UNION ALL SELECT full_address FROM {{ ref('stg_tsukuba_public_wireless_lan') }}
)
WHERE full_address IS NOT NULL
ORDER BY address
