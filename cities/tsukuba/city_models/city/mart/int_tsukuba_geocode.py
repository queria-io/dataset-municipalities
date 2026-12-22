"""施設の所在地ごとの geocoder の結果（pipelines/geocode.py）。緯度経度は市の一覧の値ではなく、所在地から求めた加工の結果"""

from pipelines import geocode


def model(dbt, session):
    dbt.config(materialized="table")
    addresses = [a for (a,) in dbt.ref("int_tsukuba_address").project("address").order("address").fetchall()]
    return session.sql(
        """
        SELECT unnest(?::STRUCT(
            address VARCHAR,
            latitude DOUBLE,
            longitude DOUBLE,
            local_government_code VARCHAR,
            match_level VARCHAR,
            coordinates_level VARCHAR
        )[], recursive := true)
        """,
        params=[geocode.geocode(addresses)],
    )
