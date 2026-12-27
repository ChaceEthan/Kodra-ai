// Voice notes (PR #96): tap mic, RECORD audio like Muse/WhatsApp,
// send the recording. Kodra transcribes it server-side and answers
// / builds from the transcript, shown under the voice bubble.
// (PR #93 typed a live transcript into the composer; Isaac asked
// for real voice recording instead - no speech-to-text typing.)
export const MAX_RECORDING_SECONDS = 120;
export interface VoiceNotePayload { mime_type: string; data: string; duration_seconds: number; }
export interface VoiceBubble { dataUrl: string; durationSeconds: number; transcript?: string; }
export function pickRecordingMimeType(isTypeSupported: ((mime: string) => boolean) | undefined): string {
  const candidates = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4", "audio/ogg;codecs=opus", "audio/ogg", "audio/wav"];
  if (!isTypeSupported) return "";
  for (const mime of candidates) { try { if (isTypeSupported(mime)) return mime; } catch { /* next */ } }
  return "";
}
export function normalizeAudioMime(raw: string | undefined): string {
  const mime = (raw || "").toLowerCase().split(";")[0].trim();
  if (mime === "audio/x-wav" || mime === "audio/wave") return "audio/wav";
  if (mime === "audio/m4a") return "audio/mp4";
  return mime || "audio/webm";
}
export function formatDuration(totalSeconds: number): string {
  const s = Math.max(0, Math.round(totalSeconds));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
export function waveformBars(seed: number, count = 28): number[] {
  const bars: number[] = [];
  let x = Math.max(1, Math.floor(seed * 997) % 2147483647);
  for (let i = 0; i < count; i += 1) { x = (x * 48271) % 2147483647; bars.push(6 + (x % 18)); }
  return bars;
}
export const VOICE_UNSUPPORTED_MESSAGE = "Voice recording isn't supported in this browser yet. Try Chrome on Android, or type your message.";
export const MIC_PERMISSION_DENIED_MESSAGE = "Microphone permission was denied. Tap the lock icon in the address bar > Site settings > Microphone > Allow. Or on Android: Settings > Apps > Chrome > Permissions > Microphone > Allow. Then tap Try mic again.";
export const VOICE_INSECURE_MESSAGE = "Voice recording needs a secure (HTTPS) page, so the microphone can't start here. Open Kodra over HTTPS, or type your message.";
export function voiceErrorMessage(code: string | undefined): string {
  switch (code) {
    case "not-allowed": case "service-not-allowed": return MIC_PERMISSION_DENIED_MESSAGE;
    case "audio-capture": return "No microphone was found on this device, so recording can't start.";
    case "too-short": return "That recording was too short. Tap the mic and speak a little longer.";
    default: return "Recording couldn't start on this browser. You can still type your message.";
  }
}
export interface MediaTrackLike { stop: () => void }
export interface MediaStreamLike { getTracks: () => MediaTrackLike[] }
export interface MediaDevicesLike { getUserMedia: (c: { audio: true }) => Promise<MediaStreamLike>; }
export type MicStreamResult = { ok: true; stream: MediaStreamLike } | { ok: false; reason: "denied" | "insecure" | "unsupported" | "no-microphone" | "unavailable"; message: string };
/** Open mic for recording; stream KEPT for MediaRecorder, caller stops tracks at end/cancel. */
export async function openMicrophoneStream(mediaDevices: MediaDevicesLike | undefined | null, isSecureContext: boolean | undefined): Promise<MicStreamResult> {
  if (isSecureContext === false) return { ok: false, reason: "insecure", message: VOICE_INSECURE_MESSAGE };
  if (!mediaDevices || typeof mediaDevices.getUserMedia !== "function") return { ok: false, reason: "unsupported", message: VOICE_UNSUPPORTED_MESSAGE };
  try { return { ok: true, stream: await mediaDevices.getUserMedia({ audio: true }) }; }
  catch (error) {
    const name = (error as { name?: string } | null)?.name || "";
    if (name === "NotAllowedError" || name === "SecurityError" || name === "PermissionDeniedError") return { ok: false, reason: "denied", message: MIC_PERMISSION_DENIED_MESSAGE };
    if (name === "NotFoundError" || name === "OverconstrainedError" || name === "DevicesNotFoundError") return { ok: false, reason: "no-microphone", message: voiceErrorMessage("audio-capture") };
    if (name === "NotReadableError" || name === "TrackStartError") return { ok: false, reason: "unavailable", message: "The microphone is busy in another app. Close it there, then tap Try mic again." };
    return { ok: false, reason: "unavailable", message: voiceErrorMessage(undefined) };
  }
}
export function stopStream(stream: MediaStreamLike | null | undefined): void {
  try { for (const t of stream?.getTracks() || []) { try { t.stop(); } catch { /* ended */ } } } catch { /* noop */ }
}
export function blobToVoiceNote(blob: Blob, durationSeconds: number): Promise<{ payload: VoiceNotePayload; bubble: VoiceBubble }> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error("read failed"));
    reader.onload = () => {
      const dataUrl = String(reader.result || "");
      const data = dataUrl.includes(",") ? dataUrl.slice(dataUrl.indexOf(",") + 1) : "";
      const mime = normalizeAudioMime(blob.type);
      const secs = Math.round(durationSeconds);
      resolve({ payload: { mime_type: mime, data, duration_seconds: secs },
                bubble: { dataUrl: `data:${mime};base64,${data}`, durationSeconds: secs } });
    };
    reader.readAsDataURL(blob);
  });
}
