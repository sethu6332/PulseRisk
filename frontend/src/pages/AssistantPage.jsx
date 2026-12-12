import { useCallback, useEffect, useRef, useState } from "react";
import {
  createAssistantConversation,
  getAssistantConversations,
  getAssistantMessages,
  sendAssistantMessage,
} from "../services/api";

function parseEvent(block) {
  const lines = block.split("\n");
  const event = lines.find((line) => line.startsWith("event:"))?.slice(6).trim();
  const data = lines.filter((line) => line.startsWith("data:"))
    .map((line) => line.slice(5).trim()).join("\n");
  if (!event || !data) return null;
  try { return { event, payload: JSON.parse(data) }; } catch { return null; }
}

function EvidenceList({ sources = [] }) {
  if (!sources.length) return null;
  return (
    <details className="assistant-evidence">
      <summary>Evidence and citations ({sources.length})</summary>
      <div className="assistant-evidence-list">
        {sources.map((source, index) => (
          <article className="assistant-evidence-item" key={source.source_ref || index}>
            <strong>{source.label || source.source_ref}</strong>
            {source.file_path && <code>{source.file_path}{source.symbol ? " · " + source.symbol : ""}{source.start_line ? " · L" + source.start_line + "-L" + source.end_line : ""}</code>}
            {source.commit_sha && <small>Git commit: {source.commit_sha}</small>}
            {source.source_ref && <code>{"[[" + source.source_ref + "]]"}</code>}
            {source.excerpt && <p>{source.excerpt}</p>}
          </article>
        ))}
      </div>
    </details>
  );
}

function Message({ message }) {
  const assistant = message.role === "assistant";
  return (
    <article className={"assistant-message " + (assistant ? "assistant-message--assistant" : "assistant-message--user")}>
      <div className="assistant-message-label">{assistant ? "PulseRisk Assistant" : "You"}</div>
      {assistant && message.route && <div className="assistant-message-meta"><span className="assistant-route-tag">{message.route} route</span></div>}
      <div className="assistant-message-content">{message.content}</div>
      {assistant && message.observed_facts?.length > 0 && (
        <div className="assistant-fact-block">
          <strong>Observed facts</strong>
          {message.observed_facts.map((fact, index) => <div key={index}>{typeof fact === "string" ? fact : (fact.label || fact.text || "Fact") + ": " + (fact.value || "")}</div>)}
        </div>
      )}
      {assistant && message.hypotheses?.length > 0 && (
        <div className="assistant-hypothesis-block">
          <strong>Hypotheses (not established facts)</strong>
          {message.hypotheses.map((item, index) => <div key={index}>{typeof item === "string" ? item : item.text}</div>)}
        </div>
      )}
      {assistant && <EvidenceList sources={message.sources || []} />}
    </article>
  );
}

