import { useEffect, useState } from "react";

// Clean text ONLY for speech synthesis (never changes visible chat messages)
function cleanTextForSpeech(rawText, targetLang = "en-IN") {
  if (!rawText) {
    return "";
  }

  const isHindi = targetLang.toLowerCase().startsWith("hi");
  let text = String(rawText);

  // 1. Remove fenced code blocks (```...```) and inline code backticks
  text = text.replace(/```[\s\S]*?```/g, " ");
  text = text.replace(/`([^`]*)`/g, "$1");

  // 2. Convert markdown links [label](url) to just "label"
  text = text.replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");

  // 3. Convert ₹250 -> "250 रुपये" (Hindi) or "250 rupees" (English)
  text = text.replace(/₹\s*(\d+(?:[.,]\d+)?)/g, (_, amount) => {
    return isHindi ? `${amount} रुपये` : `${amount} rupees`;
  });

  // 4. Remove raw restaurant/dish IDs like R001, D0001, (R012)
  text = text.replace(/\(?\b[RD]\d{3,5}\b\)?/g, " ");

  // 5. Strip Markdown formatting symbols (* _ # ~ >)
  text = text.replace(/[*_#~>]+/g, " ");

  // 6. Collapse repeated whitespace
  return text.replace(/\s+/g, " ").trim();
}

export function useSpeechOutput() {
  const isSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof window.SpeechSynthesisUtterance !== "undefined";

  const [voices, setVoices] = useState([]);
  const [isSpeaking, setIsSpeaking] = useState(false);

  // Load installed browser voices immediately and subscribe to voiceschanged
  useEffect(() => {
    if (!isSupported) {
      return undefined;
    }

    const synth = window.speechSynthesis;

    function loadVoices() {
      setVoices(synth.getVoices() || []);
    }

    loadVoices();
    synth.addEventListener("voiceschanged", loadVoices);

    return () => {
      synth.removeEventListener("voiceschanged", loadVoices);
      synth.cancel();
    };
  }, [isSupported]);

  const hasHindiVoice = voices.some((v) => v.lang.toLowerCase().startsWith("hi"));

  function stop() {
    if (!isSupported) {
      return;
    }
    window.speechSynthesis.cancel();
    setIsSpeaking(false);
  }

  function speak(rawText, overrideLang = "en-IN") {
    if (!isSupported) {
      return;
    }

    const targetLang = overrideLang || "en-IN";
    const isHindi = targetLang.toLowerCase().startsWith("hi");
    const cleanedText = cleanTextForSpeech(rawText, targetLang);

    if (!cleanedText) {
      return;
    }

    const synth = window.speechSynthesis;
    // Always cancel any previous utterance before starting a new one
    synth.cancel();

    const utterance = new window.SpeechSynthesisUtterance(cleanedText);
    const availableVoices = voices.length > 0 ? voices : synth.getVoices() || [];

    if (isHindi) {
      utterance.lang = "hi-IN";
      utterance.rate = 0.95;

      // Pick a hi-IN or hi* voice if installed.
      // Do NOT fall back to an English voice if no Hindi voice is found.
      const hindiVoice =
        availableVoices.find((v) => v.lang.toLowerCase() === "hi-in") ||
        availableVoices.find((v) => v.lang.toLowerCase().startsWith("hi"));

      if (hindiVoice) {
        utterance.voice = hindiVoice;
      }
    } else {
      utterance.lang = targetLang;
      utterance.rate = 1.0;

      const englishVoice =
        availableVoices.find((v) => v.lang.toLowerCase() === "en-in") ||
        availableVoices.find((v) => v.lang.toLowerCase().startsWith("en"));

      if (englishVoice) {
        utterance.voice = englishVoice;
      }
    }

    utterance.onstart = () => setIsSpeaking(true);
    utterance.onend = () => setIsSpeaking(false);
    utterance.onerror = () => setIsSpeaking(false);

    synth.speak(utterance);
  }

  return {
    isSupported,
    isSpeaking,
    hasHindiVoice,
    speak,
    stop,
  };
}
