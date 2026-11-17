const money = (value) => Number((Number(value) || 0).toFixed(2));

export function calculateDocumentTotals(lines, taxRates) {
  const rates = new Map(taxRates.map((rate) => [rate.id, Number(rate.rate_percent) || 0]));
  let subtotal = 0;
  let taxTotal = 0;

  for (const line of lines) {
    const quantity = parseFloat(line.quantity) || 0;
    const unitPrice = parseFloat(line.unit_price) || 0;
    const net = money(quantity * unitPrice);
    const tax = money(net * (rates.get(line.tax_rate_id) || 0) / 100);
    subtotal += net;
    taxTotal += tax;
  }

  subtotal = money(subtotal);
  taxTotal = money(taxTotal);
  return { subtotal, taxTotal, total: money(subtotal + taxTotal) };
}
