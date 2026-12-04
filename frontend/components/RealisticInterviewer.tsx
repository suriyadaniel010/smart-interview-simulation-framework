"use client";

import { useEffect, useRef, useState } from "react";

interface Props {
  state: "idle" | "speaking" | "listening";
  amplitude: number;
}

export default function RealisticInterviewer({ state, amplitude }: Props) {
  const externalUrl = process.env.NEXT_PUBLIC_DIGITAL_HUMAN_EMBED_URL || "";
  const iframeRef = useRef<HTMLIFrameElement | null>(null);
  const [externalFailed, setExternalFailed] = useState(false);

  const src = externalUrl && !externalFailed ? externalUrl : "/avatar-runtime.html";

  useEffect(() => {
    const payload = { type: "avatar-state", state, amplitude: Number.isFinite(amplitude) ? amplitude : 0 };
    iframeRef.current?.contentWindow?.postMessage(payload, "*");
  }, [state, amplitude]);

  useEffect(() => {
    const relay = (event: Event) => {
      const detail = (event as CustomEvent).detail || {};
      iframeRef.current?.contentWindow?.postMessage({ type: "avatar-audio-frame", ...detail }, "*");
    };
    window.addEventListener("interviewer-audio-frame", relay);
    return () => window.removeEventListener("interviewer-audio-frame", relay);
  }, []);

  return (
    <div className="relative h-full w-full overflow-hidden rounded-2xl bg-slate-950">
      <iframe
        ref={iframeRef}
        key={src}
        title="3D AI interviewer"
        src={src}
        allow="autoplay; fullscreen"
        className="h-full w-full border-0"
        onLoad={() => {
          iframeRef.current?.contentWindow?.postMessage({ type: "avatar-state", state, amplitude }, "*");
        }}
        onError={() => { if (externalUrl) setExternalFailed(true); }}
      />
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/25 via-transparent to-black/5" />
    </div>
  );
}
