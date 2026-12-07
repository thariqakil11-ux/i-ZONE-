import { useEffect, useMemo, useState } from "react";
import Markdown from "react-markdown";
import OperationsView from "./OperationsView";
import {
  Activity,
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Clock,
  Copy,
  Download,
  FileCheck2,
  FileSearch,
  Files,
  FileText,
  FolderClock,
  GitCompare,
  Layers,
  LayoutDashboard,
  Loader2,
  Menu,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";

const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

type ViewId = "overview" | "batch" | "qa" | "operations" | "compare" | "history";

type DocumentItem = {
  document_id: string;
  filename: string;
  created_at: string;
  total_chunks: number;
  total_batches: number;
  embedding_dim: number;
  has_report: boolean;
};

type BatchResponse = {
  document_id?: string;
  filename: string;
  total_chunks: number;
  total_batches: number;
  batch_summaries: string[];
  final_report: string;
};

type CompareResponse = {
  doc_a?: string;
  doc_b?: string;
  common_sections?: string[];
  anomalies?: { doc_index: number; unique_sections: string[] }[];
  added_clauses?: string[];
  removed_clauses?: string[];
  modified_clauses?: {
    before: string;
    after: string;
    similarity: number;
    semantic_similarity?: number;
    meaning_change?: string;
    impact?: string;
  }[];
  paraphrased_equivalents?: { doc_a: string; doc_b: string; semantic_similarity: number }[];
  missing_template_clauses?: string[];
  metric_changes?: {
    dates: { removed: string[]; added: string[] };
    amounts: { removed: string[]; added: string[] };
    obligations: { removed: string[]; added: string[] };
  };
  contradictions?: { topic?: string; doc_a?: string; doc_b?: string; severity?: string }[];
  comparison_summary?: string;
};

type HistoryItem = {
  id: number;
  filename: string;
  timestamp: string;
  total_batches: number;
  total_chunks: number;
};

type HistoryDetail = HistoryItem & {
  batch_summaries: string[];
  final_report: string;
};

type Toast = {
  id: number;
  kind: "ok" | "error";
  message: string;
};

const formatBytes = (value: number) => {
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(2)} MB`;
};

function useToasts() {
  const [toasts, setToasts] = useState<Toast[]>([]);

  const push = (message: string, kind: Toast["kind"] = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((current) => [...current, { id, kind, message }]);
    window.setTimeout(() => {
      setToasts((current) => current.filter((toast) => toast.id !== id));
    }, 3500);
  };

  return { toasts, push };
}

function ToastStack({ toasts }: { toasts: Toast[] }) {
  if (toasts.length === 0) return null;

  return (
    <div className="fixed bottom-5 right-5 z-50 flex flex-col gap-2.5 max-w-sm w-full pointer-events-none">
      {toasts.map((toast) => (
        <div
          key={toast.id}
          className={`animate-toast-enter pointer-events-auto flex items-center gap-3 px-4 py-3 rounded-lg border shadow-xl backdrop-blur-md text-sm font-medium transition-all duration-200 ${
            toast.kind === "ok"
              ? "bg-[#0B1B36]/95 border-[#14B8A6]/45 text-slate-100"
              : "bg-[#1A0D12]/95 border-red-500/40 text-red-200"
          }`}
        >
          {toast.kind === "ok" ? (
            <CheckCircle2 className="w-4 h-4 text-[#2DD4BF] shrink-0" />
          ) : (
            <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
          )}
          <span className="leading-snug">{toast.message}</span>
        </div>
      ))}
    </div>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // ignore clipboard errors
    }
  };

  return (
    <button
      type="button"
      onClick={() => void handleCopy()}
      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium bg-[#0E2244] hover:bg-[#15315E] text-slate-200 border border-[#1A365D] hover:border-[#14B8A6]/50 transition-colors cursor-pointer"
    >
      {copied ? <Check className="w-3.5 h-3.5 text-[#2DD4BF]" /> : <Copy className="w-3.5 h-3.5 text-[#F5D061]" />}
      {copied ? "Copied" : "Copy"}
    </button>
  );
}

function escapeHtml(value: string) {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function markdownToReadableHtml(title: string, md: string) {
  const lines = md.split(/\r?\n/);
  const htmlLines: string[] = [];
  let inList = false;

  const formatInline = (line: string) =>
    escapeHtml(line)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");

  for (const raw of lines) {
    const line = raw.trim();
    if (!line) {
      if (inList) {
        htmlLines.push("</ul>");
        inList = false;
      }
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      if (!inList) {
        htmlLines.push("<ul>");
        inList = true;
      }
      htmlLines.push(`<li>${formatInline(line.replace(/^[-*]\s+/, ""))}</li>`);
      continue;
    }
    if (inList) {
      htmlLines.push("</ul>");
      inList = false;
    }
    if (line.startsWith("### ")) {
      htmlLines.push(`<h3>${formatInline(line.slice(4))}</h3>`);
    } else if (line.startsWith("## ")) {
      htmlLines.push(`<h2>${formatInline(line.slice(3))}</h2>`);
    } else if (line.startsWith("# ")) {
      htmlLines.push(`<h1>${formatInline(line.slice(2))}</h1>`);
    } else {
      htmlLines.push(`<p>${formatInline(line)}</p>`);
    }
  }
  if (inList) htmlLines.push("</ul>");

  return `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>${escapeHtml(title)} — iZone Report</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; color: #0f172a; background: #f8fafc; margin: 0; padding: 36px 20px; line-height: 1.6; }
    .sheet { max-width: 820px; margin: 0 auto; background: #ffffff; border: 1px solid #e2e8f0; border-radius: 12px; padding: 40px 44px; box-shadow: 0 4px 20px rgba(15, 23, 42, 0.06); }
    .header { border-bottom: 2px solid #0b1b36; padding-bottom: 16px; margin-bottom: 24px; display: flex; justify-content: space-between; align-items: baseline; }
    .brand { font-size: 13px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #1d4ed8; }
    .meta { font-size: 12px; color: #64748b; }
    h1 { font-size: 22px; color: #0b1b36; margin: 0 0 16px; }
    h2 { font-size: 17px; color: #0b1b36; border-bottom: 1px solid #e2e8f0; padding-bottom: 6px; margin-top: 24px; }
    h3 { font-size: 15px; color: #0f766e; margin-top: 18px; }
    p { margin: 0 0 12px; color: #334155; }
    ul { margin: 0 0 14px; padding-left: 22px; color: #334155; }
    li { margin-bottom: 6px; }
    code { background: #f1f5f9; padding: 2px 6px; border-radius: 4px; font-size: 0.9em; color: #0f172a; }
    @media print { body { background: #fff; padding: 0; } .sheet { border: none; box-shadow: none; padding: 0; } }
  </style>
</head>
<body>
  <div class="sheet">
    <div class="header">
      <div class="brand">iZone · Document Analysis Report</div>
      <div class="meta">${escapeHtml(title)}</div>
    </div>
    ${htmlLines.join("\n    ")}
  </div>
</body>
</html>`;
}

function DownloadButton({ filename, text }: { filename: string; text: string }) {
  const handleDownload = () => {
    const base = filename.replace(/\.pdf$/i, "");
    const html = markdownToReadableHtml(filename, text);
    const blob = new Blob([html], { type: "text/html;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${base}-report.html`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <button
      type="button"
      onClick={handleDownload}
      title="Download formatted readable report"
      className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs font-medium bg-[#0E2244] hover:bg-[#15315E] text-slate-200 border border-[#1A365D] hover:border-[#14B8A6]/50 transition-colors cursor-pointer"
    >
      <Download className="w-3.5 h-3.5 text-[#2DD4BF]" />
      Export Report
    </button>
  );
}

function FileDrop({
  label,
  hint,
  file,
  onPick,
}: {
  label: string;
  hint: string;
  file: File | null;
  onPick: (file: File | null) => void;
}) {
  const [dragging, setDragging] = useState(false);

  return (
    <label
      className={`group relative flex flex-col items-center justify-center w-full rounded-xl border-2 border-dashed p-7 text-center cursor-pointer transition-all ${
        dragging
          ? "border-[#14B8A6] bg-[#14B8A6]/10"
          : file
          ? "border-[#14B8A6]/60 bg-[#0E2244]/80"
          : "border-[#1A365D] bg-[#08162C] hover:border-[#14B8A6]/50 hover:bg-[#0B1B36]"
      }`}
      onDragOver={(event) => {
        event.preventDefault();
        setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        onPick(event.dataTransfer.files[0] ?? null);
      }}
    >
      <input
        className="sr-only"
        type="file"
        accept=".pdf"
        onChange={(event) => onPick(event.target.files?.[0] ?? null)}
      />
      <div
        className={`w-11 h-11 rounded-lg flex items-center justify-center mb-3 transition-colors ${
          file
            ? "bg-[#14B8A6]/20 text-[#2DD4BF] border border-[#14B8A6]/40"
            : "bg-[#0E2244] text-slate-300 border border-[#1A365D] group-hover:text-[#2DD4BF] group-hover:border-[#14B8A6]/40"
        }`}
      >
        {file ? <FileCheck2 className="w-5 h-5" /> : <UploadCloud className="w-5 h-5" />}
      </div>
      <div className="text-sm font-semibold text-slate-100 truncate max-w-full px-2">
        {file ? file.name : label}
      </div>
      <div className="text-xs text-slate-400 mt-1">
        {file ? `${formatBytes(file.size)} · Ready for processing` : hint}
      </div>
    </label>
  );
}

function OverviewView({
  onNavigate,
  notify,
}: {
  onNavigate: (view: ViewId) => void;
  notify: (message: string, kind?: Toast["kind"]) => void;
}) {
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const load = async () => {
      try {
        const response = await fetch(`${API}/history`);
        const data = (await response.json()) as { history?: HistoryItem[] };
        setHistory(data.history || []);
      } catch {
        notify("Backend unreachable at localhost:8000", "error");
      } finally {
        setLoading(false);
      }
    };
    void load();
  }, []);

  const totalBatches = useMemo(
    () => history.reduce((acc, item) => acc + item.total_batches, 0),
    [history]
  );
  const totalChunks = useMemo(
    () => history.reduce((acc, item) => acc + item.total_chunks, 0),
    [history]
  );

  return (
    <div className="space-y-6">
      {/* Executive Welcome Banner */}
      <div className="rounded-xl border border-[#1A365D] bg-gradient-to-br from-[#0F274D] via-[#0B1B36] to-[#071326] p-6 sm:p-7 shadow-lg shadow-[#040B17]/60">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-5">
          <div className="space-y-2 max-w-2xl">
            <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-md bg-[#D4AF37]/15 border border-[#D4AF37]/40 text-[#F5D061] text-xs font-semibold uppercase tracking-wider">
              <ShieldCheck className="w-3.5 h-3.5 text-[#F5D061]" />
              Document Analysis Workspace
            </div>
            <h2 className="text-2xl sm:text-3xl font-semibold tracking-tight text-white">
              Workspace Overview
            </h2>
            <p className="text-sm sm:text-base text-slate-300 leading-relaxed">
              Analyze complex PDFs with automated batch summarization, compare structural differences across
              documents, and audit your historical analysis records from a single unified console.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3 shrink-0">
            <button
              type="button"
              onClick={() => onNavigate("batch")}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] text-white text-sm font-semibold border border-[#D4AF37]/30 shadow-lg shadow-[#1D4ED8]/25 transition-colors cursor-pointer"
            >
              <Plus className="w-4 h-4 text-[#F5D061]" />
              New Batch Analysis
            </button>
            <button
              type="button"
              onClick={() => onNavigate("compare")}
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] text-slate-100 border border-[#14B8A6]/40 text-sm font-medium transition-colors cursor-pointer"
            >
              <GitCompare className="w-4 h-4 text-[#2DD4BF]" />
              Compare PDFs
            </button>
          </div>
        </div>
      </div>

      {/* KPI Metrics */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Documents Analyzed
            </span>
            <FileText className="w-5 h-5 text-[#2DD4BF]" />
          </div>
          <div className="mt-3 text-3xl font-semibold text-white">
            {loading ? "—" : history.length}
          </div>
          <div className="mt-1.5 text-xs text-slate-400">Stored in local database</div>
        </div>

        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Total Batches Processed
            </span>
            <Layers className="w-5 h-5 text-[#F5D061]" />
          </div>
          <div className="mt-3 text-3xl font-semibold text-white">
            {loading ? "—" : totalBatches}
          </div>
          <div className="mt-1.5 text-xs text-slate-400">Automated section passes</div>
        </div>

        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Total Chunks Indexed
            </span>
            <Activity className="w-5 h-5 text-[#2DD4BF]" />
          </div>
          <div className="mt-3 text-3xl font-semibold text-white">
            {loading ? "—" : totalChunks}
          </div>
          <div className="mt-1.5 text-xs text-slate-400">Granular text segments</div>
        </div>
      </div>

      {/* Quick Actions & Recent Activity */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden">
          <div className="flex items-center justify-between px-5 py-4 border-b border-[#1A365D]/80">
            <div>
              <h3 className="text-sm font-semibold text-white">Recent Analyses</h3>
              <p className="text-xs text-slate-400">Latest documents processed by the pipeline</p>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("history")}
              className="inline-flex items-center gap-1 text-xs font-medium text-[#2DD4BF] hover:text-[#5EEAD4] cursor-pointer"
            >
              View all <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="divide-y divide-[#1A365D]/60">
            {loading ? (
              <div className="p-8 flex items-center justify-center text-slate-400 text-sm gap-2">
                <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                Loading recent activity...
              </div>
            ) : history.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400">
                No analyses recorded yet. Start by running a batch analysis.
              </div>
            ) : (
              history.slice(0, 5).map((item) => (
                <div
                  key={item.id}
                  className="flex items-center justify-between px-5 py-3.5 hover:bg-[#0E2244]/70 transition-colors"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <div className="w-8 h-8 rounded-lg bg-[#14B8A6]/15 border border-[#14B8A6]/30 flex items-center justify-center shrink-0">
                      <FileText className="w-4 h-4 text-[#2DD4BF]" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-slate-100 truncate">
                        {item.filename}
                      </div>
                      <div className="text-xs text-slate-400 flex items-center gap-2">
                        <span>{new Date(item.timestamp).toLocaleDateString()}</span>
                        <span>•</span>
                        <span>{item.total_batches} batches</span>
                      </div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => onNavigate("history")}
                    className="text-xs font-medium text-[#F5D061] hover:text-white px-2.5 py-1 rounded border border-[#D4AF37]/35 hover:border-[#D4AF37]/70 transition-colors cursor-pointer"
                  >
                    Inspect
                  </button>
                </div>
              ))
            )}
          </div>
        </div>

        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 space-y-4">
          <div>
            <h3 className="text-sm font-semibold text-white">Core Workflows</h3>
            <p className="text-xs text-slate-400 mt-0.5">Select a specialized tool</p>
          </div>
          <div className="space-y-3">
            <button
              type="button"
              onClick={() => onNavigate("batch")}
              className="w-full text-left p-3.5 rounded-lg border border-[#1A365D] bg-[#08162C] hover:border-[#14B8A6]/60 hover:bg-[#0E2244] transition-all group cursor-pointer"
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-100 group-hover:text-[#2DD4BF] transition-colors">
                  Batch Summarization
                </span>
                <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-[#F5D061]" />
              </div>
              <p className="text-xs text-slate-400 mt-1">
                Split large PDFs into chunks and generate a validated executive report.
              </p>
            </button>

            <button
              type="button"
              onClick={() => onNavigate("compare")}
              className="w-full text-left p-3.5 rounded-lg border border-[#1A365D] bg-[#08162C] hover:border-[#14B8A6]/60 hover:bg-[#0E2244] transition-all group cursor-pointer"
            >
              <div className="flex items-center justify-between">
                <span className="text-sm font-semibold text-slate-100 group-hover:text-[#2DD4BF] transition-colors">
                  Document Comparison
                </span>
                <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-[#F5D061]" />
              </div>
              <p className="text-xs text-slate-400 mt-1">
                Detect shared sections and structural anomalies between two PDFs.
              </p>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

type JobStatus = {
  job_id: string;
  status: "processing" | "done" | "error" | "cancelled";
  step: string;
  current: number;
  total: number;
  message: string;
  logs?: string[];
  result?: BatchResponse | null;
  error?: string | null;
};

function BatchView({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [result, setResult] = useState<BatchResponse | null>(null);

  useEffect(() => {
    if (!job || job.status !== "processing") return;

    const timer = window.setInterval(async () => {
      try {
        const res = await fetch(`${API}/jobs/${job.job_id}`);
        if (!res.ok) return;
        const next = (await res.json()) as JobStatus;
        setJob(next);

        if (next.status === "done" && next.result) {
          setResult(next.result);
          setLoading(false);
          notify(`Processed ${next.result.total_batches} batches successfully.`);
        } else if (next.status === "cancelled") {
          setLoading(false);
          notify("Batch analysis cancelled.", "error");
        } else if (next.status === "error") {
          setLoading(false);
          notify(next.error || "Batch analysis failed.", "error");
        }
      } catch {
        // transient poll error; keep polling
      }
    }, 2000);

    return () => window.clearInterval(timer);
  }, [job?.job_id, job?.status]);

  const runBatch = async () => {
    if (!file) return;

    setLoading(true);
    setResult(null);
    setJob(null);

    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("mode", "full");

      const response = await fetch(`${API}/batch-summarize`, {
        method: "POST",
        body: formData,
      });
      const data = (await response.json()) as Partial<JobStatus & BatchResponse> & { error?: string };

      if (!response.ok || data.error) {
        throw new Error(data.error || `Batch request failed with ${response.status}`);
      }

      if (data.job_id) {
        setJob({
          job_id: data.job_id,
          status: "processing",
          step: "Queued",
          current: 0,
          total: data.total_batches || 1,
          message: "Starting background analysis...",
        });
      } else if (data.final_report) {
        setResult(data as BatchResponse);
        setLoading(false);
        notify(`Processed ${data.total_batches} batches successfully.`);
      }
    } catch (error) {
      setLoading(false);
      notify(error instanceof Error ? error.message : "Batch analysis failed.", "error");
    }
  };

  const cancelBatch = async () => {
    if (!job?.job_id) return;
    try {
      await fetch(`${API}/jobs/${job.job_id}/cancel`, { method: "POST" });
      notify("Cancelling job after current batch...");
    } catch {
      notify("Failed to send cancel request.", "error");
    }
  };

  const progressPct = job && job.total > 0 ? Math.min(100, Math.round((job.current / job.total) * 100)) : 0;

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-5">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
            Batch Pipeline
          </div>
          <h2 className="text-lg font-semibold text-white mt-1">
            Automated PDF Review & Summarization
          </h2>
          <p className="text-sm text-slate-300 mt-1">
            Upload a PDF document. Long documents run asynchronously in the background with live progress
            to prevent HTTP timeouts.
          </p>
        </div>

        <FileDrop
          label="Drop a PDF for batch analysis"
          hint="Click to browse or drag and drop a .pdf file"
          file={file}
          onPick={setFile}
        />

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-semibold border border-[#D4AF37]/30 shadow-lg shadow-[#1D4ED8]/25 transition-colors cursor-pointer"
            onClick={() => void runBatch()}
            disabled={!file || loading}
          >
            {loading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                Analyzing Document...
              </>
            ) : (
              <>
                <FileSearch className="w-4 h-4 text-[#F5D061]" />
                Run Full Batch Analysis
              </>
            )}
          </button>
          {loading && job?.status === "processing" && (
            <button
              type="button"
              className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-lg bg-red-950/50 hover:bg-red-900/60 text-red-300 border border-red-900/50 text-sm font-medium transition-colors cursor-pointer"
              onClick={() => void cancelBatch()}
            >
              <X className="w-4 h-4" />
              Cancel
            </button>
          )}
          <button
            type="button"
            className="px-4 py-2.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] disabled:opacity-50 text-slate-200 border border-[#1A365D] text-sm font-medium transition-colors cursor-pointer"
            onClick={() => {
              setFile(null);
              setResult(null);
              setJob(null);
            }}
            disabled={loading}
          >
            Clear
          </button>
        </div>

        {/* Live Background Job Progress Bar */}
        {loading && job && (
          <div className="rounded-lg border border-[#14B8A6]/40 bg-[#08162C] p-4 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-[#2DD4BF]">
                {job.step} · {job.message}
              </span>
              <span className="text-[#F5D061] font-mono">
                Batch {job.current}/{job.total} ({progressPct}%)
              </span>
            </div>
            <div className="w-full h-2 rounded-full bg-[#0E2244] overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-[#1D4ED8] via-[#14B8A6] to-[#D4AF37] transition-all duration-500"
                style={{ width: `${Math.max(4, progressPct)}%` }}
              />
            </div>
          </div>
        )}
      </div>

      {result && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-4">
              <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                Document
              </div>
              <div className="mt-1.5 text-sm font-semibold text-white truncate" title={result.filename}>
                {result.filename}
              </div>
            </div>
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-4">
              <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                Total Chunks
              </div>
              <div className="mt-1.5 text-xl font-semibold text-[#2DD4BF]">{result.total_chunks}</div>
            </div>
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-4">
              <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
                Total Batches
              </div>
              <div className="mt-1.5 text-xl font-semibold text-[#F5D061]">{result.total_batches}</div>
            </div>
          </div>

          <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden">
            <div className="flex items-center justify-between px-6 py-4 border-b border-[#1A365D]/80">
              <div>
                <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                  Validated Output
                </div>
                <h3 className="text-base font-semibold text-white">Executive Summary Report</h3>
              </div>
              <div className="flex items-center gap-2">
                <DownloadButton filename={result.filename} text={result.final_report} />
                <CopyButton text={result.final_report} />
              </div>
            </div>
            <div className="p-6 dl-markdown">
              <Markdown>{result.final_report}</Markdown>
            </div>
          </div>

          <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden">
            <div className="px-6 py-4 border-b border-[#1A365D]/80">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                Detailed Passes
              </div>
              <h3 className="text-base font-semibold text-white">
                Batch Summaries ({result.batch_summaries.length})
              </h3>
            </div>
            <div className="divide-y divide-slate-800/70">
              {result.batch_summaries.map((summary, index) => (
                <details key={index} className="group">
                  <summary className="flex items-center justify-between px-6 py-3.5 cursor-pointer hover:bg-slate-900/40 text-sm font-medium text-slate-200 list-none">
                    <span>Batch {index + 1}</span>
                    <ChevronDown className="w-4 h-4 text-slate-400 group-open:rotate-180 transition-transform" />
                  </summary>
                  <div className="px-6 pb-5 pt-2 bg-[#070B14] dl-markdown border-t border-slate-800/50">
                    <Markdown>{summary}</Markdown>
                  </div>
                </details>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function CompareView({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
  const [files, setFiles] = useState<[File | null, File | null]>([null, null]);
  const [template, setTemplate] = useState<"none" | "msa" | "nda" | "sla">("none");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<CompareResponse | null>(null);

  const setFileAt = (index: 0 | 1, next: File | null) => {
    setFiles((current) => {
      const updated: [File | null, File | null] = [...current] as [File | null, File | null];
      updated[index] = next;
      return updated;
    });
  };

  const compare = async () => {
    if (!files[0] || !files[1]) return;

    setLoading(true);
    setResult(null);

    try {
      const formData = new FormData();
      formData.append("files", files[0]);
      formData.append("files", files[1]);
      formData.append("template", template);

      const response = await fetch(`${API}/compare`, {
        method: "POST",
        body: formData,
      });
      const data = (await response.json()) as CompareResponse & { error?: string };

      if (!response.ok || data.error) {
        throw new Error(data.error || `Compare request failed with ${response.status}`);
      }

      setResult(data);
      notify("Document comparison completed.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Compare failed.", "error");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-5">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
            Intelligent Comparison
          </div>
          <h2 className="text-lg font-semibold text-white mt-1">
            Compare Versions, Clauses & Contradictions
          </h2>
          <p className="text-sm text-slate-300 mt-1">
            Upload two PDFs to detect added, removed, and modified clauses, changes in dates/amounts/obligations,
            and contradictory statements.
          </p>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <FileDrop
            label="Select Document A"
            hint="Upload first PDF"
            file={files[0]}
            onPick={(file) => setFileAt(0, file)}
          />
          <FileDrop
            label="Select Document B"
            hint="Upload second PDF"
            file={files[1]}
            onPick={(file) => setFileAt(1, file)}
          />
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] disabled:opacity-50 disabled:cursor-not-allowed text-white text-sm font-semibold border border-[#D4AF37]/30 shadow-lg shadow-[#1D4ED8]/25 transition-colors cursor-pointer"
            onClick={() => void compare()}
            disabled={!files[0] || !files[1] || loading}
          >
            {loading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                Comparing Documents...
              </>
            ) : (
              <>
                <GitCompare className="w-4 h-4 text-[#2DD4BF]" />
                Compare PDFs
              </>
            )}
          </button>
          <button
            type="button"
            className="px-4 py-2.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] disabled:opacity-50 text-slate-200 border border-[#1A365D] text-sm font-medium transition-colors cursor-pointer"
            onClick={() => {
              setFiles([null, null]);
              setResult(null);
            }}
            disabled={loading}
          >
            Reset
          </button>
          <div className="flex items-center gap-2 ml-auto">
            <span className="text-xs text-slate-400">Template Check:</span>
            <select
              value={template}
              onChange={(e) => setTemplate(e.target.value as "none" | "msa" | "nda" | "sla")}
              disabled={loading}
              className="px-3 py-2 rounded-lg bg-[#071326] border border-[#1A365D] text-xs text-slate-200 focus:outline-none focus:border-[#14B8A6]"
            >
              <option value="none">None</option>
              <option value="msa">Master Services Agreement (MSA)</option>
              <option value="nda">Non-Disclosure Agreement (NDA)</option>
              <option value="sla">Service Level Agreement (SLA)</option>
            </select>
          </div>
        </div>
      </div>

      {result && (
        <div className="space-y-6">
          {/* Comparison Summary */}
          {result.comparison_summary && (
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                    Structured Comparison Report
                  </div>
                  <h3 className="text-base font-semibold text-white mt-0.5">
                    {result.doc_a || "Document A"} vs. {result.doc_b || "Document B"}
                  </h3>
                </div>
                <CopyButton text={JSON.stringify(result, null, 2)} />
              </div>
              <p className="text-sm text-slate-200 leading-relaxed">{result.comparison_summary}</p>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 pt-2">
                <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-3">
                  <div className="text-[11px] uppercase text-slate-400">Added Clauses</div>
                  <div className="text-xl font-semibold text-[#2DD4BF] mt-0.5">
                    {result.added_clauses?.length ?? 0}
                  </div>
                </div>
                <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-3">
                  <div className="text-[11px] uppercase text-slate-400">Removed Clauses</div>
                  <div className="text-xl font-semibold text-amber-300 mt-0.5">
                    {result.removed_clauses?.length ?? 0}
                  </div>
                </div>
                <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-3">
                  <div className="text-[11px] uppercase text-slate-400">Modified Clauses</div>
                  <div className="text-xl font-semibold text-[#F5D061] mt-0.5">
                    {result.modified_clauses?.length ?? 0}
                  </div>
                </div>
                <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-3">
                  <div className="text-[11px] uppercase text-slate-400">Contradictions</div>
                  <div className="text-xl font-semibold text-red-300 mt-0.5">
                    {result.contradictions?.length ?? 0}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Metric Changes (Dates, Amounts, Obligations) */}
          {result.metric_changes && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
              {(["dates", "amounts", "obligations"] as const).map((key) => {
                const diff = result.metric_changes![key];
                return (
                  <div key={key} className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 space-y-3">
                    <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                      {key} Changes
                    </div>
                    {diff.removed.length === 0 && diff.added.length === 0 ? (
                      <p className="text-xs text-slate-400">No changes detected.</p>
                    ) : (
                      <div className="space-y-2 text-xs">
                        {diff.removed.map((v, i) => (
                          <div key={`r-${i}`} className="px-2.5 py-1.5 rounded bg-red-950/35 border border-red-900/40 text-red-200">
                            − {v}
                          </div>
                        ))}
                        {diff.added.map((v, i) => (
                          <div key={`a-${i}`} className="px-2.5 py-1.5 rounded bg-[#14B8A6]/15 border border-[#14B8A6]/35 text-[#2DD4BF]">
                            + {v}
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}

          {/* Contradictions */}
          {result.contradictions && result.contradictions.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-[#0B1B36] p-6 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                Contradictory Statements ({result.contradictions.length})
              </div>
              <div className="space-y-3">
                {result.contradictions.map((c, idx) => (
                  <div key={idx} className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-2 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-white">{c.topic || `Conflict ${idx + 1}`}</span>
                      <span className="px-2 py-0.5 rounded bg-amber-950/50 text-amber-300 border border-amber-500/30">
                        {c.severity || "Conflict"}
                      </span>
                    </div>
                    <div className="text-slate-300"><strong className="text-[#F5D061]">Doc A:</strong> {c.doc_a}</div>
                    <div className="text-slate-300"><strong className="text-[#2DD4BF]">Doc B:</strong> {c.doc_b}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Missing Template Clauses */}
          {result.missing_template_clauses && result.missing_template_clauses.length > 0 && (
            <div className="rounded-xl border border-amber-500/40 bg-[#0B1B36] p-5 space-y-2.5">
              <div className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                Missing Standard Template Clauses ({result.missing_template_clauses.length})
              </div>
              <div className="flex flex-wrap gap-2">
                {result.missing_template_clauses.map((cl) => (
                  <span key={cl} className="text-xs px-2.5 py-1 rounded bg-amber-950/50 border border-amber-500/30 text-amber-200">
                    Missing: {cl}
                  </span>
                ))}
              </div>
            </div>
          )}

          {/* Paraphrased / Semantically Equivalent Clauses */}
          {result.paraphrased_equivalents && result.paraphrased_equivalents.length > 0 && (
            <div className="rounded-xl border border-[#14B8A6]/40 bg-[#0B1B36] p-6 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                Semantically Equivalent / Paraphrased Clauses ({result.paraphrased_equivalents.length})
              </div>
              <div className="space-y-3">
                {result.paraphrased_equivalents.map((p, idx) => (
                  <div key={idx} className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-2 text-xs">
                    <div className="flex justify-between text-[11px] text-[#2DD4BF] font-semibold">
                      <span>Same Obligation Detected</span>
                      <span>Semantic Match: {Math.round(p.semantic_similarity * 100)}%</span>
                    </div>
                    <div className="text-slate-200"><strong className="text-[#F5D061]">Doc A:</strong> {p.doc_a}</div>
                    <div className="text-slate-200"><strong className="text-[#2DD4BF]">Doc B:</strong> {p.doc_b}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Modified Clauses */}
          {result.modified_clauses && result.modified_clauses.length > 0 && (
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-3">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                Modified Clauses & Impact Analysis ({result.modified_clauses.length})
              </div>
              <div className="space-y-3">
                {result.modified_clauses.map((m, idx) => (
                  <div key={idx} className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-2 text-xs">
                    {m.meaning_change && (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="px-2 py-0.5 rounded bg-[#D4AF37]/15 border border-[#D4AF37]/40 text-[#F5D061] font-semibold">
                          {m.meaning_change}
                        </span>
                        {m.semantic_similarity !== undefined && (
                          <span className="text-[11px] text-slate-400 font-mono">
                            Semantic: {Math.round(m.semantic_similarity * 100)}%
                          </span>
                        )}
                      </div>
                    )}
                    <div className="text-red-200 bg-red-950/30 px-3 py-2 rounded border border-red-900/40">
                      <strong className="uppercase text-[10px] mr-1.5">Before:</strong> {m.before}
                    </div>
                    <div className="text-[#2DD4BF] bg-[#14B8A6]/10 px-3 py-2 rounded border border-[#14B8A6]/30">
                      <strong className="uppercase text-[10px] mr-1.5">After:</strong> {m.after}
                    </div>
                    {m.impact && (
                      <div className="text-slate-200 pt-1">
                        <strong className="text-[#F5D061]">Impact:</strong> {m.impact}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Added & Removed Clauses */}
          {((result.added_clauses?.length ?? 0) > 0 || (result.removed_clauses?.length ?? 0) > 0) && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-3">
                <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                  Added Clauses ({result.added_clauses?.length ?? 0})
                </div>
                {result.added_clauses?.length ? (
                  <ul className="space-y-2 text-xs text-slate-200">
                    {result.added_clauses.map((c, i) => (
                      <li key={i} className="p-2.5 rounded bg-[#14B8A6]/10 border border-[#14B8A6]/30">+ {c}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-slate-400">No added clauses.</p>
                )}
              </div>
              <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-3">
                <div className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                  Removed Clauses ({result.removed_clauses?.length ?? 0})
                </div>
                {result.removed_clauses?.length ? (
                  <ul className="space-y-2 text-xs text-slate-200">
                    {result.removed_clauses.map((c, i) => (
                      <li key={i} className="p-2.5 rounded bg-red-950/30 border border-red-900/40">− {c}</li>
                    ))}
                  </ul>
                ) : (
                  <p className="text-xs text-slate-400">No removed clauses.</p>
                )}
              </div>
            </div>
          )}

          {/* Common Sections & Anomalies */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                Common Sections
              </div>
              <h3 className="text-base font-semibold text-white mt-1 mb-4">
                Shared Across Documents
              </h3>
              {result.common_sections?.length ? (
                <ul className="space-y-2">
                  {result.common_sections.map((section) => (
                    <li
                      key={section}
                      className="flex items-start gap-2.5 text-sm text-slate-200 bg-[#08162C] border border-[#1A365D] rounded-lg px-3.5 py-2.5"
                    >
                      <CheckCircle2 className="w-4 h-4 text-[#2DD4BF] shrink-0 mt-0.5" />
                      <span>{section}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-sm text-slate-400">No common sections were returned.</p>
              )}
            </div>

            <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                Anomalies
              </div>
              <h3 className="text-base font-semibold text-white mt-1 mb-4">
                Unique Sections by File
              </h3>
              {result.anomalies?.length ? (
                <div className="space-y-4">
                  {result.anomalies.map((entry) => (
                    <div
                      key={entry.doc_index}
                      className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-2.5"
                    >
                      <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                        Document {entry.doc_index + 1}
                      </div>
                      <ul className="space-y-1.5">
                        {entry.unique_sections.map((section) => (
                          <li key={section} className="text-sm text-slate-300 flex items-start gap-2">
                            <span className="text-blue-400 mt-1">•</span>
                            <span>{section}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-sm text-slate-400">No anomalies were reported.</p>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function HistoryView({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [details, setDetails] = useState<Record<number, HistoryDetail>>({});
  const [loading, setLoading] = useState(false);
  const [query, setQuery] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const response = await fetch(`${API}/history`);
      const data = (await response.json()) as { history?: HistoryItem[] };
      setItems(data.history || []);
    } catch {
      notify("Could not load history.", "error");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const filteredItems = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter((item) => item.filename.toLowerCase().includes(q));
  }, [items, query]);

  const toggle = async (id: number) => {
    const next = expandedId === id ? null : id;
    setExpandedId(next);

    if (next === null || details[id]) return;

    try {
      const response = await fetch(`${API}/history/${id}`);
      const data = (await response.json()) as HistoryDetail & { error?: string };
      if (!response.ok || data.error) {
        throw new Error(data.error || "Could not fetch history detail.");
      }
      setDetails((current) => ({ ...current, [id]: data }));
    } catch (error) {
      notify(error instanceof Error ? error.message : "Could not load record.", "error");
    }
  };

  const remove = async (id: number) => {
    try {
      const response = await fetch(`${API}/history/${id}`, { method: "DELETE" });
      if (!response.ok) {
        throw new Error("Delete failed.");
      }
      setItems((current) => current.filter((item) => item.id !== id));
      setExpandedId((current) => (current === id ? null : current));
      notify("History item deleted.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Delete failed.", "error");
    }
  };

  return (
    <div className="space-y-5">
      <div className="rounded-xl border border-slate-800/90 bg-[#0B1120] p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
            Local Database
          </div>
          <h2 className="text-lg font-semibold text-white mt-0.5">Saved Analysis History</h2>
        </div>

        <div className="flex items-center gap-3">
          <div className="relative">
            <Search className="w-4 h-4 text-slate-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by filename..."
              className="pl-9 pr-3 py-2 rounded-lg bg-[#071326] border border-[#1A365D] text-sm text-slate-100 placeholder:text-slate-400 focus:outline-none focus:border-[#14B8A6] w-48 sm:w-60"
            />
          </div>
          <button
            type="button"
            onClick={() => void load()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-slate-200 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin text-[#2DD4BF]" : "text-[#2DD4BF]"}`} />
            Refresh
          </button>
        </div>
      </div>

      {filteredItems.length === 0 && !loading ? (
        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-10 text-center">
          <FolderClock className="w-8 h-8 text-[#F5D061]/70 mx-auto mb-2" />
          <p className="text-sm text-slate-300">
            {query ? "No matching records found." : "No saved history yet. Run a batch analysis first."}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {filteredItems.map((item) => {
            const detail = details[item.id];
            const expanded = expandedId === item.id;

            return (
              <div
                key={item.id}
                className="rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden"
              >
                <div className="p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                  <div className="flex items-start gap-3.5 min-w-0">
                    <div className="w-9 h-9 rounded-lg bg-[#14B8A6]/15 border border-[#14B8A6]/35 flex items-center justify-center shrink-0 mt-0.5">
                      <FileText className="w-4 h-4 text-[#2DD4BF]" />
                    </div>
                    <div className="min-w-0">
                      <h3 className="text-sm font-semibold text-white truncate">{item.filename}</h3>
                      <div className="flex flex-wrap items-center gap-2 text-xs text-slate-400 mt-1">
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3 h-3 text-[#F5D061]" />
                          {new Date(item.timestamp).toLocaleString()}
                        </span>
                        <span>•</span>
                        <span>{item.total_batches} batches</span>
                        <span>•</span>
                        <span>{item.total_chunks} chunks</span>
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      className="px-3 py-1.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#14B8A6]/40 text-xs font-medium text-[#2DD4BF] transition-colors cursor-pointer"
                      onClick={() => void toggle(item.id)}
                    >
                      {expanded ? "Hide Details" : "View Report"}
                    </button>
                    <button
                      type="button"
                      className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-red-950/40 hover:bg-red-900/50 border border-red-900/50 text-xs font-medium text-red-300 transition-colors cursor-pointer"
                      onClick={() => void remove(item.id)}
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                      Delete
                    </button>
                  </div>
                </div>

                {expanded && (
                  <div className="border-t border-[#1A365D] bg-[#08162C] p-5 space-y-5">
                    {detail ? (
                      <>
                        <div className="rounded-lg border border-[#1A365D] bg-[#0B1B36] overflow-hidden">
                          <div className="flex items-center justify-between px-4 py-3 border-b border-[#1A365D]/80">
                            <span className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                              Final Report
                            </span>
                            <div className="flex items-center gap-2">
                              <DownloadButton filename={item.filename} text={detail.final_report} />
                              <CopyButton text={detail.final_report} />
                            </div>
                          </div>
                          <div className="p-4 dl-markdown">
                            <Markdown>{detail.final_report}</Markdown>
                          </div>
                        </div>

                        <div className="space-y-2">
                          <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                            Batch Summaries ({detail.batch_summaries.length})
                          </div>
                          <div className="space-y-2">
                            {detail.batch_summaries.map((summary, index) => (
                              <details
                                key={index}
                                className="group rounded-lg border border-[#1A365D] bg-[#0B1B36] overflow-hidden"
                              >
                                <summary className="flex items-center justify-between px-4 py-2.5 cursor-pointer hover:bg-[#0E2244] text-xs font-medium text-slate-200 list-none">
                                  <span>Batch {index + 1}</span>
                                  <ChevronDown className="w-3.5 h-3.5 text-[#2DD4BF] group-open:rotate-180 transition-transform" />
                                </summary>
                                <div className="px-4 pb-4 pt-2 border-t border-[#1A365D]/60 dl-markdown">
                                  <Markdown>{summary}</Markdown>
                                </div>
                              </details>
                            ))}
                          </div>
                        </div>
                      </>
                    ) : (
                      <div className="flex items-center gap-2 text-sm text-slate-400 py-4">
                        <Loader2 className="w-4 h-4 animate-spin text-blue-400" />
                        Loading full record...
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

type EvidenceItem = {
  source: string;
  page: number;
  chunk_index: number;
  section?: string;
  has_table?: boolean;
  snippet: string;
  strength: string;
  score: number;
};

type StructuredExtraction = {
  entities: { name?: string; type?: string }[];
  dates: { date?: string; label?: string; page?: number }[];
  obligations: { party?: string; requirement?: string; page?: number }[];
  risks: { severity?: string; risk?: string; impact?: string; page?: number }[];
  decisions: { decision?: string; status?: string; page?: number }[];
  action_items: { task?: string; owner?: string; due_date?: string; page?: number }[];
  financials: { item?: string; amount?: string; type?: string; page?: number }[];
};

type WorkflowResult = {
  title: string;
  workflow_id: string;
  summary: string;
  results: Record<string, Record<string, unknown>[]>;
  sources: EvidenceItem[];
};

type KnowledgeGraphData = {
  document_id: string;
  filename: string;
  nodes: { id: string; label: string; type: string; pages?: number[]; frequency?: number }[];
  edges: { source: string; target: string; relation: string; page: number; clause?: string }[];
  recurring_entities?: { id: string; label: string; type: string; pages?: number[]; frequency?: number }[];
};

function DocumentQAView({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [query, setQuery] = useState("");
  const [busyAction, setBusyAction] = useState<"search" | "extract" | "summarize" | null>(null);
  const [answerTitle, setAnswerTitle] = useState("");
  const [answerBody, setAnswerBody] = useState("");
  const [confidence, setConfidence] = useState<string>("");
  const [insufficient, setInsufficient] = useState(false);
  const [evidence, setEvidence] = useState<EvidenceItem[]>([]);
  const [structuredData, setStructuredData] = useState<StructuredExtraction | null>(null);
  const [reportType, setReportType] = useState<"executive" | "risk" | "compliance">("executive");
  const [prevQueries, setPrevQueries] = useState<string[]>([]);
  const [workflowData, setWorkflowData] = useState<WorkflowResult | null>(null);
  const [graphData, setGraphData] = useState<KnowledgeGraphData | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [workflowBusy, setWorkflowBusy] = useState<string | null>(null);

  const runWorkflow = async (workflowId: string) => {
    if (!selectedId) return;
    setWorkflowBusy(workflowId);
    setWorkflowData(null);
    setGraphData(null);
    setAnswerBody("");
    setStructuredData(null);
    try {
      const res = await fetch(
        `${API}/documents/${encodeURIComponent(selectedId)}/workflow?workflow_id=${encodeURIComponent(workflowId)}`,
        { method: "POST" }
      );
      const data = (await res.json()) as WorkflowResult & { error?: string };
      if (!res.ok || data.error) throw new Error(data.error || "Workflow failed");
      setWorkflowData(data);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Workflow failed.", "error");
    } finally {
      setWorkflowBusy(null);
    }
  };

  const loadKnowledgeGraph = async (refresh = false) => {
    if (!selectedId) return;
    setWorkflowBusy("graph");
    setGraphData(null);
    setSelectedNodeId(null);
    setWorkflowData(null);
    setAnswerBody("");
    setStructuredData(null);
    try {
      const res = await fetch(
        `${API}/documents/${encodeURIComponent(selectedId)}/knowledge-graph${refresh ? "?refresh=true" : ""}`
      );
      const data = (await res.json()) as KnowledgeGraphData & { error?: string };
      if (!res.ok || data.error) throw new Error(data.error || "Knowledge graph failed");
      setGraphData(data);
      if (data.nodes.length > 0) setSelectedNodeId(data.nodes[0].id);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Knowledge graph failed.", "error");
    } finally {
      setWorkflowBusy(null);
    }
  };

  const loadDocs = async () => {
    try {
      const res = await fetch(`${API}/documents`);
      const data = (await res.json()) as { documents?: DocumentItem[] };
      const list = data.documents || [];
      setDocs(list);
      if (list.length > 0 && !list.some((d) => d.document_id === selectedId)) {
        setSelectedId(list[0].document_id);
      }
    } catch {
      notify("Could not load document registry.", "error");
    }
  };

  useEffect(() => {
    void loadDocs();
  }, []);

  const handleUploadIndex = async () => {
    if (!uploadFile) return;
    setUploading(true);
    try {
      const formData = new FormData();
      formData.append("file", uploadFile);
      const res = await fetch(`${API}/upload`, { method: "POST", body: formData });
      const data = (await res.json()) as { document_id?: string; chunks?: number; error?: string };
      if (!res.ok || data.error || !data.document_id) {
        throw new Error(data.error || "Upload failed");
      }
      notify(`Indexed ${uploadFile.name} (${data.chunks} chunks) as ${data.document_id}`);
      setUploadFile(null);
      await loadDocs();
      setSelectedId(data.document_id);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Upload failed.", "error");
    } finally {
      setUploading(false);
    }
  };

  const handleDeleteDoc = async (docId: string) => {
    try {
      const res = await fetch(`${API}/documents/${docId}`, { method: "DELETE" });
      if (!res.ok) throw new Error("Delete failed");
      const remaining = docs.filter((d) => d.document_id !== docId);
      setDocs(remaining);
      if (selectedId === docId) {
        setSelectedId(remaining[0]?.document_id || "");
        setAnswerBody("");
      }
      notify(`Deleted document ${docId}`);
    } catch {
      notify("Could not delete document.", "error");
    }
  };

  const runQuery = async () => {
    if (!selectedId || !query.trim()) return;
    setBusyAction("search");
    setEvidence([]);
    setConfidence("");
    setInsufficient(false);
    setStructuredData(null);
    try {
      const params = new URLSearchParams({ query: query.trim(), document_id: selectedId });
      if (prevQueries.length > 0) {
        params.set("history", JSON.stringify(prevQueries.slice(-3)));
      }
      const res = await fetch(`${API}/search?${params.toString()}`);
      const data = (await res.json()) as {
        results?: string;
        confidence?: string;
        insufficient_evidence?: boolean;
        evidence?: EvidenceItem[];
        error?: string;
      };
      if (!res.ok || data.error) throw new Error(data.error || "Search failed");
      setAnswerTitle(`Q&A: ${query.trim()}`);
      setAnswerBody(data.results || "");
      setConfidence(data.confidence || "");
      setInsufficient(Boolean(data.insufficient_evidence));
      setEvidence(data.evidence || []);
      setPrevQueries((curr) => [...curr.slice(-4), query.trim()]);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Query failed.", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const runQuickTool = async (kind: "extract" | "summarize") => {
    if (!selectedId) return;
    setBusyAction(kind);
    setEvidence([]);
    setConfidence("");
    setInsufficient(false);
    setStructuredData(null);
    try {
      const res = await fetch(`${API}/${kind}?document_id=${encodeURIComponent(selectedId)}`);
      const data = (await res.json()) as {
        summary?: string;
        structured?: StructuredExtraction;
        error?: string;
      };
      if (!res.ok || data.error) throw new Error(data.error || "Request failed");
      if (kind === "extract" && data.structured) {
        setAnswerBody("");
        setStructuredData(data.structured);
      } else {
        setAnswerTitle("Quick Document Summary");
        setAnswerBody(data.summary || "");
      }
    } catch (err) {
      notify(err instanceof Error ? err.message : "Operation failed.", "error");
    } finally {
      setBusyAction(null);
    }
  };

  const selectedDoc = docs.find((d) => d.document_id === selectedId);

  return (
    <div className="space-y-6">
      {/* Upload & Index New Document */}
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-4">
        <div>
          <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
            Document Intelligence Foundation
          </div>
          <h2 className="text-lg font-semibold text-white mt-1">
            Isolated Document Registry & Vector Q&A
          </h2>
          <p className="text-sm text-slate-300 mt-1">
            Every PDF receives a unique <code className="text-[#2DD4BF]">document_id</code> and its own persisted FAISS index.
            Select any document below to query it in isolation.
          </p>
        </div>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4 items-end">
          <div className="lg:col-span-2">
            <FileDrop
              label="Index a new PDF into Document Registry"
              hint="Assigns a unique document_id and persists its FAISS index"
              file={uploadFile}
              onPick={setUploadFile}
            />
          </div>
          <button
            type="button"
            onClick={() => void handleUploadIndex()}
            disabled={!uploadFile || uploading}
            className="h-12 inline-flex items-center justify-center gap-2 px-5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] disabled:opacity-50 text-white text-sm font-semibold border border-[#D4AF37]/30 transition-colors cursor-pointer"
          >
            {uploading ? (
              <>
                <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                Indexing PDF...
              </>
            ) : (
              <>
                <Plus className="w-4 h-4 text-[#F5D061]" />
                Index Document
              </>
            )}
          </button>
        </div>
      </div>

      {/* Document Selector + Query Workspace */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left: Persisted Documents List */}
        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden flex flex-col">
          <div className="flex items-center justify-between px-5 py-4 border-b border-[#1A365D]/80">
            <div>
              <h3 className="text-sm font-semibold text-white">Indexed Documents ({docs.length})</h3>
              <p className="text-xs text-slate-400">Persisted across restarts</p>
            </div>
            <button
              type="button"
              onClick={() => void loadDocs()}
              className="p-1.5 rounded-md bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-[#2DD4BF] cursor-pointer"
              title="Refresh documents"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>
          </div>
          <div className="divide-y divide-[#1A365D]/60 max-h-[420px] overflow-y-auto">
            {docs.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-400">
                No indexed documents yet. Upload a PDF above or run Batch Analysis.
              </div>
            ) : (
              docs.map((doc) => {
                const active = doc.document_id === selectedId;
                return (
                  <div
                    key={doc.document_id}
                    onClick={() => setSelectedId(doc.document_id)}
                    className={`p-4 cursor-pointer transition-colors flex items-start justify-between gap-2 ${
                      active ? "bg-[#14B8A6]/15 border-l-2 border-[#2DD4BF]" : "hover:bg-[#0E2244]/70"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="text-sm font-medium text-white truncate">{doc.filename}</div>
                      <div className="text-[11px] font-mono text-[#F5D061] mt-0.5">{doc.document_id}</div>
                      <div className="text-[11px] text-slate-400 mt-0.5">
                        {doc.total_chunks} chunks · {new Date(doc.created_at).toLocaleDateString()}
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleDeleteDoc(doc.document_id);
                      }}
                      className="p-1.5 rounded text-slate-400 hover:text-red-300 hover:bg-red-950/40 cursor-pointer shrink-0"
                      title="Delete document"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right: Scoped Q&A Panel */}
        <div className="lg:col-span-2 rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#1A365D]/80 pb-4">
            <div>
              <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                Selected Document Scope
              </div>
              <div className="text-sm font-semibold text-white mt-0.5">
                {selectedDoc ? `${selectedDoc.filename} (${selectedDoc.document_id})` : "Select a document on the left"}
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={!selectedDoc || busyAction !== null}
                onClick={() => void runQuickTool("extract")}
                className="px-3 py-1.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-[#F5D061] disabled:opacity-50 cursor-pointer"
              >
                {busyAction === "extract" ? "Extracting..." : "Extract Key Info"}
              </button>
              <button
                type="button"
                disabled={!selectedDoc || busyAction !== null}
                onClick={() => void runQuickTool("summarize")}
                className="px-3 py-1.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-[#2DD4BF] disabled:opacity-50 cursor-pointer"
              >
                {busyAction === "summarize" ? "Summarizing..." : "Quick Summary"}
              </button>
            </div>
          </div>

          {/* Automated Deliverables Bar */}
          {selectedDoc && (
            <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-3.5 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#F5D061]">
                  Deliverables
                </span>
                <select
                  value={reportType}
                  onChange={(e) => setReportType(e.target.value as "executive" | "risk" | "compliance")}
                  className="px-2.5 py-1 rounded bg-[#071326] border border-[#1A365D] text-xs text-slate-200 focus:outline-none focus:border-[#14B8A6]"
                >
                  <option value="executive">Executive Summary</option>
                  <option value="risk">Risk Assessment</option>
                  <option value="compliance">Compliance Report</option>
                </select>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <a
                  href={`${API}/documents/${encodeURIComponent(selectedDoc.document_id)}/report?report_type=${reportType}&format=pdf`}
                  download
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-white"
                >
                  <Download className="w-3 h-3 text-[#2DD4BF]" /> PDF
                </a>
                <a
                  href={`${API}/documents/${encodeURIComponent(selectedDoc.document_id)}/report?report_type=${reportType}&format=docx`}
                  download
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-white"
                >
                  <Download className="w-3 h-3 text-[#F5D061]" /> DOCX
                </a>
                <a
                  href={`${API}/documents/${encodeURIComponent(selectedDoc.document_id)}/deadlines.xlsx`}
                  download
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-[#2DD4BF]"
                >
                  <Download className="w-3 h-3" /> Deadlines (.xlsx)
                </a>
                <a
                  href={`${API}/documents/${encodeURIComponent(selectedDoc.document_id)}/report?report_type=${reportType}&format=json`}
                  download
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs font-medium text-[#F5D061]"
                >
                  <Download className="w-3 h-3" /> JSON
                </a>
              </div>
            </div>
          )}

          {/* Predefined Workflows & Knowledge Graph */}
          {selectedDoc && (
            <div className="space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
                Intelligence Workflows & Knowledge Graph
              </div>
              <div className="flex flex-wrap gap-2">
                {[
                  { id: "contract_risk", label: "Contract Risk Analyzer" },
                  { id: "compliance", label: "Compliance Analyzer" },
                  { id: "project_actions", label: "Project Action Analyzer" },
                  { id: "due_diligence", label: "Due Diligence Analyzer" },
                ].map((wf) => (
                  <button
                    key={wf.id}
                    type="button"
                    disabled={workflowBusy !== null || busyAction !== null}
                    onClick={() => void runWorkflow(wf.id)}
                    className="px-3 py-1.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] hover:border-[#14B8A6]/50 text-xs font-medium text-slate-200 disabled:opacity-50 cursor-pointer transition-colors"
                  >
                    {workflowBusy === wf.id ? `Running ${wf.label}...` : wf.label}
                  </button>
                ))}
                <button
                  type="button"
                  disabled={workflowBusy !== null || busyAction !== null}
                  onClick={() => void loadKnowledgeGraph()}
                  className="px-3 py-1.5 rounded-lg bg-[#14B8A6]/15 hover:bg-[#14B8A6]/25 border border-[#14B8A6]/40 text-xs font-semibold text-[#2DD4BF] disabled:opacity-50 cursor-pointer transition-colors"
                >
                  {workflowBusy === "graph" ? "Building Graph..." : "Knowledge Graph"}
                </button>
              </div>
            </div>
          )}

          <div className="flex gap-2.5">
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void runQuery();
              }}
              placeholder="Ask a question about this specific document..."
              disabled={!selectedDoc || busyAction !== null}
              className="flex-1 px-4 py-2.5 rounded-lg bg-[#071326] border border-[#1A365D] text-sm text-slate-100 placeholder:text-slate-400 focus:outline-none focus:border-[#14B8A6]"
            />
            <button
              type="button"
              disabled={!selectedDoc || !query.trim() || busyAction !== null}
              onClick={() => void runQuery()}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] disabled:opacity-50 text-white text-sm font-semibold border border-[#D4AF37]/30 cursor-pointer"
            >
              {busyAction === "search" ? <Loader2 className="w-4 h-4 animate-spin" /> : <Search className="w-4 h-4 text-[#2DD4BF]" />}
              Ask
            </button>
          </div>

          {workflowData && (
            <div className="space-y-4">
              <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                    {workflowData.title}
                  </span>
                  <CopyButton text={JSON.stringify(workflowData, null, 2)} />
                </div>
                <p className="text-xs text-slate-200 leading-relaxed">{workflowData.summary}</p>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {Object.entries(workflowData.results).map(([sectionKey, entries]) => (
                  <div key={sectionKey} className="rounded-lg border border-[#1A365D] bg-[#071326] p-4 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                        {sectionKey.replace(/_/g, " ")}
                      </span>
                      <span className="text-[11px] font-mono text-slate-400">{entries.length}</span>
                    </div>
                    {entries.length === 0 ? (
                      <p className="text-xs text-slate-500">None detected</p>
                    ) : (
                      <ul className="space-y-1.5 text-xs text-slate-200">
                        {entries.map((entry, idx) => (
                          <li key={idx} className="p-2 rounded bg-[#0B1B36] border border-[#1A365D]/70">
                            {Object.entries(entry)
                              .filter(([, v]) => v !== "" && v !== null && v !== undefined)
                              .map(([k, v]) => `${k}: ${v}`)
                              .join(" · ")}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {graphData && (
            <div className="rounded-lg border border-[#1A365D] bg-[#08162C] p-4 space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                    Document Knowledge Graph ({graphData.nodes.length} nodes · {graphData.edges.length} edges)
                  </span>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Click any node to inspect pages, mentions, and connected clauses
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void loadKnowledgeGraph(true)}
                    className="px-2.5 py-1.5 rounded-md text-xs font-medium bg-[#0E2244] hover:bg-[#15315E] text-[#2DD4BF] border border-[#1A365D] cursor-pointer"
                  >
                    Refresh
                  </button>
                  <CopyButton text={JSON.stringify(graphData, null, 2)} />
                </div>
              </div>

              {/* Recurring Entities */}
              {graphData.recurring_entities && graphData.recurring_entities.length > 0 && (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] uppercase tracking-wider text-[#F5D061] font-semibold">
                    Recurring:
                  </span>
                  {graphData.recurring_entities.map((re) => (
                    <button
                      key={re.id}
                      type="button"
                      onClick={() => setSelectedNodeId(re.id)}
                      className="text-[11px] px-2 py-0.5 rounded bg-[#0E2244] border border-[#1A365D] hover:border-[#F5D061]/50 text-slate-200 cursor-pointer"
                    >
                      {re.label} · <span className="text-[#2DD4BF]">{re.frequency || 1}×</span>
                    </button>
                  ))}
                </div>
              )}

              <div className="grid grid-cols-1 xl:grid-cols-3 gap-4">
                <div className="xl:col-span-2 rounded-lg border border-[#1A365D] bg-[#071326] p-2 overflow-x-auto">
                  <svg viewBox="0 0 640 360" className="w-full h-80">
                    {(() => {
                      const n = graphData.nodes.length || 1;
                      const pos: Record<string, { x: number; y: number }> = {};
                      graphData.nodes.forEach((node, idx) => {
                        const angle = (2 * Math.PI * idx) / n - Math.PI / 2;
                        pos[node.id] = {
                          x: 320 + 215 * Math.cos(angle),
                          y: 180 + 130 * Math.sin(angle),
                        };
                      });
                      return (
                        <>
                          {graphData.edges.map((e, i) => {
                            const s = pos[e.source];
                            const t = pos[e.target];
                            if (!s || !t) return null;
                            const highlighted = selectedNodeId === e.source || selectedNodeId === e.target;
                            const mx = (s.x + t.x) / 2;
                            const my = (s.y + t.y) / 2;
                            return (
                              <g key={i}>
                                <line
                                  x1={s.x}
                                  y1={s.y}
                                  x2={t.x}
                                  y2={t.y}
                                  stroke={highlighted ? "#2DD4BF" : "#1D4ED8"}
                                  strokeWidth={highlighted ? "2.2" : "1.3"}
                                  opacity={highlighted ? "0.95" : "0.45"}
                                />
                                <text
                                  x={mx}
                                  y={my - 4}
                                  fill={highlighted ? "#F5D061" : "#94A3B8"}
                                  fontSize="9"
                                  textAnchor="middle"
                                >
                                  {e.relation}
                                </text>
                              </g>
                            );
                          })}
                          {graphData.nodes.map((node) => {
                            const p = pos[node.id];
                            const isSelected = selectedNodeId === node.id;
                            const isGold = ["Company", "Vendor", "Organization", "Clause", "Document"].includes(node.type);
                            return (
                              <g
                                key={node.id}
                                onClick={() => setSelectedNodeId(node.id)}
                                className="cursor-pointer"
                              >
                                <circle
                                  cx={p.x}
                                  cy={p.y}
                                  r={isSelected ? "22" : "18"}
                                  fill={isSelected ? "#15315E" : "#0B1B36"}
                                  stroke={isGold ? "#F5D061" : "#2DD4BF"}
                                  strokeWidth={isSelected ? "3" : "2"}
                                />
                                <text x={p.x} y={p.y + 4} fill="#F8FAFC" fontSize="9" fontWeight="700" textAnchor="middle">
                                  {node.type.slice(0, 4).toUpperCase()}
                                </text>
                                <text x={p.x} y={p.y + 32} fill="#F8FAFC" fontSize="10" fontWeight="600" textAnchor="middle">
                                  {node.label.length > 20 ? `${node.label.slice(0, 18)}…` : node.label}
                                </text>
                              </g>
                            );
                          })}
                        </>
                      );
                    })()}
                  </svg>
                </div>

                {/* Selected Node Inspector */}
                <div className="rounded-lg border border-[#1A365D] bg-[#071326] p-4 space-y-3">
                  {(() => {
                    const activeNode = graphData.nodes.find((n) => n.id === selectedNodeId) || graphData.nodes[0];
                    if (!activeNode) return <p className="text-xs text-slate-400">No nodes found.</p>;
                    const connected = graphData.edges.filter(
                      (e) => e.source === activeNode.id || e.target === activeNode.id
                    );
                    const nodeMap = Object.fromEntries(graphData.nodes.map((n) => [n.id, n.label]));
                    return (
                      <>
                        <div>
                          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#F5D061]">
                            {activeNode.type}
                          </div>
                          <div className="text-sm font-semibold text-white mt-0.5">{activeNode.label}</div>
                          <div className="text-[11px] text-slate-400 mt-1">
                            Pages: {(activeNode.pages || [1]).join(", ")} · {activeNode.frequency || 1} mentions
                          </div>
                        </div>
                        <div className="border-t border-[#1A365D]/70 pt-2.5 space-y-2">
                          <div className="text-[11px] font-semibold uppercase tracking-wider text-[#2DD4BF]">
                            Relationships ({connected.length})
                          </div>
                          {connected.length === 0 ? (
                            <p className="text-xs text-slate-500">No direct edges.</p>
                          ) : (
                            <ul className="space-y-1.5 text-xs text-slate-200 max-h-48 overflow-y-auto">
                              {connected.map((edge, idx) => (
                                <li key={idx} className="p-2 rounded bg-[#0B1B36] border border-[#1A365D]/70">
                                  <span className="text-[#F5D061]">{nodeMap[edge.source] || edge.source}</span>{" "}
                                  <span className="text-[#2DD4BF] font-mono">[{edge.relation}]</span>{" "}
                                  <span className="text-white">{nodeMap[edge.target] || edge.target}</span>
                                  <div className="text-[10px] text-slate-400 mt-0.5">
                                    Page {edge.page}{edge.clause ? ` · ${edge.clause}` : ""}
                                  </div>
                                </li>
                              ))}
                            </ul>
                          )}
                        </div>
                      </>
                    );
                  })()}
                </div>
              </div>
            </div>
          )}

          {structuredData && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                  Structured Intelligence (JSON)
                </div>
                <CopyButton text={JSON.stringify(structuredData, null, 2)} />
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3.5">
                {[
                  {
                    title: "Entities",
                    items: structuredData.entities.map((e) => `${e.name || "—"} (${e.type || "Entity"})`),
                    accent: "text-[#2DD4BF]",
                  },
                  {
                    title: "Dates & Deadlines",
                    items: structuredData.dates.map((d) => `${d.date || "—"} — ${d.label || ""}${d.page ? ` (p.${d.page})` : ""}`),
                    accent: "text-[#F5D061]",
                  },
                  {
                    title: "Financials",
                    items: structuredData.financials.map((f) => `${f.amount || "—"} · ${f.item || ""} [${f.type || "Amount"}]`),
                    accent: "text-[#F5D061]",
                  },
                  {
                    title: "Risks",
                    items: structuredData.risks.map((r) => `[${r.severity || "Risk"}] ${r.risk || ""}${r.impact ? ` → ${r.impact}` : ""}`),
                    accent: "text-amber-300",
                  },
                  {
                    title: "Obligations",
                    items: structuredData.obligations.map((o) => `${o.party ? `${o.party}: ` : ""}${o.requirement || ""}`),
                    accent: "text-[#2DD4BF]",
                  },
                  {
                    title: "Decisions",
                    items: structuredData.decisions.map((d) => `${d.decision || ""}${d.status ? ` (${d.status})` : ""}`),
                    accent: "text-[#2DD4BF]",
                  },
                  {
                    title: "Action Items",
                    items: structuredData.action_items.map((a) => `${a.task || ""}${a.owner ? ` · Owner: ${a.owner}` : ""}${a.due_date ? ` · Due: ${a.due_date}` : ""}`),
                    accent: "text-[#F5D061]",
                  },
                ].map((cat) => (
                  <div key={cat.title} className="rounded-lg border border-[#1A365D] bg-[#071326] p-4 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className={`text-xs font-semibold uppercase tracking-wider ${cat.accent}`}>
                        {cat.title}
                      </span>
                      <span className="text-[11px] font-mono text-slate-400">{cat.items.length}</span>
                    </div>
                    {cat.items.length === 0 ? (
                      <p className="text-xs text-slate-500">None detected</p>
                    ) : (
                      <ul className="space-y-1.5">
                        {cat.items.map((line, i) => (
                          <li key={i} className="text-xs text-slate-200 leading-relaxed flex items-start gap-1.5">
                            <span className="text-[#2DD4BF]">•</span>
                            <span>{line}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {answerBody && (
            <div className="space-y-4">
              <div className="rounded-lg border border-[#1A365D] bg-[#08162C] overflow-hidden">
                <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-3 border-b border-[#1A365D]/80">
                  <div className="flex items-center gap-2.5">
                    <span className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                      {answerTitle}
                    </span>
                    {confidence && (
                      <span
                        className={`text-[11px] font-semibold px-2 py-0.5 rounded border ${
                          insufficient
                            ? "bg-amber-950/50 border-amber-500/40 text-amber-300"
                            : confidence === "Strong evidence"
                            ? "bg-[#14B8A6]/15 border-[#14B8A6]/40 text-[#2DD4BF]"
                            : "bg-[#D4AF37]/15 border-[#D4AF37]/40 text-[#F5D061]"
                        }`}
                      >
                        {confidence}
                      </span>
                    )}
                  </div>
                  <div className="flex items-center gap-2">
                    <DownloadButton filename={selectedDoc?.filename || "document"} text={answerBody} />
                    <CopyButton text={answerBody} />
                  </div>
                </div>
                <div className="p-4 dl-markdown">
                  <Markdown>{answerBody}</Markdown>
                </div>
              </div>

              {evidence.length > 0 && (
                <div className="space-y-2.5">
                  <div className="text-xs font-semibold uppercase tracking-wider text-[#2DD4BF]">
                    Supporting Evidence ({evidence.length})
                  </div>
                  <div className="space-y-2.5">
                    {evidence.map((ev, idx) => (
                      <div
                        key={idx}
                        className="rounded-lg border border-[#1A365D] bg-[#071326] p-4 space-y-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                          <span className="font-semibold text-white">
                            Source: <span className="text-[#F5D061]">{ev.source}</span>
                          </span>
                          <span
                            className={`font-medium px-2 py-0.5 rounded ${
                              ev.strength === "Strong evidence"
                                ? "bg-[#14B8A6]/15 text-[#2DD4BF]"
                                : ev.strength === "Moderate evidence"
                                ? "bg-[#D4AF37]/15 text-[#F5D061]"
                                : "bg-slate-800 text-slate-300"
                            }`}
                          >
                            {ev.strength} ({Math.round(ev.score * 100)}%)
                          </span>
                        </div>
                        <p className="text-xs text-slate-300 leading-relaxed italic border-l-2 border-[#14B8A6]/50 pl-3">
                          "{ev.snippet}"
                        </p>
                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] font-mono text-slate-400">
                          <span>Page {ev.page} · Chunk {ev.chunk_index}</span>
                          <div className="flex items-center gap-2">
                            {ev.section && ev.section !== "General" && (
                              <span className="px-2 py-0.5 rounded bg-[#0E2244] border border-[#1A365D] text-[#2DD4BF]">
                                {ev.section}
                              </span>
                            )}
                            {ev.has_table && (
                              <span className="px-2 py-0.5 rounded bg-[#D4AF37]/15 border border-[#D4AF37]/40 text-[#F5D061]">
                                Table
                              </span>
                            )}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

const NAV_ITEMS: { id: ViewId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "batch", label: "Batch Analysis", icon: Files },
  { id: "qa", label: "Document Q&A", icon: Search },
  { id: "operations", label: "Workspaces & Multi-Doc", icon: Layers },
  { id: "compare", label: "Compare PDFs", icon: GitCompare },
  { id: "history", label: "Analysis History", icon: FolderClock },
];

export default function DocLensApp() {
  const [view, setView] = useState<ViewId>("overview");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true);
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const { toasts, push } = useToasts();

  const isSidebarExpanded = !sidebarCollapsed || sidebarHovered;

  useEffect(() => {
    let active = true;
    const checkHealth = async () => {
      try {
        const res = await fetch(`${API}/status`);
        if (active) setBackendOnline(res.ok);
      } catch {
        if (active) setBackendOnline(false);
      }
    };
    void checkHealth();
    const timer = window.setInterval(() => void checkHealth(), 15000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  const activeNav = NAV_ITEMS.find((item) => item.id === view) ?? NAV_ITEMS[0];

  const handleSelectView = (next: ViewId) => {
    setView(next);
    setMobileMenuOpen(false);
  };

  return (
    <div className="min-h-screen bg-[#071326] text-slate-100 flex">
      <ToastStack toasts={toasts} />

      {/* Mobile Sidebar Backdrop */}
      <div
        className={`fixed inset-0 z-40 bg-black/70 backdrop-blur-sm md:hidden transition-opacity duration-300 ${
          mobileMenuOpen ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none"
        }`}
        onClick={() => setMobileMenuOpen(false)}
      />

      {/* Sidebar (auto-expands smoothly on hover when collapsed) */}
      <aside
        onMouseEnter={() => {
          if (sidebarCollapsed) setSidebarHovered(true);
        }}
        onMouseLeave={() => setSidebarHovered(false)}
        className={`fixed md:sticky top-0 left-0 z-50 h-screen bg-[#091830]/95 backdrop-blur-md border-r border-[#1A365D] flex flex-col transition-all duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          isSidebarExpanded ? "md:w-64" : "md:w-[72px]"
        } ${sidebarCollapsed && sidebarHovered ? "md:shadow-2xl md:shadow-[#040B17]/80" : ""} ${
          mobileMenuOpen ? "translate-x-0 w-64" : "-translate-x-full md:translate-x-0"
        }`}
      >
        {/* Brand Header */}
        <div className="h-16 px-4 border-b border-[#1A365D]/80 flex items-center justify-between shrink-0 overflow-hidden">
          <div className="flex items-center gap-3 min-w-0">
            <img
              src="/izone-logo.svg"
              alt="iZone Logo"
              className="w-9 h-9 shrink-0 transition-transform duration-200 hover:scale-105"
            />
            <div
              className={`min-w-0 transition-all duration-300 ${
                isSidebarExpanded
                  ? "opacity-100 translate-x-0"
                  : "md:opacity-0 md:-translate-x-2 md:pointer-events-none md:w-0"
              }`}
            >
              <div className="text-sm font-bold text-white tracking-tight truncate">iZone</div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            className="md:hidden p-1.5 rounded-md text-slate-300 hover:text-white hover:bg-[#0E2244] transition-colors"
            aria-label="Close navigation"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Navigation Links */}
        <nav className="flex-1 p-3 space-y-1 overflow-y-auto overflow-x-hidden" aria-label="Sidebar Navigation">
          <div
            className={`px-3 py-2 text-[11px] font-semibold uppercase tracking-wider text-[#F5D061]/80 transition-all duration-200 whitespace-nowrap ${
              isSidebarExpanded ? "opacity-100 h-auto" : "md:opacity-0 md:h-0 md:py-0 md:overflow-hidden"
            }`}
          >
            Workspace
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = view === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelectView(item.id)}
                title={!isSidebarExpanded ? item.label : undefined}
                className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 cursor-pointer active:scale-[0.98] ${
                  active
                    ? "bg-[#14B8A6]/15 text-[#2DD4BF] border border-[#14B8A6]/45 shadow-sm shadow-[#040B17]/40"
                    : "text-slate-300 hover:text-white hover:bg-[#0E2244]/80 border border-transparent"
                }`}
              >
                <Icon
                  className={`w-4 h-4 shrink-0 transition-transform duration-200 ${
                    active ? "text-[#F5D061] scale-110" : "text-[#2DD4BF]/80"
                  }`}
                />
                <span
                  className={`truncate transition-all duration-200 ${
                    isSidebarExpanded
                      ? "opacity-100 translate-x-0"
                      : "md:opacity-0 md:-translate-x-2 md:w-0 md:overflow-hidden"
                  }`}
                >
                  {item.label}
                </span>
              </button>
            );
          })}
        </nav>

        {/* Sidebar Footer */}
        <div className="p-3 border-t border-[#1A365D]/80 space-y-2 shrink-0 overflow-hidden">
          <div
            className={`px-3 py-2.5 rounded-lg bg-[#0B1B36] border border-[#1A365D] transition-all duration-300 ${
              isSidebarExpanded
                ? "opacity-100 max-h-20"
                : "md:opacity-0 md:max-h-0 md:py-0 md:border-0 md:overflow-hidden"
            }`}
          >
            <div className="flex items-center gap-2 text-xs font-medium text-slate-100 whitespace-nowrap">
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${
                  backendOnline === true
                    ? "bg-[#14B8A6] shadow-[0_0_8px_rgba(20,184,166,0.8)]"
                    : backendOnline === false
                    ? "bg-[#F5D061]"
                    : "bg-[#1D4ED8] animate-pulse"
                }`}
              />
              <span>
                {backendOnline === true
                  ? "Backend Connected"
                  : backendOnline === false
                  ? "Backend Offline"
                  : "Checking Backend..."}
              </span>
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5 truncate">Document Engine · v1.0</div>
          </div>

          <button
            type="button"
            onClick={() => {
              setSidebarCollapsed((prev) => !prev);
              setSidebarHovered(false);
            }}
            aria-label={sidebarCollapsed ? "Pin sidebar open" : "Collapse sidebar"}
            title={sidebarCollapsed ? "Pin sidebar open" : "Collapse sidebar"}
            className="hidden md:flex w-full items-center justify-center gap-2 px-3 py-2 rounded-lg text-xs font-medium text-slate-300 hover:text-[#F5D061] hover:bg-[#0E2244] transition-all duration-200 cursor-pointer active:scale-[0.98]"
          >
            {sidebarCollapsed ? (
              <>
                <ChevronRight className="w-4 h-4 shrink-0 text-[#2DD4BF]" />
                {isSidebarExpanded && <span className="whitespace-nowrap">Pin Open</span>}
              </>
            ) : (
              <>
                <ChevronLeft className="w-4 h-4 shrink-0 text-[#2DD4BF]" />
                <span className="whitespace-nowrap">Collapse Sidebar</span>
              </>
            )}
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {/* Top Header */}
        <header className="sticky top-0 z-30 h-16 bg-[#071326]/90 backdrop-blur-md border-b border-[#1A365D] px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="md:hidden p-2 rounded-lg bg-[#0E2244] border border-[#1A365D] text-slate-200 hover:text-white transition-colors"
              aria-label="Open navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="min-w-0">
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <span>iZone</span>
                <span>/</span>
                <span className="text-[#2DD4BF] font-medium">{activeNav.label}</span>
              </div>
              <h1 className="text-base font-semibold text-white truncate">{activeNav.label}</h1>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {view !== "batch" && (
              <button
                type="button"
                onClick={() => setView("batch")}
                className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] text-white text-xs font-semibold border border-[#D4AF37]/35 shadow-md shadow-[#1D4ED8]/25 transition-all duration-200 active:scale-[0.98] cursor-pointer"
              >
                <Plus className="w-3.5 h-3.5 text-[#F5D061]" />
                <span className="hidden sm:inline">New Analysis</span>
              </button>
            )}
          </div>
        </header>

        {/* Page Content with smooth view-enter animation */}
        <main key={view} className="animate-view-enter flex-1 p-6 sm:p-8 max-w-[1400px] w-full mx-auto">
          {view === "overview" && <OverviewView onNavigate={setView} notify={push} />}
          {view === "batch" && <BatchView notify={push} />}
          {view === "qa" && <DocumentQAView notify={push} />}
          {view === "operations" && <OperationsView notify={push} />}
          {view === "compare" && <CompareView notify={push} />}
          {view === "history" && <HistoryView notify={push} />}
        </main>
      </div>
    </div>
  );
}
