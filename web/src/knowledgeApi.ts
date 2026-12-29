export async function request(path: string, body?: unknown) {
  const form = body instanceof FormData;
  const response = await fetch("/api" + path, body === undefined ? undefined : {
    method: "POST",
    body: form ? body : JSON.stringify(body),
    headers: form ? undefined : { "Content-Type": "application/json" },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(typeof data?.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return response.json();
}
