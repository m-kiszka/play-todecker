import base64
import json
import unittest

import conftest  # noqa: F401
from playtodecker.credentials import Credentials
from playtodecker.sunshine_api import SunshineApi, validate_pin

ID_OLD = "0" * 32
ID_NEW = "abcdef0123456789abcdef0123456789"
PENDING = json.dumps({"pairings": [{"id": ID_OLD, "name": "", "address": "a"}, {"id": ID_NEW, "name": "", "address": "b"}]})


class FakeTransport:
    """Answers GET /api/pin and POST /api/pin with canned responses."""

    def __init__(self, get=(200, PENDING), post=(200, '{"status": true}'), error=None):
        self.responses = {"GET": get, "POST": post}
        self.error = error
        self.requests = []

    def __call__(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.error:
            raise self.error
        return self.responses[method]

    def posts(self):
        return [json.loads(r["body"]) for r in self.requests if r["method"] == "POST"]


CREDS = Credentials("deck", "12345678")


class SunshineApiTest(unittest.TestCase):
    def test_pair_answers_newest_pending_request_with_basic_auth_and_no_origin(self):
        transport = FakeTransport()
        ok, _ = SunshineApi(CREDS, transport).pair("1234", "Laptop")
        self.assertTrue(ok)
        self.assertEqual([r["method"] for r in transport.requests], ["GET", "POST"])
        self.assertTrue(all(r["url"] == "https://localhost:47990/api/pin" for r in transport.requests))
        self.assertEqual(transport.posts(), [{"pairing_id": ID_NEW, "pin": "1234", "name": "Laptop"}])
        headers = transport.requests[1]["headers"]
        token = base64.b64decode(headers["Authorization"].split()[1]).decode()
        self.assertEqual(token, "deck:12345678")
        # Sunshine skips the CSRF token check only for requests without Origin/Referer.
        self.assertNotIn("Origin", headers)
        self.assertNotIn("Referer", headers)

    def test_status_string_true_is_success_and_empty_name_becomes_guest(self):
        transport = FakeTransport(post=(200, '{"status": "true"}'))
        ok, _ = SunshineApi(CREDS, transport).pair("0000", "  ")
        self.assertTrue(ok)
        self.assertEqual(transport.posts()[0]["name"], "Guest")

    def test_no_pending_request(self):
        transport = FakeTransport(get=(200, '{"pairings": []}'))
        ok, message = SunshineApi(CREDS, transport).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("No guest is waiting", message)
        self.assertEqual(transport.posts(), [])

    def test_rejected_pin(self):
        ok, message = SunshineApi(CREDS, FakeTransport(post=(200, '{"status": false}'))).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("PIN", message)

    def test_wrong_login(self):
        ok, message = SunshineApi(CREDS, FakeTransport(get=(401, '{"error":"Unauthorized"}'))).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("login", message)

    def test_http_error_shows_sunshine_detail_and_garbage_body_fails(self):
        ok, message = SunshineApi(CREDS, FakeTransport(post=(400, '{"error":"Invalid CSRF token"}'))).pair("1234", "x")
        self.assertFalse(ok)
        self.assertIn("Invalid CSRF token", message)
        self.assertFalse(SunshineApi(CREDS, FakeTransport(post=(200, "<html>"))).pair("1234", "x")[0])
        self.assertFalse(SunshineApi(CREDS, FakeTransport(get=(200, "<html>"))).pair("1234", "x")[0])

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
