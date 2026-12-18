# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import json
import os
import tempfile
from unittest import mock

from google.oauth2 import service_account

from odoo.tests.common import TransactionCase

from .. import fcm


class TestFcm(TransactionCase):
    def setUp(self):
        super().setUp()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmpdir = tmp.name
        self.client = fcm.FcmClient("/unused", mock.Mock())

    def build(self, *args, **kwargs):
        return self.client.build_message(*args, **kwargs)

    def test_shorten_body_multibyte(self):
        body = "Ticket assigned to you 😀 " * 400
        message = self.build("fid", "Title", body, {"k": "v"})
        self.assertLessEqual(len(json.dumps(message).encode("utf-8")), 4000)
        inner = message["message"]
        self.assertEqual(inner["notification"]["title"], "Title")
        self.assertEqual(inner["data"], {"k": "v"})
        self.assertTrue(inner["notification"]["body"])

    def test_shorten_platform_bodies(self):
        body = "Ticket assigned to you 😀 " * 400
        message = self.build(
            "fid",
            None,
            None,
            tag="t",
            android={"notification": {"title_loc_key": "k", "body": body}},
            apns={"payload": {"aps": {"alert": {"title-loc-key": "k", "body": body}}}},
        )
        self.assertLessEqual(len(json.dumps(message).encode("utf-8")), 4000)
        inner = message["message"]
        android = inner["android"]["notification"]
        alert = inner["apns"]["payload"]["aps"]["alert"]
        self.assertTrue(android["body"])
        self.assertTrue(body.startswith(android["body"]))
        self.assertEqual(alert["body"], android["body"])
        self.assertEqual(android["title_loc_key"], "k")
        self.assertNotIn("notification", inner)

    def test_shorten_apns_string_alert(self):
        body = "Ticket assigned to you 😀 " * 400
        message = self.build(
            "fid", None, None, apns={"payload": {"aps": {"alert": body}}}
        )
        self.assertLessEqual(len(json.dumps(message).encode("utf-8")), 4000)
        alert = message["message"]["apns"]["payload"]["aps"]["alert"]
        self.assertTrue(alert)
        self.assertTrue(body.startswith(alert))

    def test_no_title_omits_notification(self):
        android = {"notification": {"title_loc_key": "k"}}
        inner = self.build("fid", None, None, android=android)["message"]
        self.assertNotIn("notification", inner)
        self.assertEqual(inner["android"]["notification"]["title_loc_key"], "k")

    def test_title_alone_too_large(self):
        with self.assertRaises(ValueError):
            self.build("fid", "t" * 5000, "body")

    def test_missing_body_is_empty(self):
        message = self.build("fid", "t", None)
        self.assertEqual(message["message"]["notification"]["body"], "")

    def test_both_blocks(self):
        with mock.patch.object(fcm.time, "time", return_value=1000):
            inner = self.build("fid", "t", "b", {"id": 5}, ttl=3600)["message"]
        self.assertEqual(inner["fid"], "fid")
        self.assertNotIn("token", inner)
        self.assertEqual(inner["data"], {"id": "5"})
        self.assertEqual(inner["notification"], {"title": "t", "body": "b"})
        self.assertEqual(inner["android"], {"priority": "HIGH", "ttl": "3600s"})
        self.assertEqual(
            inner["apns"],
            {
                "headers": {
                    "apns-push-type": "alert",
                    "apns-priority": "10",
                    "apns-expiration": "4600",
                },
                "payload": {"aps": {"sound": "default"}},
            },
        )

    def test_tag(self):
        inner = self.build("fid", "t", "b", tag="x")["message"]
        self.assertEqual(inner["android"]["notification"], {"tag": "x"})
        self.assertEqual(inner["apns"]["headers"]["apns-collapse-id"], "x")
        inner = self.build("fid", "t", "b")["message"]
        self.assertNotIn("notification", inner["android"])
        self.assertNotIn("apns-collapse-id", inner["apns"]["headers"])

    def test_tag_limit(self):
        with self.assertRaises(ValueError):
            self.build("fid", "t", "b", tag="k" * 65)
        self.build("fid", "t", "b", tag="k" * 64)

    def test_analytics_label(self):
        message = self.build("fid", "t", "b", analytics_label="label_1")
        self.assertEqual(
            message["message"]["fcm_options"], {"analytics_label": "label_1"}
        )
        self.assertNotIn("fcm_options", self.build("fid", "t", "b")["message"])
        with self.assertRaises(ValueError):
            self.build("fid", "t", "b", analytics_label="a b")

    def test_platform_overrides(self):
        inner = self.build(
            "fid",
            "t",
            "b",
            tag="t1",
            android={"priority": "NORMAL", "notification": {"channel_id": "x"}},
            apns={
                "headers": {"apns-priority": "5"},
                "payload": {"aps": {"sound": None, "badge": 1}},
            },
        )["message"]
        self.assertEqual(inner["android"]["priority"], "NORMAL")
        self.assertEqual(
            inner["android"]["notification"], {"tag": "t1", "channel_id": "x"}
        )
        self.assertEqual(inner["android"]["ttl"], "86400s")
        self.assertEqual(inner["apns"]["headers"]["apns-priority"], "5")
        self.assertEqual(inner["apns"]["headers"]["apns-push-type"], "alert")
        self.assertEqual(inner["apns"]["payload"]["aps"], {"badge": 1})
        inner = self.build("fid", "t", "b", apns={"payload": {"aps": {"sound": None}}})[
            "message"
        ]
        self.assertNotIn("payload", inner["apns"])

    def test_zero_ttl_expires_at_once(self):
        message = self.build("fid", "t", "b", ttl=0)
        self.assertEqual(message["message"]["apns"]["headers"]["apns-expiration"], "0")

    def test_send_unregistered_raises_fcm_error(self):
        response = mock.Mock(status_code=404)
        response.json.return_value = {
            "error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}
        }
        self.client.session.post.return_value = response
        self.patch(fcm.FcmClient, "access_token", lambda self: ("proj", "acc"))
        with self.assertRaises(fcm.FcmError) as raised:
            self.client.send({})
        self.assertEqual(raised.exception.code, "UNREGISTERED")
        self.assertEqual(raised.exception.status, 404)

    def test_send_other_error(self):
        response = mock.Mock(status_code=500)
        response.json.side_effect = ValueError
        self.client.session.post.return_value = response
        self.patch(fcm.FcmClient, "access_token", lambda self: ("proj", "acc"))
        with self.assertRaises(fcm.FcmError) as ctx:
            self.client.send({})
        self.assertEqual(ctx.exception.status, 500)

    def make_key_file(self, name="key.json"):
        path = os.path.join(self.tmpdir, name)
        with open(path, "w") as key_file:
            key_file.write("{}")
        return path

    def test_access_token_refreshes_only_when_invalid(self):
        credentials = mock.Mock(project_id="p", token="t", valid=False)

        def refresh(request):
            credentials.valid = True

        credentials.refresh.side_effect = refresh
        self.patch(fcm.FcmClient, "_credentials", {})
        self.client.service_account_path = self.make_key_file()
        with mock.patch.object(
            service_account.Credentials,
            "from_service_account_file",
            return_value=credentials,
        ):
            self.assertEqual(self.client.access_token(), ("p", "t"))
            self.client.access_token()
            self.assertEqual(credentials.refresh.call_count, 1)
            credentials.valid = False
            self.client.access_token()
            self.assertEqual(credentials.refresh.call_count, 2)

    def test_token_refresh_has_the_send_timeout(self):
        session = mock.Mock()
        session.request.return_value = mock.Mock(
            status_code=200, headers={}, content=b"{}"
        )
        credentials = mock.Mock(project_id="p", token="t", valid=False)

        def refresh(request):
            request(
                method="POST",
                url="https://oauth2.googleapis.com/token",
                headers={},
                body=b"",
            )

        credentials.refresh.side_effect = refresh
        self.patch(fcm.FcmClient, "_credentials", {})
        client = fcm.FcmClient(self.make_key_file(), session)
        with mock.patch.object(
            service_account.Credentials,
            "from_service_account_file",
            return_value=credentials,
        ):
            client.access_token()
        self.assertEqual(session.request.call_args[1]["timeout"], fcm.TIMEOUT)

    def test_same_path_shares_entry_and_new_mtime_rebuilds(self):
        path = self.make_key_file()
        self.client.service_account_path = path
        self.patch(fcm.FcmClient, "_credentials", {})
        with mock.patch.object(
            service_account.Credentials,
            "from_service_account_file",
            side_effect=lambda *a, **k: mock.Mock(
                project_id="p", token="t", valid=True
            ),
        ) as build:
            self.client.access_token()
            self.client.access_token()
            self.assertEqual(build.call_count, 1)
            stat = os.stat(path)
            os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 10 ** 9))
            self.client.access_token()
            self.assertEqual(build.call_count, 2)

    def test_slow_refresh_does_not_block_other_accounts(self):
        path_a = self.make_key_file("a.json")
        path_b = self.make_key_file("b.json")
        slow = mock.Mock(project_id="a", token="a", valid=False)
        fast = mock.Mock(project_id="b", token="b", valid=True)
        results = {}

        def slow_refresh(request):
            # Another account must get its token while this refresh is running.
            other = fcm.FcmClient(path_b, mock.Mock())
            results["other"] = other.access_token()
            slow.valid = True

        slow.refresh.side_effect = slow_refresh
        creds = {path_a: slow, path_b: fast}
        self.patch(fcm.FcmClient, "_credentials", {})
        with mock.patch.object(
            service_account.Credentials,
            "from_service_account_file",
            side_effect=lambda path, scopes: creds[path],
        ):
            self.client.service_account_path = path_a
            self.assertEqual(self.client.access_token(), ("a", "a"))
        self.assertEqual(results["other"], ("b", "b"))
