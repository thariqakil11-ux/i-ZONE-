import { useEffect, useMemo, useState } from "react";
import Markdown from "react-markdown";
import {
  CheckSquare,
  CopyCheck,
  Download,
  FolderPlus,
  Layers,
  Loader2,
  Search,
  Sparkles,
  Square,
  Tag,
  Trash2,
} from "lucide-react";

const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

type DocMetadata = {
  tags: string[];
  category: string;
  author: string;
  workspace: string;
  notes: string;
};

type RegistryDoc = {
  document_id: string;
  filename: string;
  created_at: string;
  total_chunks: number;
  has_report: boolean;
  metadata: DocMetadata;
  collection_ids: string[];
};

type CollectionItem = {
  collection_id: string;
  name: string;
  description: string;
  workspace: string;
  document_ids: string[];
  document_count: number;
};

type DuplicatePair = {
  doc_a: { document_id: string; filename: string; total_chunks: number };
  doc_b: { document_id: string; filename: string; total_chunks: number };
  similarity: number;
  match_type: "exact_duplicate" | "near_duplicate";
};

type MultiSearchEvidence = {
  document_id: string;
  source: string;
  page: number;
  section?: string;
  snippet: string;
  strength: string;
  score: number;
};

type ConsolidatedBundle = {
  document_ids: string[];
  filenames: string[];
  report_type: string;
  generated_at: string;
  report_text: string;
  consolidated_structured: Record<string, Array<Record<string, unknown>>>;
};

