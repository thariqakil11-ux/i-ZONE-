import type {
  CollectionItem,
  ConversationItem,
  DocumentItem,
  DocumentPreview,
  MessageItem,
  ModelSettings,
  ScopeType,
  SystemMetrics,
} from "./types";

export const API_BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error((data as { error?: string }).error || `Request failed (${res.status})`);
  }
  return data as T;
}

export const api = {
  health: () => requestJson<{ status: string }>("/health"),

  getSettings: () => requestJson<ModelSettings>("/settings/models"),

  getSystemMetrics: () => requestJson<SystemMetrics>("/system/metrics"),

  freeMemory: (unloadModels = true) =>
    requestJson<{
      before_rss_mb: number;
      after_rss_mb: number;
      unloaded_models: string[];
    }>(`/system/free-memory?unload_models=${unloadModels}`, { method: "POST" }),

  warmupModel: (model?: string) => {
    const qs = model ? `?model=${encodeURIComponent(model)}` : "";
    return requestJson<{ warmed: boolean; model: string }>(`/system/warmup${qs}`, {
      method: "POST",
    });
  },

  setLowRamMode: (lowRamMode: boolean) =>
    requestJson<{ low_ram_mode: boolean; max_cached_doc_indexes: number }>("/system/config", {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ low_ram_mode: lowRamMode }),
    }),

  listDocuments: async (): Promise<DocumentItem[]> => {
    const res = await requestJson<{ documents: DocumentItem[] }>("/documents");
    return res.documents || [];
  },

  uploadDocuments: async (
    files: File[],
    opts?: { collectionId?: string; tags?: string; category?: string }
  ) => {
    const fd = new FormData();
    files.forEach((f) => fd.append("files", f));
    if (opts?.collectionId) fd.append("collection_id", opts.collectionId);
    if (opts?.tags) fd.append("tags", opts.tags);
    if (opts?.category) fd.append("category", opts.category);
    return requestJson<{
      accepted: Array<{
        document_id: string;
        job_id: string;
        filename: string;
        file_type: string;
        file_size: number;
        status: string;
        is_duplicate: boolean;
        duplicate_of: string | null;
      }>;
      rejected: Array<{ filename: string; error: string }>;
    }>("/documents/upload", { method: "POST", body: fd });
  },

  getDocumentStatus: (documentId: string) =>
    requestJson<{
      document_id: string;
      status: string;
      error_message: string;
      total_chunks: number;
      page_count: number;
      job?: { progress: number; status: string } | null;
    }>(`/documents/${encodeURIComponent(documentId)}/status`),

  reprocessDocument: (documentId: string) =>
    requestJson<{ document_id: string; job_id: string; status: string }>(
      `/documents/${encodeURIComponent(documentId)}/reprocess`,
      { method: "POST" }
    ),

  deleteDocument: (documentId: string) =>
    requestJson<{ message: string }>(`/documents/${encodeURIComponent(documentId)}`, {
      method: "DELETE",
    }),

  getDocumentPreview: (documentId: string, page?: number) => {
    const qs = page !== undefined ? `?page=${page}` : "";
    return requestJson<DocumentPreview>(
      `/documents/${encodeURIComponent(documentId)}/preview${qs}`
    );
  },

  listCollections: async (): Promise<CollectionItem[]> => {
    const res = await requestJson<{ collections: CollectionItem[] }>("/collections");
    return res.collections || [];
  },

  createCollection: (name: string, description = "") =>
    requestJson<CollectionItem>("/collections", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    }),

  updateCollection: (collectionId: string, name: string, description?: string) =>
    requestJson<CollectionItem>(`/collections/${encodeURIComponent(collectionId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name, description }),
    }),

  deleteCollection: (collectionId: string) =>
    requestJson<{ message: string }>(`/collections/${encodeURIComponent(collectionId)}`, {
      method: "DELETE",
    }),

  attachDocToCollection: (collectionId: string, documentId: string) =>
    requestJson(`/collections/${encodeURIComponent(collectionId)}/documents`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_id: documentId }),
    }),

  removeDocFromCollection: (collectionId: string, documentId: string) =>
    requestJson(
      `/collections/${encodeURIComponent(collectionId)}/documents/${encodeURIComponent(documentId)}`,
      { method: "DELETE" }
    ),

  listConversations: async (): Promise<ConversationItem[]> => {
    const res = await requestJson<{ conversations: ConversationItem[] }>("/conversations");
    return res.conversations || [];
  },

  createConversation: (payload: {
    title?: string;
    scope_type: ScopeType;
    scope_document_ids: string[];
    scope_collection_id?: string;
  }) =>
    requestJson<ConversationItem>("/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  getConversation: (conversationId: string) =>
    requestJson<ConversationItem>(`/conversations/${encodeURIComponent(conversationId)}`),

  updateConversation: (
    conversationId: string,
    payload: {
      title?: string;
      scope_type?: ScopeType;
      scope_document_ids?: string[];
      scope_collection_id?: string;
    }
  ) =>
    requestJson<ConversationItem>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),

  deleteConversation: (conversationId: string) =>
    requestJson<{ message: string }>(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: "DELETE",
    }),

  regenerateLast: (conversationId: string, model?: string) =>
    requestJson<{ assistant_message: MessageItem }>(
      `/conversations/${encodeURIComponent(conversationId)}/regenerate`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model }),
      }
    ),

  async streamMessage(
    conversationId: string,
    content: string,
    opts: {
      model?: string;
      signal?: AbortSignal;
      onDelta: (text: string) => void;
      onDone: (userMsg: MessageItem, assistantMsg: MessageItem) => void;
    }
  ): Promise<void> {
    const res = await fetch(
      `${API_BASE}/conversations/${encodeURIComponent(conversationId)}/messages`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: opts.signal,
        body: JSON.stringify({ content, model: opts.model, stream: true }),
      }
    );
    if (!res.ok || !res.body) {
      const err = await res.json().catch(() => ({}));
      throw new Error((err as { error?: string }).error || "Chat request failed");
    }

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split("\n\n");
      buffer = parts.pop() || "";

      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith("data:")) continue;
        const payload = JSON.parse(line.slice(5).trim()) as {
          type: string;
          text?: string;
          error?: string;
          user_message?: MessageItem;
          assistant_message?: MessageItem;
        };
        if (payload.type === "delta" && payload.text) {
          opts.onDelta(payload.text);
        } else if (payload.type === "done" && payload.user_message && payload.assistant_message) {
          opts.onDone(payload.user_message, payload.assistant_message);
        } else if (payload.type === "error") {
          throw new Error(payload.error || "Streaming error");
        }
      }
    }
  },
};
