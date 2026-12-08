import base64
import json
import unittest

import conftest  # noqa: F401
from playtogedeck.credentials import Credentials
from playtogedeck.sunshine_api import SunshineApi, validate_pin

ID_OLD = "0" * 32
ID_NEW = "abcdef0123456789abcdef0123456789"
PENDING = json.dumps({"pairings": [{"id": ID_OLD, "name": "", "address": "a"}, {"id": ID_NEW, "name": "", "address": "b"}]})


class FakeTransport:
    """Canned responses keyed by method, or by (method, path) for the non-PIN endpoints."""

    def __init__(self, get=(200, PENDING), post=(200, '{"status": true}'), error=None, **routes):
        self.responses = {"GET": get, "POST": post, "DELETE": (200, '{"status": true}')}
        self.routes = routes  # e.g. clients=(200, ...), unpair=(200, ...)
        self.error = error
        self.requests = []

    def __call__(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": headers, "body": body})
        if self.error:
            raise self.error
        if url.endswith("/api/clients/list"):
            return self.routes["clients"]
        if url.endswith("/api/clients/unpair"):
            return self.routes["unpair"]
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

    def test_cancel_pending_deletes_every_waiting_request(self):
        transport = FakeTransport()
        ok, message = SunshineApi(CREDS, transport).cancel_pending()
        self.assertTrue(ok)
        deletes = [json.loads(r["body"]) for r in transport.requests if r["method"] == "DELETE"]
        self.assertEqual(deletes, [{"pairing_id": ID_OLD}, {"pairing_id": ID_NEW}])
        self.assertIn("Cancelled 2", message)

    def test_cancel_pending_with_nothing_waiting(self):
        transport = FakeTransport(get=(200, '{"pairings": []}'))
        ok, message = SunshineApi(CREDS, transport).cancel_pending()
        self.assertTrue(ok)
        self.assertIn("No pairing", message)

    def test_list_clients(self):
        body = json.dumps({"named_certs": [
            {"uuid": "u1", "name": "Laptop", "enabled": True},
            {"uuid": "u2", "name": "", "enabled": False},
            {"name": "no uuid"},
        ], "status": True})
        clients, problem = SunshineApi(CREDS, FakeTransport(clients=(200, body))).list_clients()
        self.assertEqual(problem, "")
        self.assertEqual(clients, [
            {"uuid": "u1", "name": "Laptop", "enabled": True},
            {"uuid": "u2", "name": "Unnamed device", "enabled": False},
        ])

    def test_list_clients_error(self):
        clients, problem = SunshineApi(CREDS, FakeTransport(clients=(401, ""))).list_clients()
        self.assertIsNone(clients)
        self.assertIn("login", problem)

    def test_unpair(self):
        transport = FakeTransport(unpair=(200, '{"status": true}'))
        self.assertTrue(SunshineApi(CREDS, transport).unpair("u1")[0])
        self.assertEqual(json.loads(transport.requests[0]["body"]), {"uuid": "u1"})
        self.assertFalse(SunshineApi(CREDS, FakeTransport(unpair=(200, '{"status": false}'))).unpair("u1")[0])
        self.assertFalse(SunshineApi(CREDS, FakeTransport()).unpair("")[0])


if __name__ == "__main__":
    unittest.main()
