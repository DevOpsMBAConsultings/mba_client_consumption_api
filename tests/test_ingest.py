import json
from datetime import date

from odoo.tests import HttpCase, tagged

from ..controllers.ingest import TOKEN_PARAM


@tagged("post_install", "-at_install")
class TestMbaClientConsumptionApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.token = "mba-consumption-ingest-test-token"
        cls.client_code = "API-TEST-CLIENT"
        cls.period = "2026-03"
        cls.env["ir.config_parameter"].sudo().set_str(
            TOKEN_PARAM, cls.token
        )
        cls.partner = cls.env["res.partner"].create({
            "name": "Cliente API de consumo",
        })
        cls.subscription = cls.env["mba.client.subscription"].create({
            "partner_id": cls.partner.id,
            "client_code": cls.client_code,
            "state": "active",
        })
        cls.service = cls.env["mba.consumption.service.catalog"].create({
            "name": "WhatsApp Marketing API",
            "code": "WHATSAPP_MARKETING",
            "category": "whatsapp",
            "provider": "Meta",
            "unit_label": "mensaje",
            "cost_price": 0.1200,
            "sale_price": 0.3000,
        })
        cls.other_service = cls.env["mba.consumption.service.catalog"].create({
            "name": "WhatsApp Utility API",
            "code": "WHATSAPP_UTILITY",
            "category": "whatsapp",
            "provider": "Meta",
            "unit_label": "mensaje",
            "cost_price": 0.0500,
            "sale_price": 0.1500,
        })

    def _payload(self, service_code=None, quantity=3.0, **extra):
        item = {
            "service_code": service_code or self.service.code,
            "quantity": quantity,
        }
        item.update(extra)
        return {
            "client_code": self.client_code,
            "period": self.period,
            "items": [item],
        }

    def _post(self, payload, token=None, raw_data=None):
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = "Bearer %s" % token
        return self.url_open(
            "/api/mba_consumption/ingest",
            data=raw_data if raw_data is not None else json.dumps(payload),
            headers=headers,
        )

    def _line(self, service=None):
        return self.env["mba.client.consumption.line"].search([
            ("subscription_id", "=", self.subscription.id),
            ("period", "=", self.period),
            ("service_id", "=", (service or self.service).id),
        ])

    def test_01_invalid_token_returns_401(self):
        self.authenticate(None, None)
        for token in ("token-invalido", None):
            response = self._post(self._payload(), token=token)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json()["error"], "unauthorized")
        self.assertFalse(self._line())

    def test_02_create_and_idempotent_upsert(self):
        self.authenticate(None, None)
        response = self._post(self._payload(
            quantity=3.0,
            note="Primera carga",
        ), token=self.token)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["created"], 1)
        self.assertEqual(body["updated"], 0)

        lines = self._line()
        self.assertEqual(len(lines), 1)
        line = lines
        self.assertEqual(line.date, date(2026, 3, 1))
        self.assertEqual(line.period, self.period)
        self.assertAlmostEqual(line.quantity, 3.0)
        self.assertAlmostEqual(line.cost_unit, 0.12)
        self.assertAlmostEqual(line.sale_unit, 0.30)
        self.assertEqual(line.note, "Primera carga")
        self.assertEqual(line.state, "open")

        response = self._post(self._payload(
            quantity=5.0,
            cost_unit=0.15,
            sale_unit=0.45,
            note="Segunda carga",
        ), token=self.token)
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["created"], 0)
        self.assertEqual(body["updated"], 1)
        self.assertEqual(len(self._line()), 1)
        line.invalidate_recordset()
        self.assertAlmostEqual(line.quantity, 5.0)
        self.assertAlmostEqual(line.cost_unit, 0.15)
        self.assertAlmostEqual(line.sale_unit, 0.45)
        self.assertEqual(line.note, "Segunda carga")

        response = self._post(self._payload(
            quantity=5.0,
            cost_unit=0.15,
            sale_unit=0.45,
            note="Segunda carga",
        ), token=self.token)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updated"], 1)
        self.assertEqual(len(self._line()), 1)

    def test_03_invoiced_line_is_not_overwritten(self):
        self.authenticate(None, None)
        response = self._post(self._payload(quantity=2.0), token=self.token)
        self.assertEqual(response.status_code, 200)
        line = self._line()
        self.assertEqual(len(line), 1)
        line.write({"state": "invoiced"})
        self.env.flush_all()

        response = self._post(self._payload(
            quantity=99.0,
            sale_unit=1.0,
            note="No debe aplicarse",
        ), token=self.token)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"], "line_not_open")
        line.invalidate_recordset()
        self.assertEqual(line.state, "invoiced")
        self.assertAlmostEqual(line.quantity, 2.0)
        self.assertAlmostEqual(line.sale_unit, 0.30)
        self.assertEqual(len(self._line()), 1)

    def test_04_payload_validation(self):
        self.authenticate(None, None)
        response = self._post({
            "client_code": self.client_code,
            "period": "2026-13",
            "items": [],
        }, token=self.token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "invalid_period")

        response = self._post({
            "client_code": self.client_code,
            "period": self.period,
            "items": [{"service_code": "WHATSAPP_UNKNOWN", "quantity": 1}],
        }, token=self.token)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"], "unknown_service")

        response = self._post({
            "client_code": self.client_code,
            "period": self.period,
            "items": [
                {"service_code": self.service.code, "quantity": 1},
                {"service_code": self.service.code, "quantity": 2},
            ],
        }, token=self.token)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"], "duplicated_service_code")
