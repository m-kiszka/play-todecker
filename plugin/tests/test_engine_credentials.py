import hashlib
import os
import stat
import sys
import tempfile
import unittest

import conftest  # noqa: F401
from fakes import FakeRunner
from playtogedeck import credentials
from playtogedeck.engine import EngineError, EngineInstaller, EngineRelease
from playtogedeck.system import CommandResult

PAYLOAD = b"fake appimage"
RELEASE = EngineRelease("1.0", "https://example.invalid/s.AppImage", hashlib.sha256(PAYLOAD).hexdigest())


def fake_download(payload=PAYLOAD):
    def download(url, dest, progress):
        with open(dest, "wb") as fh:
            fh.write(payload)
        if progress:
            progress(1.0)
        return hashlib.sha256(payload).hexdigest()

    return download


def extracting_runner(create_apprun=True):
    """Simulates `<AppImage> --appimage-extract`, which creates squashfs-root/AppRun in cwd."""

    def respond(argv):
        return CommandResult(0, "", "")

    runner = FakeRunner(respond)
    original = runner.run

    async def run(argv, env=None, as_user=None, cwd=None, timeout=30.0):
        if create_apprun and "--appimage-extract" in argv:
            os.makedirs(os.path.join(cwd, "squashfs-root"), exist_ok=True)
            open(os.path.join(cwd, "squashfs-root", "AppRun"), "w").close()
        return await original(argv, env, as_user, cwd, timeout)

    runner.run = run
    return runner


class EngineInstallerTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    async def test_installs_verifies_extracts_and_marks(self):
        inst = EngineInstaller(self.base, extracting_runner(), RELEASE, fake_download())
        self.assertFalse(inst.is_installed())
        progress = []
        await inst.install(progress.append)
        self.assertTrue(inst.is_installed())
        self.assertEqual(progress, [1.0])
        self.assertFalse(os.path.exists(os.path.join(inst.install_dir, "sunshine.AppImage")))

    async def test_rejects_checksum_mismatch_and_leaves_nothing(self):
        inst = EngineInstaller(self.base, extracting_runner(), RELEASE, fake_download(b"tampered"))
        with self.assertRaises(EngineError):
            await inst.install()
        self.assertFalse(os.path.exists(inst.install_dir))

    async def test_fails_when_extraction_produces_no_apprun(self):
        inst = EngineInstaller(self.base, extracting_runner(create_apprun=False), RELEASE, fake_download())
        with self.assertRaises(EngineError):
            await inst.install()
        self.assertFalse(inst.is_installed())

    async def test_removes_older_versions_after_install(self):
        old = os.path.join(self.base, "sunshine-0.9")
        os.makedirs(old)
        await EngineInstaller(self.base, extracting_runner(), RELEASE, fake_download()).install()
        self.assertFalse(os.path.exists(old))

    async def test_second_install_is_a_no_op(self):
        runner = extracting_runner()
        inst = EngineInstaller(self.base, runner, RELEASE, fake_download())
        await inst.install()
        calls = len(runner.calls)
        await inst.install()
        self.assertEqual(len(runner.calls), calls)


class SystemSslContextTest(unittest.TestCase):
    def test_uses_first_existing_bundle_and_keeps_verification(self):
        import ssl
        from unittest import mock

        from playtogedeck import engine

        with tempfile.TemporaryDirectory() as tmp:
            bundle = os.path.join(tmp, "ca.crt")
            open(bundle, "w").close()
            with mock.patch.object(engine.ssl, "create_default_context") as create:
                engine.system_ssl_context([os.path.join(tmp, "missing.crt"), bundle])
            create.assert_called_once_with(cafile=bundle)

        ctx = engine.system_ssl_context([])  # nothing found: Python default, still verifying
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(ctx.check_hostname)


class CredentialsTest(unittest.TestCase):
    def test_round_trip_and_owner_only_permissions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "sub", "credentials.json")
            creds = credentials.generate()
            credentials.save(path, creds)
            self.assertEqual(credentials.load(path), creds)
            if sys.platform != "win32":
                self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)

    def test_generated_password_is_eight_digits(self):
        passwords = {credentials.generate().password for _ in range(20)}
        for pw in passwords:
            self.assertRegex(pw, r"^\d{8}$")
        self.assertGreater(len(passwords), 1)
        self.assertEqual(credentials.generate().username, "deck")

    def test_applied_flag_round_trips_and_defaults_to_true_for_old_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.json")
            credentials.save(path, credentials.Credentials("u", "pass", applied=False))
            self.assertFalse(credentials.load(path).applied)
            with open(path, "w") as fh:
                fh.write('{"username": "u", "password": "pass"}')
            self.assertTrue(credentials.load(path).applied)

    def test_validate(self):
        self.assertIsNone(credentials.validate("deck", "1234"))
        self.assertIsNone(credentials.validate("my.name_1-x", "p" * 64))
        self.assertIsNotNone(credentials.validate("", "1234"))
        self.assertIsNotNone(credentials.validate("bad name", "1234"))
        self.assertIsNotNone(credentials.validate("deck", "123"))
        self.assertIsNotNone(credentials.validate("deck", "p" * 65))
        self.assertIsNotNone(credentials.validate("deck", "has space"))

    def test_load_missing_or_corrupt_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "c.json")
            self.assertIsNone(credentials.load(path))
            with open(path, "w") as fh:
                fh.write("{not json")
            self.assertIsNone(credentials.load(path))


if __name__ == "__main__":
    unittest.main()
