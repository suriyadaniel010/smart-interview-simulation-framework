"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, getAdminSessionUser, saveAdminSession } from "@/lib/api";
import { CalendarPlus, Download, Mail, RefreshCw, ShieldCheck, Video, Upload, CalendarClock, XCircle, Play, Copy, Pencil, Activity } from "lucide-react";

export default function AdminPage() {
  const router = useRouter();
  const [authorized, setAuthorized] = useState(false);
  const [form, setForm] = useState({
    candidate_name: "",
    candidate_email: "",
    role: "Machine Learning Engineer",
    scheduled_start: "",
    duration_minutes: 15,
    interviewer_name: "Aiden",
  });
  const [interviews, setInterviews] = useState<any[]>([]);
  const [schedules, setSchedules] = useState<any[]>([]);
  const [emailLogs, setEmailLogs] = useState<any[]>([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [bulkFile, setBulkFile] = useState<File | null>(null);
  const [health,setHealth]=useState<Record<string,boolean>>({});

  const load = () =>
    Promise.all([
      api.get("/api/platform/admin/interviews"),
      api.get("/api/platform/schedules"),
      api.get("/api/platform/admin/email-logs?limit=40"),
      api.get("/api/platform/admin/system-health"),
    ])
      .then(([interviewResponse, scheduleResponse, emailResponse, healthResponse]) => {
        setInterviews(interviewResponse.data);
        setSchedules(scheduleResponse.data);
        setEmailLogs(emailResponse.data); setHealth(healthResponse.data || {});
      })
      .catch((error) =>
        setMessage(error?.response?.data?.detail || "Admin access requires ADMIN_EMAILS in .env.")
      );

  useEffect(() => {
    const defaultStart = new Date(Date.now() + 2 * 60 * 1000);
    defaultStart.setSeconds(0, 0);
    const local = new Date(defaultStart.getTime() - defaultStart.getTimezoneOffset() * 60000).toISOString().slice(0,16);
    setForm((f) => ({ ...f, scheduled_start: f.scheduled_start || local }));
    (async () => {
      // Always get a fresh recruiter token on page open. A token saved in the
      // browser expires after 60 min and used to cause "Invalid or expired
      // token" with an empty dashboard. If auto-login is disabled we fall back
      // to whatever token is already saved.
      let user = getAdminSessionUser();
      try {
        const { data } = await api.post("/api/auth/local-admin");
        saveAdminSession(data.access_token, data.user);
        user = data.user;
      } catch {
        if (!user?.is_admin || !localStorage.getItem("admin_access_token")) {
          router.replace("/login"); return;
        }
      }
      try { sessionStorage.removeItem("admin_token_retry"); } catch {}
      setAuthorized(true); await load();
    })();
  }, [router]);

  async function scheduleInterview() {
    if (!form.scheduled_start) {
      setMessage("Choose an interview start time.");
      return;
    }
    setBusy("schedule");
    try {
      const response = await api.post("/api/platform/schedules", {
        ...form,
        scheduled_start: new Date(form.scheduled_start).toISOString(),
      });
      setMessage(
        response.data?.email_sent
          ? "Interview scheduled. Invitation email has been sent (check the Email Delivery Log below for provider/status, and the recipient's spam folder if it doesn't show up soon)."
          : `Interview scheduled, but invitation delivery failed${response.data?.email_error ? `: ${response.data.email_error}` : "."}`
      );
      await load();
    } catch (error: any) {
      setMessage(error?.response?.data?.detail || "Could not schedule interview.");
    } finally {
      setBusy("");
    }
  }

  async function resendInvitation(scheduleId: string) {
    setBusy(`invite-${scheduleId}`);
    try {
      const response = await api.post(`/api/platform/schedules/${scheduleId}/resend-invitation`);
      setMessage(response.data?.sent ? "Invitation email sent." : `Email not sent: ${response.data?.reason || "provider unavailable"}`);
      await load();
    } finally {
      setBusy("");
    }
  }

  async function resendResults(interviewId: string) {
    setBusy(`result-${interviewId}`);
    try {
      const response = await api.post(`/api/platform/admin/interviews/${interviewId}/send-results`);
      const candidateSent = Boolean(response.data?.candidate?.sent);
      setMessage(candidateSent ? "Candidate and recruiter result workflow completed." : "Result email was not delivered. Check Email Delivery Log.");
      await load();
    } catch (error: any) {
      setMessage(error?.response?.data?.detail || "Could not send result email.");
    } finally {
      setBusy("");
    }
  }

  async function runReminders() {
    setBusy("reminders");
    try {
      const response = await api.post("/api/platform/admin/reminders/run");
      setMessage(`Reminder scan completed: ${response.data?.sent || 0} sent.`);
      await load();
    } finally {
      setBusy("");
    }
  }

  async function downloadProtected(path: string, filename: string) {
    try { const response = await api.get(path, { responseType: "blob" }); const url = URL.createObjectURL(response.data); const link = document.createElement("a"); link.href = url; link.download = filename; link.click(); URL.revokeObjectURL(url); }
    catch (error: any) { setMessage(error?.response?.data?.detail || "Download failed."); }
  }

  async function uploadBulkSchedules() {
    if (!bulkFile) { setMessage("Choose a CSV file first."); return; }
    setBusy("bulk");
    try {
      const data = new FormData(); data.append("file", bulkFile);
      const response = await api.post("/api/platform/schedules/bulk", data);
      setMessage(`Bulk scheduling complete: ${response.data.created_count} created, ${response.data.error_count} errors.`);
      await load();
    } catch (error: any) {
      setMessage(error?.response?.data?.detail || "Bulk scheduling failed.");
    } finally { setBusy(""); }
  }

  async function cancelSchedule(scheduleId: string) {
    setBusy(`cancel-${scheduleId}`);
    try {
      await api.delete(`/api/platform/schedules/${scheduleId}`);
      setMessage("Schedule deleted and its invitation/reminder logs cleared.");
      await load();
    } catch (error: any) {
      setMessage(error?.response?.data?.detail || "Could not delete schedule.");
    } finally { setBusy(""); }
  }

  const fields: Array<[keyof typeof form, string, string]> = [
    ["candidate_name", "Candidate name", "text"],
    ["candidate_email", "Candidate email", "email"],
    ["scheduled_start", "Interview start", "datetime-local"],
  ];

  if (!authorized) {
    return <div className="min-h-screen flex items-center justify-center text-gray-400">Checking recruiter access...</div>;
  }

  return (
    <div className="min-h-screen enterprise-grid px-5 py-8 relative overflow-hidden">
      <div className="pointer-events-none fixed -top-32 -right-24 h-96 w-96 rounded-full bg-cyan-500/10 blur-3xl animate-pulseSlow" />
      <div className="max-w-7xl mx-auto">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <h1 className="text-3xl font-semibold text-white">Recruiter Command Center</h1>
            <p className="text-gray-400 mt-2">Schedule candidates, monitor live interviews, review evidence and make the final recruiter decision.</p>
          </div>
          <button onClick={runReminders} disabled={busy === "reminders"} className="btn-secondary flex items-center gap-2">
            <RefreshCw size={16} className={busy === "reminders" ? "animate-spin" : ""} /> Run reminder scan
          </button>
        </div>

        {message && <div className="glass rounded-xl p-3 mt-5 text-sm text-amber-300">{message}</div>}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-3 mt-5">
          <div className="glass rounded-2xl p-4"><p className="text-xs text-gray-500">Scheduled</p><p className="text-2xl text-white font-semibold mt-1">{schedules.length}</p></div>
          <div className="glass rounded-2xl p-4"><p className="text-xs text-gray-500">Completed / Active</p><p className="text-2xl text-white font-semibold mt-1">{interviews.length}</p></div>
          <div className="glass rounded-2xl p-4"><p className="text-xs text-gray-500">Recordings Ready</p><p className="text-2xl text-white font-semibold mt-1">{interviews.filter(x=>x.has_recording).length}</p></div>
          <div className="glass rounded-2xl p-4"><p className="text-xs text-gray-500">Integrity Review</p><p className="text-2xl text-white font-semibold mt-1">{interviews.filter(x=>(x.integrity_score ?? 100)<75).length}</p></div>
        </div>
        <div className="glass rounded-xl p-3 mt-4 flex flex-wrap gap-4 text-xs"><span className="text-gray-400 flex gap-1"><Activity size={14}/> System Health</span>{Object.entries(health).map(([k,v])=><span key={k} className={v?"text-emerald-300":"text-rose-300"}>{v?"✓":"✕"} {k.replaceAll("_"," ")}</span>)}</div>

        <div className="grid lg:grid-cols-3 gap-5 mt-7">
          <div className="glass-strong rounded-2xl p-5 lg:col-span-1">
            <h2 className="text-white font-semibold flex gap-2"><CalendarPlus size={18} /> Schedule Interview</h2>
            {fields.map(([key, label, type]) => (
              <label key={key} className="block mt-4 text-xs text-gray-400">
                {label}
                <input
                  type={type}
                  value={String(form[key])}
                  onChange={(event) => setForm({ ...form, [key]: event.target.value })}
                  className="input-field mt-1"
                />
              </label>
            ))}
            <label className="block mt-4 text-xs text-gray-400">
              Duration (minutes)
              <input
                type="number"
                min={5}
                max={60}
                value={form.duration_minutes}
                onChange={(event) => setForm({ ...form, duration_minutes: Number(event.target.value) })}
                className="input-field mt-1"
              />
            </label>
            <div className="mt-4 rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-gray-400">Machine Learning Engineer · AI Interviewer Aiden · 10 minutes by default</div>
            <button disabled={busy === "schedule"} onClick={scheduleInterview} className="btn-primary w-full mt-5">
              {busy === "schedule" ? "Scheduling…" : "Schedule & Invite"}
            </button>
            <div className="border-t border-white/10 mt-5 pt-5">
              <p className="text-sm font-medium text-white flex gap-2"><Upload size={16}/> Bulk CSV scheduling</p>
              <p className="text-xs text-gray-500 mt-1">Upload many candidates at once. Invalid rows are reported without cancelling valid rows.</p>
              <input type="file" accept=".csv,text/csv" onChange={(e) => setBulkFile(e.target.files?.[0] || null)} className="mt-3 text-xs text-gray-300 w-full"/>
              <div className="flex gap-2 mt-3">
                <button onClick={uploadBulkSchedules} disabled={busy === "bulk"} className="btn-secondary flex-1">{busy === "bulk" ? "Importing…" : "Import CSV"}</button>
                <button onClick={() => downloadProtected("/api/platform/schedules/template.csv", "interview_schedule_template.csv")} className="btn-secondary px-3" title="Download CSV template"><Download size={15}/></button>
              </div>
            </div>
          </div>

          <div className="glass-strong rounded-2xl p-5 lg:col-span-2">
            <h2 className="text-white font-semibold">Completed / Active Interviews</h2>
            <div className="space-y-3 mt-4 max-h-[520px] overflow-auto">
              {interviews.map((interview) => (
                <div key={interview.id} className="glass rounded-xl p-4 flex flex-wrap justify-between gap-3">
                  <div>
                    <p className="text-white">{interview.candidate_name}</p>
                    <p className="text-xs text-gray-400">{interview.role} · {new Date(interview.started_at).toLocaleString()}</p>
                    <div className="flex flex-wrap gap-3 text-xs mt-2 text-gray-300">
                      <span>Score {interview.overall_score ?? "—"}</span>
                      <span className="flex gap-1"><ShieldCheck size={13} /> Integrity {interview.integrity_score ?? 100}</span>
                      <span className={interview.candidate_result_email_sent_at ? "text-emerald-300" : "text-amber-300"}>
                        Candidate email {interview.candidate_result_email_sent_at ? "sent" : "pending"}
                      </span>
                    </div>
                  </div>
                  <div className="flex gap-2 items-center">
                    {interview.has_recording ? (
                      <>
                        {/* This is the recorded interview video for HR review -- it used to be
                            an icon-only button with a tooltip ("Synchronized replay"), which is
                            easy to miss entirely if you don't already know it's there. It now
                            says exactly what it is. */}
                        <a href={`/admin/replay/${interview.id}`} className="btn-primary py-2 px-3 flex items-center gap-1.5 text-xs font-semibold" title="Watch the recorded interview video">
                          <Play size={15} /> Watch Recording
                        </a>
                        <button onClick={() => downloadProtected(`/api/platform/recording/${interview.id}`, `interview_${interview.id}.webm`)} className="btn-secondary py-2 px-3" title="Download recording"><Video size={15} /></button>
                      </>
                    ) : (
                      <span className="flex items-center gap-1.5 text-xs text-gray-500 border border-white/10 rounded-lg py-2 px-3" title="No recording was uploaded for this interview (recording may have been declined, or upload failed)">
                        <Video size={13} /> No recording
                      </span>
                    )}
                    <a href={`/report/${interview.id}?admin=1`} className="btn-secondary py-2 px-3" title="Report"><Download size={15} /></a>
                    {interview.completed_at && (
                      <button
                        onClick={() => resendResults(interview.id)}
                        disabled={busy === `result-${interview.id}`}
                        className="btn-secondary py-2 px-3"
                        title="Send result email again"
                      ><Mail size={15} /></button>
                    )}
                  </div>
                </div>
              ))}
              {!interviews.length && <p className="text-sm text-gray-500">No interviews yet.</p>}
            </div>
          </div>
        </div>

        <div className="glass rounded-2xl p-5 mt-5">
          <h2 className="text-white font-semibold">Scheduled Interviews</h2>
          <div className="grid md:grid-cols-2 gap-3 mt-4">
            {schedules.map((schedule) => (
              <div key={schedule.id} className="border border-white/10 rounded-xl p-4">
                <div className="flex justify-between gap-3">
                  <div>
                    <p className="text-white">{schedule.candidate_name}</p>
                    <p className="text-xs text-gray-400">{new Date(schedule.scheduled_start).toLocaleString()} · {schedule.duration_minutes} min</p>
                  </div>
                  <div className="flex gap-2">
                    <button onClick={() => { navigator.clipboard.writeText(`${window.location.origin}/join/${schedule.secure_token}`); setMessage("Secure interview link copied."); }} className="btn-secondary py-2 px-3" title="Copy secure link"><Copy size={15}/></button>
                    <button onClick={async()=>{const value=window.prompt("New start time (YYYY-MM-DDTHH:MM)", new Date(schedule.scheduled_start).toISOString().slice(0,16));if(!value)return;await api.put(`/api/platform/schedules/${schedule.id}`,{scheduled_start:new Date(value).toISOString()});setMessage("Schedule updated and invitation resent.");await load();}} className="btn-secondary py-2 px-3" title="Edit start time"><Pencil size={15}/></button>
                    <button onClick={() => downloadProtected(`/api/platform/schedules/${schedule.id}/calendar.ics`, `interview_${schedule.id}.ics`)} className="btn-secondary py-2 px-3" title="Download calendar invite"><CalendarClock size={15}/></button>
                    <button onClick={() => resendInvitation(schedule.id)} disabled={busy === `invite-${schedule.id}`} className="btn-secondary py-2 px-3" title="Resend invitation"><Mail size={15} /></button>
                    <button onClick={() => cancelSchedule(schedule.id)} disabled={busy === `cancel-${schedule.id}`} className="btn-secondary py-2 px-3 text-red-300" title="Cancel schedule"><XCircle size={15}/></button>
                  </div>
                </div>
                <div className="mt-2 text-xs">
                  <span className={schedule.invitation_sent_at ? "text-emerald-300" : "text-amber-300"}>
                    {schedule.invitation_sent_at ? "Invitation sent" : "Invitation pending"}
                  </span>
                </div>
                <code className="block mt-2 text-[10px] text-cyan-300 break-all">/join/{schedule.secure_token}</code>
              </div>
            ))}
          </div>
        </div>

        <div className="glass rounded-2xl p-5 mt-5">
          <h2 className="text-white font-semibold">Email Delivery Log</h2>
          <div className="overflow-auto mt-4">
            <table className="w-full min-w-[760px] text-sm">
              <thead className="text-left text-gray-400">
                <tr><th className="p-2">Time</th><th className="p-2">Type</th><th className="p-2">Recipient</th><th className="p-2">Status</th><th className="p-2">Provider</th><th className="p-2">Details</th></tr>
              </thead>
              <tbody>
                {emailLogs.map((row) => (
                  <tr key={row.id} className="border-t border-white/10 text-gray-200">
                    <td className="p-2 text-xs">{new Date(row.created_at).toLocaleString()}</td>
                    <td className="p-2">{row.email_type}</td>
                    <td className="p-2">{row.recipient}</td>
                    <td className={`p-2 ${row.status === "sent" ? "text-emerald-300" : row.status === "failed" ? "text-red-300" : "text-amber-300"}`}>{row.status}</td>
                    <td className="p-2">{row.provider || "—"}</td>
                    <td className="p-2 text-xs text-gray-400">{row.error_message || row.provider_id || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
