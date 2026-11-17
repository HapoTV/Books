import client, { formatApiErrorDetail } from "../api";
import { toast } from "sonner";

async function errorDetail(error) {
  const data = error.response?.data;
  if (data && typeof data.text === "function") {
    const text = await data.text();
    try {
      return JSON.parse(text).detail || text || error.message;
    } catch {
      return text || error.message;
    }
  }
  return data?.detail || error.message;
}

export async function downloadFile(path, filename, params) {
  let objectUrl;
  try {
    const { data } = await client.get(path, { params, responseType: "blob" });
    objectUrl = URL.createObjectURL(data);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  } catch (error) {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    toast.error(formatApiErrorDetail(await errorDetail(error)));
  }
}
