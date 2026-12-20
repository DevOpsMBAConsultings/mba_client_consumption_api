# mba_client_consumption_api

Extensión de `mba_client_consumption` para recibir consumo de clientes por
HTTP desde un hub externo (por ejemplo, la instancia cliente con
`mba_whatsapp_consumption_sync`).

## Configuración

Definir en `ir.config_parameter`:

- `mba_client_consumption.ingest_token`: token compartido esperado en
  `Authorization: Bearer <token>`.

En `mba.client.subscription` definir el campo único `client_code`. Los
servicios del catálogo se identifican por `mba.consumption.service.catalog.code`
(por ejemplo `WHATSAPP_MARKETING`).

## Endpoint

`POST /api/mba_consumption/ingest` (`auth="none"`, `csrf=False`) recibe un
objeto JSON con `client_code`, `period` e `items`. Cada ítem tiene
`service_code`, `quantity` y, opcionalmente, `cost_unit`, `sale_unit` y
`note`.

La operación es un upsert idempotente por suscripción, período y servicio:
`quantity` se fija al valor recibido y solo se actualizan `cost_unit`,
`sale_unit` y `note` cuando vienen en el payload. Las líneas en estado
`invoiced` no se modifican y responden `409`.
