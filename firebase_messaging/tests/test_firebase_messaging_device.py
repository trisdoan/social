# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests.common import TransactionCase


class TestFirebaseMessagingDevice(TransactionCase):
    def setUp(self):
        super().setUp()
        Users = self.env["res.users"].with_context(no_reset_password=True)
        self.user_a = Users.create(
            {
                "name": "A",
                "login": "fm_a",
                "email": "a@x.com",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.user_b = Users.create(
            {
                "name": "B",
                "login": "fm_b",
                "email": "b@x.com",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.Device = self.env["firebase.messaging.device"]

    def _rows(self, fid=None):
        domain = [("fid", "=", fid)] if fid else []
        return self.Device.sudo().search(domain)

    def test_register_creates_row(self):
        self.Device.with_user(self.user_a).register_device("t1")
        row = self._rows("t1")
        self.assertEqual(len(row), 1)
        self.assertEqual(row.user_id, self.user_a)
        self.assertTrue(row.last_seen)

    def test_platform_stored_and_kept_when_omitted(self):
        Device = self.Device.with_user(self.user_a)
        Device.register_device("t1", platform="ios")
        Device.register_device("t1")
        self.assertEqual(self._rows("t1").platform, "ios")

    def test_unknown_platform_rejected(self):
        with self.assertRaises(UserError):
            self.Device.with_user(self.user_a).register_device("t1", platform="windows")
        self.assertFalse(self._rows("t1"))

    def test_register_twice_updates_last_seen(self):
        self.Device.with_user(self.user_a).register_device("t1")
        row = self._rows("t1")
        row.last_seen = fields.Datetime.now() - timedelta(days=5)
        old = row.last_seen
        self.Device.with_user(self.user_a).register_device("t1")
        self.assertEqual(len(self._rows("t1")), 1)
        self.assertGreater(self._rows("t1").last_seen, old)

    def test_fid_moves_to_other_user(self):
        self.Device.with_user(self.user_a).register_device("t1")
        self.Device.with_user(self.user_b).register_device("t1")
        row = self._rows("t1")
        self.assertEqual(len(row), 1)
        self.assertEqual(row.user_id, self.user_b)

    def test_invalid_fid_rejected(self):
        Device = self.Device.with_user(self.user_a)
        for fid in ("x" * 65, "bad fid!"):
            with self.assertRaises(UserError):
                Device.register_device(fid)
        Device.register_device("cAbC-123_x")
        self.assertEqual(len(self._rows("cAbC-123_x")), 1)

    def test_bad_input(self):
        with self.assertRaises(UserError):
            self.Device.with_user(self.user_a).register_device("")

    def test_isolation_between_users(self):
        self.Device.with_user(self.user_a).register_device("ta")
        self.Device.with_user(self.user_b).register_device("tb")
        with self.assertRaises(AccessError):
            self.Device.with_user(self.user_a).search([])
        self.Device.with_user(self.user_a).unregister_device("tb")
        self.assertEqual(len(self._rows("tb")), 1)
        self.Device.with_user(self.user_a).unregister_device("ta")
        self.assertFalse(self._rows("ta"))

    def test_admin_sees_and_deletes_all_devices(self):
        self.Device.with_user(self.user_a).register_device("ta")
        admin = self.env.ref("base.user_admin")
        devices = self.Device.with_user(admin).search([])
        self.assertIn("ta", devices.mapped("fid"))
        devices.filtered(lambda d: d.fid == "ta").unlink()
        self.assertFalse(self._rows("ta"))
