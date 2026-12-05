import base64
import json
import unittest

import conftest  # noqa: F401
from playtodecker.credentials import Credentials
from playtodecker.sunshine_api import SunshineApi, validate_pin


class FakeTransport:
    def __init__(self, status=200, body='{"status": true}', error=None):
        self.status, self.body, self.error = status, body, error
        self.requests = []

    def __call__(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.error:
            raise self.error
        return self.status, self.body


CREDS = Credentials("deck", "12345678")


class SunshineApiTest(unittest.TestCase):
    def test_pair_posts_pin_with_basic_auth_and_local_origin(self):
        transport = FakeTransport()
        ok, _ = SunshineApi(CREDS, transport).pair("1234", "Laptop")
        self.assertTrue(ok)
        req = transport.requests[0]
        self.assertEqual(req["method"], "POST")
        self.assertEqual(req["url"], "https://localhost:47990/api/pin")
        self.assertEqual(json.loads(req["body"]), {"pin": "1234", "name": "Laptop"})
        token = base64.b64decode(req["headers"]["Authorization"].split()[1]).decode()
        self.assertEqual(token, "deck:12345678")
        self.assertEqual(req["headers"]["Origin"], "https://localhost:47990")

    def test_status_string_true_is_success_and_empty_name_becomes_guest(self):
        transport = FakeTransport(body='{"status": "true"}')
        ok, _ = SunshineApi(CREDS, transport).pair("0000", "  ")
        self.assertTrue(ok)
        self.assertEqual(json.loads(transport.requests[0]["body"])["name"], "Guest")

    def test_rejected_pin(self):
        ok, message = SunshineApi(CREDS, FakeTransport(body='{"status": false}')).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("PIN", message)

    def test_wrong_login(self):
        ok, message = SunshineApi(CREDS, FakeTransport(status=401, body="")).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("login", message)

    def test_other_http_error_and_garbage_body(self):
        self.assertFalse(SunshineApi(CREDS, FakeTransport(status=500)).pair("1234", "x")[0])
        self.assertFalse(SunshineApi(CREDS, FakeTransport(body="<html>")).pair("1234", "x")[0])

    def test_unreachable(self):
        ok, message = SunshineApi(CREDS, FakeTransport(error=ConnectionRefusedError("refused"))).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("not reachable", message)

    def test_invalid_pin_is_not_sent(self):
        transport = FakeTransport()
        for pin in ("", "123", "12345", "12a4"):
            self.assertFalse(SunshineApi(CREDS, transport).pair(pin, "x")[0])
            self.assertIsNotNone(validate_pin(pin))
        self.assertEqual(transport.requests, [])


if __name__ == "__main__":
    unittest.main()
