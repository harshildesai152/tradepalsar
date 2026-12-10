"""Angel SDK error logs must never carry credentials."""
import logging

from app.data.angel_log_redact import AngelRedactFilter, install, redact

LINE = ("Error occurred while making a POST request to https://x/getOIData. Error: Invalid Bad Request. "
        "Headers: {'Content-type': 'application/json', 'X-MACAddress': '89:d2:0b:c1:b1:65', "
        "'X-PrivateKey': 'mK0ON7Yz', 'Authorization': 'Bearer eyJhbGciOi.eyJzdWIi.sig-123'}, "
        "Request: {'exchange': 'NFO'}, Response: {'errorcode': 'AB1012', 'status': False}")


def test_redact_masks_key_token_and_mac():
    out = redact(LINE.replace("getOIData", "getCandleData"))
    assert "mK0ON7Yz" not in out and "eyJhbGciOi" not in out and "89:d2" not in out
    assert "'X-PrivateKey': '***'" in out and "'exchange': 'NFO'" in out


def _rec(msg, *args):
    return logging.LogRecord("sdk", logging.ERROR, __file__, 1, msg, args, None)


def test_filter_drops_expected_no_rows_and_masks_the_rest():
    f = AngelRedactFilter()
    assert f.filter(_rec(LINE)) is False                       # AB1012 getOIData: expected, dropped
    r = _rec("Headers: %s", "{'X-PrivateKey': 'abc'}")
    assert f.filter(r) is True and r.getMessage() == "Headers: {'X-PrivateKey': '***'}"


def test_installed_on_the_sdk_logger(caplog):
    import SmartApi.smartConnect as sc

    install()
    install()  # idempotent
    assert sum(isinstance(x, AngelRedactFilter) for x in sc.logger.filters) == 1
