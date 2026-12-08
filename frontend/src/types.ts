export type NavSection = "chat" | "documents" | "collections" | "settings";

export type IngestionStatus =
  | "Uploaded"
  | "Extracting"
  | "Chunking"
  | "Embedding"
  | "Indexing"
  | "Ready"
  | "Failed";

export interface DocumentMetadata {
  tags: string[];
  category: string;
  author: string;
  workspace: string;
  notes: string;
}

export interface DocumentItem {
  document_id: string;
  filename: string;
  created_at: string;
  updated_at?: string;
  total_chunks: number;
  page_count?: number;
  text_length?: number;
  file_type?: string;
  file_size?: number;
  embedding_model?: string;
  status?: IngestionStatus;
  error_message?: string;
  has_report?: boolean;
  metadata: DocumentMetadata;
  collection_ids: string[];
}

export interface CollectionItem {
  collection_id: string;
  name: string;
  description: string;
  workspace: string;
  created_at: string;
  document_ids: string[];
  document_count: number;
}

export type ScopeType = "single" | "multiple" | "collection";

export interface CitationItem {
  citation_id?: string;
  document_id: string;
  filename: string;
  page: number;
  unit_label: string;
  section: string;
  chunk_id: string;
  snippet: string;
  score: number;
  strength?: string;
}

export interface MessageItem {
  message_id: string;
  conversation_id: string;
  role: "user" | "assistant";
  content: string;
  insufficient_evidence: boolean;
  confidence: string;
  model_name: string;
  latency_ms: number;
  created_at: string;
  citations: CitationItem[];
}

export interface ConversationItem {
  conversation_id: string;
  title: string;
  scope_type: ScopeType;
  scope_collection_id: string;
  scope_document_ids: string[];
  created_at: string;
  updated_at: string;
  message_count?: number;
  messages?: MessageItem[];
}

export interface PreviewPage {
  page: number;
  unit_label: string;
  sections: string[];
  text: string;
}

export interface DocumentPreview {
  document_id: string;
  filename: string;
  file_type: string;
  page_count: number;
  pages: PreviewPage[];
}

export interface ModelSettings {
  ollama_online: boolean;
  default_model: string;
  embedding_model: string;
  available_models: string[];
  supported_formats: string[];
  low_ram_mode?: boolean;
}

export interface SystemMetrics {
  process_rss_mb: number;
  system_ram: {
    total_mb: number;
    available_mb: number;
    used_mb: number;
    used_percent: number;
  };
  cache: {
    doc_indexes_cached: number;
    max_doc_indexes: number;
    query_embeddings_cached: number;
    bm25_cached: number;
  };
  loaded_ollama_models: Array<{
    name: string;
    size_mb: number;
    expires_at: string;
  }>;
  low_ram_mode: boolean;
}
