"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { motion } from "framer-motion";
import { api } from "@/lib/api";
import { ShieldCheck, ArrowRight } from "lucide-react";

export default function RulesPage() {
  const router = useRouter();
  const [rules, setRules] = useState<string[]>([]);
  const [agreed, setAgreed] = useState(false);

  useEffect(() => {
    api.get("/api/meta/rules").then((r) => setRules(r.data.rules));
  }, []);

  return (
    <div className="min-h-screen flex items-center justify-center px-4 py-10">
      <motion.div
        initial={{ opacity: 0, y: 16 }}
        animate={{ opacity: 1, y: 0 }}
        className="w-full max-w-2xl glass-strong rounded-3xl p-8"
      >
        <div className="flex items-center gap-3 mb-6">
          <div className="w-11 h-11 rounded-2xl bg-accent-600/20 flex items-center justify-center">
            <ShieldCheck className="text-accent-400" size={22} />
          </div>
          <h1 className="text-xl font-semibold text-white">Interview Rules & Guidelines</h1>
        </div>

        <ul className="space-y-3 mb-8">
          {rules.map((rule, i) => (
            <li key={i} className="flex items-start gap-3 text-gray-300 text-sm">
              <span className="mt-1 w-1.5 h-1.5 rounded-full bg-accent-400 flex-shrink-0" />
              {rule}
            </li>
          ))}
        </ul>

        <label className="flex items-center gap-3 mb-6 cursor-pointer">
          <input
            type="checkbox"
            checked={agreed}
            onChange={(e) => setAgreed(e.target.checked)}
            className="w-4 h-4 accent-accent-500"
          />
          <span className="text-sm text-gray-300">I have read and agree to follow these interview rules.</span>
        </label>

        <button
          disabled={!agreed}
          onClick={() => router.push("/mic-check")}
          className="btn-primary w-full flex items-center justify-center gap-2"
        >
          Continue to Voice Verification <ArrowRight size={18} />
        </button>
      </motion.div>
    </div>
  );
}
