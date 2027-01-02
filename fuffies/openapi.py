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

    number = {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}}
    goal = {"name": {"type": "string"}, "target": {"type": "number"},
            "due": {"type": ["string", "null"], "format": "date"},
            "account": {"type": ["string", "null"], "description": "null counts all cash"}}
    money, day = {"type": "number"}, {"type": "string", "format": "date"}
    maybe, listing = {"type": ["number", "null"]}, {"type": "array", "items": {"type": "object"}}
    loan = {
        "name": {"type": "string"}, "lender": {"type": ["string", "null"]}, "amount": money,
        "paidOut": {"type": ["string", "null"], "format": "date"}, "first": {**day, "description": "first instalment"},
        "days": {"enum": ["365", "360"], "description": "how the days until the first instalment count"},
        "rate": {"type": "number", "description": "percent a year"},
        "months": {"type": ["integer", "null"], "description": "the term; either this or payment"},
        "payment": {**maybe, "description": "interest and principal a month; either this or months"},
        "interestOnly": {"type": "integer"}, "insurance": money,
        "premiums": {**listing, "description": "from and amount: the insurance changes on that day"},
        "insuranceApart": {"type": "boolean", "description": "the insurer collects it, not the bank"}, "fees": money,
        "costs": {"type": "number", "description": "paid once, at the start"},
        "rates": {**listing, "description": "from, rate, keep (end, payment), payment, assumed"},
        "extras": {**listing, "description":
                   "day, amount, every (once, month, year), until, effect (shorter, lower), charge (euros or france)"},
        "known": {**listing, "description": "day and debt: the bank's own figure for the remaining debt"},
        "property": {**listing, "description": "day and value"},
        "match": {"type": ["object", "null"], "description": "category, account, text, low, high"}}
    booking = {"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}
    other = {"name": "other", "in": "path", "required": True, "schema": {"type": "string"}}
    remark = {"name": "comment", "in": "path", "required": True, "schema": {"type": "integer"}}
    logo = {"type": "string", "description": "a domain, none, or empty to look for one"}
    contact = {"name": {"type": "string"}, "kind": {"type": "string", "enum": ["company", "person", "own"]},
               "logo": logo, "matches": {"type": "array", "items": {"type": "object", "properties": {
                   "kind": {"type": "string", "enum": ["iban", "name", "text"]}, "value": {"type": "string"}}}}}

    span = [{"name": name, "in": "query", "required": True, "schema": day} for name in ("from", "to")]

    def picture(*parameters):
        return {**path("Set the picture; the body is a PNG, JPEG or WebP file", *parameters, method="put"),
                **path("Remove the picture", *parameters, method="delete")}

    return {
        "openapi": "3.1.0",
        "info": {"title": "Fuffies", "version": __version__,
                 "description": "Amounts are euros. Months look like 2026-12."},
        "servers": [{"url": base}],
        "security": [{"token": []}],
        "components": {"securitySchemes": {"token": {"type": "http", "scheme": "bearer"}}},
        "paths": {
            "/overview": path("Everything the first screen shows", month),
            "/copy": path("Everything at once, for a device that must work without the server"),
            "/summary": path("One month: what is left, what was spent on what", month),
            "/months": path("Income and spending per month", month, query("count", "integer"),
                            query("category")),
            "/wealth": path("Cash and investments at the end of each month, from a first month on", month),
            "/prices/{currency}": path(
                "Prices of a coin or share by day, in euros",
                {"name": "currency", "in": "path", "required": True, "schema": {"type": "string"}}),
            "/accounts": path("Accounts with balance and last booking"),
            "/accounts/{id}": path("Name an account and give it a logo", booking, method="put", body={
                "name": {"type": "string", "description": "empty: as in the ledger"}, "logo": logo}),
            "/accounts/{id}/picture": picture(booking),
            "/contacts": {
                **path("Contacts, and the names no logo is looked for because they could be people"),
                **path("Add a contact", method="post", body=contact)},
            "/contacts/preview": path("Which bookings these matches would get", method="post", body={
                "matches": contact["matches"], "id": {"type": "integer"}}),
            "/contacts/{id}": {**path("Change a contact", number, method="put", body=contact),
                               **path("Remove a contact", number, method="delete")},
            "/contacts/{id}/picture": picture(number),
            "/pictures/{name}": path("An uploaded picture as WebP", {**booking, "name": "name"}),
            "/me": path("Who you are, your picture, and an id of this server that stays when its address changes"),
            "/me/picture": picture(),
            "/categories": path("Categories a booking can have"),
            "/bookings": path(
                "Search transactions, newest first", month, query("q", about="words or an amount"),
                query("category", about=f"category id; {shared_category} for payments to the shared account"),
                query("account"), query("scope", about="own or shared"),
                query("kind", about="expense, income, shared, invest, transfer, or all that counts as spent or earned"),
                query("contact", "integer", "id of a contact"),
                query("name", about="words in the name of the other side"),
                query("since", about="first day, like 2026-01-31"), query("until", about="last day"),
                query("commented", about="1 for transactions with comments only"),
                query("min", "number", "smallest amount, without its sign"), query("max", "number", "largest amount"),
                query("open", about="1 for bookings without a category"),
                query("offset", "integer"), query("limit", "integer")),
            "/bookings/{id}": {
                **path("One transaction. `history` has every payment, if it is a regular one", booking),
                **path("Change its category", booking, method="patch", body={
                    "category": {"type": ["string", "null"], "description": "null undoes the change, "
                                 "Transfer marks money between your own accounts"},
                    "always": {"type": "boolean", "description": "also for every booking with this name"},
                    "before": {"type": "object", "description": "the answer to a change for all; undoes it"}})},
            "/bookings/{id}/links": path("Transactions that may belong to this one. `links` of a transaction has those "
                                         "that do", booking),
            "/bookings/{id}/links/{other}": {
                **path("Link two transactions", booking, other, method="put"),
                **path("Separate them", booking, other, method="delete")},
            "/bookings/{id}/comments": path("Comment on a transaction", booking, method="post", body={
                "text": {"type": "string"}}),
            "/bookings/{id}/comments/{comment}": {
                **path("Change a comment of your own", booking, remark, method="put", body={
                    "text": {"type": "string"}}),
                **path("Delete a comment of your own", booking, remark, method="delete")},
            "/bookings.csv": path("The same search as a table, all rows", month, query("q"), query("category")),
            "/accounts/{id}/statements": path(
                "The bank's files for a period of an account, and the formats Fuffies can make itself",
                {**booking, "description": "id of an account"}, *span),
            "/accounts/{id}/statement.{format}": path(
                "A statement made by Fuffies", {**booking, "description": "id of an account"},
                {"name": "format", "in": "path", "required": True,
                 "schema": {"type": "string", "enum": ["pdf", "csv", "xml", "ofx", "qif"]}},
                *span, query("decimal", about="a comma for amounts like 1.234,50 in PDF and CSV")),
            "/statements/{id}": path("One of the bank's files, as it is", booking),
            "/bills/{id}": {
                **path("A bill as PDF. The ids are in `bills` of a transaction", booking),
                **path("Say whether it belongs to a transaction", booking, method="patch", body={
                    "booking": {"type": "string"}, "fits": {"type": "boolean"}})},
            "/bills/{id}/pages/{page}": path("A page of a bill as WebP", booking,
                                             {"name": "page", "in": "path", "required": True,
                                              "schema": {"type": "integer"}}),
            "/bookings/months": path("The total of a search month by month, own and shared money apart",
                                     query("count", "integer"), query("category"), query("q")),
            "/plan": path("Fixed costs with their next date, limits and goals"),
            "/limits/{category}": path(
                "Set or remove a category's limit for a month",
                {"name": "category", "in": "path", "required": True, "schema": {"type": "string"}},
                method="put", body={"limit": {"type": ["number", "null"]}}),
            "/goals": path("Add a goal", method="post", body=goal),
            "/goals/{id}": {**path("Change a goal", number, method="put", body=goal),
                            **path("Remove a goal", number, method="delete")},
            "/loans": {
                **path("Loans with what is left of them, and payments that look like one"),
                **path("Add a loan", method="post", body=loan)},
            "/loans/{id}": {
                **path("Terms, remaining debt, next instalment, and planned against paid", number),
                **path("Change a loan: send all of its terms", number, method="put", body=loan),
                **path("Remove a loan", number, method="delete")},
            "/loans/{id}/schedule": path("Every instalment, and what happened between them", number),
            "/loans/{id}/what-if": path(
                "What a change would save. Nothing is stored", number,
                query("kind", about="extra, rate or refinance"),
                query("day", about="extra, refinance: from when on"), query("from", about="rate: from when on"),
                query("amount", "number"), query("every", about="extra: once, month or year"),
                query("until", about="extra: last day"), query("effect", about="extra: shorter or lower"),
                query("charge", about="euros, or france for the most French law allows"),
                query("rate", "number"), query("keep", about="rate: end or payment"),
                query("months", "integer"), query("payment", "number"), query("costs", "number"),
                query("insurance", "number", "refinance: per month")),
            "/transfers": path("A GiroCode for a bank transfer. This moves no money", method="post", body={
                "name": {"type": "string"}, "iban": {"type": "string"}, "amount": {"type": "number"},
                "text": {"type": "string"}, "remember": {"type": "boolean"}}),
            "/recipients": path("People paid before"),
            "/uploads": {
                **path("Files added, newest first"),
                **path("Add a file; its content is the body", query("name", about="with its ending"), method="post")},
            "/sources": {
                **path("Data sources, and how each account compares with the ledger"),
                **path("Connect a source", method="post", body={
                    "kind": {"type": "string"}, "name": {"type": "string"}, "config": {"type": "object"}})},
            "/sources/attention": path("The sources that need you or have not worked for six hours"),
            "/sources/{id}": {**path("Change a source; an empty secret keeps the old one", number, method="put", body={
                "name": {"type": "string"}, "config": {"type": "object"}}),
                **path("Remove a source", number, method="delete")},
            "/sources/{id}/run": path("Fetch now", number, method="post", body={
                "renew": {"type": "boolean", "description": "ask the bank for a new consent"}}),
            "/sources/{id}/answer": path("Answer what a source asked", number, method="post", body={
                "text": {"type": "string"}}),
            "/sources/{id}/account": path("Say which account of the ledger it is", number, method="put", body={
                "key": {"type": "string"},
                "account": {"type": ["string", "null"], "description": "empty leaves it out"},
                "closed": {"type": ["string", "null"], "format": "date",
                           "description": "the day it was closed, if the ledger does not have the account"}}),
            "/settings": {
                **path("Monthly amount and rules"),
                **path("Set the monthly amount, or whether property minus loans counts in what you own", method="patch",
                       body={"allowance": {"type": ["number", "null"]}, "countProperty": {"type": "boolean"}})},
            "/rules": {
                **path("Forget a rule", method="delete", body={
                    "kind": {"type": "string"}, "payee": {"type": "string"}}),
                **path("Set a rule", method="put", body={
                    "kind": {"type": "string"}, "payee": {"type": "string"}, "category": {"type": "string"}})},
        },
    }
