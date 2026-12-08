import { useCallback, useEffect, useState } from "react";
import { Activity, Cpu, Flame, Loader2, RefreshCw, Trash2 } from "lucide-react";
import { api } from "../api";
import type { ModelSettings, SystemMetrics } from "../types";

interface SettingsViewProps {
  settings: ModelSettings | null;
  selectedModel: string;
  onSelectModel: (model: string) => void;
  onRefresh: () => Promise<void>;
}

export default function SettingsView({
  settings,
  selectedModel,
  onSelectModel,
  onRefresh,
}: SettingsViewProps) {
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  const [busyAction, setBusyAction] = useState<"warmup" | "free" | "toggle" | null>(null);
  const [statusNote, setStatusNote] = useState<string>("");

  const loadMetrics = useCallback(async () => {
    try {
      const m = await api.getSystemMetrics();
      setMetrics(m);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void loadMetrics();
  }, [loadMetrics]);

  const handleWarmup = async () => {
    setBusyAction("warmup");
    setStatusNote("");
    try {
      const res = await api.warmupModel(selectedModel || undefined);
      setStatusNote(
        res.warmed
          ? `Warmed up ${res.model} in Ollama RAM.`
          : `Could not warm up ${res.model}.`
      );
      await loadMetrics();
    } catch {
      setStatusNote("Warmup failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleFreeMemory = async () => {
    setBusyAction("free");
    setStatusNote("");
    try {
      const res = await api.freeMemory(true);
      const unloaded =
        res.unloaded_models.length > 0
          ? ` Unloaded: ${res.unloaded_models.join(", ")}.`
          : "";
      setStatusNote(
        `Caches cleared (RSS ${res.before_rss_mb} MB → ${res.after_rss_mb} MB).${unloaded}`
      );
      await loadMetrics();
    } catch {
      setStatusNote("Failed to free memory.");
    } finally {
      setBusyAction(null);
    }
  };

  const handleToggleLowRam = async () => {
    if (!metrics) return;
    setBusyAction("toggle");
    try {
      await api.setLowRamMode(!metrics.low_ram_mode);
      await loadMetrics();
      setStatusNote(
        !metrics.low_ram_mode
          ? "Low-RAM Mode enabled (unloads models immediately and shrinks caches)."
          : "Balanced Mode enabled (keeps models briefly warm for faster follow-ups)."
      );
    } catch {
      setStatusNote("Failed to update memory mode.");
    } finally {
      setBusyAction(null);
    }
  };

  const totalGb = metrics ? (metrics.system_ram.total_mb / 1024).toFixed(2) : "—";
  const availGb = metrics ? (metrics.system_ram.available_mb / 1024).toFixed(2) : "—";

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-6">
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-widest text-[#F5D061]">
          System Configuration & Performance
        </div>
        <h1 className="text-xl font-bold text-white">Settings & RAM Monitor</h1>
      </div>

      {/* Live RAM & Performance Card */}
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-5 shadow-lg">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 text-base font-semibold text-white">
            <Activity className="w-5 h-5 text-[#F5D061]" />
            Memory & Model Lifecycle (8 GB RAM Optimizer)
          </div>
          <button
            type="button"
            onClick={() => void loadMetrics()}
            className="inline-flex items-center gap-1.5 text-xs text-[#2DD4BF] hover:text-[#F5D061] transition-colors cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh Metrics
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 text-sm">
          <div className="rounded-lg bg-[#061021] border border-[#1A365D] p-4">
            <div className="text-xs text-[#F5D061]">System RAM</div>
            <div className="mt-1 font-semibold text-white">
              {availGb} GB free / {totalGb} GB
            </div>
            <div className="mt-2 h-1.5 w-full rounded-full bg-[#0E2244] overflow-hidden">
              <div
                className="h-full bg-[#14B8A6] transition-all"
                style={{ width: `${metrics?.system_ram.used_percent ?? 0}%` }}
              />
            </div>
          </div>

          <div className="rounded-lg bg-[#061021] border border-[#1A365D] p-4">
            <div className="text-xs text-[#F5D061]">Backend Process RSS</div>
            <div className="mt-1 font-semibold text-[#2DD4BF]">
              {metrics ? `${metrics.process_rss_mb} MB` : "—"}
            </div>
            <div className="text-[11px] text-slate-400 mt-1">
              LRU Cache: {metrics?.cache.doc_indexes_cached ?? 0}/
              {metrics?.cache.max_doc_indexes ?? 6} docs ·{" "}
              {metrics?.cache.query_embeddings_cached ?? 0} queries
            </div>
          </div>

          <div className="rounded-lg bg-[#061021] border border-[#1A365D] p-4">
            <div className="text-xs text-[#F5D061]">Loaded Ollama Models</div>
            <div className="mt-1 text-xs text-slate-200 space-y-1">
              {!metrics || metrics.loaded_ollama_models.length === 0 ? (
                <span className="text-slate-400">None in RAM (idle)</span>
              ) : (
                metrics.loaded_ollama_models.map((m) => (
                  <div key={m.name} className="flex items-center justify-between">
                    <span className="text-[#2DD4BF] truncate">{m.name}</span>
                    <span className="text-slate-400">{m.size_mb} MB</span>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <button
            type="button"
            onClick={() => void handleToggleLowRam()}
            disabled={busyAction !== null || !metrics}
            className={`px-3.5 py-2 rounded-lg text-xs font-semibold border transition-colors cursor-pointer ${
              metrics?.low_ram_mode
                ? "bg-[#D4AF37]/20 border-[#D4AF37] text-[#F5D061]"
                : "bg-[#0E2244] border-[#1A365D] text-slate-200 hover:border-[#14B8A6]/60"
            }`}
          >
            {metrics?.low_ram_mode ? "Low-RAM Mode: ON" : "Low-RAM Mode: OFF (Balanced)"}
          </button>

          <button
            type="button"
            onClick={() => void handleWarmup()}
            disabled={busyAction !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold bg-[#14B8A6]/20 hover:bg-[#14B8A6]/35 border border-[#14B8A6]/50 text-[#2DD4BF] cursor-pointer"
          >
            {busyAction === "warmup" ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Flame className="w-3.5 h-3.5 text-[#F5D061]" />
            )}
            Warm Up Chat Model
          </button>

          <button
            type="button"
            onClick={() => void handleFreeMemory()}
            disabled={busyAction !== null}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-slate-200 hover:text-[#F5D061] cursor-pointer"
          >
            {busyAction === "free" ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Trash2 className="w-3.5 h-3.5" />
            )}
            Free RAM & Unload Models
          </button>
        </div>

        {statusNote && (
          <div className="text-xs text-[#2DD4BF] bg-[#061021] border border-[#14B8A6]/35 rounded-lg px-3 py-2">
            {statusNote}
          </div>
        )}
      </div>

      {/* Ollama & Format Settings */}
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-6 space-y-5 shadow-lg">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2 text-base font-semibold text-white">
            <Cpu className="w-5 h-5 text-[#2DD4BF]" />
            Local Ollama & Retrieval Settings
          </div>
          <button
            type="button"
            onClick={() => void onRefresh()}
            className="inline-flex items-center gap-1.5 text-xs text-[#2DD4BF] hover:text-[#F5D061] transition-colors cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
          <div className="rounded-lg bg-[#061021] border border-[#1A365D] p-4">
            <div className="text-xs text-[#F5D061]">Ollama Runtime</div>
            <div className="mt-1 font-medium text-white">
              {settings?.ollama_online ? "Connected (Local)" : "Offline / Unreachable"}
            </div>
          </div>
          <div className="rounded-lg bg-[#061021] border border-[#1A365D] p-4">
            <div className="text-xs text-[#F5D061]">Embedding Model</div>
            <div className="mt-1 font-medium text-[#2DD4BF]">
              {settings?.embedding_model || "nomic-embed-text"}
            </div>
          </div>
        </div>

        <div className="space-y-2">
          <label className="block text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
            Active Chat LLM Model
          </label>
          <select
            value={selectedModel}
            onChange={(e) => onSelectModel(e.target.value)}
            className="w-full rounded-lg bg-[#040B17] border border-[#1A365D] focus:border-[#14B8A6] focus:outline-none px-3 py-2 text-sm text-white"
          >
            <option value={settings?.default_model || "gemma3:1b"}>
              Default ({settings?.default_model || "gemma3:1b"})
            </option>
            {(settings?.available_models || [])
              .filter((m) => m !== settings?.default_model)
              .map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
          </select>
          <p className="text-xs text-slate-400">
            Lightweight models such as gemma3:1b or phi3 are recommended for 8 GB RAM CPU-only systems.
          </p>
        </div>

        <div className="pt-3 border-t border-[#1A365D]">
          <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061] mb-2">
            Supported Document Formats
          </div>
          <div className="flex flex-wrap gap-2">
            {(settings?.supported_formats || []).map((ext) => (
              <span
                key={ext}
                className="px-2.5 py-1 rounded-md bg-[#0E2244] border border-[#1A365D] text-xs text-[#2DD4BF] font-mono"
              >
                {ext}
              </span>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
