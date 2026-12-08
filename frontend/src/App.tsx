import { useCallback, useEffect, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Files,
  FolderOpen,
  Menu,
  MessageSquare,
  Settings,
  X,
} from "lucide-react";
import { api } from "./api";
import ChatView from "./components/ChatView";
import CollectionsView from "./components/CollectionsView";
import DocumentsView from "./components/DocumentsView";
import SettingsView from "./components/SettingsView";
import type {
  CollectionItem,
  ConversationItem,
  DocumentItem,
  ModelSettings,
  NavSection,
} from "./types";

type Toast = { id: number; message: string; kind: "ok" | "error" };

const NAV_ITEMS: Array<{ id: NavSection; label: string; icon: typeof MessageSquare }> = [
  { id: "chat", label: "Chat", icon: MessageSquare },
  { id: "documents", label: "Documents", icon: Files },
  { id: "collections", label: "Collections", icon: FolderOpen },
  { id: "settings", label: "Settings", icon: Settings },
];

export default function App() {
  const [nav, setNav] = useState<NavSection>("chat");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(true);
  const [sidebarHovered, setSidebarHovered] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [collections, setCollections] = useState<CollectionItem[]>([]);
  const [conversations, setConversations] = useState<ConversationItem[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [settings, setSettings] = useState<ModelSettings | null>(null);
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);

  const isSidebarExpanded = !sidebarCollapsed || sidebarHovered;

  const notify = useCallback((message: string, kind: "ok" | "error" = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, message, kind }]);
    window.setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 3500);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      const [d, c, convs, st] = await Promise.all([
        api.listDocuments(),
        api.listCollections(),
        api.listConversations(),
        api.getSettings(),
      ]);
      setDocs(d);
      setCollections(c);
      setConversations(convs);
      setSettings(st);
      setSelectedModel((curr) => curr || st.default_model);
      setBackendOnline(true);
    } catch {
      setBackendOnline(false);
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      const convs = await api.listConversations();
      setConversations(convs);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const handleSelectNav = (next: NavSection) => {
    setNav(next);
    setMobileMenuOpen(false);
  };

  const handleStartChatWithDoc = async (docId: string) => {
    try {
      const conv = await api.createConversation({
        title: "New Conversation",
        scope_type: "single",
        scope_document_ids: [docId],
      });
      await refreshConversations();
      setActiveConversationId(conv.conversation_id);
      setNav("chat");
    } catch {
      notify("Could not start conversation.", "error");
    }
  };

  const handleStartChatWithCollection = async (collectionId: string) => {
    try {
      const conv = await api.createConversation({
        title: "New Conversation",
        scope_type: "collection",
        scope_document_ids: [],
        scope_collection_id: collectionId,
      });
      await refreshConversations();
      setActiveConversationId(conv.conversation_id);
      setNav("chat");
    } catch {
      notify("Could not start collection conversation.", "error");
    }
  };

  const activeNav = NAV_ITEMS.find((item) => item.id === nav) ?? NAV_ITEMS[0];

  return (
    <div className="min-h-screen bg-[#040B17] text-slate-100 flex">
      {/* Toast Notifications */}
      {toasts.length > 0 && (
        <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-sm pointer-events-none">
          {toasts.map((t) => (
            <div
              key={t.id}
              className={`animate-toast-enter pointer-events-auto flex items-center gap-2.5 px-4 py-3 rounded-lg border shadow-xl backdrop-blur-md text-sm font-medium ${
                t.kind === "ok"
                  ? "bg-[#0B1B36]/95 border-[#14B8A6]/45 text-slate-100"
                  : "bg-[#1A0D12]/95 border-red-500/40 text-red-200"
              }`}
            >
              {t.kind === "ok" ? (
                <CheckCircle2 className="w-4 h-4 text-[#2DD4BF] shrink-0" />
              ) : (
                <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
              )}
              <span>{t.message}</span>
            </div>
          ))}
        </div>
      )}

      {/* Mobile Sidebar Backdrop */}
      <div
        className={`fixed inset-0 z-40 bg-black/70 backdrop-blur-sm md:hidden transition-opacity duration-300 ${
          mobileMenuOpen ? "opacity-100 pointer-events-auto" : "opacity-0 pointer-events-none"
        }`}
        onClick={() => setMobileMenuOpen(false)}
      />

      {/* Hover-Expandable Left Sidebar (Darkest Blue + Turquoise + Gold) */}
      <aside
        onMouseEnter={() => {
          if (sidebarCollapsed) setSidebarHovered(true);
        }}
        onMouseLeave={() => setSidebarHovered(false)}
        className={`fixed md:sticky top-0 left-0 z-50 h-screen bg-[#071326]/95 backdrop-blur-md border-r border-[#1A365D] flex flex-col transition-all duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] shrink-0 ${
          isSidebarExpanded ? "md:w-64" : "md:w-[72px]"
        } ${sidebarCollapsed && sidebarHovered ? "md:shadow-2xl md:shadow-[#040B17]/90" : ""} ${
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
              <div className="text-[10px] font-semibold uppercase tracking-widest text-[#F5D061] truncate">
                RAG Workspace
              </div>
            </div>
          </div>

          <button
            type="button"
            onClick={() => setMobileMenuOpen(false)}
            className="md:hidden p-1.5 rounded-md text-slate-300 hover:text-white hover:bg-[#0E2244] transition-colors cursor-pointer"
            aria-label="Close navigation"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Navigation Links */}
        <nav
          className="flex-1 p-3 space-y-1.5 overflow-y-auto overflow-x-hidden"
          aria-label="Primary Navigation"
        >
          <div
            className={`px-3 py-1.5 text-[10px] font-semibold uppercase tracking-widest text-[#F5D061]/80 transition-all duration-200 whitespace-nowrap ${
              isSidebarExpanded ? "opacity-100 h-auto" : "md:opacity-0 md:h-0 md:py-0 md:overflow-hidden"
            }`}
          >
            Workspace
          </div>
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = nav === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => handleSelectNav(item.id)}
                title={!isSidebarExpanded ? item.label : undefined}
                className={`w-full flex items-center gap-3 px-3.5 py-2.5 rounded-lg text-sm font-medium transition-all duration-200 cursor-pointer active:scale-[0.98] ${
                  active
                    ? "bg-[#14B8A6]/15 text-[#2DD4BF] border border-[#14B8A6]/45 shadow-sm shadow-[#040B17]/50"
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

        {/* Sidebar Footer: Engine Status + Pin/Collapse Toggle */}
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
                  ? "Local Engine Ready"
                  : backendOnline === false
                  ? "Backend Offline"
                  : "Connecting..."}
              </span>
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5 truncate">
              {selectedModel || settings?.default_model || "gemma3:1b"} · Local RAG
            </div>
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
      <div className="flex-1 flex flex-col min-w-0 bg-[#071326]">
        {/* Mobile-Only Compact Header */}
        <header className="md:hidden sticky top-0 z-30 h-14 bg-[#071326]/95 backdrop-blur-md border-b border-[#1A365D] px-4 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="p-2 rounded-lg bg-[#0E2244] border border-[#1A365D] text-slate-200 hover:text-white cursor-pointer"
              aria-label="Open navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <div className="flex items-center gap-2 text-sm font-semibold text-white truncate">
              <span className="text-[#F5D061]">iZone</span>
              <span className="text-slate-500">/</span>
              <span className="text-[#2DD4BF]">{activeNav.label}</span>
            </div>
          </div>
          <span
            className={`w-2 h-2 rounded-full ${
              backendOnline === true ? "bg-[#14B8A6]" : "bg-[#F5D061]"
            }`}
          />
        </header>

        {/* Active View */}
        <main key={nav} className="animate-view-enter flex-1 min-h-0">
          {nav === "chat" && (
            <ChatView
              docs={docs}
              collections={collections}
              conversations={conversations}
              activeConversationId={activeConversationId}
              selectedModel={selectedModel}
              onSelectConversation={setActiveConversationId}
              onRefreshConversations={refreshConversations}
              onNavigateDocs={() => setNav("documents")}
              notify={notify}
            />
          )}
          {nav === "documents" && (
            <DocumentsView
              docs={docs}
              collections={collections}
              onRefresh={refreshAll}
              onStartChatWithDoc={(id) => void handleStartChatWithDoc(id)}
              notify={notify}
            />
          )}
          {nav === "collections" && (
            <CollectionsView
              collections={collections}
              docs={docs}
              onRefresh={refreshAll}
              onStartChatWithCollection={(cid) => void handleStartChatWithCollection(cid)}
              notify={notify}
            />
          )}
          {nav === "settings" && (
            <SettingsView
              settings={settings}
              selectedModel={selectedModel}
              onSelectModel={setSelectedModel}
              onRefresh={refreshAll}
            />
          )}
        </main>
      </div>
    </div>
  );
}
