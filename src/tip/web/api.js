// The one API client. Every call sends the X-TIP header and the session cookie.
// - 401: the session is gone (server restarted or signed out); the whole page says so.
// - 400 / 422: a rejected form; returns {errors, warnings} so the form can show them.
// - anything else that is not OK: throws an ApiError with a readable message.

export const SESSION_ENDED = "Session ended — start again from the launcher";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

let sessionEnded = false;

function showSessionEnded(detail) {
  if (sessionEnded) return;
  sessionEnded = true;
  const page = document.createElement("main");
  page.className = "full-page";
  const card = document.createElement("div");
  card.className = "card";
  const title = document.createElement("h1");
  title.textContent = typeof detail === "string" && detail ? detail : SESSION_ENDED;
  const text = document.createElement("p");
  text.textContent =
    "This browser tab is no longer signed in, usually because the app was closed or restarted. " +
    "Open the app again from its launcher (or run “tip app”) to get a fresh sign-in.";
  card.append(title, text);
  page.append(card);
  document.body.replaceChildren(page);
}

// A FastAPI `detail` is a string, a list of {loc, msg} items, or missing.
export function detailMessages(detail) {
  if (detail == null || detail === "") return [];
  if (typeof detail === "string") return [detail];
  if (Array.isArray(detail)) {
    return detail.map((d) => {
      if (typeof d === "string") return d;
      const where = Array.isArray(d.loc) ? d.loc.filter((p) => p !== "body").join(".") : "";
      return where ? `${where}: ${d.msg}` : String(d.msg ?? JSON.stringify(d));
    });
  }
  return [typeof detail === "object" ? JSON.stringify(detail) : String(detail)];
}

export function isFormError(result) {
  return !!result && typeof result === "object" && Array.isArray(result.errors);
}

export async function api(method, path, body) {
  const headers = { "X-TIP": "1", Accept: "application/json" };
  const init = { method, headers, credentials: "same-origin" };
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new ApiError(0, "Could not reach the app. Check that it is still running, then try again.");
  }
  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (response.ok) return data;
  const detail = data && typeof data === "object" ? data.detail : data;
  if (response.status === 401) {
    showSessionEnded(typeof detail === "string" ? detail : SESSION_ENDED);
    throw new ApiError(401, SESSION_ENDED);
  }
  if (response.status === 400 || response.status === 422) {
    // Two shapes: FastAPI's {detail} and the server's own {errors, warnings} (e.g. a match
    // whose setup could not be prepared).
    const errors = data && typeof data === "object" && Array.isArray(data.errors)
      ? data.errors.map(String) : detailMessages(detail);
    const warnings = data && typeof data === "object" && Array.isArray(data.warnings)
      ? data.warnings.map(String) : [];
    return { errors: errors.length ? errors : [`The server refused this (error ${response.status}).`],
             warnings };
  }
  const messages = detailMessages(detail);
  throw new ApiError(response.status,
    messages.length ? messages.join("\n") : `Something went wrong (error ${response.status}).`);
}
