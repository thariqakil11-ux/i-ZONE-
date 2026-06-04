import { useEffect, useMemo, useState } from "react";

const API = "http://localhost:8000";
const THEME_KEY = "izone-theme";

type Theme = "dark" | "light";
type TabId = "batch" | "compare" | "history";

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

const getPreferredTheme = (): Theme => {
  if (typeof window === "undefined") return "dark";
  const stored = window.localStorage.getItem(THEME_KEY);
  if (stored === "dark" || stored === "light") return stored;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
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
    }, 3200);
  };

  return { toasts, push };
}

function ToastStack({ toasts }: { toasts: Toast[] }) {
  return (
    <div className="dl-toast-stack">
      {toasts.map((toast) => (
        <div key={toast.id} className={`dl-toast dl-toast-${toast.kind}`}>
          <span className="dl-toast-dot" />
          {toast.message}
        </div>
      ))}
    </div>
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
      className={`dl-dropzone${dragging ? " is-dragging" : ""}`}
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
        className="dl-hidden-input"
        type="file"
        accept=".pdf"
        onChange={(event) => onPick(event.target.files?.[0] ?? null)}
      />
      <div className="dl-drop-icon">PDF</div>
      <div className="dl-drop-title">{file ? file.name : label}</div>
      <div className="dl-drop-hint">{file ? formatBytes(file.size) : hint}</div>
    </label>
  );
}

