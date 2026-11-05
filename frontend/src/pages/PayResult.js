import React, { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import axios from "axios";
import { CheckCircle, XCircle, CircleNotch, Info } from "@phosphor-icons/react";
import { API } from "../api";

const ERRORS = {
  expired: "This payment link has expired. Please ask for a new invoice email.",
  settled: "This invoice has already been paid — no further payment is needed.",
  gateway: "The payment gateway is unavailable right now. Please try again shortly.",
};

export default function PayResult() {
  const [params] = useSearchParams();
  const reference = params.get("reference") || params.get("trxref");
  const error = params.get("error");
  const [res, setRes] = useState(null);

  useEffect(() => {
    if (!reference) { return; }
    axios.get(`${API}/public/pay/verify/${reference}`)
      .then((r) => setRes(r.data))
      .catch(() => setRes({ status: "notfound" }));
  }, [reference]);

  const accent = res?.brand_color || "#002FA7";
  let icon, title, body;
  if (error || !reference) {
    icon = <Info size={56} weight="fill" style={{ color: accent }} />;
    title = error === "settled" ? "Already paid" : "Payment not started";
    body = ERRORS[error] || "No payment reference was found.";
  } else if (!res) {
    icon = <CircleNotch size={56} className="animate-spin" style={{ color: accent }} />;
    title = "Confirming your payment…";
    body = "This only takes a moment.";
  } else if (res.status === "success") {
    icon = <CheckCircle size={56} weight="fill" className="text-[#009951]" />;
    title = "Payment received — thank you";
    body = `We've received ZAR ${Number(res.amount).toLocaleString("en-ZA", { minimumFractionDigits: 2 })} for invoice ${res.invoice_number} from ${res.entity_name}. A receipt has been sent by Paystack.`;
  } else if (res.status === "pending" || res.status === "applying") {
    icon = <CircleNotch size={56} className="animate-spin" style={{ color: accent }} />;
    title = "Payment processing";
    body = `Your payment for invoice ${res.invoice_number} is still being confirmed. You can close this page.`;
  } else {
    icon = <XCircle size={56} weight="fill" className="text-[#E11D48]" />;
    title = "Payment not completed";
    body = res.invoice_number ? `The payment for invoice ${res.invoice_number} didn't go through. You can try again from the email link.` : "We couldn't find this payment.";
  }

  return (
    <div className="min-h-screen bg-[#EEF1F6] flex items-center justify-center p-6" data-testid="pay-result-page">
      <div className="bg-white border border-[#E6E8EC] max-w-md w-full p-10 text-center" style={{ borderTop: `4px solid ${accent}` }}>
        <div className="flex justify-center mb-5" data-testid="pay-result-icon">{icon}</div>
        <h1 className="font-chivo font-bold text-2xl tracking-tight" data-testid="pay-result-title">{title}</h1>
        <p className="text-sm text-[#52525B] mt-3 leading-relaxed" data-testid="pay-result-message">{body}</p>
        {res?.entity_name && <div className="text-xs text-[#A1A1AA] mt-8 uppercase tracking-widest">{res.entity_name}</div>}
      </div>
    </div>
  );
}
