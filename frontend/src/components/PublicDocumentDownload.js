import { useEffect } from "react";
import { useParams } from "react-router-dom";
import { API } from "../api";

export function publicDocumentUrl(token) {
  if (!/^[a-f0-9]{64}$/.test(token || "")) return null;
  if (!/^https?:\/\/[^/]+\/api$/.test(API)) return null;
  return `${API}/public/documents/${token}`;
}

export default function PublicDocumentDownload() {
  const { token } = useParams();
  const downloadUrl = publicDocumentUrl(token);

  useEffect(() => {
    if (downloadUrl) window.location.replace(downloadUrl);
  }, [downloadUrl]);

  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F4F4F5]">
      <p className="text-sm text-[#52525B]">
        {downloadUrl ? "Opening secure document download…" : "This document link is invalid."}
      </p>
    </div>
  );
}
