"""The CZ close-call repair is scheduled a minute after every 1H close."""
from app.engine.orchestrator import Orchestrator
from app.scheduler.schedule import build_scheduler


class _Src:
    async def fetch_historical_candles(self, *a, **k):
        return 0


def test_close_call_repair_jobs_registered():
    sch = build_scheduler(Orchestrator(), source=_Src())
    ids = {j.id for j in sch.get_jobs()}
    assert {"cz_close_call_repair", "cz_close_call_repair_close"} <= ids
    t = str(sch.get_job("cz_close_call_repair").trigger)
    assert "hour='11-15'" in t and "minute='16'" in t
    assert "minute='31'" in str(sch.get_job("cz_close_call_repair_close").trigger)
