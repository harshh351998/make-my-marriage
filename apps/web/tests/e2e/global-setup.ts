const BASE_URL = process.env.MMM_E2E_WEB_BASE_URL?.trim() || "http://localhost:3000";

export default async function globalSetup(): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${BASE_URL}/`, { method: "GET" });
  } catch {
    throw new Error(
      `Expected frontend server at ${BASE_URL} is unavailable. ` +
        "Start `npm run dev` in apps/web before running Playwright tests.",
    );
  }
  if (!response.ok) {
    throw new Error(
      `Expected frontend server at ${BASE_URL} returned HTTP ${response.status}.`,
    );
  }
}
