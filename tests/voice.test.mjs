import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { speechRecognitionCtor, voiceLanguage, appendTranscript,
        transcriptFromResults, voiceErrorMessage, requestMicrophonePermission,
        MIC_PERMISSION_DENIED_MESSAGE, VOICE_INSECURE_MESSAGE,
        VOICE_UNSUPPORTED_MESSAGE } = await import("../src/voice.ts");

test("voice ctor: standard, webkit, or honest null", () => {
  class Fake {}
  assert.equal(speechRecognitionCtor({ SpeechRecognition: Fake }), Fake);
  assert.equal(speechRecognitionCtor({ webkitSpeechRecognition: Fake }), Fake);
  assert.equal(speechRecognitionCtor({}), null);
  assert.equal(speechRecognitionCtor(undefined), null);
  assert.match(VOICE_UNSUPPORTED_MESSAGE, /isn't supported/);
});

test("voice language follows user: Kinyarwanda hints, else browser", () => {
  assert.equal(voiceLanguage("en-US", "Ndashaka kubaka website"), "rw-RW");
  assert.equal(voiceLanguage("fr-FR", "Build a shop"), "fr-FR");
  assert.equal(voiceLanguage("", ""), "en-US");
  assert.equal(voiceLanguage(undefined, "hello"), "en-US");
});

test("transcript appends editable text, never replaces silently", () => {
  assert.equal(appendTranscript("", "  muraho "), "muraho");
  assert.equal(appendTranscript("Build a", "shop please"), "Build a shop please");
  assert.equal(appendTranscript("keep me", "  "), "keep me");
  const event = { resultIndex: 0, results: [
    { isFinal: true, 0: { transcript: "Build a shop " } },
    { isFinal: false, 0: { transcript: "for shoes" } },
  ]};
  assert.deepEqual(transcriptFromResults(event),
    { finalText: "Build a shop", interimText: "for shoes" });
});

test("voice errors are friendly and honest", () => {
  assert.match(voiceErrorMessage("not-allowed"), /permission was denied/);
  assert.match(voiceErrorMessage("not-allowed"), /Site settings > Microphone > Allow/);
  assert.match(voiceErrorMessage("not-allowed"), /Settings > Apps > Chrome > Permissions > Microphone/);
  assert.match(voiceErrorMessage("no-speech"), /didn't hear/);
  assert.match(voiceErrorMessage("audio-capture"), /No microphone/);
  assert.match(voiceErrorMessage("language-not-supported"), /doesn't support/);
});

test("image renders first above prompt text; mic in composer", () => {
  const chat = readFileSync("src/components/AgentChat.tsx", "utf8");
  const imgAt = chat.indexOf("entry.images?.map");
  const textAt = chat.indexOf("{entry.task}");
  assert.ok(imgAt > -1 && textAt > imgAt, "image before prompt text");
  assert.match(chat, /max-h-\[440px\][^"]*object-contain/);
  assert.match(chat, /aria-label=\{listening \? "Stop voice input"/);
  assert.match(chat, /Listening… speak now/);
  // Composer preview (large) sits above the textarea input.
  const previewAt = chat.indexOf("h-36 w-36");
  const textareaAt = chat.indexOf("ref={textareaRef}");
  assert.ok(previewAt > -1 && textareaAt > previewAt);
});

test("mic permission: getUserMedia prompt first, tracks stopped at once", async () => {
  let constraints = null;
  let stopped = 0;
  const mediaDevices = {
    getUserMedia: async (c) => {
      constraints = c;
      return { getTracks: () => [{ stop: () => { stopped += 1; } },
                                 { stop: () => { stopped += 1; } }] };
    },
  };
  const result = await requestMicrophonePermission(mediaDevices, true);
  assert.deepEqual(result, { ok: true });
  assert.deepEqual(constraints, { audio: true });
  assert.equal(stopped, 2, "stream released immediately, nothing recorded");
});

test("mic permission: denied gives clear Android steps", async () => {
  const denied = { getUserMedia: async () => {
    const e = new Error("denied"); e.name = "NotAllowedError"; throw e;
  }};
  const result = await requestMicrophonePermission(denied, true);
  assert.equal(result.ok, false);
  assert.equal(result.reason, "denied");
  assert.equal(result.message, MIC_PERMISSION_DENIED_MESSAGE);
  assert.match(result.message, /lock icon/);
  assert.match(result.message, /Try mic again/);
});

test("mic permission: insecure and unsupported handled honestly", async () => {
  let called = false;
  const mediaDevices = { getUserMedia: async () => { called = true; } };
  const insecure = await requestMicrophonePermission(mediaDevices, false);
  assert.equal(insecure.ok, false);
  assert.equal(insecure.reason, "insecure");
  assert.equal(insecure.message, VOICE_INSECURE_MESSAGE);
  assert.equal(called, false, "no prompt attempted on insecure page");
  for (const missing of [undefined, null, {}]) {
    const result = await requestMicrophonePermission(missing, true);
    assert.equal(result.ok, false);
    assert.equal(result.reason, "unsupported");
    assert.equal(result.message, VOICE_UNSUPPORTED_MESSAGE);
  }
  const noMic = { getUserMedia: async () => {
    const e = new Error("none"); e.name = "NotFoundError"; throw e;
  }};
  assert.equal((await requestMicrophonePermission(noMic, true)).reason,
    "no-microphone");
});

test("chat asks permission before recognition and offers retry", () => {
  const chat = readFileSync("src/components/AgentChat.tsx", "utf8");
  const permissionAt = chat.indexOf("requestMicrophonePermission(");
  const startAt = chat.indexOf("recognition.start()");
  assert.ok(permissionAt > -1 && startAt > permissionAt,
    "getUserMedia prompt before SpeechRecognition.start()");
  assert.match(chat, /navigator\.mediaDevices, window\.isSecureContext/);
  assert.match(chat, /Try mic again/);
  assert.match(chat, /Allow microphone access when your browser asks/);
  assert.match(chat, /disabled=\{micRequesting\}/);
});
