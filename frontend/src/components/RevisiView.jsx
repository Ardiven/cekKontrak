import React, { useMemo, useState } from 'react';
import RevisionChat from './RevisionChat';

const STATUS_META = {
  asli: { label: 'Asli', className: 'bg-slate-100 text-slate-600 border-slate-200' },
  diubah: { label: 'Diubah', className: 'bg-amber-100 text-amber-800 border-amber-200' },
  baru: { label: 'Baru', className: 'bg-emerald-100 text-emerald-800 border-emerald-200' },
};

const RISK_META = {
  merah: { dot: 'bg-rose-500', text: 'text-rose-700', label: 'Berisiko' },
  kuning: { dot: 'bg-amber-500', text: 'text-amber-700', label: 'Perlu teliti' },
  hijau: { dot: 'bg-emerald-500', text: 'text-emerald-700', label: 'Aman' },
};

const btn = 'h-8 px-3 rounded text-xs font-medium transition-colors cursor-pointer disabled:opacity-40 disabled:cursor-not-allowed';
const btnOutline = `${btn} border border-slate-200 text-slate-700 hover:bg-slate-50`;
const btnPrimary = `${btn} bg-accent hover:bg-accent-hover text-white`;

function AddClauseForm({ afterId, afterLabel, busy, onSubmit, onCancel }) {
  const [mode, setMode] = useState('ai');
  const [instruksi, setInstruksi] = useState('');
  const [judul, setJudul] = useState('');
  const [isi, setIsi] = useState('');
  const canSubmit = mode === 'ai' ? instruksi.trim().length >= 5 : isi.trim().length >= 10;

  const submit = async (e) => {
    e.preventDefault();
    if (!canSubmit || busy) return;
    const body = mode === 'ai'
      ? { instruksi: instruksi.trim(), judul: judul.trim() || null, setelah_id: afterId }
      : { isi: isi.trim(), judul: judul.trim() || null, setelah_id: afterId };
    const ok = await onSubmit(body);
    if (ok) {
      setInstruksi('');
      setJudul('');
      setIsi('');
    }
  };

  return (
    <form onSubmit={submit} className="rounded-lg border border-accent/30 bg-white p-4 space-y-3">
      <div className="flex items-center justify-between gap-2">
        <div className="text-sm font-semibold text-slate-900">Tambah pasal {afterLabel}</div>
        {onCancel && (
          <button type="button" onClick={onCancel} className="text-slate-400 hover:text-slate-700" aria-label="Tutup">
            <span className="material-symbols-outlined text-[18px]">close</span>
          </button>
        )}
      </div>
      <div className="inline-flex rounded border border-slate-200 p-0.5 text-xs">
        {[['ai', 'Minta AI menyusun'], ['manual', 'Tulis sendiri']].map(([key, label]) => (
          <button
            key={key}
            type="button"
            onClick={() => setMode(key)}
            className={`px-3 py-1 rounded cursor-pointer ${mode === key ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-50'}`}
          >
            {label}
          </button>
        ))}
      </div>
      <input
        type="text"
        value={judul}
        onChange={(e) => setJudul(e.target.value)}
        placeholder="Judul pasal (opsional), mis. PENGEMBALIAN DEPOSIT"
        className="w-full h-9 px-3 rounded border border-slate-200 text-sm focus:outline-none focus:border-accent"
      />
      {mode === 'ai' ? (
        <textarea
          value={instruksi}
          onChange={(e) => setInstruksi(e.target.value)}
          rows={3}
          placeholder="Jelaskan pasal yang kamu mau, mis. 'deposit dikembalikan paling lambat 7 hari setelah sewa berakhir'"
          className="w-full px-3 py-2 rounded border border-slate-200 text-sm focus:outline-none focus:border-accent"
        />
      ) : (
        <textarea
          value={isi}
          onChange={(e) => setIsi(e.target.value)}
          rows={5}
          placeholder="Tulis isi pasal di sini…"
          className="w-full px-3 py-2 rounded border border-slate-200 text-sm focus:outline-none focus:border-accent"
        />
      )}
      <div className="flex items-center gap-3">
        <button type="submit" disabled={!canSubmit || busy} className={btnPrimary}>
          {busy ? (mode === 'ai' ? 'AI sedang menyusun…' : 'Menelaah…') : mode === 'ai' ? 'Susun & tambahkan' : 'Tambahkan'}
        </button>
        <span className="text-[11px] text-slate-500">Pasal baru otomatis ditelaah risikonya dan diberi saran perbaikan.</span>
      </div>
    </form>
  );
}

