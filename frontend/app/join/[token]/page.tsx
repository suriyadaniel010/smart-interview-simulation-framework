"use client";
import { useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { api, saveSession } from "@/lib/api";
import { Clock3, Video } from "lucide-react";

// Re-fetch the join state every few seconds instead of only once on mount.
// The old version fetched once, then just ticked a local counter down --
// so a candidate who opened the link before the join window (or whose
// window then closed) stayed on "too_early"/disabled forever, since only
// the backend clock decides that state and nothing ever asked it again.
// Re-polling also means a stale/expired/deleted invitation surfaces a real
// error instead of leaving the page sitting there with no explanation.
const POLL_MS = 5000;

export default function JoinPage() {
  const { token } = useParams<{ token: string }>();
  const router = useRouter();
  const [data, setData] = useState<any>(null);
  const [error, setError] = useState("");
  const [left, setLeft] = useState(0);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    let cancelled = false;
    async function fetchState() {
      try {
        const r = await api.get(`/api/platform/join/${token}`);
        if (cancelled) return;
        setData(r.data);
        setError("");
        setLeft(r.data.seconds_until_start ?? r.data.seconds_until_open ?? 0);
      } catch (e: any) {
        if (cancelled) return;
        // This used to be an unhandled rejection -- `data` just stayed null
        // forever and the page showed nothing but the title, with no way
        // to tell a genuinely broken link from a slow network. Now a bad
        // token (deleted, expired, or from before a database reset) shows
        // a plain explanation instead of looking frozen.
        setError(e?.response?.data?.detail || "This interview link is invalid or has expired. Please ask HR for a fresh invitation link.");
      }
    }
    fetchState();
    pollRef.current = setInterval(fetchState, POLL_MS);
    return () => {
      cancelled = true;
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [token]);

  useEffect(() => {
    const t = setInterval(() => setLeft((x) => Math.max(0, x - 1)), 1000);
    return () => clearInterval(t);
  }, []);

  async function enterInterview() {
    try {
      const r = await api.post(`/api/auth/claim-invitation/${token}`);
      saveSession(r.data.user);
      localStorage.setItem("schedule_token", token as string);
      router.push("/rules");
    } catch (e: any) {
      alert(e?.response?.data?.detail || "Could not verify invitation");
    }
  }

  if (error) {
    return (
      <div className="min-h-screen flex items-center justify-center p-5">
        <div className="glass-strong rounded-3xl p-8 max-w-xl w-full text-center">
          <Video className="mx-auto text-accent-400" size={42} />
          <h1 className="text-2xl text-white mt-4">Interview Waiting Room</h1>
          <p className="text-sm text-rose-300 mt-4">{error}</p>
        </div>
      </div>
    );
  }

  const closedStates = new Set(["join_window_closed", "expired"]);

  return (
    <div className="min-h-screen flex items-center justify-center p-5">
      <div className="glass-strong rounded-3xl p-8 max-w-xl w-full text-center">
        <Video className="mx-auto text-accent-400" size={42} />
        <h1 className="text-2xl text-white mt-4">Interview Waiting Room</h1>
        {data && (
          <>
            <p className="text-gray-300 mt-3">{data.candidate_name} · {data.role}</p>
            <p className="text-sm text-gray-400 mt-2">Interviewer: {data.interviewer_name} · Duration: {data.duration_minutes} minutes</p>
            {closedStates.has(data.state) ? (
              <p className="text-sm text-amber-300 mt-6">
                {data.state === "expired" ? "This interview window has already ended." : "The join window for this interview has closed."} Please contact HR to reschedule.
              </p>
            ) : (
              <>
                <p className="text-xs text-gray-500 mt-6">{data.state === "too_early" ? "Room opens in" : "Interview starts in"}</p>
                <div className="text-4xl text-cyan-300 mt-2 flex justify-center gap-2">
                  <Clock3 />{Math.floor(left / 60)}:{String(left % 60).padStart(2, "0")}
                </div>
              </>
            )}
            <button disabled={!data.can_join} onClick={enterInterview} className="btn-primary w-full mt-7">
              Enter Secure Interview
            </button>
            <p className="text-xs text-gray-500 mt-3">The system enforces the configured start and end time.</p>
          </>
        )}
      </div>
    </div>
  );
}
