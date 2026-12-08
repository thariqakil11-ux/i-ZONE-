import { useEffect, useMemo, useRef, useState } from "react";
import Markdown from "react-markdown";
import {
  BookOpen,
  Check,
  Copy,
  Edit3,
  FileText,
  FolderOpen,
  Layers,
  Loader2,
  MessageSquarePlus,
  RefreshCw,
  Send,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { api } from "../api";
import type {
  CitationItem,
  CollectionItem,
  ConversationItem,
  DocumentItem,
  DocumentPreview,
  MessageItem,
  ScopeType,
} from "../types";

interface ChatViewProps {
  docs: DocumentItem[];
  collections: CollectionItem[];
  conversations: ConversationItem[];
  activeConversationId: string | null;
  selectedModel: string;
  onSelectConversation: (id: string | null) => void;
  onRefreshConversations: () => Promise<void>;
  onNavigateDocs: () => void;
  notify: (msg: string, kind?: "ok" | "error") => void;
}

export default function ChatView({
  docs,
  collections,
  conversations,
  activeConversationId,
  selectedModel,
  onSelectConversation,
  onRefreshConversations,
  onNavigateDocs,
  notify,
}: ChatViewProps) {
  const readyDocs = useMemo(
    () => docs.filter((d) => !d.status || d.status === "Ready"),
    [docs]
  );

  const [messages, setMessages] = useState<MessageItem[]>([]);
  const [scopeType, setScopeType] = useState<ScopeType>("single");
  const [scopeDocIds, setScopeDocIds] = useState<string[]>([]);
  const [scopeCollectionId, setScopeCollectionId] = useState<string>("");
  const [scopePickerOpen, setScopePickerOpen] = useState(false);

  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const [renamingId, setRenamingId] = useState<string | null>(null);
  const [renameText, setRenameText] = useState("");

  const [previewData, setPreviewData] = useState<DocumentPreview | null>(null);
  const [activeCitation, setActiveCitation] = useState<CitationItem | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!activeConversationId && scopeDocIds.length === 0 && readyDocs.length > 0) {
      setScopeType("single");
      setScopeDocIds([readyDocs[0].document_id]);
    }
  }, [activeConversationId, readyDocs, scopeDocIds.length]);

  useEffect(() => {
    if (!activeConversationId) {
      setMessages([]);
      return;
    }
    let cancelled = false;
    api
      .getConversation(activeConversationId)
      .then((conv) => {
        if (cancelled) return;
        setMessages(conv.messages || []);
        setScopeType(conv.scope_type);
        setScopeDocIds(conv.scope_document_ids || []);
        setScopeCollectionId(conv.scope_collection_id || "");
      })
      .catch(() => notify("Failed to load conversation.", "error"));
    return () => {
      cancelled = true;
    };
  }, [activeConversationId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, streamingText]);

  const activeScopeDocs = useMemo(() => {
    if (scopeType === "collection" && scopeCollectionId) {
      const col = collections.find((c) => c.collection_id === scopeCollectionId);
      const ids = new Set(col?.document_ids || []);
      return readyDocs.filter((d) => ids.has(d.document_id));
    }
    const ids = new Set(scopeDocIds);
    return readyDocs.filter((d) => ids.has(d.document_id));
  }, [scopeType, scopeCollectionId, scopeDocIds, collections, readyDocs]);

  const applyScopeUpdate = async (
    nextType: ScopeType,
    nextDocIds: string[],
    nextColId: string
  ) => {
    setScopeType(nextType);
    setScopeDocIds(nextDocIds);
    setScopeCollectionId(nextColId);
    if (activeConversationId) {
      try {
        await api.updateConversation(activeConversationId, {
          scope_type: nextType,
          scope_document_ids: nextDocIds,
          scope_collection_id: nextColId,
        });
        await onRefreshConversations();
        notify("Retrieval scope updated.");
      } catch {
        notify("Failed to update conversation scope.", "error");
      }
    }
  };

  const handleNewConversation = () => {
    onSelectConversation(null);
    setMessages([]);
    setStreamingText("");
    setScopePickerOpen(false);
  };

  const handleSend = async () => {
    const query = input.trim();
    if (!query || streaming) return;

    if (activeScopeDocs.length === 0) {
      notify("Select at least one Ready document or collection first.", "error");
      return;
    }

    setInput("");
    setStreaming(true);
    setStreamingText("");

    let convId = activeConversationId;
    let optimisticId = "";
    try {
      if (!convId) {
        const created = await api.createConversation({
          title: "New Conversation",
          scope_type: scopeType,
          scope_document_ids: scopeDocIds,
          scope_collection_id: scopeCollectionId,
        });
        convId = created.conversation_id;
        onSelectConversation(convId);
      }

      optimisticId = `temp_${Date.now()}`;
      const optimisticUser: MessageItem = {
        message_id: optimisticId,
        conversation_id: convId,
        role: "user",
        content: query,
        insufficient_evidence: false,
        confidence: "",
        model_name: selectedModel,
        latency_ms: 0,
        created_at: new Date().toISOString(),
        citations: [],
      };
      setMessages((prev) => [...prev, optimisticUser]);

      const controller = new AbortController();
      abortRef.current = controller;

      await api.streamMessage(convId, query, {
        model: selectedModel || undefined,
        signal: controller.signal,
        onDelta: (delta) => setStreamingText((prev) => prev + delta),
        onDone: (savedUser, savedAssistant) => {
          setMessages((prev) => [
            ...prev.filter((m) => m.message_id !== optimisticUser.message_id),
            savedUser,
            savedAssistant,
          ]);
          setStreamingText("");
        },
      });
      await onRefreshConversations();
    } catch (err) {
      if (optimisticId) {
        setMessages((prev) => prev.filter((m) => m.message_id !== optimisticId));
      }
      if ((err as Error).name !== "AbortError") {
        notify(err instanceof Error ? err.message : "Failed to generate reply.", "error");
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setStreamingText("");
    }
  };

  const handleStop = () => {
    abortRef.current?.abort();
    setStreaming(false);
  };

  const handleRegenerate = async () => {
    if (!activeConversationId || streaming) return;
    setStreaming(true);
    try {
      const res = await api.regenerateLast(activeConversationId, selectedModel || undefined);
      setMessages((prev) => {
        const withoutLastAssistant =
          prev.length > 0 && prev[prev.length - 1].role === "assistant"
            ? prev.slice(0, -1)
            : prev;
        return [...withoutLastAssistant, res.assistant_message];
      });
      await onRefreshConversations();
    } catch (err) {
      notify(err instanceof Error ? err.message : "Could not regenerate.", "error");
    } finally {
      setStreaming(false);
    }
  };

  const handleCopy = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 1500);
    } catch {
      // ignore
    }
  };

  const handleSaveRename = async (cid: string) => {
    if (!renameText.trim()) return;
    try {
      await api.updateConversation(cid, { title: renameText.trim() });
      setRenamingId(null);
      await onRefreshConversations();
    } catch {
      notify("Rename failed.", "error");
    }
  };

  const handleDeleteConv = async (cid: string) => {
    try {
      await api.deleteConversation(cid);
      if (activeConversationId === cid) {
        onSelectConversation(null);
        setMessages([]);
      }
      await onRefreshConversations();
    } catch {
      notify("Delete failed.", "error");
    }
  };

  const openCitationPreview = async (cit: CitationItem) => {
    setActiveCitation(cit);
    setPreviewLoading(true);
    try {
      const data = await api.getDocumentPreview(cit.document_id, cit.page);
      setPreviewData(data);
    } catch {
      notify("Could not load source preview.", "error");
    } finally {
      setPreviewLoading(false);
    }
  };

  return (
    <div className="flex h-[calc(100vh-3.5rem)] md:h-screen overflow-hidden">
      {/* Conversation History Panel */}
      <aside className="hidden lg:flex w-72 shrink-0 border-r border-[#1A365D] bg-[#061021] flex-col">
        <div className="p-3.5 border-b border-[#1A365D]/80">
          <button
            type="button"
            onClick={handleNewConversation}
            className="w-full flex items-center justify-center gap-2 px-3 py-2.5 rounded-lg bg-[#0E2244] hover:bg-[#15315E] border border-[#D4AF37]/40 hover:border-[#14B8A6]/60 text-white text-sm font-semibold shadow-sm transition-all cursor-pointer active:scale-[0.99]"
          >
            <MessageSquarePlus className="w-4 h-4 text-[#F5D061]" />
            New Conversation
          </button>
        </div>

        <div className="px-3.5 pt-3 pb-1 text-[10px] font-semibold uppercase tracking-widest text-[#F5D061]/80">
          Conversations
        </div>

        <div className="flex-1 overflow-y-auto p-2 space-y-1">
          {conversations.length === 0 ? (
            <p className="text-xs text-slate-400 px-3 py-6 text-center leading-relaxed">
              No conversations yet. Select documents and ask a question.
            </p>
          ) : (
            conversations.map((conv) => {
              const active = conv.conversation_id === activeConversationId;
              return (
                <div
                  key={conv.conversation_id}
                  className={`group rounded-lg px-3 py-2.5 text-sm transition-all ${
                    active
                      ? "bg-[#0E2244] text-white border border-[#14B8A6]/50 shadow-sm"
                      : "text-slate-300 hover:bg-[#0B1B36] border border-transparent"
                  }`}
                >
                  {renamingId === conv.conversation_id ? (
                    <div className="flex items-center gap-1">
                      <input
                        value={renameText}
                        onChange={(e) => setRenameText(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") void handleSaveRename(conv.conversation_id);
                          if (e.key === "Escape") setRenamingId(null);
                        }}
                        className="flex-1 bg-[#040B17] border border-[#1A365D] rounded px-2 py-1 text-xs text-white focus:border-[#14B8A6] focus:outline-none"
                        autoFocus
                      />
                      <button
                        type="button"
                        onClick={() => void handleSaveRename(conv.conversation_id)}
                        className="p-1 text-[#2DD4BF] hover:text-white cursor-pointer"
                      >
                        <Check className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ) : (
                    <div className="flex items-center justify-between gap-2">
                      <button
                        type="button"
                        onClick={() => onSelectConversation(conv.conversation_id)}
                        className="flex-1 text-left truncate cursor-pointer"
                      >
                        <div className="truncate font-medium">{conv.title}</div>
                        <div className="text-[11px] text-slate-400 mt-0.5 flex items-center gap-1.5">
                          <span className="text-[#2DD4BF] capitalize">{conv.scope_type}</span>
                          <span>·</span>
                          <span>{conv.message_count ?? 0} msgs</span>
                        </div>
                      </button>
                      <div className="hidden group-hover:flex items-center gap-1 shrink-0">
                        <button
                          type="button"
                          onClick={() => {
                            setRenamingId(conv.conversation_id);
                            setRenameText(conv.title);
                          }}
                          className="p-1 text-slate-400 hover:text-[#F5D061] cursor-pointer"
                          title="Rename"
                        >
                          <Edit3 className="w-3.5 h-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleDeleteConv(conv.conversation_id)}
                          className="p-1 text-slate-400 hover:text-red-400 cursor-pointer"
                          title="Delete"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </aside>

      {/* Main Chat Pane */}
      <div className="flex-1 flex flex-col min-w-0 bg-[#071326]">
        {/* Retrieval Scope Bar */}
        <div className="px-5 py-3 border-b border-[#1A365D] bg-[#091830]/90 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-[11px] font-semibold uppercase tracking-widest text-[#F5D061]">
              Scope:
            </span>
            {activeScopeDocs.length === 0 ? (
              <span className="text-xs text-[#F5D061]">No Ready documents selected</span>
            ) : (
              activeScopeDocs.slice(0, 4).map((d) => (
                <span
                  key={d.document_id}
                  className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs bg-[#0E2244] border border-[#1A365D] text-slate-100"
                >
                  <FileText className="w-3 h-3 text-[#2DD4BF]" />
                  <span className="max-w-[160px] truncate">{d.filename}</span>
                </span>
              ))
            )}
            {activeScopeDocs.length > 4 && (
              <span className="text-xs text-[#2DD4BF]">
                +{activeScopeDocs.length - 4} more
              </span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleNewConversation}
              className="lg:hidden inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-[#0E2244] border border-[#D4AF37]/40 text-white cursor-pointer"
            >
              <MessageSquarePlus className="w-3.5 h-3.5 text-[#F5D061]" />
              New
            </button>
            <button
              type="button"
              onClick={() => setScopePickerOpen((p) => !p)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-[#0E2244] hover:bg-[#15315E] text-slate-100 border border-[#1A365D] hover:border-[#14B8A6]/60 transition-colors cursor-pointer"
            >
              <Layers className="w-3.5 h-3.5 text-[#2DD4BF]" />
              Change Scope
            </button>
          </div>
        </div>

        {/* Collapsible Scope Selector */}
        {scopePickerOpen && (
          <div className="px-5 py-4 border-b border-[#1A365D] bg-[#0B1B36] space-y-3">
            <div className="flex items-center gap-2">
              {(["single", "multiple", "collection"] as ScopeType[]).map((mode) => (
                <button
                  key={mode}
                  type="button"
                  onClick={() => {
                    if (mode === "collection") {
                      const cid = scopeCollectionId || collections[0]?.collection_id || "";
                      void applyScopeUpdate("collection", [], cid);
                    } else if (mode === "single") {
                      const first = scopeDocIds[0] || readyDocs[0]?.document_id || "";
                      void applyScopeUpdate("single", first ? [first] : [], "");
                    } else {
                      void applyScopeUpdate("multiple", scopeDocIds, "");
                    }
                  }}
                  className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-colors cursor-pointer ${
                    scopeType === mode
                      ? "bg-[#14B8A6] text-[#040B17]"
                      : "bg-[#0E2244] text-slate-300 border border-[#1A365D] hover:text-white"
                  }`}
                >
                  {mode === "single"
                    ? "Single Document"
                    : mode === "multiple"
                    ? "Selected Documents"
                    : "Collection"}
                </button>
              ))}
            </div>

            {scopeType === "collection" ? (
              <div className="flex flex-wrap gap-2">
                {collections.length === 0 ? (
                  <span className="text-xs text-slate-400">
                    No collections yet. Create one in the Collections tab.
                  </span>
                ) : (
                  collections.map((c) => (
                    <button
                      key={c.collection_id}
                      type="button"
                      onClick={() => void applyScopeUpdate("collection", [], c.collection_id)}
                      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs border cursor-pointer transition-colors ${
                        scopeCollectionId === c.collection_id
                          ? "bg-[#14B8A6]/15 border-[#14B8A6] text-[#2DD4BF]"
                          : "bg-[#0E2244] border-[#1A365D] text-slate-300 hover:border-[#2DD4BF]/50"
                      }`}
                    >
                      <FolderOpen className="w-3.5 h-3.5 text-[#F5D061]" />
                      {c.name} ({c.document_count})
                    </button>
                  ))
                )}
              </div>
            ) : (
              <div className="flex flex-wrap gap-2 max-h-36 overflow-y-auto">
                {readyDocs.map((d) => {
                  const selected = scopeDocIds.includes(d.document_id);
                  return (
                    <button
                      key={d.document_id}
                      type="button"
                      onClick={() => {
                        if (scopeType === "single") {
                          void applyScopeUpdate("single", [d.document_id], "");
                        } else {
                          const next = selected
                            ? scopeDocIds.filter((x) => x !== d.document_id)
                            : [...scopeDocIds, d.document_id];
                          void applyScopeUpdate("multiple", next, "");
                        }
                      }}
                      className={`px-3 py-1.5 rounded-lg text-xs border cursor-pointer transition-colors ${
                        selected
                          ? "bg-[#14B8A6]/15 border-[#14B8A6] text-[#2DD4BF]"
                          : "bg-[#0E2244] border-[#1A365D] text-slate-300 hover:border-[#2DD4BF]/50"
                      }`}
                    >
                      {d.filename}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Messages Thread */}
        <div className="flex-1 overflow-y-auto px-5 py-6 space-y-5">
          {readyDocs.length === 0 ? (
            <div className="max-w-md mx-auto mt-16 text-center space-y-3 bg-[#0B1B36] border border-[#1A365D] rounded-xl p-6 shadow-xl">
              <FileText className="w-8 h-8 text-[#F5D061] mx-auto" />
              <h2 className="text-base font-semibold text-white">No Indexed Documents Yet</h2>
              <p className="text-sm text-slate-400">
                Upload PDF, Word, Markdown, CSV, Excel, or PowerPoint files to start chatting.
              </p>
              <button
                type="button"
                onClick={onNavigateDocs}
                className="px-4 py-2 rounded-lg bg-[#14B8A6] hover:bg-[#2DD4BF] text-[#040B17] text-sm font-semibold cursor-pointer"
              >
                Upload Documents
              </button>
            </div>
          ) : messages.length === 0 && !streaming ? (
            <div className="max-w-lg mx-auto mt-20 text-center space-y-3 bg-[#0B1B36]/60 border border-[#1A365D]/70 rounded-2xl p-8">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-[#0E2244] border border-[#D4AF37]/30 text-[11px] font-semibold uppercase tracking-widest text-[#F5D061]">
                iZone RAG Assistant
              </div>
              <h2 className="text-xl font-semibold text-white">Ask your documents anything</h2>
              <p className="text-sm text-slate-400">
                Answers are grounded in your selected scope with clickable page and section citations.
              </p>
            </div>
          ) : (
            messages.map((msg, idx) => {
              const uniqueCitedDocs = Array.from(
                new Set(msg.citations.map((c) => c.filename))
              );
              const isLastAssistant =
                msg.role === "assistant" && idx === messages.length - 1;
              return (
                <div
                  key={msg.message_id}
                  className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
                >
                  <div
                    className={`max-w-3xl rounded-xl px-4 py-3.5 text-sm shadow-md ${
                      msg.role === "user"
                        ? "bg-[#0E2244] border border-[#14B8A6]/45 text-white"
                        : "bg-[#0B1B36] border border-[#1A365D] text-slate-200 w-full"
                    }`}
                  >
                    {msg.role === "assistant" && uniqueCitedDocs.length > 1 && (
                      <div className="mb-2.5 inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-[#0E2244] border border-[#D4AF37]/40 text-[11px] font-medium text-[#F5D061]">
                        <Layers className="w-3 h-3" />
                        Synthesized across {uniqueCitedDocs.length} documents
                      </div>
                    )}

                    <div className="dl-markdown max-w-none">
                      <Markdown>{msg.content}</Markdown>
                    </div>

                    {msg.role === "assistant" && msg.citations.length > 0 && (
                      <div className="mt-3 pt-3 border-t border-[#1A365D] flex flex-wrap gap-2">
                        {msg.citations.map((cit, cIdx) => (
                          <button
                            key={cit.citation_id || `${cit.chunk_id}_${cIdx}`}
                            type="button"
                            onClick={() => void openCitationPreview(cit)}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-md text-xs bg-[#0E2244] hover:bg-[#15315E] border border-[#1A365D] hover:border-[#14B8A6]/60 text-[#2DD4BF] transition-colors cursor-pointer"
                            title={cit.snippet}
                          >
                            <BookOpen className="w-3 h-3 text-[#F5D061]" />
                            <span className="truncate max-w-[140px]">{cit.filename}</span>
                            <span className="text-slate-400">· {cit.unit_label}</span>
                          </button>
                        ))}
                      </div>
                    )}

                    <div className="mt-2.5 flex items-center justify-between text-[11px] text-slate-400">
                      <span>
                        {new Date(msg.created_at).toLocaleTimeString([], {
                          hour: "2-digit",
                          minute: "2-digit",
                        })}
                        {msg.role === "assistant" && msg.latency_ms > 0
                          ? ` · ${(msg.latency_ms / 1000).toFixed(1)}s`
                          : ""}
                      </span>
                      {msg.role === "assistant" && (
                        <div className="flex items-center gap-3">
                          <button
                            type="button"
                            onClick={() => void handleCopy(msg.message_id, msg.content)}
                            className="inline-flex items-center gap-1 hover:text-[#F5D061] transition-colors cursor-pointer"
                          >
                            {copiedId === msg.message_id ? (
                              <Check className="w-3 h-3 text-[#2DD4BF]" />
                            ) : (
                              <Copy className="w-3 h-3" />
                            )}
                            {copiedId === msg.message_id ? "Copied" : "Copy"}
                          </button>
                          {isLastAssistant && !streaming && (
                            <button
                              type="button"
                              onClick={() => void handleRegenerate()}
                              className="inline-flex items-center gap-1 hover:text-[#2DD4BF] transition-colors cursor-pointer"
                            >
                              <RefreshCw className="w-3 h-3" />
                              Regenerate
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })
          )}

          {streaming && (
            <div className="flex justify-start">
              <div className="max-w-3xl w-full rounded-xl px-4 py-3.5 text-sm bg-[#0B1B36] border border-[#14B8A6]/40 text-slate-200 shadow-md">
                {streamingText ? (
                  <div className="dl-markdown max-w-none">
                    <Markdown>{streamingText}</Markdown>
                  </div>
                ) : (
                  <div className="flex items-center gap-2 text-slate-300">
                    <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                    Retrieving evidence and generating response...
                  </div>
                )}
              </div>
            </div>
          )}
          <div ref={bottomRef} />
        </div>

        {/* Input Bar */}
        <div className="p-4 border-t border-[#1A365D] bg-[#091830]/90">
          <div className="max-w-4xl mx-auto flex items-end gap-2.5">
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              placeholder={
                activeScopeDocs.length > 0
                  ? `Ask a question across ${activeScopeDocs.length} selected document(s)...`
                  : "Select documents above to start chatting..."
              }
              className="flex-1 resize-none rounded-xl bg-[#040B17] border border-[#1A365D] focus:border-[#14B8A6] focus:outline-none px-4 py-2.5 text-sm text-white placeholder-slate-500"
            />
            {streaming ? (
              <button
                type="button"
                onClick={handleStop}
                className="px-4 py-3 rounded-xl bg-red-600 hover:bg-red-500 text-white text-sm font-semibold inline-flex items-center gap-1.5 cursor-pointer"
              >
                <Square className="w-4 h-4" />
                Stop
              </button>
            ) : (
              <button
                type="button"
                onClick={() => void handleSend()}
                disabled={!input.trim() || activeScopeDocs.length === 0}
                className="px-5 py-3 rounded-xl bg-[#14B8A6] hover:bg-[#2DD4BF] disabled:opacity-40 text-[#040B17] text-sm font-semibold inline-flex items-center gap-1.5 shadow-md shadow-[#14B8A6]/20 transition-all cursor-pointer"
              >
                <Send className="w-4 h-4" />
                Send
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Source Preview Drawer */}
      {activeCitation && (
        <aside className="w-96 shrink-0 border-l border-[#1A365D] bg-[#091830] flex flex-col">
          <div className="px-4 py-3.5 border-b border-[#1A365D] flex items-center justify-between gap-2">
            <div className="min-w-0">
              <div className="text-sm font-semibold text-white truncate">
                {activeCitation.filename}
              </div>
              <div className="text-xs text-[#F5D061] truncate">
                {activeCitation.unit_label} · {activeCitation.section}
              </div>
            </div>
            <button
              type="button"
              onClick={() => {
                setActiveCitation(null);
                setPreviewData(null);
              }}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-[#0E2244] cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            <div className="rounded-lg bg-[#0E2244] border border-[#14B8A6]/45 p-3 text-xs text-slate-100">
              <div className="font-semibold text-[#2DD4BF] mb-1">Cited Snippet</div>
              {activeCitation.snippet}
            </div>
            {previewLoading ? (
              <div className="flex items-center gap-2 text-xs text-slate-400">
                <Loader2 className="w-4 h-4 animate-spin text-[#2DD4BF]" />
                Loading page content...
              </div>
            ) : (
              previewData?.pages.map((pg) => (
                <div key={pg.page} className="space-y-2">
                  <div className="text-xs font-semibold uppercase tracking-wider text-[#F5D061]">
                    {pg.unit_label}
                  </div>
                  <div className="text-xs text-slate-200 whitespace-pre-wrap leading-relaxed bg-[#040B17]/80 border border-[#1A365D] rounded-lg p-3">
                    {pg.text}
                  </div>
                </div>
              ))
            )}
          </div>
        </aside>
      )}
    </div>
  );
}
