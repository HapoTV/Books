import React, { useEffect, useRef, useState } from "react";
import { Camera, X } from "@phosphor-icons/react";
import { toast } from "sonner";

// Capture a photo of a receipt/bill using the device (phone or laptop) camera.
export default function CameraCaptureModal({ onCapture, onClose }) {
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
        if (!active) { stream.getTracks().forEach((t) => t.stop()); return; }
        streamRef.current = stream;
        if (videoRef.current) { videoRef.current.srcObject = stream; await videoRef.current.play(); }
        setReady(true);
      } catch (e) {
        toast.error("Could not access the camera. Check browser permissions, or use Upload instead.");
        onClose();
      }
    })();
    return () => { active = false; if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop()); };
  }, [onClose]);

  const snap = () => {
    const v = videoRef.current;
    if (!v) return;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth; canvas.height = v.videoHeight;
    canvas.getContext("2d").drawImage(v, 0, 0);
    canvas.toBlob((blob) => {
      if (!blob) return toast.error("Could not capture the photo. Try again.");
      const file = new File([blob], `receipt-${Date.now()}.jpg`, { type: "image/jpeg" });
      if (streamRef.current) streamRef.current.getTracks().forEach((t) => t.stop());
      onCapture(file);
    }, "image/jpeg", 0.92);
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-[#09090B] border border-[#3f3f46] w-full max-w-xl fade-up" onClick={(e) => e.stopPropagation()} data-testid="camera-capture-modal">
        <div className="px-5 py-3 border-b border-[#3f3f46] flex items-center justify-between">
          <span className="text-white font-chivo font-bold flex items-center gap-2"><Camera size={18} weight="fill" /> Capture receipt</span>
          <button onClick={onClose} data-testid="camera-close" className="text-white/60 hover:text-white"><X size={18} weight="bold" /></button>
        </div>
        <div className="bg-black">
          <video ref={videoRef} playsInline muted className="w-full max-h-[60vh] object-contain" />
        </div>
        <div className="px-5 py-4 flex justify-center">
          <button onClick={snap} disabled={!ready} data-testid="camera-snap" className="flex items-center gap-2 bg-white text-[#09090B] font-semibold text-sm px-6 py-2.5 disabled:opacity-50">
            <Camera size={16} weight="fill" /> {ready ? "Take photo" : "Starting camera…"}
          </button>
        </div>
      </div>
    </div>
  );
}
