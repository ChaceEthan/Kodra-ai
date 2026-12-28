// User-facing errors: never show provider/model internals to normal users.
//
// REGRESSION 2026-12-27 (phone): this filter used to run on SUCCESSFUL
// answers too, and its bare /token|checkpoint|quota/ patterns matched the
// bundled instant answers themselves ("tokenizer", "256-token context",
// "KODRA_CHECKPOINT_URL", "quota"). Three of the four Ask example prompts
// therefore rendered as "Kodra couldn't complete that..." / "busy" on
// Isaac's phone while the server returned instant success - only the
// agent-loop answer (no such word) displayed. Successful answers must
// display as-is (the server already scrubs provider names from them);
// friendlyError is for failures only, and INTERNAL no longer matches
// ordinary coding vocabulary.
const INTERNAL =
  /gemini|groq|openrouter|fallback|finishreason|malformed_function|api[_ ]?key|github_token|traceback|http \d{3}|empty response|rate.?limit|--max-steps|max_steps|stopped after \d+ steps/i;

export function hasInternals(text: unknown): boolean {
  return INTERNAL.test(String(text ?? ""));
}

/** Extract the server's error message from a JSON body. The gateway and
 * backend send `error` as a plain string; the old frontend read only
 * `error.message`, so every failure collapsed to "Request failed
 * (HTTP nnn)" and then to the generic friendly message, hiding the real
 * busy/auth/credits reason. */
export function serverErrorMessage(data: unknown, status: number): string {
  const d = data as any;
  if (typeof d?.detail === "string" && d.detail.trim()) return d.detail;
  if (typeof d?.error === "string" && d.error.trim()) return d.error;
  if (typeof d?.error?.message === "string" && d.error.message.trim()) return d.error.message;
  if (typeof d?.message === "string" && d.message.trim()) return d.message;
  return `Request failed (HTTP ${status})`;
}

/** What to render for an agent result: successful answers verbatim
 * (never friendly-filtered - see regression note above), failures as a
 * friendly message unless developer mode is on. */
export function answerTextForDisplay(
  text: string,
  success: boolean | undefined,
  developerMode: boolean
): string {
  if (developerMode || success !== false) return text;
  return friendlyError(text);
}

export function friendlyError(raw: unknown): string {
  const text = String(raw ?? "");
  const low = text.toLowerCase();
  // PR #102: the server's distinct build-failure messages (capacity
  // vs timeout vs incomplete, credits not charged, prompt saved)
  // are already user-safe. Pass them through verbatim instead of
  // re-collapsing them into generic "busy" here.
  if (!hasInternals(text)
      && /(capacity is full|took too long and stopped|generated an incomplete|could not finish that build|could not reach the builder)/.test(low)
      && /(credits were not charged|check my apps)/.test(low))
    return text;
  if (/out of credits|credits? (exhausted|remaining|left)|insufficient credits|spend cap/.test(low))
    return "You're out of credits for this month. Upgrade your plan or wait for the monthly reset.";
  if (/session (expired|invalid)|log ?in again|not logged in/.test(low))
    return "Your session expired. Log in again and retry.";
  if (/already running|already in progress|busy|429|quota|rate.?limit|too many/.test(low))
    return "Kodra is busy right now. Try again in a minute.";
  if (/--max-steps|max_steps|stopped after \d+ steps/.test(low))
    return "Kodra couldn't finish that. Try a smaller, more specific task.";
  if (/timeout|timed out/.test(low))
    return "That took too long. Try a smaller, more specific task.";
  if (/unauthorized|401|403/.test(low))
    return "You don't have access to do that. Check your key and try again.";
  if (!hasInternals(text) && text.trim() && text.length <= 200) return text;
  return "Kodra couldn't complete that. Try a smaller, more specific task.";
}
