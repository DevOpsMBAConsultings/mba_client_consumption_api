from odoo import fields, models


class MbaClientConsumptionLine(models.Model):
    _inherit = "mba.client.consumption.line"

    note = fields.Text(string="Nota")
