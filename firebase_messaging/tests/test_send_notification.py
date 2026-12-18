# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from unittest import mock

from odoo.tests.common import TransactionCase

from .. import fcm

LOGGER = "odoo.addons.firebase_messaging.models.res_users"


class TestSendNotification(TransactionCase):
    def setUp(self):
        super().setUp()
        Users = self.env["res.users"].with_context(no_reset_password=True)
        group = self.env.ref("base.group_user").id
        self.user_a = Users.create(
            {
                "name": "A",
                "login": "send_a",
                "email": "a@x.com",
                "groups_id": [(6, 0, [group])],
            }
        )
        self.user_b = Users.create(
            {
                "name": "B",
                "login": "send_b",
                "email": "b@x.com",
                "groups_id": [(6, 0, [group])],
            }
        )
        Device = self.env["firebase.messaging.device"].sudo()
        self.devices = Device.create(
            [
                {"fid": "good", "user_id": self.user_a.id},
                {"fid": "dead", "user_id": self.user_a.id},
                {"fid": "boom", "user_id": self.user_a.id, "platform": "ios"},
            ]
        )
        self.messages = []
        self.errors = {
            "dead": fcm.FcmError(404, "UNREGISTERED"),
            "boom": fcm.FcmError(401, "THIRD_PARTY_AUTH_ERROR"),
        }

        def fake_send(client, message):
            self.messages.append(message["message"])
            if message["message"]["fid"] in self.errors:
                raise self.errors[message["message"]["fid"]]

        self.patch(fcm.FcmClient, "send", fake_send)
        self.patch(fcm.FcmClient, "access_token", lambda client: ("proj", "acc"))
        self.env["ir.config_parameter"].sudo().set_param(
            "firebase_messaging.service_account_path", "/etc/odoo/firebase/key.json"
        )

    @property
    def sent(self):
        return [m["fid"] for m in self.messages]

    def test_dead_deleted_after_batch_and_errors_logged(self):
        boom_id = self.devices.filtered(lambda d: d.fid == "boom").id
        with self.assertLogs(LOGGER, level="INFO") as logs:
            self.user_a.sudo()._send_firebase_notification("t", "b", {})
        self.assertEqual(sorted(self.sent), ["boom", "dead", "good"])
        self.assertEqual(self.devices.exists().mapped("fid"), ["good", "boom"])
        text = "\n".join(logs.output)
        self.assertIn("HTTP 401 THIRD_PARTY_AUTH_ERROR", text)
        self.assertIn("device %s (ios)" % boom_id, text)
        for fid in ("good", "dead", "boom"):
            self.assertNotIn(fid, text)

    def test_sender_id_mismatch_deleted_invalid_argument_kept(self):
        self.errors = {
            "dead": fcm.FcmError(403, "SENDER_ID_MISMATCH"),
            "boom": fcm.FcmError(400, "INVALID_ARGUMENT"),
        }
        with self.assertLogs(LOGGER, level="ERROR"):
            self.user_a.sudo()._send_firebase_notification("t", "b", {})
        self.assertEqual(self.devices.exists().mapped("fid"), ["good", "boom"])

    def test_no_devices_makes_no_token_request_or_call(self):
        token = mock.Mock()
        self.patch(fcm.FcmClient, "access_token", token)
        self.user_b.sudo()._send_firebase_notification("t", "b")
        token.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_bad_path_sends_nothing(self):
        self.patch(
            fcm.FcmClient,
            "access_token",
            mock.Mock(side_effect=FileNotFoundError("missing")),
        )
        with self.assertLogs(LOGGER, level="ERROR"):
            self.user_a.sudo()._send_firebase_notification("t", "b")
        self.assertEqual(self.sent, [])

    def test_unset_path_sends_nothing(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "firebase_messaging.service_account_path", False
        )
        with self.assertLogs(LOGGER, level="WARNING"):
            self.user_a.sudo()._send_firebase_notification("t", "b")
        self.assertEqual(self.sent, [])

    def test_bad_option_sends_nothing(self):
        with self.assertLogs(LOGGER, level="ERROR"):
            self.user_a.sudo()._send_firebase_notification("t", "b", tag="k" * 70)
        self.assertEqual(self.sent, [])

    def test_oversized_message_sends_nothing(self):
        with self.assertLogs(LOGGER, level="ERROR"):
            self.user_a.sudo()._send_firebase_notification("t" * 5000, "b")
        self.assertEqual(self.sent, [])
