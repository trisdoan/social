# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import functools
import json
import logging
import os
import re
import threading
import time

from google.auth.transport.requests import Request
from google.oauth2 import service_account

_logger = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
SEND_URL = "https://fcm.googleapis.com/v1/projects/%s/messages:send"
MAX_MESSAGE_BYTES = 4000
# FCM recommends at least 10 seconds; bounds each send and token refresh request
TIMEOUT = 10
DEFAULT_TTL = 86400
APNS_COLLAPSE_ID_BYTES = 64
ANALYTICS_LABEL = re.compile(r"[a-zA-Z0-9\-_.~%]{1,50}")


class FcmError(Exception):
    """A failed send; carries the HTTP status and the FCM error code."""

    def __init__(self, status, code=None):
        super().__init__("FCM answered HTTP %s %s" % (status, code))
        self.status = status
        self.code = code


class FcmClient:
    """Sends messages to FCM with one service account over one HTTP session."""

    _credentials = {}
    _lock = threading.Lock()

    def __init__(self, service_account_path, session):
        self.service_account_path = service_account_path
        self.session = session

    def access_token(self):
        """Return (project_id, access_token); refresh only when expired.

        Minting a token signs a JWT and calls Google's token endpoint, and the
        token lives about an hour, so it is cached and reused. Odoo serves
        requests from many threads sharing this class-level cache, so locking
        stops two threads refreshing the same token or building duplicate
        credentials. The class lock guards the cache only; each account
        refreshes under its own lock, so a slow refresh never blocks other
        accounts. The cache key is the key file's path and mtime, so replacing
        the file builds new credentials. The cache is per process and entries
        for old mtimes are never evicted.
        """
        path = self.service_account_path
        key = (path, os.stat(path).st_mtime_ns)
        with self._lock:
            entry = self._credentials.get(key)
            if entry is None:
                entry = (
                    service_account.Credentials.from_service_account_file(
                        self.service_account_path, scopes=[SCOPE]
                    ),
                    threading.Lock(),
                )
                self._credentials[key] = entry
        credentials, lock = entry
        with lock:
            if not credentials.valid:
                credentials.refresh(
                    functools.partial(Request(self.session), timeout=TIMEOUT)
                )
            return credentials.project_id, credentials.token

    def shorten_body(self, message, limit=MAX_MESSAGE_BYTES):
        """Cut the bodies so the JSON message fits in `limit` bytes.

        Cuts the common notification body, the Android `notification.body`
        and the APNs alert body (dict `body` or string `alert`) to one byte
        length. Cuts UTF-8 bytes and decodes with errors='ignore', so a
        multi-byte character is never split. Titles, localization keys and
        data stay intact.
        """

        def size():
            return len(json.dumps(message).encode("utf-8"))

        if size() <= limit:
            return message
        inner = message["message"]
        aps = inner.get("apns", {}).get("payload", {}).get("aps", {})
        alert = aps.get("alert")
        candidates = [
            (inner.get("notification", {}), "body"),
            (inner.get("android", {}).get("notification", {}), "body"),
            (aps, "alert") if isinstance(alert, str) else (alert or {}, "body"),
        ]
        slots = [
            (container, key, container[key].encode("utf-8"))
            for container, key in candidates
            if isinstance(container.get(key), str)
        ]
        if not slots:
            raise ValueError("message too large: no body to shorten")

        def fits(length):
            for container, key, raw in slots:
                container[key] = raw[:length].decode("utf-8", errors="ignore")
            return size() <= limit

        # Longest byte prefix, shared by all bodies, that fits.
        low, high = 0, max(len(raw) for _container, _key, raw in slots)
        while low < high:
            mid = (low + high + 1) // 2
            if fits(mid):
                low = mid
            else:
                high = mid - 1
        fits(low)
        if size() > limit:
            raise ValueError("message too large: title and data exceed the limit")
        return message

    def merge(self, base, override):
        """Merge `override` into `base` in place and return it.

        Nested dicts merge recursively, a `None` value removes the key, and
        any dict left empty is dropped.
        """
        for key, value in override.items():
            if value is None:
                base.pop(key, None)
            elif isinstance(value, dict) and isinstance(base.get(key), dict):
                self.merge(base[key], value)
                if not base[key]:
                    del base[key]
            else:
                base[key] = value
        return base

    def build_message(
        self,
        fid,
        title,
        body,
        data=None,
        tag=None,
        ttl=DEFAULT_TTL,
        analytics_label=None,
        android=None,
        apns=None,
    ):
        """Build the FCM v1 message for the device with Firebase Installation ID `fid`.

        The message carries an `android` and an `apns` block; FCM applies the one
        that matches the device. `tag` replaces the notification already on
        screen (Android tag, APNs collapse id of at most 64 bytes).
        `analytics_label` is 1 to 50 of letters, digits and -_.~%. `android` and
        `apns` are FCM AndroidConfig and ApnsConfig fields merged over the
        defaults; a `None` value removes a key.
        """
        if analytics_label is not None and not ANALYTICS_LABEL.fullmatch(
            analytics_label
        ):
            raise ValueError("invalid analytics label")
        if tag and len(tag.encode("utf-8")) > APNS_COLLAPSE_ID_BYTES:
            raise ValueError("tag too long for APNs")
        # Android HIGH: FCM tries to deliver at once, even in Doze. Safe because
        # every message carries a visible notification; high priority without
        # one risks FCM downgrading later messages.
        android_block = {"priority": "HIGH", "ttl": "%ds" % int(ttl)}
        # apns-push-type alert: the payload shows a notification (alert/sound),
        # and Apple requires the header to match the payload. apns-priority 10
        # is Apple's advice for notifications needing immediate attention (use 5
        # otherwise, via the `apns` override); it is also FCM's default. Data-only
        # messages would need priority 5 and push type background.
        headers = {
            "apns-push-type": "alert",
            "apns-priority": "10",
            "apns-expiration": str(int(time.time()) + int(ttl)) if int(ttl) else "0",
        }
        if tag:
            android_block["notification"] = {"tag": tag}
            headers["apns-collapse-id"] = tag
        apns_block = {"headers": headers, "payload": {"aps": {"sound": "default"}}}
        message = {
            "message": {
                "fid": fid,
                "data": {str(k): str(v) for k, v in (data or {}).items()},
                "android": self.merge(android_block, android or {}),
                "apns": self.merge(apns_block, apns or {}),
            },
        }
        if title is not None:
            message["message"]["notification"] = {"title": title, "body": body or ""}
        if analytics_label is not None:
            message["message"]["fcm_options"] = {"analytics_label": analytics_label}
        return self.shorten_body(message)

    def send(self, message):
        project_id, access_token = self.access_token()
        response = self.session.post(
            SEND_URL % project_id,
            data=json.dumps(message),
            headers={
                "Authorization": "Bearer %s" % access_token,
                "Content-Type": "application/json; charset=UTF-8",
            },
            timeout=TIMEOUT,
        )
        if not 200 <= response.status_code < 300:
            raise FcmError(response.status_code, self.error_code(response))
        return response

    def error_code(self, response):
        try:
            error = response.json().get("error", {})
        except ValueError:
            return None
        for detail in error.get("details", []):
            if detail.get("errorCode"):
                return detail["errorCode"]
        return error.get("status")
