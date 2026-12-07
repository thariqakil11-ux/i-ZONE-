import { useEffect, useMemo, useState } from "react";
import Markdown from "react-markdown";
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

const API = "http://127.0.0.1:8000";

type ViewId = "overview" | "batch" | "compare" | "history";

type BatchResponse = {
  filename: string;
  total_chunks: number;
  total_batches: number;
  batch_summaries: string[];
  final_report: string;
};

type CompareResponse = {
  common_sections?: string[];
  anomalies?: { doc_index: number; unique_sections: string[] }[];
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
              Enterprise Document Intelligence
            </div>
            <h2 className="text-2xl font-semibold tracking-tight text-white">
              Workspace Overview
            </h2>
            <p className="text-sm text-slate-300 leading-relaxed">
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
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Documents Analyzed
            </span>
            <FileText className="w-4 h-4 text-[#2DD4BF]" />
          </div>
          <div className="mt-3 text-2xl font-semibold text-white">
            {loading ? "—" : history.length}
          </div>
          <div className="mt-1 text-xs text-slate-400">Stored in local database</div>
        </div>

        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Total Batches Processed
            </span>
            <Layers className="w-4 h-4 text-[#F5D061]" />
          </div>
          <div className="mt-3 text-2xl font-semibold text-white">
            {loading ? "—" : totalBatches}
          </div>
          <div className="mt-1 text-xs text-slate-400">Automated section passes</div>
        </div>

        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 transition-all duration-200 hover:-translate-y-0.5 hover:border-[#14B8A6]/60 hover:shadow-lg hover:shadow-[#040B17]/60">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-300">
              Total Chunks Indexed
            </span>
            <Activity className="w-4 h-4 text-[#2DD4BF]" />
          </div>
          <div className="mt-3 text-2xl font-semibold text-white">
            {loading ? "—" : totalChunks}
          </div>
          <div className="mt-1 text-xs text-slate-400">Granular text segments</div>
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
              <CopyButton text={result.final_report} />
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
            Structural Comparison
          </div>
          <h2 className="text-lg font-semibold text-white mt-1">
            Compare Structure Across Two PDFs
          </h2>
          <p className="text-sm text-slate-300 mt-1">
            Identify common sections and structural anomalies between two PDF documents.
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
        </div>
      </div>

      {result && (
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
          <div className="text-xs font-semibold uppercase tracking-wider text-blue-400">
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
                            <CopyButton text={detail.final_report} />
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

const NAV_ITEMS: { id: ViewId; label: string; icon: typeof LayoutDashboard }[] = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "batch", label: "Batch Analysis", icon: Files },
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
            <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-[#1D4ED8] via-[#14B8A6] to-[#D4AF37] flex items-center justify-center shadow-md shadow-[#14B8A6]/20 ring-1 ring-[#D4AF37]/50 shrink-0 transition-transform duration-200 hover:scale-105">
              <span className="text-white font-bold text-sm tracking-tight drop-shadow">iZ</span>
            </div>
            <div
              className={`min-w-0 transition-all duration-300 ${
                isSidebarExpanded
                  ? "opacity-100 translate-x-0"
                  : "md:opacity-0 md:-translate-x-2 md:pointer-events-none md:w-0"
              }`}
            >
              <div className="text-sm font-bold text-white tracking-tight truncate">iZone</div>
              <div className="text-[11px] text-[#F5D061] truncate">Enterprise Intelligence</div>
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
            <div className="text-[11px] text-slate-400 mt-0.5 truncate">FastAPI · localhost:8000</div>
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
        <main key={view} className="animate-view-enter flex-1 p-4 sm:p-6 lg:p-8 max-w-6xl w-full mx-auto">
          {view === "overview" && <OverviewView onNavigate={setView} notify={push} />}
          {view === "batch" && <BatchView notify={push} />}
          {view === "compare" && <CompareView notify={push} />}
          {view === "history" && <HistoryView notify={push} />}
        </main>
      </div>
    </div>
  );
}
