import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  createAssistantConversation,
  getAssistantConversations,
  getAssistantMessages,
  sendAssistantMessage,
} from "../services/api";
import {
  normalizeAssistantMessage,
  readAssistantStream,
} from "../services/assistant_stream";
import {
  AssistantErrorState,
  AssistantLoadingState,
  AssistantMessage,
} from "../components/AssistantMessage";


export function AssistantPage({ expanded, visible, onToggleSize, onMinimize }) {
  const [historyOpen, setHistoryOpen] = useState(false);
  const [baseline, setBaseline] = useState(null);
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [initializing, setInitializing] = useState(true);
  const [switching, setSwitching] = useState(false);
  const selection = useRef(0);
  const followLatest = useRef(true);
  const transcriptRef = useRef(null);
  const abortRef = useRef(null);

  const refreshConversations = useCallback(async () => {
    const data = await getAssistantConversations();
    setBaseline(data.baseline_mode);
    setConversations(data.conversations || []);
    return data.conversations || [];
  }, []);

  // History requests may finish out of order. Only the latest selection
  // may install a thread, including when a new conversation is being created.
  const selectConversation = useCallback(async (id = null) => {
    const version = ++selection.current;
    setSwitching(true);
    setError("");
    setHistoryOpen(false);
    setConversationId("");
    setMessages([]);
    setDraft("");
    followLatest.current = true;
    try {
      if (id) {
        const data = await getAssistantMessages(id);
        if (version !== selection.current) return;
        setMessages((data.messages || []).map(item =>
          normalizeAssistantMessage(item, crypto.randomUUID())
        ));
        setConversationId(id);
      } else {
        const created = await createAssistantConversation();
        if (version !== selection.current) return;
        setBaseline(created.baseline_mode);
        setConversations(previous => [created, ...previous]);
        setConversationId(created.conversation_id);
      }
    } catch (loadError) {
      if (version === selection.current) {
        setError(loadError.message || "Could not open conversation.");
      }
    } finally {
      if (version === selection.current) setSwitching(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    async function initialize() {
      try {
        let rows;
        try { rows = await refreshConversations(); }
        catch (loadError) {
          if (loadError.status !== 401) throw loadError;
          rows = [];
        }
        if (!active) return;
        await selectConversation(rows[0]?.conversation_id);
      } catch (loadError) {
        if (active) setError(loadError.message || "Could not initialize assistant.");
      } finally {
        if (active) setInitializing(false);
      }
    }
    initialize();
    return () => { active = false; abortRef.current?.abort(); };
  }, [selectConversation, refreshConversations]);

  useLayoutEffect(() => {
    if (!expanded) return;
    const layout = transcriptRef.current.closest(".assistant-layout");
    const shell = layout.closest(".app-shell");
    const nav = shell?.querySelector(".sidebar-nav");
    const investigation = nav?.querySelector('[data-page="investigation"]');
    if (!investigation) return;
    const composer = layout.querySelector(".assistant-input-row");
    const alignComposer = () => {
      const target = investigation.getBoundingClientRect();
      const center = target.top + target.height / 2;
      const height = center - layout.getBoundingClientRect().top
        + composer.offsetHeight / 2 + 1;
      layout.style.setProperty("--investigation-height", height + "px");
    };
    const observer = new ResizeObserver(alignComposer);
    for (const node of [nav, composer, shell.querySelector(".page-heading")]) {
      if (node) observer.observe(node);
    }
    alignComposer();
    return () => observer.disconnect();
  }, [expanded]);

  useEffect(() => {
    if (!visible || !followLatest.current) return;
    const element = transcriptRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages, visible, expanded]);

  async function submitMessage(event) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !conversationId || busy) return;
    followLatest.current = true;
    setDraft("");
    setError("");
    setBusy(true);
    const userMessage = { id: crypto.randomUUID(), role: "user", content };
    const assistantId = crypto.randomUUID();
    setMessages((previous) => [...previous, userMessage, { id: assistantId, role: "assistant", content: "", streaming: true }]);
    const abortController = new AbortController();
    abortRef.current = abortController;
    try {
      const response = await sendAssistantMessage(conversationId, content, { signal: abortController.signal });
      let accumulated = "";
      const updateAssistant = patch => setMessages(previous =>
        previous.map(item => item.id === assistantId ? { ...item, ...patch } : item)
      );
      const complete = await readAssistantStream(response.body, token => {
        accumulated += token;
        updateAssistant({ content: accumulated });
      });
      updateAssistant({
        content: accumulated, streaming: false, route: complete.route,
        sources: complete.sources || [], observed_facts: complete.observed_facts || [],
        hypotheses: complete.hypotheses || [],
      });
      await refreshConversations().catch(() => setError("Could not refresh conversation list."));
    } catch (sendError) {
      if (sendError.name !== "AbortError") {
        setError(sendError.message || "Assistant request failed.");
        setMessages((previous) => previous.map((item) => item.id === assistantId ? { ...item, content: item.content ? item.content + "\n\n[Incomplete response]" : "The assistant could not complete this turn.", streaming: false } : item));
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  return (
    <div
      className={expanded ? "assistant-layout assistant-expanded" : "assistant-layout assistant-popup"}
      hidden={!visible}
      role={expanded ? "region" : "dialog"}
      aria-label="PulseRisk AI Assistant"
      onKeyDown={event => {
        if (event.key === "Escape" && !expanded) {
          if (historyOpen) setHistoryOpen(false);
          else onMinimize();
        }
      }}
    >
      <aside className="assistant-history" hidden={!expanded && !historyOpen}>
        <div className="assistant-history-heading"><span>CONVERSATIONS</span><span>{conversations.length}</span></div>
        <button className="assistant-new-chat" type="button" onClick={() => selectConversation()} disabled={busy || initializing || switching}>+ New conversation</button>
        <div className="assistant-history-list">
          {conversations.map((conversation) => (
            <button type="button" key={conversation.conversation_id} className={"assistant-history-item " + (conversationId === conversation.conversation_id ? "assistant-history-item--active" : "")} onClick={() => selectConversation(conversation.conversation_id)} disabled={busy || initializing}>
              {conversation.title || "New chat"}
              <small>{new Date(conversation.updated_at).toLocaleString()}</small>
            </button>
          ))}
        </div>
      </aside>
      <section className="assistant-chat-panel">
        <header className="assistant-chat-header">
          <div><strong>PulseRisk AI Assistant</strong><div><small>Groq · Private conversation history</small></div></div>
          <div className="assistant-actions">
            <small>{busy ? "RESPONDING" : baseline == null ? "CONNECTING" : baseline ? "BASELINE" : "TOOLS ENABLED"}</small>
            {!expanded && (
              <button type="button" aria-label="Conversation history" title="Conversation history" aria-expanded={historyOpen} onClick={() => setHistoryOpen(!historyOpen)}>
                <svg viewBox="0 0 24 24"><path d="M3 5v6h6M3 11a9 9 0 1 1 2 7M12 7v5l3 2" /></svg>
              </button>
            )}
            <button type="button" aria-label={expanded ? "Restore popup" : "Maximize assistant"} title={expanded ? "Restore popup" : "Maximize assistant"} onClick={() => { setHistoryOpen(false); onToggleSize(); }}>
              <svg viewBox="0 0 24 24"><path d={expanded ? "M4 10h6V4m4 16v-6h6M10 10 3 3m11 11 7 7" : "M4 10V4h6m4 16h6v-6M4 4l6 6m4 4 6 6"} /></svg>
            </button>
            <button
              type="button"
              aria-label="Minimize assistant"
              title="Minimize assistant"
              onClick={() => { setHistoryOpen(false); onMinimize(); }}
            >
              <svg viewBox="0 0 24 24"><path d="M5 17h14" /></svg>
            </button>
          </div>
        </header>
        <div
          className="assistant-transcript"
          ref={transcriptRef}
          onScroll={({ currentTarget: el }) => {
            followLatest.current = el.scrollHeight - el.scrollTop - el.clientHeight < 32;
          }}
        >
          {initializing || switching ? (
            <AssistantLoadingState />
          ) : !conversationId ? null : messages.length === 0 ? (
            <div className="assistant-welcome">
              <h2>Ask PulseRisk anything.</h2>
              <p>{baseline ? "Ask about the current BTCUSDT trend or the last five completed trends. Other questions use baseline Groq chat." : "Ask about market records, investigate an alert, compare incidents or explore project sources. Check the evidence and limitations below each answer."}</p>
            </div>
          ) : messages.map((message) => (
            <AssistantMessage key={message.id} message={message} />
          ))}
        </div>
        {error && <AssistantErrorState message={error} />}
        <form className="assistant-input-row" onSubmit={submitMessage}>
          <textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }}
            placeholder={expanded ? "Message PulseRisk… (Enter to send, Shift + Enter for a new line)" : "Message PulseRisk…"}
            aria-label="Message PulseRisk assistant"
            disabled={busy || initializing || !conversationId}
          />
          <button className="assistant-send" type="submit" disabled={busy || initializing || !draft.trim() || !conversationId}>{busy ? "Responding…" : "Send"}</button>
        </form>
      </section>
    </div>
  );
}
