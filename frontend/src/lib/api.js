export async function requestJson(path, options, fetchImpl = fetch) {
  let response;
  try {
    response = await fetchImpl(path, options);
  } catch {
    throw new Error("FocusAI is not responding. Check that it is running.");
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
    // Handled below: an unreadable reply is treated as a failure.
  }
  if (!response.ok || data === null) {
    const detail = data?.error?.message || (typeof data?.error === "string" ? data.error : "");
    const error = new Error(detail || "Something went wrong. Please try again.");
    error.status = response.status;
    throw error;
  }
  return data;
}

export const postJson = (path, body = {}) =>
  requestJson(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
