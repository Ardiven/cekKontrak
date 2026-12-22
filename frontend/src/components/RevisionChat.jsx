import React, { useEffect, useRef, useState } from 'react';
import MarkdownRenderer from './MarkdownRenderer';

const ACTION_META = {
  ubah: { label: 'Ubah', className: 'bg-amber-100 text-amber-800 border-amber-200' },
  tambah: { label: 'Tambah', className: 'bg-emerald-100 text-emerald-800 border-emerald-200' },
  hapus: { label: 'Hapus', className: 'bg-rose-100 text-rose-800 border-rose-200' },
};

const EDIT_EXAMPLES = [
  'Perbaiki pasal deposit supaya lebih adil',
  'Tambahkan pasal tentang pengembalian deposit',
  'Hapus pasal yang paling merugikan saya',
];

// Kartu usulan perubahan dari asisten: teks lama vs baru + tombol Setuju / Tolak
function OperationCard({ op, busy, onAccept, onReject }) {
  const meta = ACTION_META[op.aksi] || ACTION_META.ubah;
  const target =
    op.aksi === 'tambah'
      ? op.nomor_pasal ? `Pasal baru setelah Pasal ${op.nomor_pasal}` : 'Pasal baru di akhir kontrak'
      : `Pasal ${op.nomor_pasal}${op.judul ? ` · ${op.judul}` : ''}`;

  return (
    <div className="mt-2 rounded-lg border border-slate-200 bg-white p-3 text-xs">
      <div className="flex items-center gap-2 mb-2">
        <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${meta.className}`}>
          {meta.label}
        </span>
        <span className="font-semibold text-slate-900 truncate">{target}</span>
      </div>
      {op.alasan && <p className="text-slate-600 mb-2">{op.alasan}</p>}
      {op.aksi === 'ubah' && op.isi_lama && (
        <details className="mb-2">
          <summary className="cursor-pointer text-slate-500">Teks sebelumnya</summary>
          <p className="mt-1 whitespace-pre-line text-slate-500 line-through decoration-slate-300">{op.isi_lama}</p>
        </details>
      )}
      {op.aksi === 'hapus' && op.isi_lama && (
        <p className="mb-2 whitespace-pre-line text-slate-500 line-through decoration-rose-300">{op.isi_lama}</p>
      )}
      {op.isi && (
        <div className="mb-2 rounded border border-emerald-200 bg-emerald-50/60 p-2 text-[13px] leading-relaxed text-slate-800 whitespace-pre-line">
          {op.judul && op.aksi === 'tambah' && <div className="font-semibold mb-1">{op.judul}</div>}
          {op.isi}
        </div>
      )}
      {op.state === 'menunggu' ? (
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onAccept}
            disabled={busy}
            className="h-7 px-3 rounded bg-accent hover:bg-accent-hover text-white font-medium cursor-pointer disabled:opacity-50"
          >
            {busy ? 'Menerapkan…' : 'Setuju'}
          </button>
          <button
            type="button"
            onClick={onReject}
            disabled={busy}
            className="h-7 px-3 rounded border border-slate-200 text-slate-600 hover:bg-slate-50 cursor-pointer disabled:opacity-50"
          >
            Tolak
          </button>
        </div>
      ) : (
        <div className={`font-medium ${op.state === 'diterapkan' ? 'text-emerald-700' : 'text-slate-400'}`}>
          {op.state === 'diterapkan' ? '✓ Diterapkan ke draf' : 'Ditolak'}
        </div>
      )}
    </div>
  );
}

export default function RevisionChat({ messages, sending, onSend, onResolve, draftBusy, heightClass = 'max-h-[56vh] min-h-[320px]' }) {
  const [input, setInput] = useState('');
  const endRef = useRef(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [messages, sending]);

  const submit = (text) => {
    const value = (text ?? input).trim();
    if (!value || sending) return;
    onSend(value);
    if (text === undefined) setInput('');
  };

  return (
    <div className="flex flex-col">
      <div aria-live="polite" className={`space-y-3 mb-3 overflow-y-auto pr-1 custom-scrollbar ${heightClass}`}>
        <div className="mr-auto max-w-[95%] bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 text-sm text-slate-800">
          Minta saya mengubah, menambah, atau menghapus pasal. Setiap usulan baru masuk ke draf setelah kamu menekan{' '}
          <strong>Setuju</strong>.
        </div>
        {messages.map((m, idx) =>
          m.role === 'user' ? (
            <div key={idx} className="ml-auto max-w-[85%] bg-slate-900 text-white rounded-xl px-4 py-2.5 text-sm">
              {m.content}
            </div>
          ) : (
            <div key={idx} className="mr-auto max-w-[95%] bg-slate-50 border border-slate-200 rounded-xl px-4 py-3 text-sm">
              <MarkdownRenderer content={m.content} />
              {(m.operations || []).map((op, j) => (
                <OperationCard
                  key={j}
                  op={op}
                  busy={draftBusy === `op:${idx}:${j}`}
                  onAccept={() => onResolve(idx, j, true)}
                  onReject={() => onResolve(idx, j, false)}
                />
              ))}
              {m.model_used && <div className="text-[11px] text-slate-400 mt-2">{m.model_used}</div>}
            </div>
          )
        )}
        {sending && <div className="text-xs text-slate-500 px-1">Asisten sedang menyusun usulan…</div>}
        <div ref={endRef} />
      </div>

      {messages.length === 0 && (
        <div className="text-xs text-slate-500 mb-3 flex flex-wrap gap-x-2 gap-y-1">
          <span>Contoh:</span>
          {EDIT_EXAMPLES.map((q) => (
            <button key={q} type="button" onClick={() => submit(q)} className="text-accent hover:underline cursor-pointer text-left">
              {q}
            </button>
          ))}
        </div>
      )}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          submit();
        }}
        className="flex items-center gap-2 pt-2 border-t border-slate-200"
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Mis. ubah Pasal 5 agar denda dihitung prorata…"
          disabled={sending}
          className="flex-1 min-w-0 h-10 px-3 rounded border border-slate-200 text-sm focus:outline-none focus:border-accent focus:ring-2 focus:ring-accent/20"
        />
        <button
          type="submit"
          disabled={sending || !input.trim()}
          className="h-10 px-4 bg-accent hover:bg-accent-hover text-white rounded text-sm font-medium cursor-pointer disabled:opacity-40 shrink-0"
        >
          Kirim
        </button>
      </form>
    </div>
  );
}
