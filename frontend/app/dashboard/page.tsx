"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { api, getSessionUser, clearSession, UserOut } from "@/lib/api";
import { Play, LogOut, FileText, TrendingUp, Award, BriefcaseBusiness } from "lucide-react";

interface InterviewSummary {
  id: string;
  role: string;
  status: string;
  overall_score: number | null;
  decision: string | null;
  started_at: string;
  completed_at: string | null;
}

interface Stats {
  total_interviews: number;
  average_score: number;
  best_score: number;
  latest_decision: string | null;
  previous_score: number | null;
  current_score: number | null;
  improvement: number | null;
}

export default function DashboardPage() {
  const router = useRouter();
  const [user, setUser] = useState<UserOut | null>(null);
  const [history, setHistory] = useState<InterviewSummary[]>([]);
  const [stats, setStats] = useState<Stats | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const sessionUser = getSessionUser();
    if (!sessionUser) {
      router.replace("/login");
      return;
    }
    setUser(sessionUser);

    Promise.all([api.get("/api/dashboard/history"), api.get("/api/dashboard/stats")])
      .then(([h, s]) => {
        setHistory(h.data);
        setStats(s.data);
      })
      .finally(() => setLoading(false));
  }, [router]);

  function handleLogout() {
    clearSession();
    router.replace("/login");
  }

  return (
    <div className="min-h-screen px-4 py-8 md:px-10">
      <div className="max-w-5xl mx-auto">
        <div className="flex items-center justify-between mb-8">
          <div>
            <h1 className="text-2xl font-semibold text-white">
              Welcome back, <span className="text-gradient">{user?.full_name?.split(" ")[0]}</span>
            </h1>
            <p className="text-sm text-gray-400 mt-1">Ready for your next ML Engineer mock interview?</p>
          </div>
          <div className="flex gap-2">
            {user?.is_admin && (
              <button onClick={() => router.push("/admin")} className="btn-secondary flex items-center gap-2 text-sm">
                <BriefcaseBusiness size={16}/> HR Console
              </button>
            )}
            <button onClick={handleLogout} className="btn-secondary flex items-center gap-2 text-sm">
            <LogOut size={16} /> Logout
          </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4 mb-8">
          <StatCard icon={<Award size={18} />} label="Interviews Taken" value={stats?.total_interviews ?? 0} />
          <StatCard icon={<TrendingUp size={18} />} label="Average Score" value={`${stats?.average_score ?? 0}/10`} />
          <StatCard icon={<TrendingUp size={18} />} label="Best Score" value={`${stats?.best_score ?? 0}/10`} />
          <StatCard icon={<TrendingUp size={18} />} label="Latest Improvement" value={stats?.improvement == null ? "First attempt" : `${stats.improvement > 0 ? "+" : ""}${stats.improvement}%`} />
        </div>

        <motion.div
          initial={{ opacity: 0, y: 10 }}
          animate={{ opacity: 1, y: 0 }}
          className="glass-strong rounded-2xl p-6 mb-8 flex flex-col md:flex-row items-center justify-between gap-4"
        >
          <div>
            <h2 className="text-lg font-semibold text-white">Start a new mock interview</h2>
            <p className="text-sm text-gray-400 mt-1">
              Professional Profile · Core ML Competency · Algorithmic Reasoning · Real-World Deployment
            </p>
          </div>
          <button onClick={() => router.push("/rules")} className="btn-primary flex items-center gap-2 whitespace-nowrap">
            <Play size={18} /> Start Interview
          </button>
        </motion.div>

        <h2 className="text-lg font-semibold text-white mb-4">Interview History</h2>
        {loading ? (
          <p className="text-gray-500 text-sm">Loading...</p>
        ) : history.length === 0 ? (
          <div className="glass rounded-2xl p-8 text-center text-gray-400">
            No interviews yet. Start your first mock interview above.
          </div>
        ) : (
          <div className="space-y-3">
            {history.map((h) => (
              <div key={h.id} className="glass rounded-2xl p-5 flex items-center justify-between flex-wrap gap-3">
                <div>
                  <p className="text-white font-medium">{h.role}</p>
                  <p className="text-xs text-gray-400 mt-1">
                    {new Date(h.started_at).toLocaleString()} &middot;{" "}
                    <span className="capitalize">{h.status.replace(/_/g, " ")}</span>
                  </p>
                </div>
                <div className="flex items-center gap-4">
                  {h.overall_score !== null && (
                    <span className="text-accent-400 font-semibold">{h.overall_score}/10</span>
                  )}
                  {h.decision && <span className="text-xs text-gray-300 glass px-3 py-1 rounded-full">{h.decision}</span>}
                  {h.status === "completed" && (
                    <button
                      onClick={() => router.push(`/report/${h.id}`)}
                      className="btn-secondary flex items-center gap-2 text-xs py-2"
                    >
                      <FileText size={14} /> View Report
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

function StatCard({ icon, label, value }: { icon: React.ReactNode; label: string; value: string | number }) {
  return (
    <div className="glass rounded-2xl p-5 flex items-center gap-4">
      <div className="w-10 h-10 rounded-xl bg-accent-600/20 text-accent-400 flex items-center justify-center">{icon}</div>
      <div>
        <p className="text-xs text-gray-400">{label}</p>
        <p className="text-lg font-semibold text-white">{value}</p>
      </div>
    </div>
  );
}
