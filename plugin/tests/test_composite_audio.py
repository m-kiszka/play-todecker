import unittest

import conftest  # noqa: F401
from fakes import FakeRunner
from playtodecker.audio import AudioGuard
from playtodecker.composite import CompositeForcer, parse_xprop_value
from playtodecker.system import CommandResult


class ParseXpropTest(unittest.TestCase):
    def test_parses_value(self):
        self.assertEqual(parse_xprop_value("GAMESCOPE_COMPOSITE_FORCE(CARDINAL) = 1\n"), 1)
        self.assertEqual(parse_xprop_value("GAMESCOPE_COMPOSITE_FORCE(CARDINAL) = 0"), 0)

    def test_unset_atom(self):
        self.assertIsNone(parse_xprop_value("GAMESCOPE_COMPOSITE_FORCE:  not found."))
        self.assertIsNone(parse_xprop_value(""))


def xprop_responder(current: str):
    def respond(argv):
        if "-set" in argv:
            return CommandResult(0, "", "")
        return CommandResult(0, current, "")

    return respond


class CompositeForcerTest(unittest.IsolatedAsyncioTestCase):
    async def test_enable_sets_one_as_deck_user_on_display_0(self):
        runner = FakeRunner(xprop_responder("GAMESCOPE_COMPOSITE_FORCE:  not found."))
        forcer = CompositeForcer(runner, "deck")
        self.assertTrue(await forcer.enable())
        last = runner.calls[-1]
        self.assertEqual(last["as_user"], "deck")
        self.assertEqual(
            last["argv"],
            ["env", "DISPLAY=:0", "xprop", "-root", "-f", "GAMESCOPE_COMPOSITE_FORCE", "32c",
             "-set", "GAMESCOPE_COMPOSITE_FORCE", "1"],
        )

    async def test_restore_puts_back_zero_when_previously_unset(self):
        runner = FakeRunner(xprop_responder("GAMESCOPE_COMPOSITE_FORCE:  not found."))
        forcer = CompositeForcer(runner, "deck")
        await forcer.enable()
        await forcer.restore()
        self.assertTrue(runner.commands()[-1].endswith("-set GAMESCOPE_COMPOSITE_FORCE 0"))

    async def test_restore_keeps_users_developer_toggle(self):
        runner = FakeRunner(xprop_responder("GAMESCOPE_COMPOSITE_FORCE(CARDINAL) = 1"))
        forcer = CompositeForcer(runner, "deck")
        await forcer.enable()
        await forcer.restore()
        self.assertTrue(runner.commands()[-1].endswith("-set GAMESCOPE_COMPOSITE_FORCE 1"))

    async def test_restore_without_enable_does_nothing(self):
        runner = FakeRunner()
        await CompositeForcer(runner, "deck").restore()
        self.assertEqual(runner.calls, [])


class AudioGuardTest(unittest.IsolatedAsyncioTestCase):
    def make(self, sinks):
        """`sinks` is the sequence of values `pactl get-default-sink` returns."""
        values = iter(sinks)

        def respond(argv):
            if argv[:2] == ["pactl", "get-default-sink"]:
                return CommandResult(0, next(values) + "\n", "")
            return CommandResult(0, "", "")

        runner = FakeRunner(respond)
        return runner, AudioGuard(runner, "deck", "/run/user/1000")

    async def test_restores_speakers_when_left_on_sunshine_sink(self):
        runner, guard = self.make(["alsa_speaker", "sink-sunshine-stereo"])
        await guard.remember()
        await guard.restore()
        self.assertEqual(runner.calls[-1]["argv"], ["pactl", "set-default-sink", "alsa_speaker"])
        self.assertEqual(runner.calls[-1]["env"], {"XDG_RUNTIME_DIR": "/run/user/1000"})
        self.assertEqual(runner.calls[-1]["as_user"], "deck")

    async def test_leaves_audio_alone_when_sunshine_already_switched_back(self):
        runner, guard = self.make(["alsa_speaker", "alsa_speaker"])
        await guard.remember()
        await guard.restore()
        self.assertNotIn("set-default-sink", " ".join(runner.commands()))

    async def test_never_remembers_the_sunshine_sink(self):
        runner, guard = self.make(["sink-sunshine-stereo", "sink-sunshine-stereo"])
        await guard.remember()
        await guard.restore()
        self.assertNotIn("set-default-sink", " ".join(runner.commands()))


if __name__ == "__main__":
    unittest.main()
