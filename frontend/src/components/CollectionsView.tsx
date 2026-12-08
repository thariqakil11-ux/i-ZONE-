import { useState } from "react";
import {
  Check,
  Edit3,
  FolderPlus,
  MessageSquare,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import type { CollectionItem, DocumentItem } from "../types";

interface CollectionsViewProps {
  collections: CollectionItem[];
  docs: DocumentItem[];
  onRefresh: () => Promise<void>;
  onStartChatWithCollection: (collectionId: string) => void;
  notify: (msg: string, kind?: "ok" | "error") => void;
}

export default function CollectionsView({
  collections,
  docs,
  onRefresh,
  onStartChatWithCollection,
  notify,
}: CollectionsViewProps) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");

  const handleCreate = async () => {
    if (!name.trim()) return;
    try {
      await api.createCollection(name.trim(), description.trim());
      setName("");
      setDescription("");
      notify("Collection created.");
      await onRefresh();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not create collection.", "error");
    }
  };

  const handleRename = async (cid: string) => {
    if (!editName.trim()) return;
    try {
      await api.updateCollection(cid, editName.trim());
      setEditingId(null);
      notify("Collection renamed.");
      await onRefresh();
    } catch {
      notify("Failed to rename collection.", "error");
    }
  };

  const handleDelete = async (cid: string) => {
    try {
      await api.deleteCollection(cid);
      notify("Collection deleted.");
      await onRefresh();
    } catch {
      notify("Failed to delete collection.", "error");
    }
  };

  const toggleMembership = async (cid: string, docId: string, attached: boolean) => {
    try {
      if (attached) {
        await api.removeDocFromCollection(cid, docId);
      } else {
        await api.attachDocToCollection(cid, docId);
      }
      await onRefresh();
    } catch {
      notify("Failed to update collection membership.", "error");
    }
  };

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div>
        <div className="text-[11px] font-semibold uppercase tracking-widest text-[#F5D061]">
          Knowledge Organization
        </div>
        <h1 className="text-xl font-bold text-white">Collections</h1>
      </div>

      {/* Create Collection */}
      <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 space-y-3 shadow-md">
        <div className="text-sm font-semibold text-white flex items-center gap-2">
          <FolderPlus className="w-4 h-4 text-[#F5D061]" />
          New Knowledge Collection
        </div>
        <div className="flex flex-wrap gap-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Collection name (e.g., Q4 Engineering Docs)"
            className="flex-1 min-w-[220px] rounded-lg bg-[#040B17] border border-[#1A365D] focus:border-[#14B8A6] focus:outline-none px-3 py-2 text-sm text-white"
          />
          <input
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Optional description"
            className="flex-1 min-w-[220px] rounded-lg bg-[#040B17] border border-[#1A365D] focus:border-[#14B8A6] focus:outline-none px-3 py-2 text-sm text-white"
          />
          <button
            type="button"
            onClick={() => void handleCreate()}
            disabled={!name.trim()}
            className="px-4 py-2 rounded-lg bg-[#14B8A6] hover:bg-[#2DD4BF] disabled:opacity-40 text-[#040B17] text-sm font-semibold inline-flex items-center gap-1.5 cursor-pointer"
          >
            <Plus className="w-4 h-4" />
            Create
          </button>
        </div>
      </div>

      {/* Collections Grid */}
      {collections.length === 0 ? (
        <div className="rounded-xl border border-[#1A365D] bg-[#0B1B36]/60 p-10 text-center text-sm text-slate-400">
          No collections created yet. Group related documents into collections for focused multi-document chat.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {collections.map((col) => {
            const memberSet = new Set(col.document_ids);
            return (
              <div
                key={col.collection_id}
                className="rounded-xl border border-[#1A365D] bg-[#0B1B36] p-5 space-y-4 flex flex-col shadow-md"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    {editingId === col.collection_id ? (
                      <div className="flex items-center gap-1.5">
                        <input
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="flex-1 rounded bg-[#040B17] border border-[#1A365D] px-2 py-1 text-sm text-white"
                          autoFocus
                        />
                        <button
                          type="button"
                          onClick={() => void handleRename(col.collection_id)}
                          className="p-1 text-[#2DD4BF] cursor-pointer"
                        >
                          <Check className="w-4 h-4" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingId(null)}
                          className="p-1 text-slate-400 cursor-pointer"
                        >
                          <X className="w-4 h-4" />
                        </button>
                      </div>
                    ) : (
                      <h3 className="text-base font-semibold text-white truncate">{col.name}</h3>
                    )}
                    {col.description && (
                      <p className="text-xs text-slate-400 mt-0.5">{col.description}</p>
                    )}
                    <div className="text-xs text-[#2DD4BF] mt-1">
                      {col.document_count} document(s)
                    </div>
                  </div>

                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => onStartChatWithCollection(col.collection_id)}
                      disabled={col.document_count === 0}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-[#14B8A6]/20 hover:bg-[#14B8A6]/35 disabled:opacity-40 text-[#2DD4BF] text-xs font-semibold cursor-pointer"
                    >
                      <MessageSquare className="w-3.5 h-3.5" />
                      Chat
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(col.collection_id);
                        setEditName(col.name);
                      }}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-[#F5D061] hover:bg-[#0E2244] cursor-pointer"
                    >
                      <Edit3 className="w-4 h-4" />
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDelete(col.collection_id)}
                      className="p-1.5 rounded-lg text-slate-400 hover:text-red-400 hover:bg-[#0E2244] cursor-pointer"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                <div className="space-y-1.5 border-t border-[#1A365D] pt-3 max-h-44 overflow-y-auto">
                  <div className="text-[11px] uppercase tracking-wider text-[#F5D061]/85 font-semibold">
                    Documents in Collection
                  </div>
                  {docs.length === 0 ? (
                    <div className="text-xs text-slate-500">No documents uploaded yet.</div>
                  ) : (
                    docs.map((d) => {
                      const attached = memberSet.has(d.document_id);
                      return (
                        <label
                          key={d.document_id}
                          className="flex items-center gap-2 text-xs text-slate-300 hover:text-white cursor-pointer py-0.5"
                        >
                          <input
                            type="checkbox"
                            checked={attached}
                            onChange={() =>
                              void toggleMembership(col.collection_id, d.document_id, attached)
                            }
                            className="accent-[#14B8A6]"
                          />
                          <span className="truncate">{d.filename}</span>
                        </label>
                      );
                    })
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
