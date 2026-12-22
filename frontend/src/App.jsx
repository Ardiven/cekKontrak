import React, { useState, useEffect } from 'react';
import Navbar from './components/Navbar';
import UnggahView from './components/UnggahView';
import DashboardView from './components/DashboardView';
import TanyaView from './components/TanyaView';
import RiwayatView from './components/RiwayatView';
import RevisiView from './components/RevisiView';
import Toast from './components/Toast';

export default function App() {
  const [view, setView] = useState('unggah'); // 'unggah', 'analisis', 'tanya', 'revisi', 'riwayat'
  const [currentDoc, setCurrentDoc] = useState(null);
  // Draf revisi kontrak (fitur modifikasi): dibagi antara halaman Analisis, Revisi, dan Tanya AI
  const [draft, setDraft] = useState(null);
  const [draftBusy, setDraftBusy] = useState(null); // kunci aksi yang sedang berjalan, mis. 'saran:2'
  const [revMessages, setRevMessages] = useState([]);
  const [revSending, setRevSending] = useState(false);
  const [tanyaMode, setTanyaMode] = useState('tanya'); // 'tanya' | 'edit'
  const [isLoading, setIsLoading] = useState(false);
  const [toast, setToast] = useState('');
  const [sampleContracts, setSampleContracts] = useState({});

  useEffect(() => {
    fetch('/api/samples')
      .then((res) => res.json())
      .then((data) => setSampleContracts(data))
      .catch((err) => console.warn('Could not load samples:', err));
  }, []);

  const showToast = (msg, ms = 3000) => {
    setToast(msg);
    setTimeout(() => setToast(''), ms);
  };

  const fetchDraft = async (docId) => {
    try {
      const res = await fetch(`/api/documents/${docId}/draft`);
      if (res.ok) setDraft(await res.json());
    } catch (err) {
      console.warn('Draf revisi belum bisa dimuat:', err);
    }
  };

  const openDocument = (docData) => {
    setCurrentDoc(docData);
    setDraft(null);
    setRevMessages([]);
    setTanyaMode('tanya');
    fetchDraft(docData.document_id);
  };

  // Semua aksi draf memakai helper ini: backend selalu mengembalikan draf terbaru.
  const draftRequest = async (path, { method = 'POST', body, key = path, success } = {}) => {
    if (!currentDoc) return null;
    setDraftBusy(key);
    try {
      const res = await fetch(`/api/documents/${currentDoc.document_id}/draft${path}`, {
        method,
        headers: body ? { 'Content-Type': 'application/json' } : undefined,
        body: body ? JSON.stringify(body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        const detail = Array.isArray(data.detail) ? data.detail[0]?.msg : data.detail;
        throw new Error(detail || 'Gagal memperbarui draf revisi.');
      }
      setDraft(data);
      if (data.notice) showToast(data.notice, 7000);
      else if (success) showToast(success);
      return data;
    } catch (err) {
      showToast(err.message, 6000);
      return null;
    } finally {
      setDraftBusy(null);
    }
  };

  const sendRevisionMessage = async (text) => {
    if (!currentDoc || revSending || !text.trim()) return;
    const history = revMessages.map((m) => ({ role: m.role, content: m.content }));
    setRevMessages((prev) => [...prev, { role: 'user', content: text }]);
    setRevSending(true);
    try {
      const res = await fetch(`/api/documents/${currentDoc.document_id}/draft/assistant`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ message: text, history }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'Asisten revisi gagal menjawab.');
      setRevMessages((prev) => [
        ...prev,
        {
          role: 'assistant',
          content: data.reply,
          model_used: data.model_used,
          operations: (data.operations || []).map((op) => ({ ...op, state: 'menunggu' })),
        },
      ]);
    } catch (err) {
      setRevMessages((prev) => [...prev, { role: 'assistant', content: `Terjadi kendala: ${err.message}`, operations: [] }]);
    } finally {
      setRevSending(false);
    }
  };

  // Setuju / Tolak usulan asisten. state: 'menunggu' | 'diterapkan' | 'ditolak'
  const resolveOperation = async (msgIndex, opIndex, accept) => {
    const setState = (state) =>
      setRevMessages((prev) =>
        prev.map((m, i) =>
          i !== msgIndex ? m : { ...m, operations: m.operations.map((op, j) => (j === opIndex ? { ...op, state } : op)) }
        )
      );
    if (!accept) {
      setState('ditolak');
      return;
    }
    const op = revMessages[msgIndex]?.operations?.[opIndex];
    if (!op) return;
    const { state: _ignored, ...operation } = op;
    const data = await draftRequest('/operations', {
      body: { operations: [operation] },
      key: `op:${msgIndex}:${opIndex}`,
      success: 'Perubahan diterapkan ke draf',
    });
    if (data) setState('diterapkan');
  };

  const handleEditRequestFromChat = (text) => {
    setTanyaMode('edit');
    sendRevisionMessage(text);
  };

  const handleCopy = (text) => {
    navigator.clipboard
      .writeText(text)
      .then(() => {
        showToast('Disalin');
      })
      .catch(() => {
        prompt('Salin teks berikut:', text);
      });
  };

  const handleLoadSample = (key) => {
    const sample = sampleContracts[key];
    if (!sample) return;
    handleAnalyze({
      type: 'text',
      text: sample.text,
      title: sample.title,
      contractType: sample.contract_type,
    });
  };

  const handleAnalyze = async ({ type, file, text, title, contractType }) => {
    setIsLoading(true);
    try {
      let res;
      if (type === 'pdf') {
        const formData = new FormData();
        formData.append('file', file);
        if (title) formData.append('title', title);
        if (contractType) formData.append('contract_type', contractType);

        res = await fetch('/api/analyze', {
          method: 'POST',
          body: formData,
        });
      } else {
        const payload = {
          text: text,
          title: title || 'Kontrak Input Teks',
          contract_type: contractType || 'lainnya',
        };

        res = await fetch('/api/analyze/json', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
      }

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Gagal memproses analisis kontrak.');
      }

      const docData = await res.json();
      openDocument(docData);
      setView('analisis');
    } catch (error) {
      alert(`Terjadi kesalahan: ${error.message}`);
    } finally {
      setIsLoading(false);
    }
  };

  const handleSelectHistoryDoc = async (docId) => {
    setIsLoading(true);
    try {
      const res = await fetch(`/api/documents/${docId}`);
      if (!res.ok) throw new Error('Gagal mengambil dokumen riwayat.');
      const docData = await res.json();
      openDocument(docData);
      setView('analisis');
    } catch (err) {
      alert(err.message);
    } finally {
      setIsLoading(false);
    }
  };

  const handleHighlightClause = (clauseNum) => {
    setView('analisis');
    setTimeout(() => {
      const el = document.getElementById(`clause-card-${clauseNum}`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      }
    }, 150);
  };

  // Safe navigation handler
  const handleSetView = (newView) => {
    if ((newView === 'analisis' || newView === 'tanya' || newView === 'revisi') && !currentDoc) {
      setView('unggah');
      return;
    }
    setView(newView);
  };

  return (
    <div className="min-h-screen bg-white flex flex-col font-sans text-slate-900">
      
      {/* Top Fixed Navbar (56px) */}
      <Navbar currentView={view} setView={handleSetView} />

      {/* Main Page Content (with top padding for fixed navbar) */}
      <main className="flex-1 w-full pt-14">
        {view === 'unggah' && (
          <UnggahView
            onAnalyze={handleAnalyze}
            isLoading={isLoading}
            onLoadSample={handleLoadSample}
          />
        )}

        {view === 'analisis' && currentDoc && (
          <DashboardView
            doc={currentDoc}
            onOpenChat={() => setView('tanya')}
            onNewAnalysis={() => setView('unggah')}
            onCopy={handleCopy}
            draft={draft}
            draftBusy={draftBusy}
            onApproveSuggestion={(nomor) =>
              draftRequest('/apply-suggestion', {
                body: { nomor_pasal: nomor },
                key: `saran-asal:${nomor}`,
                success: `Saran Pasal ${nomor} diterapkan ke draf revisi`,
              })
            }
            onOpenRevision={() => setView('revisi')}
          />
        )}

        {view === 'revisi' && currentDoc && (
          <RevisiView
            doc={currentDoc}
            draft={draft}
            draftBusy={draftBusy}
            draftRequest={draftRequest}
            revMessages={revMessages}
            revSending={revSending}
            onSendRevision={sendRevisionMessage}
            onResolveOperation={resolveOperation}
            onBackToDashboard={() => setView('analisis')}
          />
        )}

        {view === 'tanya' && currentDoc && (
          <TanyaView
            doc={currentDoc}
            onBackToDashboard={() => setView('analisis')}
            onHighlightClause={handleHighlightClause}
            mode={tanyaMode}
            onModeChange={setTanyaMode}
            onEditRequest={handleEditRequestFromChat}
            revMessages={revMessages}
            revSending={revSending}
            onSendRevision={sendRevisionMessage}
            onResolveOperation={resolveOperation}
            draftBusy={draftBusy}
            onOpenRevision={() => setView('revisi')}
          />
        )}

        {view === 'riwayat' && (
          <RiwayatView
            onSelectDoc={handleSelectHistoryDoc}
            onGoToUpload={() => setView('unggah')}
          />
        )}
      </main>

      {/* Footer */}
      <footer className="py-6 border-t border-slate-200 mt-auto text-center text-xs text-slate-500">
        CekKontrak membantu memahami kontrak, bukan pengganti nasihat hukum.
      </footer>

      {/* Minimal Toast Notification */}
      <Toast message={toast} />

    </div>
  );
}
