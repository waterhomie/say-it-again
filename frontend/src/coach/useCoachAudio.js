import { useCallback, useEffect, useRef, useState } from "react";
import { useAnswerRecording } from "../hooks/useAnswerRecording.js";

// The exam speech service caches by text. Private Coach replies are read by
// a local device voice only. Nothing is synthesised for a learner's messages.
export function useCoachAudio({ chat, sheet, screen, setChat, setSheet, setWarning, focusEditor, freshReply }) {
  const voice = useRef(null);
  const [playing, setPlaying] = useState("");
  const [automatic, setAutomatic] = useState(false);
  const [recordError, setRecordError] = useState("");
  const last = chat.messages.at(-1);

  const stop = useCallback(() => {
    if (voice.current) {
      voice.current = null;
      window.speechSynthesis?.cancel();
      setPlaying("");
    }
  }, []);

  const listen = useCallback((text, key) => {
    stop();
    if (!text || key === playing) return;
    const local = window.speechSynthesis?.getVoices().filter(v => v.localService && /^en[-_]/i.test(v.lang));
    const selected = local?.find(v => /^en[-_]GB/i.test(v.lang)) || local?.[0];
    if (!selected || !window.SpeechSynthesisUtterance) {
      setAutomatic(false);
      setWarning("No English voice is available on this device. You can keep typing.");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = selected.lang;
    utterance.voice = selected;
    utterance.onend = () => {
      if (voice.current === utterance) {
        voice.current = null;
        setPlaying("");
      }
    };
    utterance.onerror = () => {
      if (voice.current !== utterance) return;
      utterance.onend();
      setAutomatic(false);
      setWarning("Couldn’t play that reply. You can keep typing.");
    };
    voice.current = utterance;
    setPlaying(key);
    window.speechSynthesis.speak(utterance);
  }, [playing, setWarning, stop]);

  useEffect(() => {
    window.speechSynthesis?.getVoices();
    const hide = () => { if (document.hidden) stop(); };
    document.addEventListener("visibilitychange", hide);
    return () => { document.removeEventListener("visibilitychange", hide); stop(); };
  }, [stop]);

  useEffect(() => {
    stop();
  }, [sheet, screen, stop]);

  useEffect(() => {
    stop();
    if (automatic && screen === "chat" && !sheet && last?.id === freshReply && !document.hidden) {
      listen(last.text, last.id);
    }
  }, [freshReply]);

  const recorder = useAnswerRecording({
    draftOnly: true,
    session: chat.session_id,
    onTranscribed(text) {
      if (text.length + chat.draft.length + (chat.draft ? 1 : 0) > 4000) {
        setRecordError("That recording is too long to fit with your draft. Try a shorter reply.");
        return;
      }
      setChat(prev => ({
        ...prev, draft: [prev.draft, text].filter(Boolean).join(" "),
        source: prev.draft ? "edited" : "speech", caret: null,
      }));
      setSheet("");
      focusEditor();
    },
    onError: recovery => setRecordError(recovery.message || "Couldn’t record. You can keep typing."),
    maxSeconds: 120,
  });

  useEffect(() => {
    if (sheet !== "voice") recorder.resetRecording();
  }, [sheet, recorder.resetRecording]);

  function toggleAuto() {
    setAutomatic(!automatic);
    if (automatic) stop();
    else if (screen === "chat" && last?.role === "assistant" && playing !== last.id) listen(last.text, last.id);
  }

  return {
    automatic, toggleAuto, playing, listen, stop, recorder, recordError,
    record() {
      stop();
      setRecordError("");
      setSheet("voice");
      void recorder.start();
    },
  };
}