function ClauseCard({ clause, original, busyKey, draftRequest, insertOpen, onToggleInsert }) {
  const [editing, setEditing] = useState(false);
  const [judul, setJudul] = useState(clause.judul || '');
  const [isi, setIsi] = useState(clause.isi);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const status = STATUS_META[clause.status] || STATUS_META.asli;
  const level = clause.review?.level || (clause.status === 'asli' ? original?.level : null);
  const risk = level ? RISK_META[level] : null;
  const suggestion = clause.review ? clause.review.saran_revisi : clause.status === 'asli' ? original?.saran_revisi : null;
  const reason = clause.review ? clause.review.alasan : clause.status === 'asli' ? original?.alasan : null;
  const isBusy = (key) => busyKey === key;

  const startEdit = () => {
    setJudul(clause.judul || '');
    setIsi(clause.isi);
    setEditing(true);
  };

  const saveEdit = async () => {
    const data = await draftRequest(`/clauses/${clause.id}`, {
      method: 'PUT',
      body: { judul: judul.trim() || null, isi: isi.trim(), telaah: true },
      key: `edit:${clause.id}`,
      success: `Pasal ${clause.nomor_pasal} disimpan`,
    });
    if (data) setEditing(false);
  };

  return (
    <div id={`draft-clause-${clause.id}`} className="py-4">
      <div className="flex items-center gap-2 flex-wrap">
        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${status.className}`}>
          {status.label}
        </span>
        <span className="text-sm font-semibold text-slate-900">
          Pasal {clause.nomor_pasal} {clause.judul ? `· ${clause.judul}` : ''}
        </span>
        {risk && (
          <span className={`inline-flex items-center gap-1 text-xs font-medium ${risk.text}`}>
            <span className={`w-2 h-2 rounded-full ${risk.dot}`} />
            {risk.label}
          </span>
        )}
        {clause.review?.model_used === 'heuristic' && (
          <span className="text-[10px] uppercase tracking-wide text-amber-800 bg-amber-100 border border-amber-200 rounded px-1.5 py-0.5">
            Kata kunci
          </span>
        )}
      </div>

      {editing ? (
        <div className="mt-3 space-y-2">
          <input
            type="text"
            value={judul}
            onChange={(e) => setJudul(e.target.value)}
            placeholder="Judul pasal"
            className="w-full h-9 px-3 rounded border border-slate-200 text-sm focus:outline-none focus:border-accent"
          />
          <textarea
            value={isi}
            onChange={(e) => setIsi(e.target.value)}
            rows={Math.min(14, Math.max(4, Math.ceil(isi.length / 80)))}
            className="w-full px-3 py-2 rounded border border-slate-200 text-[15px] leading-[26px] focus:outline-none focus:border-accent"
          />
          <div className="flex gap-2">
            <button type="button" onClick={saveEdit} disabled={isi.trim().length < 3 || isBusy(`edit:${clause.id}`)} className={btnPrimary}>
              {isBusy(`edit:${clause.id}`) ? 'Menyimpan & menelaah…' : 'Simpan & telaah'}
            </button>
            <button type="button" onClick={() => setEditing(false)} className={btnOutline}>
              Batal
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-2 text-[15px] leading-[26px] text-slate-800 bg-slate-50 border border-slate-200 rounded p-3 whitespace-pre-line">
          {clause.isi}
        </div>
      )}

      {clause.catatan && clause.status !== 'asli' && (
        <p className="mt-1.5 text-xs text-slate-500 italic">{clause.catatan}</p>
      )}

      {clause.status === 'diubah' && original && original.isi !== clause.isi && (
        <details className="mt-2 text-xs">
          <summary className="cursor-pointer text-slate-500 hover:text-slate-800">Lihat teks asli</summary>
          <p className="mt-1 whitespace-pre-line text-slate-500 line-through decoration-slate-300">{original.isi}</p>
        </details>
      )}

      {!editing && reason && level !== 'hijau' && (
        <p className="mt-3 text-sm text-slate-700">
          <span className="font-semibold text-slate-900">{level === 'merah' ? 'Kenapa berisiko: ' : 'Perlu diteliti: '}</span>
          {reason}
        </p>
      )}

      {!editing && suggestion && (
        <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-3 flex flex-col sm:flex-row sm:items-start gap-3">
          <div className="flex-1 min-w-0">
            <div className="text-xs font-semibold text-slate-900 mb-1">Saran perbaikan</div>
            <p className="text-sm text-slate-800 italic leading-relaxed">"{suggestion}"</p>
          </div>
          <button
            type="button"
            onClick={() =>
              draftRequest('/apply-suggestion', {
                body: { clause_id: clause.id },
                key: `saran:${clause.id}`,
                success: `Saran diterapkan ke Pasal ${clause.nomor_pasal}`,
              })
            }
            disabled={!!busyKey}
            className={`${btnPrimary} shrink-0`}
            title="AI menulis ulang pasal ini dengan menerapkan saran"
          >
            {isBusy(`saran:${clause.id}`) ? 'Menerapkan…' : 'Setuju'}
          </button>
        </div>
      )}

      {!editing && clause.review && level === 'hijau' && clause.status !== 'asli' && (
        <p className="mt-2 text-xs text-emerald-700">✓ Ditelaah: {clause.review.alasan}</p>
      )}

      {!editing && (
        <div className="mt-3 flex items-center gap-3 flex-wrap text-xs">
          <button type="button" onClick={startEdit} className="text-accent hover:underline cursor-pointer">Ubah</button>
          {confirmDelete ? (
            <span className="inline-flex items-center gap-2">
              <span className="text-slate-600">Hapus pasal ini?</span>
              <button
                type="button"
                onClick={() => draftRequest(`/clauses/${clause.id}`, { method: 'DELETE', key: `hapus:${clause.id}`, success: `Pasal ${clause.nomor_pasal} dihapus` })}
                className="text-rose-700 font-semibold hover:underline cursor-pointer"
              >
                Ya, hapus
              </button>
              <button type="button" onClick={() => setConfirmDelete(false)} className="text-slate-500 hover:underline cursor-pointer">Batal</button>
            </span>
          ) : (
            <button type="button" onClick={() => setConfirmDelete(true)} className="text-rose-700 hover:underline cursor-pointer">Hapus</button>
          )}
          {clause.status !== 'asli' && (
            <button
              type="button"
              onClick={() => draftRequest(`/clauses/${clause.id}/review`, { key: `telaah:${clause.id}`, success: 'Telaah diperbarui' })}
              disabled={!!busyKey}
              className="text-accent hover:underline cursor-pointer disabled:opacity-40"
            >
              {isBusy(`telaah:${clause.id}`) ? 'Menelaah…' : 'Telaah ulang'}
            </button>
          )}
          <button type="button" onClick={onToggleInsert} className="text-slate-600 hover:text-slate-900 hover:underline cursor-pointer">
            {insertOpen ? 'Tutup form sisip' : '+ Sisipkan pasal setelah ini'}
          </button>
        </div>
      )}
    </div>
  );
}

export default function RevisiView({
  doc,
  draft,
  draftBusy,
  draftRequest,
  revMessages,
  revSending,
  onSendRevision,
  onResolveOperation,
  onBackToDashboard,
}) {
  const [insertAfter, setInsertAfter] = useState(null);
  const [markChanges, setMarkChanges] = useState(false);
  const [confirmReset, setConfirmReset] = useState(false);

  const originals = useMemo(() => {
    const map = {};
    (doc?.clauses || []).forEach((c) => {
      map[c.nomor_pasal] = c;
    });
    return map;
  }, [doc]);

  if (!draft) {
    return <div className="max-w-5xl mx-auto px-4 sm:px-6 py-10 text-sm text-slate-500">Memuat draf revisi…</div>;
  }

  const changed = draft.clauses.filter((c) => c.status !== 'asli').length + (draft.deleted_original?.length || 0);
  const risky = draft.clauses.filter((c) => (c.review?.level || (c.status === 'asli' ? originals[c.asal_pasal]?.level : null)) === 'merah').length;
  const downloadUrl = (format) => `/api/documents/${doc.document_id}/draft/download?format=${format}&tandai=${markChanges}`;

  const addClause = async (body) => {
    const data = await draftRequest('/clauses', { body, key: 'tambah', success: 'Pasal baru ditambahkan' });
    if (data) setInsertAfter(null);
    return !!data;
  };

  const userChanges = (draft.changes || []).slice().reverse();

  return (
    <div className="max-w-6xl mx-auto px-4 sm:px-6 py-6">
      <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-3 pb-4 border-b border-slate-200 mb-4">
        <div className="min-w-0">
          <h1 className="text-lg sm:text-xl font-bold text-slate-900 tracking-tight">
            Revisi kontrak · <span className="font-normal text-slate-600">{doc.title}</span>
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            {draft.clauses.length} pasal · {changed} perubahan · {risky} pasal masih berisiko tinggi
          </p>
        </div>
        <button type="button" onClick={onBackToDashboard} className={`${btnOutline} shrink-0 self-start`}>
          ← Analisis
        </button>
      </div>

      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3 mb-4">
        <div className="flex items-center gap-2 flex-wrap">
          <button
            type="button"
            onClick={() => draftRequest('/undo', { key: 'undo', success: 'Perubahan terakhir dibatalkan' })}
            disabled={!draft.can_undo || !!draftBusy}
            className={btnOutline}
          >
            Batalkan
          </button>
          <button
            type="button"
            onClick={() => draftRequest('/renumber', { key: 'renumber', success: 'Penomoran dirapikan' })}
            disabled={!!draftBusy}
            className={btnOutline}
            title="Nomori ulang pasal 1, 2, 3, … dan perbarui rujukan 'Pasal X' di dalam teks"
          >
            Rapikan nomor
          </button>
          {confirmReset ? (
            <span className="inline-flex items-center gap-2 text-xs">
              <span className="text-slate-600">Buang semua perubahan?</span>
              <button
                type="button"
                onClick={async () => {
                  await draftRequest('/reset', { key: 'reset', success: 'Draf dikembalikan ke kontrak asli' });
                  setConfirmReset(false);
                }}
                className="text-rose-700 font-semibold hover:underline cursor-pointer"
              >
                Ya
              </button>
              <button type="button" onClick={() => setConfirmReset(false)} className="text-slate-500 hover:underline cursor-pointer">
                Tidak
              </button>
            </span>
          ) : (
            <button type="button" onClick={() => setConfirmReset(true)} disabled={!changed || !!draftBusy} className={btnOutline}>
              Kembalikan ke asli
            </button>
          )}
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
            <input type="checkbox" checked={markChanges} onChange={(e) => setMarkChanges(e.target.checked)} />
            Tandai pasal yang diubah
          </label>
          <a href={downloadUrl('docx')} className={`${btnPrimary} inline-flex items-center gap-1`}>
            <span className="material-symbols-outlined text-[16px]">download</span>
            Word (.docx)
          </a>
          <a href={downloadUrl('pdf')} className={`${btnOutline} inline-flex items-center gap-1`}>
            <span className="material-symbols-outlined text-[16px]">download</span>
            PDF
          </a>
        </div>
      </div>

      <p className="mb-5 text-xs text-slate-500 border border-slate-200 bg-slate-50 rounded p-2.5">{draft.disclaimer}</p>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
        <div className="lg:col-span-7">
          <div className="divide-y divide-slate-200">
            {draft.clauses.map((clause) => (
              <div key={clause.id}>
                <ClauseCard
                  clause={clause}
                  original={clause.asal_pasal ? originals[clause.asal_pasal] : null}
                  busyKey={draftBusy}
                  draftRequest={draftRequest}
                  insertOpen={insertAfter === clause.id}
                  onToggleInsert={() => setInsertAfter(insertAfter === clause.id ? null : clause.id)}
                />
                {insertAfter === clause.id && (
                  <div className="pb-4">
                    <AddClauseForm
                      afterId={clause.id}
                      afterLabel={`setelah Pasal ${clause.nomor_pasal}`}
                      busy={draftBusy === 'tambah'}
                      onSubmit={addClause}
                      onCancel={() => setInsertAfter(null)}
                    />
                  </div>
                )}
              </div>
            ))}
          </div>

          <div className="mt-4">
            <AddClauseForm afterId={null} afterLabel="di akhir kontrak" busy={draftBusy === 'tambah'} onSubmit={addClause} />
          </div>
        </div>

        <aside className="lg:col-span-5 lg:sticky lg:top-20 space-y-4">
          <div className="border border-slate-200 rounded-xl p-4">
            <div className="text-sm font-semibold text-slate-900 mb-0.5">Edit dengan AI</div>
            <p className="text-xs text-slate-500 mb-3">Tanyakan revisi, atau minta pasal ditambah, diubah, dan dihapus.</p>
            <RevisionChat
              messages={revMessages}
              sending={revSending}
              onSend={onSendRevision}
              onResolve={onResolveOperation}
              draftBusy={draftBusy}
              heightClass="max-h-[45vh] min-h-[200px]"
            />
          </div>

          <details className="border border-slate-200 rounded-xl p-4 text-xs">
            <summary className="cursor-pointer text-sm font-semibold text-slate-900">
              Riwayat perubahan ({userChanges.length})
            </summary>
            {userChanges.length === 0 ? (
              <p className="mt-2 text-slate-500">Belum ada perubahan.</p>
            ) : (
              <ol className="mt-2 space-y-1.5 max-h-60 overflow-y-auto">
                {userChanges.map((ch, i) => (
                  <li key={i} className="flex gap-2">
                    <span className="text-slate-400 shrink-0 tabular-nums">{ch.waktu?.substring(11, 16)}</span>
                    <span className="text-slate-700">
                      {ch.ringkasan}
                      {ch.sumber === 'ai' && <span className="ml-1 text-[10px] text-accent font-semibold">AI</span>}
                    </span>
                  </li>
                ))}
              </ol>
            )}
          </details>
        </aside>
      </div>
    </div>
  );
}
