**Mobile app.** Use the Firebase Installation ID (FID) APIs, not the deprecated
registration-token APIs, and never both.

* Enable FID registration. Android: ``<meta-data
  android:name="firebase_messaging_installation_id_enabled"
  android:value="true"/>`` in ``AndroidManifest.xml``. iOS:
  ``FirebaseMessagingInstallationIdEnabled = YES`` in ``Info.plist``.
* On every launch and sign-in call ``register()``, read the FID, and call
  ``firebase.messaging.device.register_device(fid, platform=None)`` over
  JSON-RPC as the signed-in user. This keeps ``last_seen`` current.
* Pass ``platform`` as ``"android"`` or ``"ios"`` so admins can tell a user's
  devices apart. Any other value is rejected and omitting it keeps the stored
  value. Sending does not depend on it: FCM applies the Android or APNs block
  that matches the device.
* On sign-out call ``firebase.messaging.device.unregister_device(fid)`` first,
  then the SDK ``unregister()``.
* Never call ``register_device`` twice at once for the same FID: ``unique(fid)``
  makes the second call fail.

**Odoo developers.** Call, once per user so each gets their language::

    user.with_context(lang=user.lang)._send_firebase_notification(
        title, body, data=None, tag=None, ttl=86400, analytics_label=None,
        android=None, apns=None)

* The message goes to every device of the users in ``self``. The method is
  private, so JSON-RPC cannot call it: call it from server code only.
* Keep title and body free of sensitive data: they pass through Google and
  Apple and show on the lock screen. Put a record id in ``data`` and let the
  app fetch the details.
* Pushes are best effort: an offline iPhone keeps only the latest
  notification, and a failed send is only logged. The record in Odoo (activity,
  message) stays the source of truth.
* ``tag`` replaces the notification already on screen (Android tag, iOS
  ``apns-collapse-id``, at most 64 bytes), for example "Ticket #42: 5 new
  comments".
* ``analytics_label`` names the message type in the Firebase console (1 to 50
  letters, digits or ``-_.~%``).
* ``android`` and ``apns`` are FCM `AndroidConfig and ApnsConfig
  <https://firebase.google.com/docs/reference/fcm/rest/v1/projects.messages>`_
  fields merged over the defaults (Android priority ``HIGH``; APNs priority
  ``10`` and sound ``default``). A ``None`` value removes a key. For example
  ``android={"notification": {"channel_id": "tasks"}},
  apns={"payload": {"aps": {"sound": None}}}``.
* A bad ``tag`` or ``analytics_label`` is logged and nothing is sent (no
  exception is raised); FCM rejects bad ``android``/``apns`` fields with
  HTTP 400, which is logged.
* To show text in the phone's language, pass ``title=None`` and put the
  localization keys in the platform blocks; the message then has no common
  ``notification`` and the strings live in the app. Android:
  ``android={"notification": {"title_loc_key": "k_title", "body_loc_key":
  "k_body", "body_loc_args": ["x"]}}``. APNs: ``apns={"payload": {"aps":
  {"alert": {"title-loc-key": "k_title", "loc-key": "k_body", "loc-args":
  ["x"]}}}}``. Such a message does not depend on the user's language, so one
  call can target many users.
* A message over FCM's 4000-byte limit has its bodies cut (the common
  ``notification`` body, ``android.notification.body`` and the APNs alert
  body) at a character boundary; when the titles and data alone exceed the
  limit, nothing is sent and the error is logged.
