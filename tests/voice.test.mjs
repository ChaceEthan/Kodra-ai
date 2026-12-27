import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const { speechRecognitionCtor, voiceLanguage, appendTranscript,
        transcriptFromResults, voiceErrorMessage,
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
