import asyncio
from types import SimpleNamespace

import server


class FakeCursor:
    def __init__(self, documents):
        self.documents = documents

    async def to_list(self, _length=None):
        return self.documents


class FakeCollection:
    def __init__(self, documents=None):
        self.documents = documents or []
        self.inserted = []

    def find(self, _query=None, _projection=None):
        return FakeCursor(self.documents)

    async def find_one(self, _query=None, _projection=None):
        return self.documents[0] if self.documents else None

    async def insert_one(self, document):
        self.inserted.append(document)
        return SimpleNamespace(inserted_id=document.get("id"))


def _fake_database():
    return SimpleNamespace(
        contacts=FakeCollection([{"id": "customer-1", "entity_id": "entity-1"}]),
        chart_of_accounts=FakeCollection([{
            "id": "revenue-1",
            "code": "4000",
            "name": "Sales",
            "entity_id": "entity-1",
        }]),
        tax_rates=FakeCollection([{
            "id": "vat-15",
            "rate_percent": 15,
            "entity_id": "entity-1",
        }]),
        invoices=FakeCollection(),
        quotes=FakeCollection(),
    )


def test_invoice_and_quote_creation_persist_calculated_totals(monkeypatch):
    async def allow_access(*_args, **_kwargs):
        return "bookkeeper"

    async def skip_audit(*_args, **_kwargs):
        return None

    monkeypatch.setattr(server, "db", _fake_database())
    monkeypatch.setattr(server, "require_entity_access", allow_access)
    monkeypatch.setattr(server, "_audit", skip_audit)

    async def create_documents():
        invoice = await server.create_invoice(
            "entity-1",
            server.InvoiceInput(
                contact_id="customer-1",
                invoice_number="INV-TEST",
                issue_date="2026-01-01",
                due_date="2026-01-31",
                lines=[server.InvoiceLineInput(
                    description="Test service",
                    quantity=2,
                    unit_price=100,
                    account_id="revenue-1",
                    tax_rate_id="vat-15",
                )],
            ),
            user={"id": "user-1"},
        )
        quote = await server.create_quote(
            "entity-1",
            server.QuoteInput(
                contact_id="customer-1",
                quote_number="QUO-TEST",
                issue_date="2026-01-01",
                expiry_date="2026-01-31",
                lines=[server.QuoteLineInput(
                    description="Test service",
                    quantity=2,
                    unit_price=100,
                    account_id="revenue-1",
                    tax_rate_id="vat-15",
                )],
            ),
            user={"id": "user-1"},
        )
        small_quote = await server.create_quote(
            "entity-1",
            server.QuoteInput(
                contact_id="customer-1",
                quote_number="QUO-ROUNDING",
                issue_date="2026-01-01",
                expiry_date="2026-01-31",
                lines=[server.QuoteLineInput(
                    description="Small item",
                    quantity=1,
                    unit_price=0.03,
                    account_id="revenue-1",
                    tax_rate_id="vat-15",
                ) for _ in range(3)],
            ),
            user={"id": "user-1"},
        )
        return invoice, quote, small_quote

    invoice, quote, small_quote = asyncio.run(create_documents())

    for document in (invoice, quote):
        assert document["subtotal"] == 200
        assert document["tax_total"] == 30
        assert document["total"] == 230
        assert document["lines"][0]["line_total"] == 230

    assert small_quote["subtotal"] == 0.09
    assert small_quote["tax_total"] == 0
    assert small_quote["total"] == 0.09


def test_recurring_schedules_display_the_tax_inclusive_total(monkeypatch):
    schedule = {
        "id": "schedule-1",
        "entity_id": "entity-1",
        "contact_id": "customer-1",
        "next_run_date": "2026-02-01",
        "lines": [{
            "quantity": 1,
            "unit_price": 100,
            "tax_rate_id": "vat-15",
        }],
    }
    database = _fake_database()
    database.recurring_invoices = FakeCollection([schedule])
    database.recurring_bills = FakeCollection([schedule])
    monkeypatch.setattr(server, "db", database)

    async def get_schedule_totals():
        invoices = await server._recurring_with_meta("entity-1")
        bills = await server._recurring_bills_with_meta("entity-1")
        return invoices, bills

    invoices, bills = asyncio.run(get_schedule_totals())

    assert invoices[0]["total"] == 115
    assert bills[0]["total"] == 115


def test_document_pdf_totals_align_with_item_description_and_amount_columns():
    import pymupdf

    invoice = {
        "invoice_number": "INV-LAYOUT",
        "quote_number": "QUO-LAYOUT",
        "bill_number": "BILL-LAYOUT",
        "order_number": "ORDER-LAYOUT",
        "issue_date": "2026-01-01",
        "due_date": "2026-01-31",
        "currency": "ZAR",
        "subtotal": 300,
        "tax_total": 45,
        "total": 345,
        "amount_paid": 0,
        "lines": [
            {
                "description": "Consulting service",
                "quantity": 2,
                "unit_price": 100,
                "tax_rate_percent": 15,
                "net": 200,
            },
            {
                "description": "Support service",
                "quantity": 1,
                "unit_price": 100,
                "tax_rate_percent": 15,
                "net": 100,
            },
        ],
    }
    for kind in ("invoice", "quote", "bill", "purchase_order", "sales_order"):
        pdf_bytes, _ = server._invoice_pdf(
            {"name": "Example Company"},
            {"name": "Example Customer"},
            invoice,
            kind=kind,
            as_bytes=True,
        )
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            page = document[0]
            spans = [
                span
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])
                for span in line["spans"]
            ]

        def span_for(text):
            return next(span for span in spans if span["text"].strip() == text)

        description_x = span_for("Description")["bbox"][0]
        item_description_x = span_for("Consulting service")["bbox"][0]
        subtotal_label_x = span_for("Subtotal")["bbox"][0]
        item_amount_right = span_for("200.00")["bbox"][2]
        subtotal_amount_right = span_for("300.00")["bbox"][2]
        tax_amount_right = span_for("45.00")["bbox"][2]
        total_amount_right = span_for("345.00")["bbox"][2]

        assert abs(description_x - item_description_x) < 1, kind
        assert abs(description_x - subtotal_label_x) < 1, kind
        assert abs(item_amount_right - subtotal_amount_right) < 1, kind
        assert abs(item_amount_right - tax_amount_right) < 1, kind
        assert abs(item_amount_right - total_amount_right) < 1, kind
