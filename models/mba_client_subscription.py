from odoo import fields, models


class MbaClientSubscription(models.Model):
    _inherit = "mba.client.subscription"

    client_code = fields.Char(
        string="Código de cliente",
        index=True,
        copy=False,
        help="Código único usado por los clientes para reportar su consumo en la API.",
    )

    _client_code_unique = models.Constraint(
        "UNIQUE(client_code)",
        "El código de cliente debe ser único.",
    )
