import { useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Loader2,
  MessageSquare,
  RefreshCw,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { api } from "../api";
import type { CollectionItem, DocumentItem } from "../types";

interface DocumentsViewProps {
  docs: DocumentItem[];
  collections: CollectionItem[];
  onRefresh: () => Promise<void>;
  onStartChatWithDoc: (docId: string) => void;
  notify: (msg: string, kind?: "ok" | "error") => void;
}

const ACTIVE_STATUSES = new Set([
  "Uploaded",
  "Extracting",
  "Chunking",
  "Embedding",
  "Indexing",
]);

export default function DocumentsView({
  docs,
  collections,
  onRefresh,
  onStartChatWithDoc,
  notify,
}: DocumentsViewProps) {
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);

  const hasActiveJobs = docs.some((d) => d.status && ACTIVE_STATUSES.has(d.status));

  useEffect(() => {
    if (!hasActiveJobs) return;
    const timer = window.setInterval(() => {
      void onRefresh();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, onRefresh]);

  const colMap = new Map(collections.map((c) => [c.collection_id, c.name]));

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const files = Array.from(fileList);
    setUploading(true);
    try {
      const res = await api.uploadDocuments(files);
      if (res.accepted.length > 0) {
        notify(`Queued ${res.accepted.length} file(s) for ingestion.`);
      }
      if (res.rejected.length > 0) {
        res.rejected.forEach((r) => notify(`${r.filename}: ${r.error}`, "error"));
      }
      await onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Upload failed.", "error");
    } finally {
      setUploading(false);
    }
  };

  const handleReprocess = async (docId: string) => {
    try {
      await api.reprocessDocument(docId);
      notify("Reprocessing queued.");
      await onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Reprocess failed.", "error");
    }
  };

  const handleDelete = async (docId: string) => {
    try {
      await api.deleteDocument(docId);
      notify("Document deleted.");
      await onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Delete failed.", "error");
    }
  };

  const formatSize = (bytes = 0) => {
    if (!bytes) return "—";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <div className="text-[11px] font-semibold uppercase tracking-widest text-[#F5D061]">
            Document Ingestion
          </div>
          <h1 className="text-xl font-bold text-white">Knowledge Documents</h1>
        </div>
      </div>

      {/* Multi-file Dropzone */}
      <label
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void handleFiles(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center rounded-xl border-2 border-dashed p-8 text-center cursor-pointer transition-all ${
          dragging
            ? "border-[#2DD4BF] bg-[#14B8A6]/10"
            : "border-[#1A365D] bg-[#0B1B36]/80 hover:border-[#14B8A6]/60 hover:bg-[#0E2244]/70"
        }`}
      >
        <input
          type="file"
          multiple
          accept=".pdf,.docx,.txt,.md,.markdown,.csv,.xlsx,.pptx"
          className="hidden"
          onChange={(e) => void handleFiles(e.target.files)}
        />
        {uploading ? (
          <Loader2 className="w-8 h-8 text-[#2DD4BF] animate-spin mb-2" />
        ) : (
          <UploadCloud className="w-8 h-8 text-[#F5D061] mb-2" />
        )}
        <div className="text-sm font-semibold text-white">
          Drop files here or click to upload
        </div>
        <div className="text-xs text-slate-400 mt-1">
          Supports PDF, DOCX, TXT, Markdown, CSV, XLSX, and PPTX (multiple files supported)
        </div>
      </label>

      {/* Document Registry Table */}
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] overflow-hidden shadow-lg">
        <div className="px-5 py-3.5 border-b border-[#1A365D] flex items-center justify-between bg-[#091830]">
          <h2 className="text-sm font-semibold text-white">
            Uploaded Documents ({docs.length})
          </h2>
          <button
            type="button"
            onClick={() => void onRefresh()}
            className="inline-flex items-center gap-1.5 text-xs text-[#2DD4BF] hover:text-[#F5D061] transition-colors cursor-pointer"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            Refresh
          </button>
        </div>

        {docs.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-400">
            No documents uploaded yet. Upload files above to begin indexing.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-[#061021] text-xs uppercase text-[#F5D061]/85">
                <tr>
                  <th className="px-4 py-3">Document</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Units / Chunks</th>
                  <th className="px-4 py-3">Collections</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#1A365D]/70">
                {docs.map((doc) => {
                  const status = doc.status || "Ready";
                  const isReady = status === "Ready";
                  const isFailed = status === "Failed";
                  return (
                    <tr key={doc.document_id} className="hover:bg-[#0E2244]/50 transition-colors">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 font-medium text-white">
                          <FileText className="w-4 h-4 text-[#2DD4BF] shrink-0" />
                          <span className="truncate max-w-[260px]">{doc.filename}</span>
                        </div>
                        <div className="text-xs text-slate-400 mt-0.5">
                          {formatSize(doc.file_size)} ·{" "}
                          {new Date(doc.created_at).toLocaleDateString()}
                        </div>
                      </td>
                      <td className="px-4 py-3 uppercase text-xs font-mono text-[#F5D061]">
                        {doc.file_type || "pdf"}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium ${
                            isReady
                              ? "bg-[#14B8A6]/15 text-[#2DD4BF] border border-[#14B8A6]/40"
                              : isFailed
                              ? "bg-red-500/15 text-red-300 border border-red-500/35"
                              : "bg-[#D4AF37]/15 text-[#F5D061] border border-[#D4AF37]/40"
                          }`}
                          title={doc.error_message || status}
                        >
                          {isReady ? (
                            <CheckCircle2 className="w-3 h-3" />
                          ) : isFailed ? (
                            <AlertCircle className="w-3 h-3" />
                          ) : (
                            <Loader2 className="w-3 h-3 animate-spin" />
                          )}
                          {status}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300">
                        {doc.page_count || "—"} units · {doc.total_chunks} chunks
                      </td>
                      <td className="px-4 py-3">
                        <div className="flex flex-wrap gap-1">
                          {doc.collection_ids.length === 0 ? (
                            <span className="text-xs text-slate-500">None</span>
                          ) : (
                            doc.collection_ids.map((cid) => (
                              <span
                                key={cid}
                                className="px-2 py-0.5 rounded bg-[#0E2244] border border-[#1A365D] text-[11px] text-[#2DD4BF]"
                              >
                                {colMap.get(cid) || cid}
                              </span>
                            ))
                          )}
                        </div>
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {isReady && (
                            <button
                              type="button"
                              onClick={() => onStartChatWithDoc(doc.document_id)}
                              className="p-1.5 rounded-md bg-[#14B8A6]/20 hover:bg-[#14B8A6]/35 text-[#2DD4BF] cursor-pointer"
                              title="Chat with this document"
                            >
                              <MessageSquare className="w-4 h-4" />
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => void handleReprocess(doc.document_id)}
                            className="p-1.5 rounded-md bg-[#0E2244] hover:bg-[#15315E] text-slate-300 hover:text-[#F5D061] cursor-pointer"
                            title="Reprocess"
                          >
                            <RefreshCw className="w-4 h-4" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDelete(doc.document_id)}
                            className="p-1.5 rounded-md bg-[#0E2244] hover:bg-red-900/50 text-slate-400 hover:text-red-300 cursor-pointer"
                            title="Delete"
                          >
                            <Trash2 className="w-4 h-4" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
