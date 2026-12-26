import { useEffect, useRef, useState } from "react";

// Map browser SpeechRecognition error codes to clear, friendly messages
function getFriendlyError(code) {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      return "Microphone permission was blocked. Please allow mic access in your browser settings.";
    case "audio-capture":
      return "No microphone was found. Please check your mic connection.";
    case "no-speech":
      return "No speech was heard. Please try speaking again.";
    case "network":
      return "Speech recognition needs an internet connection. Please check your network and retry.";
    case "language-not-supported":
      return "This browser does not support the selected voice language.";
    default:
      return "Voice input ran into an error. Please try again.";
  }
}

function getSpeechRecognitionClass() {
  if (typeof window === "undefined") {
    return null;
  }
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export function useVoiceInput({ lang = "en-IN", onTranscript } = {}) {
  const [isSupported] = useState(() => Boolean(getSpeechRecognitionClass()));
  const [isListening, setIsListening] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState("");
  const [error, setError] = useState("");

  const recognitionRef = useRef(null);
  const activeLangRef = useRef(lang);
  const onTranscriptRef = useRef(onTranscript);

  // Keep the latest callback without recreating the recognition instance
  useEffect(() => {
    onTranscriptRef.current = onTranscript;
  }, [onTranscript]);

  // Abort cleanly if the user switches language mid-recording
  useEffect(() => {
    if (recognitionRef.current && activeLangRef.current !== lang) {
      recognitionRef.current.abort();
      recognitionRef.current = null;
      setIsListening(false);
      setInterimTranscript("");
    }
    activeLangRef.current = lang;
  }, [lang]);

  // Abort cleanly if the component unmounts while listening
  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.abort();
        recognitionRef.current = null;
      }
    };
  }, []);

  function clearError() {
    setError("");
  }

  function stopListening() {
    if (recognitionRef.current) {
      recognitionRef.current.abort();
      recognitionRef.current = null;
    }
    setIsListening(false);
    setInterimTranscript("");
  }

  function toggleListening() {
    if (!isSupported) {
      setError("Voice input is not supported in this browser. Try Chrome or Edge.");
      return;
    }

    if (isListening) {
      stopListening();
      return;
    }

    const SpeechRecognitionClass = getSpeechRecognitionClass();
    if (!SpeechRecognitionClass) {
      return;
    }

    // Capture the language at the moment recording starts
    const sessionLang = lang;
    activeLangRef.current = sessionLang;

    const recognition = new SpeechRecognitionClass();
    recognition.lang = sessionLang;
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;
    // Do NOT set processLocally = true, so hi-IN works via online recognition

    setError("");
    setInterimTranscript("");

    recognition.onstart = () => {
      setIsListening(true);
    };

    recognition.onresult = (event) => {
      let interimText = "";
      let finalText = "";

      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const result = event.results[i];
        const transcript = result[0]?.transcript || "";
        if (result.isFinal) {
          finalText += transcript;
        } else {
          interimText += transcript;
        }
      }

      setInterimTranscript(interimText.trim());

      if (finalText.trim() && onTranscriptRef.current) {
        onTranscriptRef.current(finalText.trim(), sessionLang);
      }
    };

    recognition.onerror = (event) => {
      // Ignore normal abort events triggered by Stop, unmount, or language switch
      if (event.error === "aborted") {
        return;
      }
      setError(getFriendlyError(event.error));
      setIsListening(false);
      setInterimTranscript("");
    };

    recognition.onend = () => {
      if (recognitionRef.current === recognition) {
        recognitionRef.current = null;
      }
      setIsListening(false);
      setInterimTranscript("");
    };

    recognitionRef.current = recognition;

    try {
      recognition.start();
    } catch {
      recognitionRef.current = null;
      setIsListening(false);
      setError("Could not start microphone. Please try again.");
    }
  }

  return {
    isSupported,
    isListening,
    interimTranscript,
    error,
    toggleListening,
    clearError,
  };
}
