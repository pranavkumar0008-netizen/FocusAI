export async function fetchDashboardJson(path, fetchImpl = fetch) {
  let response;
  try {
    response = await fetchImpl(path);
  } catch {
    throw new Error(`Dashboard request failed for ${path} (network or CORS).`);
  }

  if (!response?.ok) {
    throw new Error(
      `Dashboard request failed for ${path} (HTTP ${response?.status ?? "unknown"}).`,
    );
  }

  try {
    return await response.json();
  } catch {
    throw new Error(`Dashboard response could not be read for ${path}.`);
  }
}
