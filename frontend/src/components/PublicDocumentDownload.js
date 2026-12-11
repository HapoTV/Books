import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { API } from "../api";

export function publicDocumentUrl(token) {
  if (!/^[a-f0-9]{64}$/.test(token || "")) return null;
  if (!/^https?:\/\/[^/]+\/api$/.test(API)) return null;
  return `${API}/public/documents/${token}`;
}

export async function downloadPublicDocument(
  token,
  fetchDocument = window.fetch.bind(window),
  signal
) {
  const url = publicDocumentUrl(token);
  if (!url) throw new Error("This document link is invalid.");

  const options = {
    credentials: "omit",
    headers: { Accept: "application/pdf" },
  };
  if (signal) options.signal = signal;
  const response = await fetchDocument(url, options);
  if (!response.ok) {
    throw new Error(
      response.status === 410
        ? "This document link has expired. Ask the sender for a new copy."
        : "Could not download this document. Ask the sender to resend it."
    );
  }

  const contentType = response.headers.get("content-type") || "";
  if (!contentType.toLowerCase().includes("application/pdf")) {
    throw new Error("The document server returned an invalid file.");
  }

  const disposition = response.headers.get("content-disposition") || "";
  const filenameMatch = disposition.match(/filename="?([^";]+)"?/i);
  const filename = (filenameMatch?.[1] || "document.pdf").replace(/[\\/:*?"<>|]/g, "_");
  const objectUrl = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  link.style.display = "none";
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export default function PublicDocumentDownload() {
  const { token } = useParams();
  const downloadUrl = publicDocumentUrl(token);
  const [message, setMessage] = useState("Preparing secure download…");

  useEffect(() => {
    if (!downloadUrl) {
      setMessage("This document link is invalid.");
      return;
    }

    let active = true;
    const controller = new AbortController();
    downloadPublicDocument(token, undefined, controller.signal)
      .then(() => {
        if (active) setMessage("Your download should begin shortly.");
      })
      .catch((error) => {
        if (active && error.name !== "AbortError") {
          setMessage(error.message || "Could not download this document.");
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [downloadUrl, token]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F4F4F5]">
      <p className="text-sm text-[#52525B]" role="status">{message}</p>
    </div>
  );
}
