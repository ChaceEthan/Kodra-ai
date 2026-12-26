/**
 * Repository attachment rules for GitHub Fix.
 *
 * The attached repo belongs to one message in one conversation. It is
 * never remembered across sends, chats, or accounts: attaching always
 * starts with no repo selected, and removing/sending clears it, so a
 * previous repository can never silently become the target again.
 */

export function normalizeRepo(repo: string): string {
  return repo.trim().replace(/^https?:\/\/github\.com\//i, "").replace(/\.git$/i, "").replace(/\/$/, "");
}

export function isValidRepo(repo: string): boolean {
  return /^[\w.-]+\/[\w.-]+$/.test(normalizeRepo(repo));
}

/** "owner/name" from a GitHub PR URL, or null when it doesn't parse. */
export function repoFromPrUrl(prUrl: string | null | undefined): string | null {
  if (!prUrl) return null;
  const match = prUrl.match(/github\.com\/([\w.-]+\/[\w.-]+)\/pull\/\d+/i);
  return match ? match[1] : null;
}

export function sameRepo(a: string, b: string): boolean {
  return normalizeRepo(a).toLowerCase() === normalizeRepo(b).toLowerCase();
}

/**
 * The job the server created must target exactly the repo shown on the
 * chip the user sent. Returns an error message on mismatch, else null.
 */
export function fixTargetMismatch(
  selectedRepo: string,
  jobRepo: string | null | undefined,
  prUrl?: string | null,
): string | null {
  if (jobRepo && !sameRepo(selectedRepo, jobRepo)) {
    return `Kodra stopped: the fix job targeted ${jobRepo}, not the ${selectedRepo} you selected. Check the repository chip and try again.`;
  }
  const prRepo = repoFromPrUrl(prUrl);
  if (prRepo && !sameRepo(selectedRepo, prRepo)) {
    return `Kodra stopped: the pull request is in ${prRepo}, not the ${selectedRepo} you selected.`;
  }
  return null;
}
