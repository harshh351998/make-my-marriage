/**
 * Mask an email address for prominent UI display without exposing the full
 * local-part in screenshots or over-the-shoulder views.
 * Examples:
 * - "aarav.mehta@example.com" -> "a***a@example.com"
 * - "ab@example.com"          -> "a***@example.com"
 * - "a@example.com"           -> "a***@example.com"
 */
export function maskEmailForDisplay(rawEmail: string): string {
  const trimmed = rawEmail.trim();
  const atIndex = trimmed.indexOf("@");
  if (atIndex <= 0 || atIndex === trimmed.length - 1) {
    return trimmed;
  }
  const local = trimmed.slice(0, atIndex);
  const domain = trimmed.slice(atIndex + 1);
  if (local.length <= 2) {
    return `${local[0]}***@${domain}`;
  }
  return `${local[0]}***${local[local.length - 1]}@${domain}`;
}
