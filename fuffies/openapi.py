"""A short OpenAPI description, so other tools can find their way."""

from . import __version__


def document(base, shared_category):
    month = {"name": "month", "in": "query", "schema": {"type": "string", "example": "2026-12"}}

    def query(name, kind="string", about=""):
        return {"name": name, "in": "query", "description": about, "schema": {"type": kind}}

    def path(about, *parameters, method="get", body=None):
        operation = {"summary": about, "parameters": list(parameters), "responses": {"200": {"description": "OK"}}}
        if body:
            operation["requestBody"] = {"content": {"application/json": {
                "schema": {"type": "object", "properties": body}}}}
        return {method: operation}

    booking = {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
    return {
        "openapi": "3.1.0",
        "info": {"title": "Fuffies", "version": __version__,
                 "description": "Amounts are euros. Months look like 2026-12."},
        "servers": [{"url": base}],
        "security": [{"token": []}],
        "components": {"securitySchemes": {"token": {"type": "http", "scheme": "bearer"}}},
        "paths": {
            "/overview": path("Everything the first screen shows", month),
            "/summary": path("One month: what is left, what was spent on what", month),
            "/months": path("Income and spending per month", month, query("count", "integer")),
            "/wealth": path("Cash and investments at the end of each month, from a first month on", month),
            "/accounts": path("Accounts with balance and last booking"),
            "/categories": path("Categories a booking can have"),
            "/bookings": path(
                "Search bookings, newest first", month, query("q", about="words or an amount"),
                query("category", about=f"category id; {shared_category} for payments to the shared account"),
                query("account"), query("scope", about="own or shared"), query("kind"),
                query("open", about="1 for bookings without a category"),
                query("offset", "integer"), query("limit", "integer")),
            "/bookings/{id}": {
                **path("One booking", booking),
                **path("Change its category", booking, method="patch", body={
                    "category": {"type": ["string", "null"], "description": "null undoes the change"},
                    "always": {"type": "boolean", "description": "also for every booking with this name"}})},
            "/settings": {
                **path("Monthly amount and rules"),
                **path("Set the monthly amount", method="patch", body={"allowance": {"type": ["number", "null"]}})},
            "/rules": path("Forget a rule", method="delete", body={
                "kind": {"type": "string"}, "payee": {"type": "string"}}),
        },
    }
