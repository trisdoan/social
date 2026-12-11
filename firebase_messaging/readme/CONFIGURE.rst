Create the service-account key in the Firebase console (Project settings >
Service accounts > Generate new private key).

Put the file on the Odoo server outside git and outside the addons path, owned
by the Odoo user with mode ``600``, for example
``/etc/odoo/firebase/<project>.json``. Then set the system parameter
``firebase_messaging.service_account_path`` to that path (Settings > Technical >
System Parameters), once per database. The private key never enters the
database; only the path does.

To rotate the key, replace the file. The next send uses it, no restart needed.
One Odoo server with several databases can use a different file per database.

With ``server_environment_ir_config_parameter`` the path can be pinned from
the server-environment file, but a pinned value applies to every database on
that server.

When the parameter is empty, or the file is missing or not a valid key, the
module skips the send and writes one warning to the log.

An iOS send failing with ``HTTP 401 THIRD_PARTY_AUTH_ERROR`` means the APNs
authentication key (.p8) is missing or invalid in the Firebase project
(Project settings > Cloud Messaging), not that the Odoo key is wrong.

Devices are removed when the app signs out (``unregister_device``) or when FCM
answers ``UNREGISTERED`` or ``SENDER_ID_MISMATCH`` (app uninstalled, phone
reset, FID deleted). A lost phone that is switched off is never reported: an
administrator deletes it from Settings > Users & Companies > Mobile Devices. Internal users have no direct
access to the model; they reach it only through ``register_device`` and
``unregister_device``.
