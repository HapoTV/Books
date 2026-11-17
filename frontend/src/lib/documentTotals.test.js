import { calculateDocumentTotals } from "./documentTotals";

describe("calculateDocumentTotals", () => {
  it("rounds each line's net and tax the same way as the backend", () => {
    const lines = [
      { quantity: 1, unit_price: 0.03, tax_rate_id: "vat-15" },
      { quantity: 1, unit_price: 0.03, tax_rate_id: "vat-15" },
      { quantity: 1, unit_price: 0.03, tax_rate_id: "vat-15" },
    ];

    expect(calculateDocumentTotals(lines, [{ id: "vat-15", rate_percent: 15 }])).toEqual({
      subtotal: 0.09,
      taxTotal: 0,
      total: 0.09,
    });
  });

  it("calculates quantities, tax, and totals for ordinary values", () => {
    const totals = calculateDocumentTotals(
      [{ quantity: "2", unit_price: "100", tax_rate_id: "vat-15" }],
      [{ id: "vat-15", rate_percent: 15 }]
    );

    expect(totals).toEqual({ subtotal: 200, taxTotal: 30, total: 230 });
  });
});
