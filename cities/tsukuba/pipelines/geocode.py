"""施設の所在地を Queria の geocoder（https://geocoder.queria.io）で座標と市区町村コードにする。

所在地ごとに 1 回だけ問い合わせ、25 件ずつの一括変換（POST /v1/forward/batch）で呼ぶ。
Sync は GitHub OIDC を使う。ローカル実行時だけ QUERIA_API_KEY を使う。

dbt の intermediate のモデル int_tsukuba_geocode から呼ぶ。
"""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request

from shared.fetch import request
from shared.scripts import queria_token

logger = logging.getLogger("pipelines")

USER_AGENT = "dataset-tsukuba (+https://github.com/queria-io/dataset-tsukuba)"
ENDPOINT = "https://geocoder.queria.io/v1/forward/batch"
BATCH = 25
# 無料のキーは 1 分に 300 回まで。送り出しの間隔でこれを守り、応答待ちは並行させる
INTERVAL = 60 / 280
WORKERS = 8

def batch(addresses: list[str]) -> list[dict]:
    body = json.dumps({"addresses": addresses}).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "Authorization": f"Bearer {queria_token.geocoder_token()}",
    }
    items = request(
        Request(ENDPOINT, data=body, headers=headers), lambda r: json.load(r)["results"]
    )
    rows = []
    for item in items:
        best = (item.get("results") or [{}])[0]
        rows.append(
            {
                "address": item["address"],
                "latitude": best.get("latitude"),
                "longitude": best.get("longitude"),
                "local_government_code": best.get("local_government_code"),
                "match_level": best.get("match_level"),
                "coordinates_level": best.get("coordinates_level"),
            }
        )
    return rows


def geocode(addresses: list[str]) -> list[dict]:
    if addresses:
        # 認証に失敗したら全バッチをキューに積む前に止める。
        queria_token.geocoder_token()
    chunks = [addresses[i : i + BATCH] for i in range(0, len(addresses), BATCH)]
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = []
        for chunk in chunks:
            futures.append(pool.submit(batch, chunk))
            time.sleep(INTERVAL)
        rows = [row for f in futures for row in f.result()]
    logger.info(
        "geocode: %d addresses, %d with coordinates",
        len(rows),
        sum(r["latitude"] is not None for r in rows),
    )
    return rows