export function AssistantPage() {
  const [conversations, setConversations] = useState([]);
  const [conversationId, setConversationId] = useState("");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [initializing, setInitializing] = useState(true);
  const transcriptRef = useRef(null);
  const abortRef = useRef(null);

  const refreshConversations = useCallback(async () => {
    const data = await getAssistantConversations();
    setConversations(data.conversations || []);
    return data.conversations || [];
  }, []);

  const openConversation = useCallback(async (id) => {
    setError("");
    setConversationId(id);
    const data = await getAssistantMessages(id);
    setMessages((data.messages || []).map((item) => ({ id: crypto.randomUUID(), ...item })));
  }, []);

  const createNewConversation = useCallback(async () => {
    const created = await createAssistantConversation();
    setConversations((previous) => [created, ...previous]);
    setConversationId(created.conversation_id);
    setMessages([]);
    setError("");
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
        if (rows.length) await openConversation(rows[0].conversation_id);
        else await createNewConversation();
      } catch (loadError) {
        if (active) setError(loadError.message || "Could not initialize assistant.");
      } finally {
        if (active) setInitializing(false);
      }
    }
    initialize();
    return () => { active = false; abortRef.current?.abort(); };
  }, [createNewConversation, openConversation, refreshConversations]);

  useEffect(() => {
    const element = transcriptRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  async function submitMessage(event) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !conversationId || busy) return;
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
      if (!response.body) throw new Error("Streaming response body is unavailable.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      let complete = null;
      let accumulated = "";
      const updateAssistant = (patch) => setMessages((previous) => previous.map((item) => item.id === assistantId ? { ...item, ...patch } : item));
      while (true) {
        const part = await reader.read();
        if (part.done) break;
        buffer += decoder.decode(part.value, { stream: true });
        const blocks = buffer.split("\n\n");
        buffer = blocks.pop() || "";
        for (const block of blocks) {
          const parsed = parseEvent(block);
          if (!parsed) continue;
          if (parsed.event === "token") {
            accumulated += parsed.payload.text || "";
            updateAssistant({ content: accumulated });
          } else if (parsed.event === "complete") {
            complete = parsed.payload;
          } else if (parsed.event === "error") {
            throw new Error(parsed.payload.message || "Assistant request failed.");
          }
        }
      }
      if (complete) {
        updateAssistant({
          content: accumulated, streaming: false, route: complete.route,
          sources: complete.sources || [], observed_facts: complete.observed_facts || [],
          hypotheses: complete.hypotheses || [],
        });
        await refreshConversations();
      } else {
        updateAssistant({ content: accumulated || "No response returned.", streaming: false });
      }
    } catch (sendError) {
      if (sendError.name !== "AbortError") {
        setError(sendError.message || "Assistant request failed.");
        setMessages((previous) => previous.map((item) => item.id === assistantId ? { ...item, content: item.content || "The assistant could not complete this turn.", streaming: false } : item));
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  return (
    <div className="assistant-layout">
      <aside className="assistant-history">
        <div className="assistant-history-heading"><span>CONVERSATIONS</span><span>{conversations.length}</span></div>
        <button className="assistant-new-chat" type="button" onClick={() => createNewConversation().catch((item) => setError(item.message))} disabled={busy}>+ New conversation</button>
        <div className="assistant-history-list">
          {conversations.map((conversation) => (
            <button type="button" key={conversation.conversation_id} className={"assistant-history-item " + (conversationId === conversation.conversation_id ? "assistant-history-item--active" : "")} onClick={() => openConversation(conversation.conversation_id).catch((item) => setError(item.message))} disabled={busy}>
              {conversation.title || "New chat"}
              <small>{new Date(conversation.updated_at).toLocaleString()}</small>
            </button>
          ))}
        </div>
      </aside>
      <section className="assistant-chat-panel">
        <header className="assistant-chat-header">
          <div><strong>Unified AI Assistant</strong><div><small>Project RAG · Market tools · Incident workflow · Approved research</small></div></div>
          <small>{busy ? "RESPONDING" : "READ-ONLY MODE"}</small>
        </header>
        <div className="assistant-transcript" ref={transcriptRef}>
          {initializing ? (
            <div className="assistant-welcome"><p>Loading private conversation history…</p></div>
          ) : messages.length === 0 ? (
            <div className="assistant-welcome">
              <h2>Ask PulseRisk anything about the system.</h2>
              <p>Project questions retrieve source code. Market questions use fixed read-only PostgreSQL tools. Incident questions reuse the existing evidence-grounded investigation workflow.</p>
            </div>
          ) : messages.map((message) => <Message key={message.id} message={message} />)}
        </div>
        {error && <div className="assistant-status" role="alert">{error}</div>}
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
            placeholder="Ask about PulseRisk code, market incidents, alerts, analytics or research…"
            aria-label="Message PulseRisk assistant"
            disabled={busy || initializing || !conversationId}
          />
          <button className="assistant-send" type="submit" disabled={busy || initializing || !draft.trim() || !conversationId}>{busy ? "Responding…" : "Send"}</button>
        </form>
      </section>
    </div>
  );
}
