import hmac
import math
import re
from datetime import date

from odoo import http
from odoo.http import request


TOKEN_PARAM = "mba_client_consumption.ingest_token"
PERIOD_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


class MbaClientConsumptionIngestController(http.Controller):

    @staticmethod
    def _json_error(message, error, status):
        return request.make_json_response(
            {"ok": False, "error": error, "message": message},
            status=status,
        )

    @staticmethod
    def _number_or_none(value):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(number) or number < 0:
            return None
        return number

    def _has_valid_token(self):
        header = request.httprequest.headers.get("Authorization") or ""
        scheme, separator, token = header.partition(" ")
        if not separator or scheme.lower() != "bearer" or not token.strip():
            return False
        expected = request.env["ir.config_parameter"].sudo().get_str(TOKEN_PARAM)
        if not expected:
            return False
        return hmac.compare_digest(
            token.strip().encode("utf-8"),
            str(expected).encode("utf-8"),
        )

    def _validate_items(self, raw_items):
        if not isinstance(raw_items, list):
            return None, self._json_error(
                "items must be a list.", "invalid_items", 400
            )
        items = []
        seen = set()
        for index, raw_item in enumerate(raw_items):
            if not isinstance(raw_item, dict):
                return None, self._json_error(
                    "Each item must be an object.", "invalid_item", 400
                )
            service_code = raw_item.get("service_code")
            if not isinstance(service_code, str) or not service_code.strip():
                return None, self._json_error(
                    "service_code is required for item %s." % index,
                    "invalid_service_code",
                    400,
                )
            service_code = service_code.strip()
            if service_code in seen:
                return None, self._json_error(
                    "Duplicated service_code in items: %s." % service_code,
                    "duplicated_service_code",
                    400,
                )
            seen.add(service_code)
            quantity = self._number_or_none(raw_item.get("quantity"))
            if quantity is None:
                return None, self._json_error(
                    "quantity must be a non-negative number for item %s."
                    % index,
                    "invalid_quantity",
                    400,
                )
            item = {
                "service_code": service_code,
                "quantity": quantity,
            }
            for field_name in ("cost_unit", "sale_unit"):
                if field_name in raw_item and raw_item[field_name] is not None:
                    number = self._number_or_none(raw_item[field_name])
                    if number is None:
                        return None, self._json_error(
                            "%s must be a non-negative number for item %s."
                            % (field_name, index),
                            "invalid_%s" % field_name,
                            400,
                        )
                    item[field_name] = number
            if "note" in raw_item and raw_item["note"] is not None:
                if not isinstance(raw_item["note"], str):
                    return None, self._json_error(
                        "note must be a string for item %s." % index,
                        "invalid_note",
                        400,
                    )
                item["note"] = raw_item["note"]
            items.append(item)
        return items, None

    @http.route(
        ["/api/mba_consumption/ingest"],
        type="http",
        auth="none",
        methods=["POST"],
        csrf=False,
        readonly=False,
    )
    def ingest(self, **kwargs):
        if not self._has_valid_token():
            return request.make_json_response(
                {
                    "ok": False,
                    "error": "unauthorized",
                    "message": "Invalid or missing bearer token.",
                },
                status=401,
                headers={"WWW-Authenticate": "Bearer"},
            )

        try:
            body = request.get_json_data()
        except (ValueError, UnicodeDecodeError):
            return self._json_error(
                "Request body must be valid JSON.", "invalid_json", 400
            )
        if not isinstance(body, dict):
            return self._json_error(
                "Request body must be a JSON object.", "invalid_payload", 400
            )

        client_code = body.get("client_code")
        if not isinstance(client_code, str) or not client_code.strip():
            return self._json_error(
                "client_code is required.", "invalid_client_code", 400
            )
        client_code = client_code.strip()

        period = body.get("period")
        if not isinstance(period, str) or not PERIOD_RE.match(period):
            return self._json_error(
                "period must have the YYYY-MM format.", "invalid_period", 400
            )
        try:
            period_start = date.fromisoformat(period + "-01")
        except ValueError:
            return self._json_error(
                "period must have the YYYY-MM format.", "invalid_period", 400
            )

        items, error_response = self._validate_items(body.get("items"))
        if error_response:
            return error_response

        subscription = request.env["mba.client.subscription"].sudo().search([
            ("client_code", "=", client_code),
        ], limit=1)
        if not subscription:
            return self._json_error(
                "Unknown client_code.", "unknown_client", 404
            )

        Service = request.env["mba.consumption.service.catalog"].sudo()
        service_codes = [item["service_code"] for item in items]
        services = Service.search([("code", "in", service_codes)])
        services_by_code = {service.code: service for service in services}
        missing = sorted(set(service_codes) - set(services_by_code))
        if missing:
            return request.make_json_response(
                {
                    "ok": False,
                    "error": "unknown_service",
                    "message": "Unknown service_code values.",
                    "service_codes": missing,
                },
                status=404,
            )

        # Serialize ingest against monthly billing for this subscription.
        # The billing generator takes the same row lock before reading lines.
        request.env.cr.execute(
            "SELECT id FROM mba_client_subscription WHERE id = %s FOR UPDATE",
            [subscription.id],
        )

        Line = request.env["mba.client.consumption.line"].sudo()
        existing_lines = Line.search([
            ("subscription_id", "=", subscription.id),
            ("period", "=", period),
            ("service_id", "in", services.ids),
        ], order="id")
        lines_by_service = {}
        for line in existing_lines:
            lines_by_service.setdefault(line.service_id.id, []).append(line)

        conflicts = []
        for item in items:
            service = services_by_code[item["service_code"]]
            matching = lines_by_service.get(service.id, [])
            if any(line.state != "open" for line in matching) or len(matching) > 1:
                conflicts.append(item["service_code"])
        if conflicts:
            return request.make_json_response(
                {
                    "ok": False,
                    "error": "line_not_open",
                    "message": (
                        "Cannot update invoiced or ambiguous consumption lines."
                    ),
                    "service_codes": sorted(set(conflicts)),
                },
                status=409,
            )

        created = 0
        updated = 0
        for item in items:
            service = services_by_code[item["service_code"]]
            vals = {"quantity": item["quantity"]}
            for field_name in ("cost_unit", "sale_unit", "note"):
                if field_name in item:
                    vals[field_name] = item[field_name]
            matching = lines_by_service.get(service.id, [])
            if matching:
                matching[0].write(vals)
                updated += 1
            else:
                vals.update({
                    "subscription_id": subscription.id,
                    "service_id": service.id,
                    "date": period_start,
                })
                Line.create(vals)
                created += 1

        return request.make_json_response({
            "ok": True,
            "client_code": client_code,
            "period": period,
            "created": created,
            "updated": updated,
        })
