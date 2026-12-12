# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# FIDs are base64url strings of 22 chars; 64 leaves room and rejects junk.
FID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,64}")


class FirebaseMessagingDevice(models.Model):
    _name = "firebase.messaging.device"
    _description = "Firebase Messaging Device"

    fid = fields.Char(string="Firebase Installation ID", required=True)
    platform = fields.Selection([("android", "Android"), ("ios", "iOS")])
    user_id = fields.Many2one(
        "res.users", required=True, index=True, ondelete="cascade"
    )
    last_seen = fields.Datetime(required=True, default=fields.Datetime.now)

    _sql_constraints = [
        ("fid_unique", "unique(fid)", "This device is already registered."),
    ]

    @api.model
    def register_device(self, fid, platform=None):
        if not fid:
            raise UserError(_("The Firebase Installation ID is empty."))
        if not FID_PATTERN.fullmatch(fid):
            raise UserError(_("The Firebase Installation ID is not valid."))
        if platform and platform not in dict(self._fields["platform"].selection):
            raise UserError(_("Unknown device platform: %s") % platform)
        devices = self.sudo()
        values = {
            "fid": fid,
            "user_id": self.env.uid,
            "last_seen": fields.Datetime.now(),
        }
        if platform:
            values["platform"] = platform
        current = devices.search([("fid", "=", fid)])
        if current:
            current.write(values)
        else:
            devices.create(values)
        return True

    @api.model
    def unregister_device(self, fid):
        if not fid:
            return True
        self.sudo().search([("fid", "=", fid), ("user_id", "=", self.env.uid)]).unlink()
        return True
