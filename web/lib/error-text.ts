/**
 * What an API refusal says, for a person to read. `detail` is a sentence, or,
 * when a request field was refused, a list with one message for each field.
 */
export async function errorText(response: Response, fallback: string): Promise<string> {
  const body = await response.json().catch(() => null);
  const detail: unknown = body?.detail;
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return fallback;
  return detail.map(({ msg }) => String(msg).replace(/^Value error, /, "")).join("; ") || fallback;
}

/**
 * The API asks who is speaking (401), or does not let this contributor do it
 * (403). `signIn.proof_needed` in web/messages says it in words.
 */
export function needsProof(response: Response): boolean {
  return response.status === 401 || response.status === 403;
}
