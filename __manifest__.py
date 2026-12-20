# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
{
    "name": "MBA - API de Consumo de Clientes (MBA Consultings)",
    "version": "20.0.1.0.0",
    "category": "Accounting/Accounting",
    "summary": "Endpoint de ingesta de consumo para mba_client_consumption (MBA Consultings)",
    "author": "MBA Consultings, Brooks Gonzalez",
    "website": "https://mbaconsultings.com",
    "license": "LGPL-3",
    "depends": ["mba_client_consumption"],
    "data": [
        "views/mba_client_subscription_views.xml",
        "views/mba_client_consumption_line_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}
