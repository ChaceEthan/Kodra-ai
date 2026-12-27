import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { pickRecordingMimeType, normalizeAudioMime, formatDuration,
        waveformBars, openMicrophoneStream, stopStream,
        voiceErrorMessage, MIC_PERMISSION_DENIED_MESSAGE,
        VOICE_INSECURE_MESSAGE, VOICE_UNSUPPORTED_MESSAGE,
        MAX_RECORDING_SECONDS } = await import("../src/voice.ts");
const { validateAudioAttachment, hasAudioAttachment } =
  await import("../server-utils.ts");

test("recording mime: webm first, mp4 fallback, honest default", () => {
  assert.equal(pickRecordingMimeType(() => true), "audio/webm;codecs=opus");
  assert.equal(pickRecordingMimeType((m) => m === "audio/mp4"), "audio/mp4");
  assert.equal(pickRecordingMimeType(() => false), "");
  assert.equal(pickRecordingMimeType(undefined), "");
  assert.equal(normalizeAudioMime("audio/webm;codecs=opus"), "audio/webm");
  assert.equal(normalizeAudioMime("audio/m4a"), "audio/mp4");
  assert.equal(MAX_RECORDING_SECONDS, 120);
});

test("duration + waveform bars", () => {
  assert.equal(formatDuration(0), "0:00");
  assert.equal(formatDuration(65), "1:05");
  assert.equal(formatDuration(120), "2:00");
  const bars = waveformBars(12);
  assert.equal(bars.length, 28);
  assert.ok(bars.every((h) => h >= 6 && h <= 23));
  assert.deepEqual(waveformBars(12), bars);
});

test("mic stream kept for recording, stopped by caller", async () => {
  let stopped = 0;
  const stream = { getTracks: () => [{ stop: () => { stopped += 1; } }] };
  const opened = await openMicrophoneStream(
    { getUserMedia: async () => stream }, true);
  assert.equal(opened.ok, true);
  assert.equal(stopped, 0, "stream kept while recording");
  stopStream(opened.stream);
  assert.equal(stopped, 1);
});

test("mic errors honest: denied steps, insecure, unsupported", async () => {
  const denied = { getUserMedia: async () => {
    const e = new Error("denied"); e.name = "NotAllowedError"; throw e;
  }};
  const result = await openMicrophoneStream(denied, true);
  assert.equal(result.ok, false);
  assert.equal(result.message, MIC_PERMISSION_DENIED_MESSAGE);
  assert.match(result.message, /Try mic again/);
  assert.equal((await openMicrophoneStream(denied, false)).message,
    VOICE_INSECURE_MESSAGE);
  assert.equal((await openMicrophoneStream(undefined, true)).message,
    VOICE_UNSUPPORTED_MESSAGE);
  assert.match(voiceErrorMessage("too-short"), /too short/);
});

test("gateway audio validation mirrors backend", () => {
  const data = Buffer.from([0x1a, 0x45, 0xdf, 0xa3, 1, 2, 3]).toString("base64");
  assert.equal(validateAudioAttachment({ audio: {
    mime_type: "audio/webm;codecs=opus", data, duration_seconds: 9 } }), null);
  assert.equal(validateAudioAttachment({}), null);
  assert.match(validateAudioAttachment({ audio: {
    mime_type: "audio/mpeg", data } }), /can't be read/);
  assert.match(validateAudioAttachment({ audio: {
    mime_type: "audio/webm", data, duration_seconds: 999 } }), /2 minutes/);
  assert.equal(hasAudioAttachment({ audio: { mime_type: "audio/webm" } }), true);
  assert.equal(hasAudioAttachment({}), false);
});

test("chat records voice note, no speech-to-text typing", () => {
  const chat = readFileSync("src/components/AgentChat.tsx", "utf8");
  assert.match(chat, /new MediaRecorder/);
  assert.match(chat, /Recording voice message/);
  assert.match(chat, /Cancel recording/);
  assert.match(chat, /Send voice message/);
  assert.match(chat, /Play voice message/);
  assert.match(chat, /entry\.voice\.transcript/);
  assert.doesNotMatch(chat, /SpeechRecognition|Listening… speak now/);
  const voiceAt = chat.indexOf("entry.voice &&");
  const textAt = chat.indexOf("{entry.task}");
  assert.ok(voiceAt > -1 && textAt > voiceAt, "voice bubble first");
});
