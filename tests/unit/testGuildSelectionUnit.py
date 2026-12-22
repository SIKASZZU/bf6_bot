import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

import discord

import src.helper as helper


class FakeGuild:
    def __init__(self, guild_id, members=None):
        self.id = guild_id
        self.name = f"Guild {guild_id}"
        self.members = members or []


    async def fetch_member(self, member_id):
        for member in self.members:
            if getattr(member, "id", None) == int(member_id):
                return member
        return None

class FakeMember:
    def __init__(self, member_id, name=None):
        self.id = int(member_id)
        self.name = name or str(member_id)
        self.bot = False


class FakeChannel:
    def __init__(self, channel_id):
        self.id = channel_id
        self.name = f"channel-{channel_id}"

class FakeResponse:
    def __init__(self, is_done=False):
        self._is_done = is_done
        self.messages = []

    def is_done(self):
        return self._is_done

    async def send_message(self, message, **kwargs):
        self.messages.append((message, kwargs))


class FakeFollowup:
    def __init__(self):
        self.messages = []

    async def send(self, message, **kwargs):
        self.messages.append((message, kwargs))


class FakeInteraction:
    def __init__(self, is_done=False):
        self.response = FakeResponse(is_done=is_done)
        self.followup = FakeFollowup()

class DummySession:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class TestGuildSelection(unittest.IsolatedAsyncioTestCase):
    async def test_run_guild_update_updates_every_member_of_the_given_guild(self):
        guild_a = FakeGuild(111, [FakeMember(1, "Alice")])
        guild_b = FakeGuild(222, [FakeMember(1, "Bob"), FakeMember(2, "Carol")])

        with patch("src.helper.load_config", return_value={"222": {"channel_id": 999}, "111": {"channel_id": 999}}), \
            patch("src.helper.load_data", return_value={"222": {"1": {}, "2": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.bot.get_channel", return_value=FakeChannel(999)), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(return_value={"success": True})) as update_member:
            await helper._run_guild_update(guild_b)

        self.assertEqual(update_member.await_count, 2)
        self.assertTrue(all(call.args[0] is guild_b for call in update_member.await_args_list))

    async def test_run_guild_update_resolves_configured_channel(self):
        guild = FakeGuild(111, [FakeMember(1, "Alice")])

        with patch("src.helper.load_config", return_value={"111": {"channel_id": 999}}), \
            patch("src.helper.load_data", return_value={"111": {"1": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(return_value={
                "success": True,
                "value": "",
                "assign_rank_role": {"value": "", "rank_added": None},
                "remove_rank_role": {"value": "", "rank_removed": None},
            })) as update_member:
            await helper._run_guild_update(guild)

        self.assertIs(update_member.await_args_list[0].args[0], guild)
        self.assertIs(update_member.await_args_list[0].args[1], guild.members[0])

    async def test_run_guild_update_reports_role_changes_per_member(self):
        guild = FakeGuild(111, [FakeMember(1, "Alice"), FakeMember(2, "Bob")])
        update_results = [
            {
                "success": True,
                "value": "",
                "assign_rank_role": {"value": "Assigned `Major`", "rank_added": "Major"},
                "remove_rank_role": {"value": "", "rank_removed": "Kapral"},
            },
            {
                "success": True,
                "value": "",
                "assign_rank_role": {"value": "", "rank_added": None},
                "remove_rank_role": {"value": "", "rank_removed": None},
            },
        ]

        with patch("src.helper.load_config", return_value={"111": {"channel_id": 999}}), \
            patch("src.helper.load_data", return_value={"111": {"1": {}, "2": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(side_effect=update_results)):
            update_result = await helper._run_guild_update(guild)
        self.assertTrue(update_result["success"])
        self.assertIn("Assigned", update_result["value"])

    async def test_run_guild_update_continues_after_a_member_raises(self):
        guild = FakeGuild(111, [FakeMember(1, "Alice"), FakeMember(2, "Bob")])

        with patch("src.helper.load_config", return_value={"111": {"channel_id": 999}}), \
            patch("src.helper.load_data", return_value={"111": {"1": {}, "2": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.bot.get_channel", return_value=FakeChannel(999)), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(side_effect=[Exception("boom"), {
                "success": True,
                "value": "",
                "assign_rank_role": {"value": "", "rank_added": None},
                "remove_rank_role": {"value": "", "rank_removed": None},
            }])) as update_member:
            update_result: dict = await helper._run_guild_update(guild)

        self.assertEqual(update_member.await_count, 2)
        self.assertTrue(update_result["success"])
        self.assertNotIn("boom", update_result["value"])

    async def test_run_guild_update_continues_when_a_member_has_left(self):
        bob = FakeMember(2, "Bob")
        guild = FakeGuild(111)
        not_found = discord.NotFound(
            SimpleNamespace(status=404, reason="Not Found"), {"code": 10007, "message": "Unknown Member"})
        guild.fetch_member = AsyncMock(side_effect=[not_found, bob])

        with patch("src.helper.load_data", return_value={"111": {"1": {}, "2": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(return_value={"success": True, "value": "ok"})) as update_member:
            result = await helper._run_guild_update(guild)

        update_member.assert_awaited_once()
        self.assertIs(update_member.await_args.args[1], bob)
        self.assertIn("`1`", result["failed_player_updates_summary_list"])
        self.assertIn("Unknown Member", result["failed_player_updates_summary_list"])

    async def test_run_guild_update_reports_completed_attempts(self):
        guild = FakeGuild(111, [FakeMember(1, "Alice"), FakeMember(2, "Bob")])
        on_progress = AsyncMock()

        with patch("src.helper.load_config", return_value={"111": {"channel_id": 999}}), \
            patch("src.helper.load_data", return_value={"111": {"1": {}, "2": {}}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": True, "issues": []}), \
            patch("src.helper.aiohttp.ClientSession", return_value=DummySession()), \
            patch("src.helper._update_member", new=AsyncMock(side_effect=[
                Exception("boom"),
                {"success": True, "value": ""},
            ])):
            await helper._run_guild_update(guild, on_progress=on_progress)

        self.assertEqual(
            on_progress.await_args_list,
            [call(1, 2, False), call(2, 2, True)],
        )

    async def test_loop_reports_failed_requirements_to_channel(self):
        guild = FakeGuild(111)

        with patch("src.helper.bot.wait_until_ready", new=AsyncMock()), \
            patch("src.helper.bot.get_guild", return_value=guild), \
            patch("src.helper.bot.get_channel", return_value=FakeChannel(999)), \
            patch("src.helper.load_config", return_value={"111": {"channel_id": 999}}), \
            patch("src.helper.check_guild_requirements", return_value={"ok": False, "issues": ["Missing role(s)"]}), \
            patch("src.helper.messages._send_embed_to_channel", new=AsyncMock()) as send:
            await helper._make_guild_update_loop(111, 3).coro()

        embed = send.await_args.args[1][0]
        self.assertIn("❌", embed.title)
        self.assertIn("Missing role(s)", embed.description)


if __name__ == "__main__":
    unittest.main()
