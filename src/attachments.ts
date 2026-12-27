// Attachment centre (PR #90, vision PR #91). Text-like files are
// read in the browser and appended to the prompt context; images
// (PNG/JPG/WebP, max 3, 4 MB each) are sent as base64 for this
// request only and read by a vision model server-side - Ask answers
// about the image, Build uses it as a design reference. ZIP archives are listed
// (central directory) but not extracted/executed; PDFs and other
// binaries get a clear unsupported error instead of fake parsing.

export interface Attachment {
  id: string;
  name: string;
  kind: "image" | "text" | "zip" | "reference";
  size: number;
  previewUrl?: string;
  /** Base64 image bytes (image kind only), sent with the message
   * and never stored. */
  imageData?: string;
  mimeType?: string;
  /** Text appended to the prompt context sent to Kodra. */
  context: string;
  note: string;
}

export const MAX_ATTACHMENT_BYTES = 2_000_000;
export const MAX_ATTACHMENTS = 5;
export const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
export const MAX_IMAGES = 3;
export const IMAGE_MIME_TYPES = ["image/png", "image/jpeg", "image/webp"];
const MAX_CONTEXT_CHARS = 6000;

const TEXT_EXT = /\.(txt|md|markdown|json|csv|tsv|html?|css|m?js|tsx?|jsx|py|rb|go|rs|java|php|sql|ya?ml|toml|xml|env\.example|gitignore|sh)$/i;

export function attachmentKind(name: string, type: string):
  "image" | "text" | "zip" | "unsupported" {
  if (type.startsWith("image/")) return "image";
  if (/\.zip$/i.test(name) || type === "application/zip") return "zip";
  if (type.startsWith("text/") || TEXT_EXT.test(name)) return "text";
  return "unsupported";
}

export function validateAttachment(
  name: string, type: string, size: number, currentCount: number,
  currentImageCount = 0,
): string | null {
  if (currentCount >= MAX_ATTACHMENTS)
    return `Up to ${MAX_ATTACHMENTS} attachments per message.`;
  if (attachmentKind(name, type) === "image") {
    const mime = type === "image/jpg" ? "image/jpeg" : type;
    if (!IMAGE_MIME_TYPES.includes(mime))
      return `${name}: only PNG, JPG or WebP images can be read.`;
    if (currentImageCount >= MAX_IMAGES)
      return `Attach at most ${MAX_IMAGES} images per message.`;
    if (size > MAX_IMAGE_BYTES)
      return `${name} is larger than 4 MB - attach a smaller image.`;
    return null;
  }
  if (size > MAX_ATTACHMENT_BYTES)
    return `${name} is larger than 2 MB - attach a smaller file.`;
  if (attachmentKind(name, type) === "unsupported")
    return `${name}: Kodra can't read this file type yet (PDF/binary parsing is not supported). Attach text, code, CSV, JSON, an image, or a ZIP to list its files.`;
  return null;
}

export function textAttachmentContext(name: string, text: string): string {
  const clipped = text.slice(0, MAX_CONTEXT_CHARS);
  const note = text.length > MAX_CONTEXT_CHARS
    ? `\n[attachment truncated for context: ${text.length} chars total, first ${MAX_CONTEXT_CHARS} shown - this truncation is labeled, not silent]`
    : "";
  return `\n\n[Attached file: ${name}]\n${clipped}${note}`;
}

export function imageAttachmentContext(name: string): string {
  // The image bytes travel separately (images[] in the request);
  // this note only names it in the prompt text.
  return `\n\n[Attached image: ${name} - read the attached image ` +
    `itself and answer about what is visible in it.]`;
}

/** File -> raw base64 (no data: prefix) for the images[] payload. */
export function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("read failed"));
    reader.onload = () => {
      const url = String(reader.result || "");
      resolve(url.slice(url.indexOf(",") + 1));
    };
    reader.readAsDataURL(file);
  });
}

export interface ImagePayload {
  name: string;
  mime_type: string;
  data: string;
}

export function imagePayloads(attachments: Attachment[]): ImagePayload[] {
  return attachments
    .filter((a) => a.kind === "image" && a.imageData && a.mimeType)
    .map((a) => ({ name: a.name, mime_type: a.mimeType!, data: a.imageData! }));
}

/** List file names in a ZIP from its central directory (no
 * extraction, no execution). Returns [] when not a readable ZIP. */
export function listZipEntries(buffer: ArrayBuffer): string[] {
  const bytes = new Uint8Array(buffer);
  const view = new DataView(buffer);
  // Find End Of Central Directory record (signature 0x06054b50).
  let eocd = -1;
  for (let i = bytes.length - 22; i >= 0 && i >= bytes.length - 65557; i--) {
    if (view.getUint32(i, true) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) return [];
  const count = view.getUint16(eocd + 10, true);
  let offset = view.getUint32(eocd + 16, true);
  const names: string[] = [];
  const decoder = new TextDecoder();
  for (let n = 0; n < count && offset + 46 <= bytes.length; n++) {
    if (view.getUint32(offset, true) !== 0x02014b50) break;
    const nameLen = view.getUint16(offset + 28, true);
    const extraLen = view.getUint16(offset + 30, true);
    const commentLen = view.getUint16(offset + 32, true);
    const name = decoder.decode(
      bytes.subarray(offset + 46, offset + 46 + nameLen));
    // Archive-extraction protection: never surface traversal paths
    // as usable entries.
    if (name && !name.includes("..") && !name.startsWith("/"))
      names.push(name);
    offset += 46 + nameLen + extraLen + commentLen;
  }
  return names.slice(0, 200);
}

export function zipAttachmentContext(name: string, entries: string[]): string {
  if (!entries.length)
    return `\n\n[Attached ZIP: ${name} - Kodra could not list its contents (unsupported or corrupt archive); contents were NOT read.]`;
  return `\n\n[Attached ZIP project: ${name} - file listing only, ` +
    `contents not extracted]\n${entries.join("\n")}`;
}

export function referenceContext(url: string): string {
  return `\n\n[Website reference: ${url} - use as design/structure ` +
    `inspiration only; do not copy its content or branding.]`;
}

export function isValidReferenceUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:";
  } catch {
    return false;
  }
}
