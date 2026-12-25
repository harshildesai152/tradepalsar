"""A page gets only the live events it asked for (app/api/ws.py)."""
import asyncio
import json

from app.api.ws import ConnectionManager


class _Socket:
    def __init__(self, events=None):
        self.query_params = {} if events is None else {"events": events}
        self.got = []

    async def accept(self):
        pass

    async def send_text(self, text):
        self.got.append(json.loads(text)["event"])


def test_each_page_gets_its_own_events():
    async def run():
        m = ConnectionManager()
        assert not m._connections and not m.wanted("cz_update")
        prices, scanner = _Socket("price_update"), _Socket("cz_update,sp_update")
        await m.connect(prices)
        await m.connect(scanner)
        assert m.wanted("price_update") and m.wanted("sp_update") and not m.wanted("stocks_update")
        older = _Socket()                     # a page loaded before the change names none: it gets all
        await m.connect(older)
        assert m.wanted("stocks_update")
        for event in ("price_update", "stocks_update", "cz_update", "sp_update"):
            await m.broadcast({"event": event})
        assert prices.got == ["price_update"] and scanner.got == ["cz_update", "sp_update"]
        assert older.got == ["price_update", "stocks_update", "cz_update", "sp_update"]
        await m.disconnect(older)
        await m.disconnect(older)             # twice does no harm
        assert not m.wanted("stocks_update") and len(m._connections) == 2

    asyncio.run(run())