function BatchTab({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<BatchResponse | null>(null);

  const runBatch = async () => {
    if (!file) return;

    setLoading(true);
    setResult(null);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch(`${API}/batch-summarize`, {
        method: "POST",
        body: formData,
      });
      const data = (await response.json()) as BatchResponse & { error?: string };

      if (!response.ok || data.error) {
        throw new Error(data.error || `Batch request failed with ${response.status}`);
      }

      setResult(data);
      notify(`Processed ${data.total_batches} batches successfully.`);
    } catch (error) {
      notify(error instanceof Error ? error.message : "Batch analysis failed.", "error");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="dl-stack">
      <div className="dl-panel dl-hero">
        <div className="dl-eyebrow">Batch Pipeline</div>
        <h2 className="dl-section-title">Run a full PDF review in one go</h2>
        <p className="dl-section-copy">
          Upload a document and the backend will split it into batches, analyze each section, and generate
          a validated final report.
        </p>

        <FileDrop
          label="Drop a PDF for batch analysis"
          hint="Click or drag a PDF here"
          file={file}
          onPick={setFile}
        />

        <div className="dl-actions">
          <button className="dl-button dl-button-primary" onClick={runBatch} disabled={!file || loading}>
            {loading ? "Analyzing..." : "Run Full Batch Analysis"}
          </button>
          <button
            className="dl-button dl-button-ghost"
            onClick={() => {
              setFile(null);
              setResult(null);
            }}
            disabled={loading}
          >
            Clear
          </button>
        </div>
      </div>

      {result && (
        <>
          <div className="dl-grid dl-grid-metrics">
            <div className="dl-panel dl-metric">
              <span className="dl-metric-label">Document</span>
              <strong>{result.filename}</strong>
            </div>
            <div className="dl-panel dl-metric">
              <span className="dl-metric-label">Total Chunks</span>
              <strong>{result.total_chunks}</strong>
            </div>
            <div className="dl-panel dl-metric">
              <span className="dl-metric-label">Total Batches</span>
              <strong>{result.total_batches}</strong>
            </div>
          </div>

          <div className="dl-panel">
            <div className="dl-panel-header">
              <div>
                <div className="dl-eyebrow">Validated Output</div>
                <h3 className="dl-card-title">Final Summary</h3>
              </div>
            </div>
            <pre className="dl-pre">{result.final_report}</pre>
          </div>

          <div className="dl-panel">
            <div className="dl-panel-header">
              <div>
                <div className="dl-eyebrow">Detailed Passes</div>
                <h3 className="dl-card-title">Batch Summaries</h3>
              </div>
            </div>
            <div className="dl-stack">
              {result.batch_summaries.map((summary, index) => (
                <details key={index} className="dl-disclosure">
                  <summary>Batch {index + 1}</summary>
                  <pre className="dl-pre">{summary}</pre>
                </details>
              ))}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function CompareTab({ notify }: { notify: (message: string, kind?: Toast["kind"]) => void }) {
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
      notify("Comparison finished.");
    } catch (error) {
      notify(error instanceof Error ? error.message : "Compare failed.", "error");
    } finally {
      setLoading(false);
    }
  };

  return (
    <section className="dl-stack">
      <div className="dl-panel">
        <div className="dl-eyebrow">Document Comparison</div>
        <h2 className="dl-section-title">Compare structure across two PDFs</h2>
        <p className="dl-section-copy">
          This view highlights common sections and anomalies returned by the backend compare endpoint.
        </p>

        <div className="dl-grid dl-grid-compare">
          <FileDrop
            label="Select the first PDF"
            hint="Upload document A"
            file={files[0]}
            onPick={(file) => setFileAt(0, file)}
          />
          <FileDrop
            label="Select the second PDF"
            hint="Upload document B"
            file={files[1]}
            onPick={(file) => setFileAt(1, file)}
          />
        </div>

        <div className="dl-actions">
          <button className="dl-button dl-button-primary" onClick={compare} disabled={!files[0] || !files[1] || loading}>
            {loading ? "Comparing..." : "Compare PDFs"}
          </button>
          <button className="dl-button dl-button-ghost" onClick={() => setFiles([null, null])} disabled={loading}>
            Reset
          </button>
        </div>
      </div>

      {result && (
        <div className="dl-grid dl-grid-compare-results">
          <div className="dl-panel">
            <div className="dl-eyebrow">Common Sections</div>
            <h3 className="dl-card-title">Shared across documents</h3>
            {result.common_sections?.length ? (
              <ul className="dl-list">
                {result.common_sections.map((section) => (
                  <li key={section}>{section}</li>
                ))}
              </ul>
            ) : (
              <p className="dl-muted">No common sections were returned.</p>
            )}
          </div>

          <div className="dl-panel">
            <div className="dl-eyebrow">Anomalies</div>
            <h3 className="dl-card-title">Unique sections by file</h3>
            {result.anomalies?.length ? (
              <div className="dl-stack">
                {result.anomalies.map((entry) => (
                  <div key={entry.doc_index} className="dl-anomaly">
                    <strong>Document {entry.doc_index + 1}</strong>
                    <ul className="dl-list">
                      {entry.unique_sections.map((section) => (
                        <li key={section}>{section}</li>
                      ))}
                    </ul>
                  </div>
                ))}
              </div>
            ) : (
              <p className="dl-muted">No anomalies were reported.</p>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

function HistoryTab({ notify, active }: { notify: (message: string, kind?: Toast["kind"]) => void; active: boolean }) {
  const [items, setItems] = useState<HistoryItem[]>([]);
  const [expandedId, setExpandedId] = useState<number | null>(null);
  const [details, setDetails] = useState<Record<number, HistoryDetail>>({});
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    if (!active) return;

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

    void load();
  }, [active]);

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
    <section className="dl-stack">
      <div className="dl-panel">
        <div className="dl-panel-header">
          <div>
            <div className="dl-eyebrow">Local Database</div>
            <h2 className="dl-section-title">Saved Analysis History</h2>
          </div>
          <span className="dl-muted">{loading ? "Refreshing..." : `${items.length} items`}</span>
        </div>
      </div>

      {items.length === 0 && !loading ? (
        <div className="dl-panel">
          <p className="dl-muted">No saved history yet. Run a batch analysis first.</p>
        </div>
      ) : null}

      {items.map((item) => {
        const detail = details[item.id];
        const expanded = expandedId === item.id;

        return (
          <div key={item.id} className="dl-panel">
            <div className="dl-panel-header">
              <div>
                <h3 className="dl-card-title">{item.filename}</h3>
                <p className="dl-muted">
                  {new Date(item.timestamp).toLocaleString()} · {item.total_batches} batches · {item.total_chunks} chunks
                </p>
              </div>
              <div className="dl-actions">
                <button className="dl-button dl-button-ghost" onClick={() => void toggle(item.id)}>
                  {expanded ? "Hide" : "View"}
                </button>
                <button className="dl-button dl-button-danger" onClick={() => void remove(item.id)}>
                  Delete
                </button>
              </div>
            </div>

            {expanded && (
              <div className="dl-stack">
                {detail ? (
                  <>
                    <div className="dl-subpanel">
                      <div className="dl-eyebrow">Final Report</div>
                      <pre className="dl-pre">{detail.final_report}</pre>
                    </div>

                    <div className="dl-subpanel">
                      <div className="dl-eyebrow">Batch Summaries</div>
                      <div className="dl-stack">
                        {detail.batch_summaries.map((summary, index) => (
                          <details key={index} className="dl-disclosure">
                            <summary>Batch {index + 1}</summary>
                            <pre className="dl-pre">{summary}</pre>
                          </details>
                        ))}
                      </div>
                    </div>
                  </>
                ) : (
                  <p className="dl-muted">Loading record...</p>
                )}
              </div>
            )}
          </div>
        );
      })}
    </section>
  );
}

export default function DocLensApp() {
  const [theme, setTheme] = useState<Theme>(getPreferredTheme);
  const [tab, setTab] = useState<TabId>("batch");
  const { toasts, push } = useToasts();

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    window.localStorage.setItem(THEME_KEY, theme);
  }, [theme]);

  const statusText = useMemo(() => {
    if (tab === "batch") return "Batch mode ready";
    if (tab === "compare") return "Compare mode ready";
    return "History mode ready";
  }, [tab]);

  return (
    <div className="dl-shell">
      <ToastStack toasts={toasts} />

      <header className="dl-topbar">
        <div>
          <div className="dl-brand-row">
            <div className="dl-brand-badge">DL</div>
            <div>
              <div className="dl-brand-title">DocLens</div>
              <div className="dl-brand-subtitle">Local AI document intelligence workspace</div>
            </div>
          </div>
        </div>

        <div className="dl-topbar-actions">
          <button
            className="dl-theme-toggle"
            type="button"
            onClick={() => setTheme((current) => (current === "dark" ? "light" : "dark"))}
          >
            <span className="dl-theme-orb">{theme === "dark" ? "☀" : "☾"}</span>
            {theme === "dark" ? "Light mode" : "Dark mode"}
          </button>
          <div className="dl-status-pill">{statusText}</div>
        </div>
      </header>

      <section className="dl-hero-panel">
        <div className="dl-eyebrow">Izone Frontend</div>
        <h1 className="dl-hero-title">Dark-first document analysis dashboard</h1>
        <p className="dl-hero-copy">
          Upload PDFs, run batch intelligence, compare documents, and review saved analysis history with a
          cleaner interface built around your FastAPI + Ollama backend.
        </p>
      </section>

      <nav className="dl-tabbar" aria-label="Primary">
        {[
          { id: "batch", label: "Batch Analysis" },
          { id: "compare", label: "Compare PDFs" },
          { id: "history", label: "History" },
        ].map((item) => (
          <button
            key={item.id}
            className={`dl-tab${tab === item.id ? " is-active" : ""}`}
            onClick={() => setTab(item.id as TabId)}
            type="button"
          >
            {item.label}
          </button>
        ))}
      </nav>

      <main className="dl-main">
        {tab === "batch" ? <BatchTab notify={push} /> : null}
        {tab === "compare" ? <CompareTab notify={push} /> : null}
        {tab === "history" ? <HistoryTab notify={push} active={tab === "history"} /> : null}
      </main>
    </div>
  );
}
