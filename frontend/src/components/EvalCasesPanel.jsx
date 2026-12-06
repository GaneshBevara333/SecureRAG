import React, { useState, useEffect } from 'react';
import { api } from '../api';
import { ClipboardList, Plus, Trash2, ThumbsDown, Loader2, AlertCircle, CheckCircle2 } from 'lucide-react';

// Admin tool: build the test set that "Run Eval" measures.
// A test case = a question + the document that should be found for it.
export default function EvalCasesPanel({ onCountChange }) {
  const [cases, setCases] = useState([]);
  const [documents, setDocuments] = useState([]);
  const [feedbackItems, setFeedbackItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [success, setSuccess] = useState('');

  const [question, setQuestion] = useState('');
  const [expectedDocId, setExpectedDocId] = useState('');
  const [saving, setSaving] = useState(false);
  const [promoteDoc, setPromoteDoc] = useState({}); // query_log_id -> chosen document id
  const [promotingId, setPromotingId] = useState(null);

  const docName = (id) => {
    const d = documents.find((x) => x.id === id);
    return d ? d.title || d.filename : id ? 'Deleted document' : '-';
  };

  const load = async () => {
    try {
      const [caseList, docList, fbList] = await Promise.all([
        api.listEvalCases(),
        api.listDocuments(),
        api.listNegativeFeedback(),
      ]);
      setCases(caseList);
      setDocuments(docList);
      setFeedbackItems(fbList);
      onCountChange?.(caseList.length);
    } catch (err) {
      setError(err.message || 'Failed to load test cases');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleAdd = async (e) => {
    e.preventDefault();
    if (!question.trim() || !expectedDocId) return;
    setSaving(true);
    setError('');
    setSuccess('');
    try {
      await api.createEvalCase({ question: question.trim(), expected_doc_id: expectedDocId });
      setQuestion('');
      setSuccess('Test case added.');
      await load();
    } catch (err) {
      setError(err.message || 'Failed to add test case');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (caseId) => {
    setError('');
    setSuccess('');
    try {
      await api.deleteEvalCase(caseId);
      await load();
    } catch (err) {
      setError(err.message || 'Failed to delete test case');
    }
  };

  const handlePromote = async (item) => {
    setPromotingId(item.query_log_id);
    setError('');
    setSuccess('');
    try {
      await api.promoteFeedback({
        query_log_id: item.query_log_id,
        expected_doc_id: promoteDoc[item.query_log_id] || null,
      });
      setSuccess('Added to your test cases.');
      await load();
    } catch (err) {
      setError(err.message || 'Failed to add this answer as a test case');
    } finally {
      setPromotingId(null);
    }
  };

  return (
    <div className="bg-white rounded-2xl shadow-sm border border-gray-200 p-6 space-y-6">
      <div>
        <h2 className="text-base font-semibold text-gray-900 flex items-center space-x-2">
          <ClipboardList className="h-4 w-4 text-indigo-600" />
          <span>Test Cases ({cases.length})</span>
        </h2>
        <p className="text-xs text-gray-500 mt-1">
          Each test case is a question plus the document that should answer it. "Run Eval" checks how often search finds
          that document.
        </p>
      </div>

      {error && (
        <div className="flex items-center space-x-2 p-3 text-sm rounded-lg bg-red-50 text-red-700 border border-red-200">
          <AlertCircle className="h-4 w-4 flex-shrink-0" />
          <span>{error}</span>
        </div>
      )}
      {success && (
        <div className="flex items-center space-x-2 p-3 text-sm rounded-lg bg-green-50 text-green-700 border border-green-200">
          <CheckCircle2 className="h-4 w-4 flex-shrink-0" />
          <span>{success}</span>
        </div>
      )}

      {/* Add a test case */}
      <form onSubmit={handleAdd} className="grid grid-cols-1 md:grid-cols-12 gap-3 items-end">
        <div className="md:col-span-6">
          <label className="block text-xs font-semibold uppercase text-gray-600 mb-1">Question</label>
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. What is the warranty period?"
            required
            className="w-full px-3 py-2 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500"
          />
        </div>
        <div className="md:col-span-4">
          <label className="block text-xs font-semibold uppercase text-gray-600 mb-1">Document with the answer</label>
          <select
            value={expectedDocId}
            onChange={(e) => setExpectedDocId(e.target.value)}
            required
            className="w-full px-3 py-2 text-sm border border-gray-300 rounded-lg focus:ring-2 focus:ring-indigo-500 bg-white"
          >
            <option value="">Select a document...</option>
            {documents.map((d) => (
              <option key={d.id} value={d.id}>
                {d.title || d.filename}
              </option>
            ))}
          </select>
        </div>
        <button
          type="submit"
          disabled={saving || !question.trim() || !expectedDocId}
          className="md:col-span-2 px-4 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded-lg text-sm font-medium transition-colors disabled:opacity-50 flex items-center justify-center space-x-1.5"
        >
          {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Plus className="h-4 w-4" />}
          <span>Add</span>
        </button>
      </form>

      {/* Existing cases */}
      {loading ? (
        <p className="text-sm text-gray-400">Loading test cases...</p>
      ) : cases.length === 0 ? (
        <p className="text-sm text-gray-500 bg-gray-50 border border-dashed border-gray-300 rounded-lg p-4">
          No test cases yet. Add a few questions above (5 to 10 is a good start), then run an evaluation.
        </p>
      ) : (
        <div className="overflow-x-auto border border-gray-200 rounded-lg">
          <table className="w-full text-left text-sm text-gray-600">
            <thead className="bg-gray-50 text-xs uppercase font-semibold text-gray-500">
              <tr>
                <th className="px-4 py-2">Question</th>
                <th className="px-4 py-2">Expected document</th>
                <th className="px-4 py-2">Source</th>
                <th className="px-4 py-2 w-12"></th>
              </tr>
            </thead>
            <tbody className="divide-y divide-gray-200">
              {cases.map((c) => (
                <tr key={c.id} className="hover:bg-gray-50">
                  <td className="px-4 py-2 text-gray-900">{c.question}</td>
                  <td className="px-4 py-2">{docName(c.expected_doc_id)}</td>
                  <td className="px-4 py-2">
                    <span
                      className={`inline-block px-2 py-0.5 rounded text-xs font-semibold ${
                        c.source === 'feedback' ? 'bg-amber-100 text-amber-800' : 'bg-gray-100 text-gray-700'
                      }`}
                    >
                      {c.source === 'feedback' ? 'from feedback' : 'manual'}
                    </span>
                  </td>
                  <td className="px-4 py-2 text-right">
                    <button
                      onClick={() => handleDelete(c.id)}
                      title="Delete test case"
                      className="text-gray-400 hover:text-red-600"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Thumbs-down answers that can become test cases */}
      <div>
        <h3 className="text-sm font-semibold text-gray-900 flex items-center space-x-2">
          <ThumbsDown className="h-4 w-4 text-amber-600" />
          <span>Answers users marked as bad ({feedbackItems.length})</span>
        </h3>
        <p className="text-xs text-gray-500 mt-1 mb-3">
          Turn a bad answer into a test case, so future evaluations check that it gets fixed.
        </p>
        {feedbackItems.length === 0 ? (
          <p className="text-sm text-gray-400">No thumbs-down feedback yet.</p>
        ) : (
          <ul className="space-y-3">
            {feedbackItems.map((item) => (
              <li key={item.query_log_id} className="border border-gray-200 rounded-lg p-3 text-sm">
                <p className="font-medium text-gray-900">{item.question}</p>
                {item.comment && <p className="text-xs text-gray-600 mt-1">Comment: {item.comment}</p>}
                <div className="mt-2 flex flex-col sm:flex-row gap-2 sm:items-center">
                  {item.already_promoted ? (
                    <span className="inline-flex items-center space-x-1 text-xs font-semibold text-green-700">
                      <CheckCircle2 className="h-3.5 w-3.5" />
                      <span>Already a test case</span>
                    </span>
                  ) : (
                    <>
                      <select
                        value={promoteDoc[item.query_log_id] || ''}
                        onChange={(e) => setPromoteDoc((prev) => ({ ...prev, [item.query_log_id]: e.target.value }))}
                        className="flex-1 px-2 py-1.5 text-xs border border-gray-300 rounded-lg bg-white"
                      >
                        <option value="">Document with the right answer (optional)</option>
                        {documents.map((d) => (
                          <option key={d.id} value={d.id}>
                            {d.title || d.filename}
                          </option>
                        ))}
                      </select>
                      <button
                        onClick={() => handlePromote(item)}
                        disabled={promotingId === item.query_log_id}
                        className="px-3 py-1.5 text-xs font-medium text-white bg-amber-600 hover:bg-amber-700 rounded-lg disabled:opacity-50"
                      >
                        {promotingId === item.query_log_id ? 'Adding...' : 'Add as test case'}
                      </button>
                    </>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
