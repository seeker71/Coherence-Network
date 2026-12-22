export type SignIn =
  | { ok: true; contributorId: string }
  | { ok: false; error: string; message: string };

/**
 * Give this browser the key for a contributor name: a first key for a free
 * name, the one it already holds, or the one passed in. Safe to repeat.
 */
export async function signIn(name: string, apiKey?: string): Promise<SignIn> {
  try {
    const response = await fetch("/session/welcome", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, api_key: apiKey }),
    });
    const answer = await response.json();
    return response.ok
      ? { ok: true, contributorId: answer.contributor_id }
      : { ok: false, error: answer.error, message: answer.message };
  } catch {
    return { ok: false, error: "network", message: "Network error. Try again in a moment." };
  }
}