export default function OperationsView({
  notify,
}: {
  notify: (message: string, kind?: "ok" | "error") => void;
}) {
  const [docs, setDocs] = useState<RegistryDoc[]>([]);
  const [collections, setCollections] = useState<CollectionItem[]>([]);
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  // Metadata filters
  const [metaQuery, setMetaQuery] = useState("");
  const [filterWorkspace, setFilterWorkspace] = useState("");
  const [filterCollection, setFilterCollection] = useState("");
  const [filterTag, setFilterTag] = useState("");

  // Collection creation
  const [newColName, setNewColName] = useState("");
  const [newColWorkspace, setNewColWorkspace] = useState("Default");
  const [newColDesc, setNewColDesc] = useState("");

  // Metadata editor
  const [editingDocId, setEditingDocId] = useState<string | null>(null);
  const [editTags, setEditTags] = useState("");
  const [editCategory, setEditCategory] = useState("");
  const [editAuthor, setEditAuthor] = useState("");
  const [editWorkspace, setEditWorkspace] = useState("Default");
  const [editNotes, setEditNotes] = useState("");

  // Multi-doc query
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [multiAnswer, setMultiAnswer] = useState<{
    results: string;
    confidence: string;
    insufficient_evidence: boolean;
    evidence: MultiSearchEvidence[];
  } | null>(null);

  // Consolidated report
  const [reportType, setReportType] = useState<"executive" | "risk" | "compliance">("executive");
  const [generatingReport, setGeneratingReport] = useState(false);
  const [consolidated, setConsolidated] = useState<ConsolidatedBundle | null>(null);

  // Duplicate detection
  const [scanningDupes, setScanningDupes] = useState(false);
  const [duplicates, setDuplicates] = useState<DuplicatePair[] | null>(null);

  const loadAll = async () => {
    try {
      const params = new URLSearchParams();
      if (metaQuery.trim()) params.set("q", metaQuery.trim());
      if (filterWorkspace.trim()) params.set("workspace", filterWorkspace.trim());
      if (filterCollection) params.set("collection_id", filterCollection);
      if (filterTag.trim()) params.set("tag", filterTag.trim());

      const [docsRes, colsRes] = await Promise.all([
        fetch(`${API}/documents/search-metadata?${params.toString()}`),
        fetch(`${API}/collections`),
      ]);
      const docsJson = (await docsRes.json()) as { documents?: RegistryDoc[] };
      const colsJson = (await colsRes.json()) as { collections?: CollectionItem[] };
      setDocs(docsJson.documents || []);
      setCollections(colsJson.collections || []);
    } catch {
      notify("Failed to load workspace documents.", "error");
    }
  };

  useEffect(() => {
    void loadAll();
  }, [filterWorkspace, filterCollection]);

  const workspaces = useMemo(() => {
    const set = new Set<string>(["Default"]);
    docs.forEach((d) => set.add(d.metadata.workspace || "Default"));
    collections.forEach((c) => set.add(c.workspace || "Default"));
    return Array.from(set);
  }, [docs, collections]);

  const toggleSelect = (id: string) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  const selectAllVisible = () => {
    if (selectedIds.length === docs.length) {
      setSelectedIds([]);
    } else {
      setSelectedIds(docs.map((d) => d.document_id));
    }
  };

  const handleCreateCollection = async () => {
    if (!newColName.trim()) return;
    try {
      const res = await fetch(`${API}/collections`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name: newColName.trim(),
          workspace: newColWorkspace.trim() || "Default",
          description: newColDesc.trim(),
        }),
      });
      if (!res.ok) throw new Error("Could not create collection");
      setNewColName("");
      setNewColDesc("");
      notify("Collection created.");
      await loadAll();
    } catch {
      notify("Failed to create collection.", "error");
    }
  };

  const handleDeleteCollection = async (cid: string) => {
    try {
      await fetch(`${API}/collections/${encodeURIComponent(cid)}`, { method: "DELETE" });
      if (filterCollection === cid) setFilterCollection("");
      notify("Collection removed.");
      await loadAll();
    } catch {
      notify("Failed to remove collection.", "error");
    }
  };

  const handleAssignToCollection = async (cid: string) => {
    if (selectedIds.length === 0) {
      notify("Select one or more documents first.", "error");
      return;
    }
    try {
      await Promise.all(
        selectedIds.map((did) =>
          fetch(`${API}/collections/${encodeURIComponent(cid)}/documents`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ document_id: did }),
          })
        )
      );
      notify(`Added ${selectedIds.length} document(s) to collection.`);
      await loadAll();
    } catch {
      notify("Could not assign documents.", "error");
    }
  };

  const openMetadataEditor = (doc: RegistryDoc) => {
    setEditingDocId(doc.document_id);
    setEditTags((doc.metadata.tags || []).join(", "));
    setEditCategory(doc.metadata.category || "");
    setEditAuthor(doc.metadata.author || "");
    setEditWorkspace(doc.metadata.workspace || "Default");
    setEditNotes(doc.metadata.notes || "");
  };

  const saveMetadata = async () => {
    if (!editingDocId) return;
    try {
      const res = await fetch(`${API}/documents/${encodeURIComponent(editingDocId)}/metadata`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          tags: editTags.split(",").map((t) => t.trim()).filter(Boolean),
          category: editCategory,
          author: editAuthor,
          workspace: editWorkspace || "Default",
          notes: editNotes,
        }),
      });
      if (!res.ok) throw new Error("Save failed");
      setEditingDocId(null);
      notify("Metadata updated.");
      await loadAll();
    } catch {
      notify("Could not update metadata.", "error");
    }
  };

  const runMultiSearch = async () => {
    if (selectedIds.length === 0 || !query.trim()) {
      notify("Select documents and enter a question.", "error");
      return;
    }
    setSearching(true);
    setMultiAnswer(null);
    try {
      const res = await fetch(`${API}/documents/multi-search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ document_ids: selectedIds, query: query.trim(), top_k: 6 }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Search failed");
      setMultiAnswer(data);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Multi-document search failed.", "error");
    } finally {
      setSearching(false);
    }
  };

  const runConsolidatedReport = async () => {
    if (selectedIds.length === 0) {
      notify("Select one or more documents.", "error");
      return;
    }
    setGeneratingReport(true);
    setConsolidated(null);
    try {
      const res = await fetch(`${API}/documents/consolidated-report`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          document_ids: selectedIds,
          report_type: reportType,
          export_format: "json",
        }),
      });
      const data = await res.json();
      if (!res.ok || data.error) throw new Error(data.error || "Report failed");
      setConsolidated(data);
    } catch (err) {
      notify(err instanceof Error ? err.message : "Consolidated report failed.", "error");
    } finally {
      setGeneratingReport(false);
    }
  };

  const exportConsolidated = async (fmt: "pdf" | "docx" | "xlsx" | "md" | "json") => {
    if (selectedIds.length === 0) return;
    try {
      const res = await fetch(`${API}/documents/consolidated-report`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          document_ids: selectedIds,
          report_type: reportType,
          export_format: fmt,
        }),
      });
      if (!res.ok) throw new Error("Export failed");
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = fmt === "xlsx" ? "izone-consolidated-findings.xlsx" : `izone-consolidated-${reportType}.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
      notify(`Exported consolidated ${fmt.toUpperCase()} deliverable.`);
    } catch {
      notify("Export failed.", "error");
    }
  };

  const runDuplicateScan = async () => {
    setScanningDupes(true);
    try {
      const res = await fetch(`${API}/documents/duplicates?threshold=0.75`);
      const data = (await res.json()) as { duplicate_pairs?: DuplicatePair[] };
      setDuplicates(data.duplicate_pairs || []);
      notify(`Scan complete: ${(data.duplicate_pairs || []).length} duplicate/near-duplicate pair(s).`);
    } catch {
      notify("Duplicate scan failed.", "error");
    } finally {
      setScanningDupes(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="rounded-xl bg-gradient-to-r from-[#0B1B36] via-[#0E2244] to-[#0B1B36] border border-[#1A365D] p-6 flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-full bg-[#14B8A6]/10 border border-[#14B8A6]/30 text-[#2DD4BF] text-xs font-medium mb-2">
            <Layers className="w-3.5 h-3.5" />
            Workspaces & Multi-Document Operations
          </div>
          <h2 className="text-xl font-bold text-white">Structured Cross-Document Intelligence</h2>
          <p className="text-sm text-slate-300 mt-1">
            Organize collections, search metadata, detect duplicates, query across separate document indexes, and export consolidated findings.
          </p>
        </div>
        <button
          type="button"
          onClick={runDuplicateScan}
          disabled={scanningDupes}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] text-[#F5D061] border border-[#D4AF37]/40 text-xs font-semibold cursor-pointer disabled:opacity-50 shrink-0"
        >
          {scanningDupes ? <Loader2 className="w-4 h-4 animate-spin" /> : <CopyCheck className="w-4 h-4" />}
          Scan for Duplicates
        </button>
      </div>

      {/* Duplicate Results */}
      {duplicates !== null && (
        <div className="rounded-xl bg-[#0B1B36] border border-[#1A365D] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Duplicate & Near-Duplicate Detection ({duplicates.length} pair{duplicates.length === 1 ? "" : "s"})
            </h3>
            <button
              type="button"
              onClick={() => setDuplicates(null)}
              className="text-xs text-slate-400 hover:text-white cursor-pointer"
            >
              Dismiss
            </button>
          </div>
          {duplicates.length === 0 ? (
            <p className="text-xs text-slate-400">No exact or near-duplicate documents detected above 75% similarity.</p>
          ) : (
            <div className="grid gap-2.5">
              {duplicates.map((pair, idx) => (
                <div
                  key={`${pair.doc_a.document_id}-${pair.doc_b.document_id}-${idx}`}
                  className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-lg bg-[#08162C] border border-[#1A365D] px-4 py-3 text-xs"
                >
                  <div className="text-slate-200">
                    <span className="font-semibold text-white">{pair.doc_a.filename}</span>
                    <span className="mx-2 text-slate-500">↔</span>
                    <span className="font-semibold text-white">{pair.doc_b.filename}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span
                      className={`px-2 py-0.5 rounded-full font-medium ${
                        pair.match_type === "exact_duplicate"
                          ? "bg-rose-500/20 text-rose-300 border border-rose-500/40"
                          : "bg-amber-500/20 text-amber-300 border border-amber-500/40"
                      }`}
                    >
                      {pair.match_type === "exact_duplicate" ? "Exact Duplicate" : "Near Duplicate"} ·{" "}
                      {Math.round(pair.similarity * 100)}%
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Left: Collections & Metadata Search + Document Selector */}
        <div className="lg:col-span-5 space-y-5">
          {/* Collections / Workspaces */}
          <div className="rounded-xl bg-[#0B1B36] border border-[#1A365D] p-5 space-y-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-white">
              <FolderPlus className="w-4 h-4 text-[#2DD4BF]" />
              Collections & Project Workspaces
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <input
                value={newColName}
                onChange={(e) => setNewColName(e.target.value)}
                placeholder="Collection name"
                className="rounded-lg bg-[#08162C] border border-[#1A365D] px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-[#14B8A6]"
              />
              <input
                value={newColWorkspace}
                onChange={(e) => setNewColWorkspace(e.target.value)}
                placeholder="Workspace (e.g. Legal)"
                className="rounded-lg bg-[#08162C] border border-[#1A365D] px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-[#14B8A6]"
              />
            </div>
            <div className="flex gap-2">
              <input
                value={newColDesc}
                onChange={(e) => setNewColDesc(e.target.value)}
                placeholder="Optional description"
                className="flex-1 rounded-lg bg-[#08162C] border border-[#1A365D] px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-[#14B8A6]"
              />
              <button
                type="button"
                onClick={handleCreateCollection}
                className="px-3.5 py-2 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] text-white text-xs font-semibold cursor-pointer"
              >
                Create
              </button>
            </div>

            {collections.length > 0 && (
              <div className="space-y-2 max-h-44 overflow-y-auto pr-1">
                {collections.map((c) => (
                  <div
                    key={c.collection_id}
                    className={`flex items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs ${
                      filterCollection === c.collection_id
                        ? "bg-[#14B8A6]/15 border-[#14B8A6]/50 text-white"
                        : "bg-[#08162C] border-[#1A365D] text-slate-300"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() =>
                        setFilterCollection(filterCollection === c.collection_id ? "" : c.collection_id)
                      }
                      className="text-left flex-1 min-w-0 cursor-pointer"
                    >
                      <div className="font-semibold truncate">
                        {c.name}{" "}
                        <span className="text-[10px] text-[#2DD4BF] font-normal">[{c.workspace}]</span>
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {c.document_count} doc{c.document_count === 1 ? "" : "s"}
                        {c.description ? ` · ${c.description}` : ""}
                      </div>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleAssignToCollection(c.collection_id)}
                      className="px-2 py-1 rounded bg-[#0E2244] hover:bg-[#15315E] text-[#2DD4BF] border border-[#1A365D] cursor-pointer"
                      title="Add selected documents to this collection"
                    >
                      + Add Selected
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteCollection(c.collection_id)}
                      className="p-1 text-slate-400 hover:text-rose-400 cursor-pointer"
                      title="Delete collection"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Metadata Search & Multi-Doc Selector */}
          <div className="rounded-xl bg-[#0B1B36] border border-[#1A365D] p-5 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold text-white">
                <Tag className="w-4 h-4 text-[#F5D061]" />
                Metadata Search & Selection ({selectedIds.length} selected)
              </div>
              <button
                type="button"
                onClick={selectAllVisible}
                className="text-xs text-[#2DD4BF] hover:underline cursor-pointer"
              >
                {selectedIds.length === docs.length && docs.length > 0 ? "Clear" : "Select All"}
              </button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <input
                value={metaQuery}
                onChange={(e) => setMetaQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void loadAll()}
                placeholder="Search filename, entity, notes..."
                className="sm:col-span-2 rounded-lg bg-[#08162C] border border-[#1A365D] px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-[#14B8A6]"
              />
              <button
                type="button"
                onClick={() => void loadAll()}
                className="px-3 py-2 rounded-lg bg-[#0E2244] hover:bg-[#15315E] text-white text-xs font-medium border border-[#1A365D] cursor-pointer"
              >
                Filter
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <select
                value={filterWorkspace}
                onChange={(e) => setFilterWorkspace(e.target.value)}
                className="rounded-lg bg-[#08162C] border border-[#1A365D] px-2.5 py-1.5 text-xs text-slate-200"
              >
                <option value="">All Workspaces</option>
                {workspaces.map((ws) => (
                  <option key={ws} value={ws}>
                    {ws}
                  </option>
                ))}
              </select>
              <input
                value={filterTag}
                onChange={(e) => setFilterTag(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void loadAll()}
                placeholder="Filter by tag..."
                className="rounded-lg bg-[#08162C] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white placeholder-slate-500"
              />
            </div>

            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {docs.length === 0 ? (
                <p className="text-xs text-slate-400 py-4 text-center">No matching documents found.</p>
              ) : (
                docs.map((doc) => {
                  const checked = selectedIds.includes(doc.document_id);
                  return (
                    <div
                      key={doc.document_id}
                      className={`rounded-lg border p-3 transition-colors ${
                        checked
                          ? "bg-[#1D4ED8]/15 border-[#3B82F6]/50"
                          : "bg-[#08162C] border-[#1A365D]"
                      }`}
                    >
                      <div className="flex items-start gap-2.5">
                        <button
                          type="button"
                          onClick={() => toggleSelect(doc.document_id)}
                          className="mt-0.5 text-[#2DD4BF] cursor-pointer"
                        >
                          {checked ? <CheckSquare className="w-4 h-4" /> : <Square className="w-4 h-4 text-slate-500" />}
                        </button>
                        <div className="flex-1 min-w-0">
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-semibold text-white truncate">{doc.filename}</span>
                            <button
                              type="button"
                              onClick={() => openMetadataEditor(doc)}
                              className="text-[11px] text-[#F5D061] hover:underline shrink-0 cursor-pointer"
                            >
                              Edit Meta
                            </button>
                          </div>
                          <div className="text-[11px] text-slate-400 mt-0.5">
                            Workspace: {doc.metadata.workspace || "Default"} · {doc.total_chunks} chunks
                            {doc.metadata.category ? ` · ${doc.metadata.category}` : ""}
                          </div>
                          {doc.metadata.tags?.length > 0 && (
                            <div className="flex flex-wrap gap-1 mt-1.5">
                              {doc.metadata.tags.map((t) => (
                                <span
                                  key={t}
                                  className="px-1.5 py-0.5 rounded bg-[#0E2244] border border-[#1A365D] text-[10px] text-[#2DD4BF]"
                                >
                                  #{t}
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>

            {editingDocId && (
              <div className="rounded-lg bg-[#08162C] border border-[#14B8A6]/40 p-3 space-y-2">
                <div className="text-xs font-semibold text-[#2DD4BF]">Edit Document Metadata</div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    value={editWorkspace}
                    onChange={(e) => setEditWorkspace(e.target.value)}
                    placeholder="Workspace"
                    className="rounded bg-[#0B1B36] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white"
                  />
                  <input
                    value={editCategory}
                    onChange={(e) => setEditCategory(e.target.value)}
                    placeholder="Category (e.g. Contract)"
                    className="rounded bg-[#0B1B36] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white"
                  />
                  <input
                    value={editAuthor}
                    onChange={(e) => setEditAuthor(e.target.value)}
                    placeholder="Author / Owner"
                    className="rounded bg-[#0B1B36] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white"
                  />
                  <input
                    value={editTags}
                    onChange={(e) => setEditTags(e.target.value)}
                    placeholder="Tags (comma-separated)"
                    className="rounded bg-[#0B1B36] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white"
                  />
                </div>
                <input
                  value={editNotes}
                  onChange={(e) => setEditNotes(e.target.value)}
                  placeholder="Notes"
                  className="w-full rounded bg-[#0B1B36] border border-[#1A365D] px-2.5 py-1.5 text-xs text-white"
                />
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setEditingDocId(null)}
                    className="px-2.5 py-1 rounded text-xs text-slate-400 hover:text-white cursor-pointer"
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    onClick={saveMetadata}
                    className="px-3 py-1 rounded bg-[#14B8A6] text-[#071326] text-xs font-semibold cursor-pointer"
                  >
                    Save
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Right: Multi-Document Q&A + Consolidated Report & Export */}
        <div className="lg:col-span-7 space-y-5">
          {/* Multi-Document Question Answering */}
          <div className="rounded-xl bg-[#0B1B36] border border-[#1A365D] p-5 space-y-4">
            <div>
              <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                <Search className="w-4 h-4 text-[#2DD4BF]" />
                Cross-Document Question Answering (Separate Indexes)
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                Queries each selected document&apos;s own FAISS + BM25 index and synthesizes cited findings.
              </p>
            </div>
            <div className="flex gap-2">
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && void runMultiSearch()}
                placeholder="Ask a structured question across selected documents..."
                className="flex-1 rounded-lg bg-[#08162C] border border-[#1A365D] px-3.5 py-2.5 text-sm text-white placeholder-slate-500 focus:outline-none focus:border-[#14B8A6]"
              />
              <button
                type="button"
                onClick={runMultiSearch}
                disabled={searching || selectedIds.length === 0}
                className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-[#1D4ED8] hover:bg-[#2563EB] text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
              >
                {searching ? <Loader2 className="w-4 h-4 animate-spin" /> : <Sparkles className="w-4 h-4" />}
                Ask Selected ({selectedIds.length})
              </button>
            </div>

            {multiAnswer && (
              <div className="rounded-lg bg-[#08162C] border border-[#1A365D] p-4 space-y-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-semibold text-[#2DD4BF]">Cross-Document Synthesis</span>
                  <span className="px-2 py-0.5 rounded-full bg-[#0E2244] border border-[#1A365D] text-slate-300">
                    {multiAnswer.confidence}
                  </span>
                </div>
                <div className="prose prose-invert prose-sm max-w-none text-slate-200">
                  <Markdown>{multiAnswer.results}</Markdown>
                </div>
                {multiAnswer.evidence.length > 0 && (
                  <div className="space-y-2 pt-2 border-t border-[#1A365D]">
                    <div className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                      Source Citations
                    </div>
                    {multiAnswer.evidence.map((ev, i) => (
                      <div key={i} className="rounded bg-[#0B1B36] border border-[#1A365D] p-2.5 text-xs">
                        <div className="flex items-center justify-between text-[#F5D061] font-medium mb-1">
                          <span>
                            {ev.source} · Page {ev.page} ({ev.section || "General"})
                          </span>
                          <span className="text-slate-400">Score {ev.score}</span>
                        </div>
                        <p className="text-slate-300 text-[11px] leading-relaxed">{ev.snippet}</p>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Consolidated Report & Export */}
          <div className="rounded-xl bg-[#0B1B36] border border-[#1A365D] p-5 space-y-4">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div>
                <h3 className="text-sm font-semibold text-white">Consolidated Multi-Document Report & Export</h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Aggregate findings, dates, risks, and obligations across selected documents.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <select
                  value={reportType}
                  onChange={(e) => setReportType(e.target.value as "executive" | "risk" | "compliance")}
                  className="rounded-lg bg-[#08162C] border border-[#1A365D] px-3 py-2 text-xs text-white"
                >
                  <option value="executive">Executive Summary</option>
                  <option value="risk">Risk Assessment</option>
                  <option value="compliance">Compliance Report</option>
                </select>
                <button
                  type="button"
                  onClick={runConsolidatedReport}
                  disabled={generatingReport || selectedIds.length === 0}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-[#14B8A6] hover:bg-[#0D9488] text-[#071326] text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  {generatingReport && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  Generate
                </button>
              </div>
            </div>

            <div className="flex flex-wrap gap-2">
              {(["pdf", "docx", "xlsx", "md", "json"] as const).map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  disabled={selectedIds.length === 0}
                  onClick={() => exportConsolidated(fmt)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] text-xs text-slate-200 disabled:opacity-40 cursor-pointer"
                >
                  <Download className="w-3.5 h-3.5 text-[#2DD4BF]" />
                  Export {fmt.toUpperCase()}
                </button>
              ))}
            </div>

            {consolidated && (
              <div className="rounded-lg bg-[#08162C] border border-[#1A365D] p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                  <span>
                    Sources: <strong className="text-white">{consolidated.filenames.join(", ")}</strong>
                  </span>
                  <span>
                    Dates: {consolidated.consolidated_structured.dates?.length || 0} · Risks:{" "}
                    {consolidated.consolidated_structured.risks?.length || 0} · Obligations:{" "}
                    {consolidated.consolidated_structured.obligations?.length || 0}
                  </span>
                </div>
                <div className="prose prose-invert prose-sm max-w-none text-slate-200">
                  <Markdown>{consolidated.report_text}</Markdown>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
