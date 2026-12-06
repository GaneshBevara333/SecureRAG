import React, { useState, useEffect, useRef } from 'react';
import MarkdownMessage from '../components/MarkdownMessage';
import { api } from '../api';
import { Send, ThumbsUp, ThumbsDown, Zap, Clock, CheckCircle2, AlertCircle, Bot, User, Loader2, Sparkles, SlidersHorizontal, Trash2, GitCompare } from 'lucide-react';

// Friendly names for the three retrieval modes (the values sent to the backend stay the same)
const SEARCH_MODE_LABELS = {
  'hybrid+rerank': 'Best Accuracy',
  hybrid: 'Balanced',
  dense: 'Fast',
};

export default function ChatPage({ user }) {
  const storageKey = user?.id ? `securerag_chat_${user.id}` : null;

  const [messages, setMessages] = useState(() => {
    if (!storageKey) return [];
    try {
      const raw = localStorage.getItem(storageKey);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  });

  // Keep the newest text in view while an answer streams in (unless the user scrolled up)
  const scrollRef = useRef(null);
  const stickToBottom = useRef(true);
  const handleScroll = () => {
    const el = scrollRef.current;
    if (!el) return;
    stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
  };
  useEffect(() => {
    const el = scrollRef.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  // Save the conversation whenever it changes
  useEffect(() => {
    if (!storageKey) return;
    if (messages.some((m) => m.streaming)) return; // wait until the answer has finished streaming
    try {
      localStorage.setItem(storageKey, JSON.stringify(messages));
    } catch {
      /* storage full or unavailable: ignore */
    }
  }, [messages, storageKey]);

  const [inputQuery, setInputQuery] = useState('');

  // Document comparison mode: pick 2 to 3 documents and compare them on a question
  const MAX_COMPARE_DOCS = 3;
  const [compareMode, setCompareMode] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [docsLoading, setDocsLoading] = useState(false);
  const [selectedDocIds, setSelectedDocIds] = useState([]);

  useEffect(() => {
    if (!compareMode) return;
    let cancelled = false;
    setDocsLoading(true);
    api
      .listDocuments()
      .then((list) => {
        if (cancelled) return;
        const ready = list.filter((d) => d.status === 'processed');
        setDocuments(ready);
        // forget selections for documents that no longer exist
        setSelectedDocIds((prev) => prev.filter((id) => ready.some((d) => d.id === id)));
      })
      .catch((err) => !cancelled && setError(err.message || 'Failed to load documents'))
      .finally(() => !cancelled && setDocsLoading(false));
    return () => {
      cancelled = true;
    };
  }, [compareMode]);

  const toggleDoc = (id) => {
    setSelectedDocIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      return prev.length >= MAX_COMPARE_DOCS ? prev : [...prev, id];
    });
  };
  const docLabel = (d) => d.title || d.filename;
  const canSend = compareMode ? selectedDocIds.length >= 2 : true;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  // Settings
  const [retrievalMode, setRetrievalMode] = useState('hybrid+rerank'); // 'dense' | 'hybrid' | 'hybrid+rerank'
  const [feedbackComment, setFeedbackComment] = useState({});
  const [activeFeedbackId, setActiveFeedbackId] = useState(null);

  const handleSend = async (e) => {
    e.preventDefault();
    if (!inputQuery.trim() || loading) return;

    if (compareMode && selectedDocIds.length < 2) {
      setError('Pick at least 2 documents to compare.');
      return;
    }

    const userQuestion = inputQuery.trim();
    setInputQuery('');
    setError('');

    // Conversation memory: send the last few messages so follow-ups like "explain it more" work
    const history = messages
      .filter((m) => !m.isError && m.text)
      .slice(-6)
      .map((m) => ({ role: m.sender === 'user' ? 'user' : 'assistant', content: m.text }));

    // Append the user message plus an empty assistant message that fills in as tokens arrive
    const stamp = new Date().toLocaleTimeString();
    const userMsg = {
      id: `usr_${Date.now()}`,
      sender: 'user',
      text: userQuestion,
      timestamp: stamp,
    };
    const comparing = compareMode;
    const compareDocs = comparing
      ? selectedDocIds.map((id) => documents.find((d) => d.id === id)).filter(Boolean).map((d) => ({ id: d.id, filename: docLabel(d) }))
      : null;
    const asstId = `asst_${Date.now()}`;
    const asstMsg = {
      id: asstId,
      sender: 'assistant',
      text: '',
      streaming: true,
      citations: [],
      latencyMs: 0,
      cacheHit: false,
      retrievalMode,
      compareDocs,
      feedback: null, // null | 1 | -1
      timestamp: stamp,
    };
    stickToBottom.current = true;
    setMessages((prev) => [...prev, userMsg, asstMsg]);
    setLoading(true);

    // Batch rapid tokens so the page re-renders at most ~25 times per second
    let received = '';
    let flushTimer = null;
    const flush = () => {
      flushTimer = null;
      const text = received;
      setMessages((prev) => prev.map((m) => (m.id === asstId ? { ...m, text } : m)));
    };

    try {
      const payload = comparing
        ? { question: userQuestion, retrieval_mode: retrievalMode, document_ids: selectedDocIds }
        : { question: userQuestion, retrieval_mode: retrievalMode, history };
      const res = await (comparing ? api.streamCompare : api.streamQuery)(payload, (token) => {
        received += token;
        if (!flushTimer) flushTimer = setTimeout(flush, 40);
      });

      if (flushTimer) clearTimeout(flushTimer);
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstId
            ? {
                ...m,
                text: res.answer,
                streaming: false,
                citations: res.citations || [],
                latencyMs: res.latency_ms,
                cacheHit: res.cache_hit,
                queryLogId: res.query_log_id,
                compareDocs: res.compared_documents || m.compareDocs,
              }
            : m
        )
      );
    } catch (err) {
      if (flushTimer) clearTimeout(flushTimer);
      setError(err.message || 'Query execution failed');
      setMessages((prev) =>
        prev.map((m) =>
          m.id === asstId
            ? {
                id: asstId,
                sender: 'assistant',
                text: `Error: ${err.message || 'Failed to generate response'}`,
                citations: [],
                latencyMs: 0,
                cacheHit: false,
                isError: true,
                timestamp: stamp,
              }
            : m
        )
      );
    } finally {
      setLoading(false);
    }
  };

  const handleFeedback = async (msgId, queryLogId, rating) => {
    if (!queryLogId) return;
    try {
      const comment = feedbackComment[msgId] || null;
      await api.submitFeedback({
        query_log_id: queryLogId,
        rating,
        comment,
      });

      setMessages((prev) =>
        prev.map((m) => (m.id === msgId ? { ...m, feedback: rating, feedbackSaved: true } : m))
      );
      setActiveFeedbackId(null);
    } catch (err) {
      alert(`Feedback submission failed: ${err.message}`);
    }
  };

  const lastMsg = messages[messages.length - 1];
  const waitingForFirstToken = loading && !(lastMsg?.streaming && lastMsg.text);

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 flex flex-col h-[calc(100vh-5rem)]">
      {/* Header & Controls Bar */}
      <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-4 mb-4 flex flex-col sm:flex-row justify-between items-start sm:items-center gap-3">
        <div>
          <h1 className="text-xl font-bold text-gray-900 tracking-tight flex items-center space-x-2">
            <span>Ask Your Documents</span>
          </h1>
        </div>

        {/* Configuration Selectors */}
        <div className="flex flex-wrap items-center gap-2">
          {/* Clear conversation */}
          {messages.length > 0 && (
            <button
              onClick={() => {
                setMessages([]);
                setError('');
                setActiveFeedbackId(null);
              }}
              title="Clear chat"
              className="flex items-center space-x-1 text-xs font-medium text-gray-600 bg-gray-50 border border-gray-200 px-2.5 py-1 rounded-lg hover:bg-gray-100 transition-colors"
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span>Clear chat</span>
            </button>
          )}

          {/* Compare documents toggle */}
          <button
            type="button"
            onClick={() => setCompareMode((v) => !v)}
            title="Compare 2 to 3 documents"
            className={`flex items-center space-x-1.5 text-xs font-medium px-2.5 py-1 rounded-lg border transition-colors ${
              compareMode
                ? 'bg-teal-50 text-teal-700 border-teal-300'
                : 'bg-gray-50 text-gray-600 border-gray-200 hover:bg-gray-100'
            }`}
          >
            <GitCompare className="h-3.5 w-3.5" />
            <span>Compare documents</span>
          </button>

          {/* Retrieval Mode: dense, hybrid, hybrid+rerank */}
          <div className="flex items-center space-x-1.5 bg-gray-50 border border-gray-200 px-2.5 py-1 rounded-lg">
            <SlidersHorizontal className="h-3.5 w-3.5 text-gray-500" />
            <select
              value={retrievalMode}
              onChange={(e) => setRetrievalMode(e.target.value)}
              className="text-xs font-medium text-gray-700 bg-transparent focus:outline-none cursor-pointer"
            >
              <option value="hybrid+rerank">{SEARCH_MODE_LABELS['hybrid+rerank']}</option>
              <option value="hybrid">{SEARCH_MODE_LABELS.hybrid}</option>
              <option value="dense">{SEARCH_MODE_LABELS.dense}</option>
            </select>
          </div>
        </div>
      </div>

      {/* Document picker (compare mode) */}
      {compareMode && (
        <div className="bg-teal-50/60 border border-teal-200 rounded-2xl p-4 mb-4">
          <p className="text-xs font-semibold text-teal-800 mb-2">
            Pick 2 to {MAX_COMPARE_DOCS} documents to compare ({selectedDocIds.length} selected)
          </p>
          {docsLoading ? (
            <p className="text-xs text-gray-500">Loading your documents...</p>
          ) : documents.length < 2 ? (
            <p className="text-xs text-gray-600">Upload at least two documents on the Documents page to compare them.</p>
          ) : (
            <div className="flex flex-wrap gap-2">
              {documents.map((d) => {
                const selected = selectedDocIds.includes(d.id);
                const locked = !selected && selectedDocIds.length >= MAX_COMPARE_DOCS;
                return (
                  <button
                    key={d.id}
                    type="button"
                    disabled={locked || loading}
                    onClick={() => toggleDoc(d.id)}
                    className={`text-xs px-3 py-1.5 rounded-full border transition-colors disabled:opacity-40 ${
                      selected
                        ? 'bg-teal-600 text-white border-teal-600'
                        : 'bg-white text-gray-700 border-gray-300 hover:border-teal-400'
                    }`}
                  >
                    {selected ? `${selectedDocIds.indexOf(d.id) + 1}. ` : ''}
                    {docLabel(d)}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* Messages Scroll Area */}
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto bg-white rounded-2xl shadow-sm border border-gray-200 p-6 space-y-6"
      >
        {messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-8 text-gray-400">
            <div className="h-12 w-12 rounded-2xl bg-indigo-50 text-indigo-600 flex items-center justify-center mb-3">
              <Sparkles className="h-6 w-6" />
            </div>
            <h3 className="text-base font-semibold text-gray-800">Ask a question over your documents</h3>
            <p className="text-xs text-gray-500 max-w-sm mt-1">
              Documents visible to your role, teams, and org will be searched. Inaccessible content is filtered directly inside SQL.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            msg.streaming && !msg.text ? null : (
            <div
              key={msg.id}
              className={`flex flex-col ${msg.sender === 'user' ? 'items-end' : 'items-start'}`}
            >
              {/* Message Bubble */}
              <div
                className={`max-w-2xl rounded-2xl px-5 py-4 ${
                  msg.sender === 'user'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : msg.isError
                    ? 'bg-red-50 border border-red-200 text-red-900'
                    : 'bg-gray-50 border border-gray-200/80 text-gray-900'
                }`}
              >
                <div className="flex items-center space-x-2 mb-1.5">
                  {msg.sender === 'user' ? (
                    <User className="h-4 w-4 text-indigo-200" />
                  ) : (
                    <Bot className="h-4 w-4 text-indigo-600" />
                  )}
                  <span className="text-xs font-semibold opacity-75">
                    {msg.sender === 'user' ? 'You' : 'SecureRAG Assistant'}
                  </span>
                  <span className="text-[10px] opacity-50">{msg.timestamp}</span>
                </div>

                {msg.sender === 'assistant' && !msg.isError ? (
                  <MarkdownMessage text={msg.text} />
                ) : (
                  <div className="text-sm leading-relaxed whitespace-pre-wrap">{msg.text}</div>
                )}

                {msg.streaming && (
                  <span className="mt-2 inline-block h-2 w-2 rounded-full bg-indigo-500 animate-pulse" />
                )}

                {/* Assistant Metadata Badges */}
                {msg.sender === 'assistant' && !msg.isError && !msg.streaming && (
                  <div className="mt-4 pt-3 border-t border-gray-200 flex flex-wrap items-center gap-2">
                    {/* Latency Badge */}
                    <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-gray-100 text-gray-700">
                      <Clock className="h-3 w-3 text-gray-500" />
                      <span>{Math.round(msg.latencyMs)} ms</span>
                    </span>

                    {/* Cache Badge */}
                    {msg.cacheHit ? (
                      <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                        <Zap className="h-3 w-3 fill-emerald-600 text-emerald-600" />
                        <span>Cache Hit</span>
                      </span>
                    ) : (
                      <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-blue-50 text-blue-700 border border-blue-200">
                        <span>Live Retrieval</span>
                      </span>
                    )}

                    {/* Comparison Badge */}
                    {msg.compareDocs && msg.compareDocs.length > 0 && (
                      <span
                        title={msg.compareDocs.map((d) => d.filename).join(' vs ')}
                        className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md text-[11px] font-medium bg-teal-50 text-teal-700 border border-teal-200 max-w-[16rem]"
                      >
                        <GitCompare className="h-3 w-3 flex-shrink-0" />
                        <span className="truncate">Compared: {msg.compareDocs.map((d) => d.filename).join(' vs ')}</span>
                      </span>
                    )}

                    {/* Retrieval Mode Badge */}
                    <span className="inline-flex items-center px-2 py-0.5 rounded-md text-[11px] font-medium bg-purple-50 text-purple-700 border border-purple-200">
                      {SEARCH_MODE_LABELS[msg.retrievalMode] || msg.retrievalMode}
                    </span>

                    {/* Feedback buttons */}
                    {msg.queryLogId && (
                      <div className="ml-auto flex items-center space-x-1">
                        <button
                          onClick={() => handleFeedback(msg.id, msg.queryLogId, 1)}
                          title="Thumbs Up"
                          className={`p-1 rounded hover:bg-gray-200 transition-colors ${
                            msg.feedback === 1 ? 'text-green-600 font-bold' : 'text-gray-400'
                          }`}
                        >
                          <ThumbsUp className="h-3.5 w-3.5" />
                        </button>

                        <button
                          onClick={() => {
                            setActiveFeedbackId(activeFeedbackId === msg.id ? null : msg.id);
                            handleFeedback(msg.id, msg.queryLogId, -1);
                          }}
                          title="Thumbs Down"
                          className={`p-1 rounded hover:bg-gray-200 transition-colors ${
                            msg.feedback === -1 ? 'text-red-600 font-bold' : 'text-gray-400'
                          }`}
                        >
                          <ThumbsDown className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {/* Feedback Comment Drawer */}
                {activeFeedbackId === msg.id && (
                  <div className="mt-3 p-3 bg-white rounded-lg border border-gray-200 space-y-2">
                    <label className="block text-xs font-semibold text-gray-700">
                      Add details about what was wrong with this answer:
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. Missed confidential policy update..."
                      value={feedbackComment[msg.id] || ''}
                      onChange={(e) =>
                        setFeedbackComment({ ...feedbackComment, [msg.id]: e.target.value })
                      }
                      className="w-full text-xs px-2.5 py-1.5 border border-gray-300 rounded focus:ring-1 focus:ring-indigo-500"
                    />
                    <div className="flex justify-end">
                      <button
                        onClick={() => handleFeedback(msg.id, msg.queryLogId, -1)}
                        className="px-2.5 py-1 text-xs bg-indigo-600 text-white rounded font-medium hover:bg-indigo-700"
                      >
                        Submit Feedback
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </div>
            )
          ))
        )}

        {waitingForFirstToken && (
          <div className="flex items-center space-x-2 text-gray-400 text-sm">
            <Loader2 className="h-4 w-4 animate-spin text-indigo-600" />
            <span>Retrieving permitted chunks & generating answer...</span>
          </div>
        )}
      </div>

      {/* Query Input Box */}
      <form onSubmit={handleSend} className="mt-4 flex space-x-3">
        <input
          type="text"
          value={inputQuery}
          onChange={(e) => setInputQuery(e.target.value)}
          placeholder={
            compareMode
              ? 'What should be compared? e.g. leave policy, pricing, requirements...'
              : 'Ask a question across permitted documents...'
          }
          disabled={loading}
          className="flex-1 px-4 py-3 bg-white text-sm border border-gray-300 rounded-xl shadow-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 focus:border-indigo-500"
        />
        <button
          type="submit"
          disabled={loading || !inputQuery.trim() || !canSend}
          className="px-5 py-3 bg-indigo-600 hover:bg-indigo-700 text-white rounded-xl font-medium text-sm transition-colors disabled:opacity-50 flex items-center space-x-1.5 shadow-sm"
        >
          <Send className="h-4 w-4" />
          <span className="hidden sm:inline">Send</span>
        </button>
      </form>
    </div>
  );
}
