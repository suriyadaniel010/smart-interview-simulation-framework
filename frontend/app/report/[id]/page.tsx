"use client";

import { useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { api } from "@/lib/api";
import {
  Download,
  ArrowLeft,
  CheckCircle2,
  XCircle,
  TrendingUp,
  TrendingDown,
  Minus,
  ShieldCheck,
  BrainCircuit,
  MessageSquareText,
  Sparkles,
  Lightbulb,
  Workflow,
  Waves,
} from "lucide-react";

interface EvaluationDetails {
  scores?: Record<string, number>;
  explanations?: Record<string, string>;
  correct_points?: string[];
  missing_points?: string[];
  incorrect_claims?: string[];
  evaluator_confidence?: number;
  scoring_method?: string;
}

interface RoundInfo {
  round_name: string;
  round_label?: string;
  technical_score: number;
  communication_score: number;
  confidence_score: number;
  advanced_to_next: boolean;
  questions: {
    question: string;
    transcript: string | null;
    score: number | null;
    feedback: string | null;
    is_followup: boolean;
    evaluation_details?: EvaluationDetails;
  }[];
}

interface ProgressData {
  previous_interview_id: string;
  previous_score_percent: number;
  current_score_percent: number;
  improvement_percent: number;
  direction: "improved" | "declined" | "unchanged";
}

interface ConversationalEngagement {
  average_nervousness: number;
  sample_size: number;
  steadiest_moment: { question: string; nervousness: number };
  least_steady_moment: { question: string; nervousness: number };
  summary: string;
  disclaimer: string;
}

interface ReportData {
  id: string;
  status: string;
  technical_score: number;
  communication_score: number;
  confidence_score: number;
  overall_score: number;
  strengths: string[];
  weaknesses: string[];
  recommendations: string[];
  decision: string;
  integrity_score: number | null;
  integrity_risk: number | null;
  detailed_scores: Record<string, number>;
  score_explanations: Record<string, string>;
  progress: ProgressData | null;
  rounds: RoundInfo[];
  conversational_engagement: ConversationalEngagement | null;
}

const scoreMeta = [
  { key: "technical", label: "Technical", icon: BrainCircuit },
  { key: "communication", label: "Communication", icon: MessageSquareText },
  { key: "confidence", label: "Confidence", icon: Sparkles },
  { key: "reasoning", label: "Reasoning", icon: Lightbulb },
  { key: "examples", label: "Examples", icon: CheckCircle2 },
  { key: "problem_solving", label: "Problem Solving", icon: Workflow },
];

export default function ReportPage() {
  const params = useParams();
  const router = useRouter();
  const id = params?.id as string;
  const [report, setReport] = useState<ReportData | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!id) return;
    api.get(`/api/reports/${id}`).then((r) => setReport(r.data)).finally(() => setLoading(false));
  }, [id]);

  async function downloadPdf() {
    const res = await api.get(`/api/reports/${id}/pdf`, { responseType: "blob" });
    const url = window.URL.createObjectURL(new Blob([res.data]));
    const link = document.createElement("a");
    link.href = url;
    link.setAttribute("download", `interview_report_${id}.pdf`);
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  }

  if (loading) return <div className="min-h-screen flex items-center justify-center text-gray-400">Loading professional report...</div>;
  if (!report) return <div className="min-h-screen flex items-center justify-center text-gray-400">Report not found.</div>;

  const recommended = (report.overall_score || 0) >= 6;
  const overallPercent = Math.round((report.overall_score || 0) * 10);

  return (
    <div className="min-h-screen enterprise-grid px-4 py-8 md:px-10">
      <div className="max-w-6xl mx-auto">
        <button onClick={() => router.push("/dashboard")} className="flex items-center gap-2 text-sm text-gray-400 hover:text-white mb-6">
          <ArrowLeft size={16} /> Back to Dashboard
        </button>

        <motion.section initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="glass-strong rounded-3xl p-7 md:p-9 mb-6 overflow-hidden relative">
          <div className="absolute -top-24 -right-24 h-64 w-64 rounded-full bg-blue-500/10 blur-3xl" />
          <div className="relative flex items-center justify-between flex-wrap gap-4">
            <div>
              <p className="text-xs uppercase tracking-[0.3em] text-blue-300">Recruitment Intelligence</p>
              <h1 className="text-3xl font-semibold text-white mt-2">Professional Interview Report</h1>
              <p className="text-sm text-gray-400 mt-2">Machine Learning Engineer · Explainable Evaluation</p>
            </div>
            <button onClick={downloadPdf} className="btn-primary flex items-center gap-2"><Download size={18} /> Download PDF</button>
          </div>

          <div className="relative grid lg:grid-cols-[1fr_210px] gap-6 mt-7">
            <div className={`rounded-2xl p-5 border ${recommended ? "bg-emerald-500/10 border-emerald-400/20" : "bg-amber-500/10 border-amber-400/20"}`}>
              <div className="flex items-center gap-3">
                {recommended ? <CheckCircle2 className="text-emerald-400" /> : <XCircle className="text-amber-400" />}
                <div><p className="text-white font-semibold">{report.decision}</p><p className="text-xs text-gray-400 mt-1">AI assessment recommendation only. Final hiring decisions are made by authorized HR personnel.</p></div>
              </div>
            </div>
            <div className="glass rounded-2xl p-5 text-center">
              <p className="text-4xl font-semibold text-gradient">{overallPercent}%</p>
              <p className="text-xs text-gray-400 mt-2">Overall Readiness</p>
            </div>
          </div>
        </motion.section>

        {report.progress && <ProgressCard progress={report.progress} />}
        {report.conversational_engagement && <ConversationalEngagementCard data={report.conversational_engagement} />}

        <section className="mb-7">
          <div className="flex items-end justify-between mb-4">
            <div><p className="text-xs uppercase tracking-[0.25em] text-blue-300">Score Intelligence</p><h2 className="text-xl font-semibold text-white mt-1">Why the candidate received this score</h2></div>
            <div className="flex items-center gap-2 text-xs text-emerald-300"><ShieldCheck size={15} /> Integrity {Math.round(report.integrity_score ?? 100)}%</div>
          </div>
          <div className="grid md:grid-cols-2 xl:grid-cols-3 gap-4">
            {scoreMeta.map(({ key, label, icon: Icon }) => (
              <ScoreInsight key={key} label={label} value={report.detailed_scores?.[key] ?? 0} explanation={report.score_explanations?.[key] || "No explanation available."} icon={<Icon size={18} />} />
            ))}
          </div>
        </section>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-7">
          <ListCard title="Strengths" items={report.strengths} tone="emerald" />
          <ListCard title="Areas to Improve" items={report.weaknesses} tone="amber" />
          <ListCard title="Action Plan" items={report.recommendations} tone="blue" />
        </div>

        <h2 className="text-xl font-semibold text-white mb-4">Professional Round Analysis</h2>
        <div className="space-y-4">
          {report.rounds.map((round, index) => (
            <div key={round.round_name} className="glass rounded-2xl p-5 md:p-6">
              <div className="flex items-center justify-between flex-wrap gap-3 mb-4">
                <div><p className="text-xs text-blue-300">ROUND {index + 1}</p><h3 className="text-white font-medium mt-1">{round.round_label || round.round_name.replace(/_/g, " ")}</h3></div>
                <span className={`text-xs px-3 py-1 rounded-full ${round.advanced_to_next ? "bg-emerald-500/20 text-emerald-300" : "bg-slate-500/20 text-slate-300"}`}>{round.advanced_to_next ? "Completed" : "Round Ended"}</span>
              </div>
              <div className="grid grid-cols-3 gap-3 mb-5">
                <MiniMetric label="Technical" value={round.technical_score} />
                <MiniMetric label="Communication" value={round.communication_score} />
                <MiniMetric label="Confidence" value={round.confidence_score} />
              </div>
              <div className="space-y-3">
                {round.questions.map((q, qi) => (
                  <details key={qi} className="rounded-xl border border-white/5 bg-slate-950/25 p-4 group">
                    <summary className="cursor-pointer list-none flex items-start justify-between gap-3">
                      <p className="text-sm text-gray-200"><span className="text-blue-300 mr-2">Q{qi + 1}</span>{q.is_followup && <span className="text-xs text-purple-300 mr-2">Follow-up</span>}{q.question}</p>
                      {q.score !== null && <span className="text-sm text-blue-300 whitespace-nowrap">{q.score}/10</span>}
                    </summary>
                    <div className="pt-4 mt-4 border-t border-white/5 space-y-2">
                      {q.transcript && <p className="text-xs text-gray-400"><span className="text-gray-300">Candidate:</span> “{q.transcript}”</p>}
                      {q.feedback && <p className="text-xs text-gray-400"><span className="text-gray-300">Evaluation:</span> {q.feedback}</p>}
                      {!!q.evaluation_details?.correct_points?.length && <p className="text-xs text-emerald-300"><span className="font-semibold">Correct evidence:</span> {q.evaluation_details.correct_points.join(" · ")}</p>}
                      {!!q.evaluation_details?.missing_points?.length && <p className="text-xs text-amber-300"><span className="font-semibold">Expected more:</span> {q.evaluation_details.missing_points.join(" · ")}</p>}
                      {!!q.evaluation_details?.incorrect_claims?.length && <p className="text-xs text-rose-300"><span className="font-semibold">Incorrect / unsupported:</span> {q.evaluation_details.incorrect_claims.join(" · ")}</p>}
                      {q.evaluation_details?.evaluator_confidence != null && <p className="text-[11px] text-gray-500">Evaluator confidence: {Math.round(q.evaluation_details.evaluator_confidence*100)}% · Evidence-anchored rubric scoring</p>}
                    </div>
                  </details>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ProgressCard({ progress }: { progress: ProgressData }) {
  const Icon = progress.direction === "improved" ? TrendingUp : progress.direction === "declined" ? TrendingDown : Minus;
  const tone = progress.direction === "improved" ? "text-emerald-300" : progress.direction === "declined" ? "text-rose-300" : "text-gray-300";
  return (
    <section className="glass-strong rounded-2xl p-6 mb-7">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div><p className="text-xs uppercase tracking-[0.25em] text-blue-300">Candidate Progress</p><h2 className="text-lg font-semibold text-white mt-1">Performance compared with the previous attempt</h2></div>
        <div className={`flex items-center gap-2 font-semibold ${tone}`}><Icon size={20} /> {progress.improvement_percent > 0 ? "+" : ""}{progress.improvement_percent}%</div>
      </div>
      <div className="grid grid-cols-3 gap-3 mt-5">
        <MiniMetric label="Previous" value={progress.previous_score_percent} suffix="%" />
        <MiniMetric label="Current" value={progress.current_score_percent} suffix="%" />
        <MiniMetric label="Improvement" value={progress.improvement_percent} suffix="%" signed />
      </div>
    </section>
  );
}

function ConversationalEngagementCard({ data }: { data: ConversationalEngagement }) {
  const steadyPercent = Math.round((1 - data.average_nervousness) * 100);
  return (
    <section className="glass-strong rounded-2xl p-6 mb-7">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <p className="text-xs uppercase tracking-[0.25em] text-blue-300">Live Delivery Signal</p>
          <h2 className="text-lg font-semibold text-white mt-1 flex items-center gap-2"><Waves size={18} className="text-cyan-300" /> Conversational Engagement</h2>
        </div>
        <div className="flex items-center gap-2 font-semibold text-cyan-300"><Sparkles size={18} /> {steadyPercent}% steady</div>
      </div>
      <p className="text-sm text-gray-300 mt-4">{data.summary}</p>
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 mt-5">
        <div className="rounded-xl bg-white/[0.035] border border-white/5 p-3">
          <p className="text-[11px] text-gray-500 mb-1">Steadiest moment</p>
          <p className="text-xs text-gray-300 truncate" title={data.steadiest_moment.question}>{data.steadiest_moment.question}</p>
        </div>
        <div className="rounded-xl bg-white/[0.035] border border-white/5 p-3">
          <p className="text-[11px] text-gray-500 mb-1">Least steady moment</p>
          <p className="text-xs text-gray-300 truncate" title={data.least_steady_moment.question}>{data.least_steady_moment.question}</p>
        </div>
      </div>
      <p className="text-[11px] text-gray-500 mt-4">{data.disclaimer} Based on {data.sample_size} answer{data.sample_size === 1 ? "" : "s"} with a usable voice signal.</p>
    </section>
  );
}

function ScoreInsight({ label, value, explanation, icon }: { label: string; value: number; explanation: string; icon: React.ReactNode }) {
  const width = `${Math.max(0, Math.min(100, value * 10))}%`;
  return (
    <div className="glass rounded-2xl p-5">
      <div className="flex items-center justify-between"><div className="flex items-center gap-2 text-gray-200">{icon}<span className="text-sm font-medium">{label}</span></div><span className="text-xl font-semibold text-blue-300">{value.toFixed(1)}</span></div>
      <div className="h-1.5 bg-slate-800 rounded-full mt-4 overflow-hidden"><div className="h-full bg-gradient-to-r from-blue-500 to-cyan-300 rounded-full" style={{ width }} /></div>
      <p className="text-xs text-gray-400 leading-5 mt-4">{explanation}</p>
    </div>
  );
}

function MiniMetric({ label, value, suffix = "/10", signed = false }: { label: string; value: number; suffix?: string; signed?: boolean }) {
  const rendered = signed && value > 0 ? `+${value}` : value;
  return <div className="rounded-xl bg-white/[0.035] border border-white/5 p-3 text-center"><p className="text-lg font-semibold text-white">{rendered}{suffix}</p><p className="text-[11px] text-gray-500 mt-1">{label}</p></div>;
}

function ListCard({ title, items, tone }: { title: string; items: string[]; tone: "emerald" | "amber" | "blue" }) {
  const colors = { emerald: "text-emerald-400", amber: "text-amber-400", blue: "text-blue-400" };
  return <div className="glass rounded-2xl p-5"><h3 className={`text-sm font-semibold mb-3 ${colors[tone]}`}>{title}</h3><ul className="space-y-2">{(items || []).map((item, i) => <li key={i} className="text-xs text-gray-300 flex items-start gap-2"><span className={`mt-1.5 w-1.5 h-1.5 rounded-full flex-shrink-0 ${colors[tone]} bg-current`} />{item}</li>)}</ul></div>;
}
