# Copyright 2026 Trobz
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "Firebase Cloud Messaging",
    "summary": "Register mobile devices and send them notifications "
    "through Firebase Cloud Messaging",
    "version": "13.0.1.0.0",
    "category": "Social Network",
    "website": "https://github.com/OCA/social",
    "author": "Trobz, Odoo Community Association (OCA)",
    "maintainers": ["trisdoan"],
    "license": "LGPL-3",
    "development_status": "Beta",
    "depends": ["base"],
    "external_dependencies": {"python": ["google.auth"]},
    "data": [
        "security/ir.model.access.csv",
        "views/firebase_messaging_device_views.xml",
    ],
    "installable": True,
}
