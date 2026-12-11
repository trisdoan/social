This module stores the Firebase Installation IDs of the mobile devices of each
user and sends notifications to them through Firebase Cloud Messaging (FCM)
HTTP v1.

A mobile app registers its device with two JSON-RPC methods. Other Odoo
modules send a notification with ``res.users._send_firebase_notification``.
Android and iOS devices receive messages.
