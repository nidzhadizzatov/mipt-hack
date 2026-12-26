import asyncio

from bot import tunnel


def test_dead_tunnel_is_replaced(monkeypatch):
    """Cloudflare забыл адрес: открываем новый и сообщаем его боту, живой туннель не трогаем."""
    class Process:
        returncode, stderr = None, None

    old, new, stopped, urls = Process(), Process(), [], []
    answers = iter([True, False, True] + [False] * tunnel.FAILURES)

    async def stop(process):
        stopped.append(process)

    async def run():
        done = asyncio.Event()

        async def announce(url):
            urls.append(url)
            done.set()

        monkeypatch.setattr(tunnel, "CHECK_EVERY", 0)
        monkeypatch.setattr(tunnel, "alive", lambda: asyncio.sleep(0, next(answers, True)))
        monkeypatch.setattr(tunnel, "drain", lambda process: asyncio.sleep(0))
        monkeypatch.setattr(tunnel, "stop", stop)
        monkeypatch.setattr(tunnel, "open_tunnel", lambda program: asyncio.sleep(0, (new, "https://new.trycloudflare.com")))
        monkeypatch.setattr(tunnel, "announce", announce)
        job = asyncio.create_task(tunnel.keep("cloudflared", old))
        await asyncio.wait_for(done.wait(), 5)
        job.cancel()
        await asyncio.gather(job, return_exceptions=True)

    asyncio.run(run())
    assert urls == ["https://new.trycloudflare.com"] and stopped == [old, new]
