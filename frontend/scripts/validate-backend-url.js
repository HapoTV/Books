const path = require("path");

require("dotenv").config({ path: path.resolve(__dirname, "..", ".env") });

const value = (process.env.REACT_APP_BACKEND_URL || "").trim();

function fail(message) {
  console.error(`Invalid REACT_APP_BACKEND_URL: ${message}`);
  process.exit(1);
}

if (!value) {
  fail("set the HTTPS backend origin before building.");
}

let backendUrl;
try {
  backendUrl = new URL(value);
} catch {
  fail("expected an absolute HTTP(S) URL.");
}

if (!["http:", "https:"].includes(backendUrl.protocol)) {
  fail("expected an HTTP(S) URL.");
}

if (
  backendUrl.username ||
  backendUrl.password ||
  backendUrl.pathname !== "/" ||
  backendUrl.search ||
  backendUrl.hash
) {
  fail("provide only the backend origin, without credentials, path, query, or fragment.");
}

if (process.env.VERCEL_ENV && backendUrl.protocol !== "https:") {
  fail("Vercel builds require HTTPS.");
}

if (process.env.VERCEL_ENV) {
  const hostname = backendUrl.hostname.toLowerCase();
  if (
    ["localhost", "127.0.0.1", "::1"].includes(hostname) ||
    hostname === "example.com" ||
    hostname.endsWith(".example.com") ||
    hostname.endsWith(".invalid")
  ) {
    fail("Vercel deployments cannot use local or example backend hosts.");
  }
}
