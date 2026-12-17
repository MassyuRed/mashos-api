"""Exercise the push candidate's paginated settings reader without a network."""
from pathlib import Path
import asyncio
import os
import sys
from unittest.mock import AsyncMock
from uuid import uuid4


async def check(root):
    def reject(event, args):
        if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
            raise AssertionError("Network disabled")
    sys.addaudithook(reject)
    os.environ.clear()
    os.environ.update(PYTHON_DOTENV_DISABLED="1", HOME="/nonexistent")
    sys.path.insert(0, str(root/"ai/services/ai_inference"))
    import httpx
    import report_distribution_settings_store as settings
    settings.ensure_supabase_config = lambda: None
    store = settings.ReportDistributionSettingsStore()
    ids = [str(uuid4()) for _ in range(65)]

    def answer(records, content_range, code=200):
        return httpx.Response(code, json=records, headers={"content-range":content_range})
    disabled = {"user_id":ids[0],"notification_enabled":False,"timezone_name":"Asia/Tokyo","delivery_time_local":"16:00"}
    settings.sb_get = mock = AsyncMock(side_effect=[answer([disabled],"0-0/1"),answer([],"*/0")])
    result = await store.fetch_settings_map_for_users(ids)
    assert len(result) == 65 and not result[ids[0]]["notification_enabled"]
    assert result[ids[-1]] == settings.report_distribution_default_settings_public()
    assert [c.kwargs["params"]["limit"] for c in mock.await_args_list] == ["64","1"]
    assert all(c.kwargs["prefer"] == "count=exact" for c in mock.await_args_list)
    for invalid in [answer([disabled],"0-0/1",206), answer([disabled],"0-0/2"),answer([disabled],"0-0/*"),
                    answer([], "*/1"), answer([dict(disabled,notification_enabled="false")],"0-0/1"),
                    answer([disabled,disabled],"0-1/2"),answer([dict(disabled,user_id=ids[-1])],"0-0/1")]:
        settings.sb_get = AsyncMock(return_value=invalid)
        try:
            await store.fetch_settings_map_for_users(ids[:-1])
        except ValueError:
            continue
        raise AssertionError("Incomplete notification settings accepted")
    print("Complete and truncated preferences checked")


if __name__ == "__main__":
    asyncio.run(check(Path(sys.argv[1]).resolve()))
