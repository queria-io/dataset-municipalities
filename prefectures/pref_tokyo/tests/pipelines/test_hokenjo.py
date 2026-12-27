"""東京都の保健所台帳の CSV の読み取り。"""

from pipelines.hokenjo import _parse


def test_parse_preserves_line_breaks_in_operator_name():
    text = '名称,所在地,営業者\r\n店舗,○○市,"法人名\r\n代表者名\n役職\u2028氏名\r\n"\r\n'
    columns = {"名称": "name", "所在地": "address", "営業者": "operator_name"}
    assert _parse(text, columns, {}) == [
        {"name": "店舗", "address": "○○市", "operator_name": "法人名\r\n代表者名\n役職\u2028氏名\r\n"}
    ]
