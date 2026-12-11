# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import logging

import requests

from odoo import models

from .. import fcm

_logger = logging.getLogger(__name__)


class ResUsers(models.Model):
    _inherit = "res.users"

    def _send_firebase_notification(self, title, body, data=None, **options):
        """Send a notification to every registered device of these users.

        Call it once per user with `with_context(lang=user.lang)` so each user
        gets their language. Keep title and body free of sensitive data: they
        pass through Google and Apple. `options` are the keyword arguments of
        `FcmClient.build_message`. `title=None` sends no common notification, for
        text localized by the app through `android`/`apns` keys; such a call
        may target many users at once.
        """
        path = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("firebase_messaging.service_account_path")
        )
        if not path:
            _logger.warning(
                "firebase_messaging: system parameter "
                "firebase_messaging.service_account_path is not set; nothing sent."
            )
            return
        devices = (
            self.env["firebase.messaging.device"]
            .sudo()
            .search([("user_id", "in", self.ids)])
        )
        if not devices:
            return
        dead = devices.browse()
        with requests.Session() as session:
            client = fcm.FcmClient(path, session)
            try:
                client.access_token()
            except Exception as error:  # pylint: disable=broad-except
                _logger.error(
                    "firebase_messaging: cannot get an access token (%s).",
                    type(error).__name__,
                )
                return
            # Options apply to every message: check them before any HTTP call.
            try:
                messages = [
                    (
                        device,
                        client.build_message(device.fid, title, body, data, **options),
                    )
                    for device in devices
                ]
            except ValueError as error:
                _logger.error("firebase_messaging: invalid message (%s).", error)
                return
            # shortcut: one blocking HTTP call per device and no retry on 429/5xx
            # (FCM asks for a 60 s wait on 429 and backoff from 10 s on 5xx,
            # impossible inside a request); move to queue_job when one call
            # targets dozens of devices.
            for device, message in messages:
                try:
                    client.send(message)
                except fcm.FcmError as error:
                    if error.code in ("UNREGISTERED", "SENDER_ID_MISMATCH"):
                        dead |= device
                        continue
                    _logger.error(
                        "firebase_messaging: send to device %s (%s) failed, HTTP %s %s.",
                        device.id,
                        device.platform or "platform unknown",
                        error.status,
                        error.code,
                    )
                except Exception as error:  # pylint: disable=broad-except
                    _logger.error(
                        "firebase_messaging: send to device %s (%s) failed (%s).",
                        device.id,
                        device.platform or "platform unknown",
                        type(error).__name__,
                    )
        dead.unlink()
