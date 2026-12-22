import unittest
from unittest.mock import AsyncMock, patch

import src.helper as helper


class FakeGuild:
    id = 123


class FakeMember:
    id = 456
    name = "Player"
    bot = False


class FakeSession:
    def get(self, url):
        raise OSError(f"stats API unavailable: {url}")


class TestMemberStatsLookup(unittest.IsolatedAsyncioTestCase):
    async def test_query_returns_empty_ids_after_retries_fail(self):
        with patch("src.helper.API_MAX_RETRIES", 1):
            result = await helper._query_member_stats("Player", "EA", FakeSession())

        self.assertEqual(result, (None, None, None))

    async def test_update_uses_saved_player_id_when_nucleus_id_exists(self):
        guild = FakeGuild()
        member = FakeMember()
        data = {"123": {"456": {"name": "Player", "nucleus_id": 789, "player_id": 987}}}
        session = object()

        with patch("src.helper.bot.wait_until_ready", new=AsyncMock()), \
            patch("src.helper.get_player_entry", return_value=data["123"]["456"]), \
            patch("src.helper.load_data", return_value=data), \
            patch("src.helper._query_member_stats", new=AsyncMock(return_value=(None, None, None))) as query_stats, \
            patch("src.helper._query_member_profile", new=AsyncMock(return_value={"profile": True})) as fetch_stats, \
            patch("src.helper.get_rank_value_from_data", return_value=1), \
            patch("src.helper.getRankNameFromCareerRank", return_value="Major"), \
            patch("src.helper.assign_rank_role", new=AsyncMock(return_value={"success": True, "value": ""})), \
            patch("src.helper.remove_rank_role", new=AsyncMock(return_value={"success": True, "value": ""})), \
            patch("src.helper.save_data"):
            result = await helper._update_member(guild, member, session)

        query_stats.assert_awaited_once_with("Player", "EA", session)
        fetch_stats.assert_awaited_once_with(guild, session, "Player", "EA", 789, 987)
        self.assertTrue(result["success"])

    async def test_update_continues_by_name_when_stats_lookup_fails(self):
        guild = FakeGuild()
        member = FakeMember()
        session = object()

        with patch("src.helper.bot.wait_until_ready", new=AsyncMock()), \
            patch("src.helper.load_data", return_value={"123": {"456": {"name": "Player"}}}), \
            patch("src.helper.get_player_entry", return_value={"name": "Player"}), \
            patch("src.helper._query_member_stats", new=AsyncMock(return_value=(None, None, None))), \
            patch("src.helper._search_member_ids", new=AsyncMock(return_value=(None, None))), \
            patch("src.helper._query_member_profile", new=AsyncMock(return_value=None)) as fetch_stats:
            result = await helper._update_member(guild, member, session)

        fetch_stats.assert_awaited_once_with(guild, session, "Player", "EA", None, None)
        self.assertFalse(result["success"])

    async def test_update_uses_search_ids_when_name_not_indexed(self):
        guild = FakeGuild()
        member = FakeMember()
        session = object()

        with patch("src.helper.bot.wait_until_ready", new=AsyncMock()), \
            patch("src.helper.load_data", return_value={"123": {"456": {"name": "Player"}}}), \
            patch("src.helper.get_player_entry", return_value={"name": "Player"}), \
            patch("src.helper._query_member_stats", new=AsyncMock(return_value=(None, None, None))), \
            patch("src.helper._search_member_ids", new=AsyncMock(return_value=("111", "222"))), \
            patch("src.helper._query_member_profile", new=AsyncMock(return_value=None)) as fetch_stats:
            await helper._update_member(guild, member, session)

        fetch_stats.assert_awaited_once_with(guild, session, "Player", "EA", "111", "222")

    async def test_search_only_accepts_exact_name_match(self):
        class Resp:
            status = 200
            def __init__(self, data): self.data = data
            async def json(self): return self.data
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        class Session:
            def __init__(self, data): self.data = data
            def get(self, url): return Resp(self.data)

        results = [
            {"personaName": "RealMyztX", "userId": "1", "personaId": "2"},
            {"personaName": "realmyzt", "userId": "3", "personaId": "4"},
        ]
        self.assertEqual(await helper._search_member_ids("RealMyzt", Session(results)), ("3", "4"))
        self.assertEqual(await helper._search_member_ids("RealMyzt", Session(results[:1])), (None, None))
        with patch("src.helper.asyncio.sleep", new=AsyncMock()):
            self.assertEqual(await helper._search_member_ids("RealMyzt", FakeSession()), (None, None))

        class FlakySession(Session):
            calls = 0
            def get(self, url):
                FlakySession.calls += 1
                if FlakySession.calls == 1:
                    raise OSError("transient")
                return Resp(self.data)

        with patch("src.helper.asyncio.sleep", new=AsyncMock()):
            self.assertEqual(await helper._search_member_ids("RealMyzt", FlakySession(results)), ("3", "4"))
        self.assertEqual(FlakySession.calls, 2)

    async def test_search_backs_off_exponentially(self):
        with patch("src.helper.asyncio.sleep", new=AsyncMock()) as sleep:
            await helper._search_member_ids("RealMyzt", FakeSession())
        self.assertEqual(
            [c.args[0] for c in sleep.await_args_list],
            [2 ** a for a in range(1, helper.API_MAX_RETRIES)],
        )

    async def test_profile_retries_503_and_player_not_found(self):
        class Resp:
            url = "url"
            def __init__(self, status, body): self.status, self.body = status, body
            async def text(self): return self.body
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

        class Session:
            calls = 0
            def __init__(self, *resp): self.resp = resp
            def get(self, url):
                self.calls += 1
                return Resp(*self.resp)

        for resp in ((404, '{"errors":["Player not found"]}'), (503, "upstream connect error")):
            session = Session(*resp)
            with patch("src.helper.asyncio.sleep", new=AsyncMock()):
                self.assertIsNone(await helper._query_member_profile(FakeGuild(), session, "Player", "EA", None, None))
            self.assertEqual(session.calls, helper.API_MAX_RETRIES)


if __name__ == "__main__":
    unittest.main()
