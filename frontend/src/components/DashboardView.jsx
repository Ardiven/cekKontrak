import React, { useState, useMemo, useEffect } from 'react';

export default function DashboardView({
  doc,
  onOpenChat,
  onNewAnalysis,
  onCopy,
  draft,
  draftBusy,
  onApproveSuggestion,
  onOpenRevision,
}) {
  const [filter, setFilter] = useState('all'); // 'all', 'merah', 'kuning', 'hijau'
  const [obligations, setObligations] = useState(null);
  const [obligationsLoading, setObligationsLoading] = useState(false);
  const [obligationsError, setObligationsError] = useState('');
  const [crossClauseAnalysis, setCrossClauseAnalysis] = useState(null);
  const [crossClauseLoading, setCrossClauseLoading] = useState(false);
  const [crossClauseError, setCrossClauseError] = useState('');
  const [scenarioInput, setScenarioInput] = useState('');
  const [scenarioResult, setScenarioResult] = useState(null);
  const [scenarioLoading, setScenarioLoading] = useState(false);
  const [scenarioError, setScenarioError] = useState('');

  useEffect(() => {
    setObligations(null);
    setObligationsError('');
    setObligationsLoading(false);
    setCrossClauseAnalysis(null);
    setCrossClauseError('');
    setCrossClauseLoading(false);
    setScenarioInput('');
    setScenarioResult(null);
    setScenarioError('');
    setScenarioLoading(false);
  }, [doc?.document_id]);

  // Sort clauses: Berisiko (merah) -> Perlu teliti (kuning) -> Aman (hijau)
  const sortedClauses = useMemo(() => {
    if (!doc?.clauses) return [];
    const priority = { merah: 1, kuning: 2, hijau: 3 };
    return [...doc.clauses].sort((a, b) => {
      const pA = priority[a.level] || 4;
      const pB = priority[b.level] || 4;
      if (pA !== pB) return pA - pB;
      return (parseInt(a.nomor_pasal, 10) || 0) - (parseInt(b.nomor_pasal, 10) || 0);
    });
  }, [doc]);

  // Accordion state: Berisiko (merah) open by default, others closed
  const [openMap, setOpenMap] = useState(() => {
    const initial = {};
    if (doc?.clauses) {
      doc.clauses.forEach((c) => {
        if (c.level === 'merah') {
          initial[c.nomor_pasal] = true;
        }
      });
    }
    return initial;
  });

  const toggleAccordion = (num) => {
    setOpenMap((prev) => ({ ...prev, [num]: !prev[num] }));
  };

  const handleExtractObligations = async () => {
    if (!doc?.document_id || obligationsLoading) return;
    setObligationsLoading(true);
    setObligationsError('');
    try {
      const response = await fetch(`/api/documents/${doc.document_id}/obligations`, {
        method: 'POST',
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || 'Gagal mengekstrak hak dan kewajiban.');
      }
      setObligations(data);
    } catch (error) {
      setObligationsError(error.message || 'Terjadi kendala saat mengekstrak data.');
    } finally {
      setObligationsLoading(false);
    }
  };

  const handleAnalyzeCrossClauses = async () => {
    if (!doc?.document_id || crossClauseLoading) return;
    setCrossClauseLoading(true);
    setCrossClauseError('');
    try {
      const response = await fetch(`/api/documents/${doc.document_id}/cross-clause-analysis`, {
        method: 'POST',
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || 'Gagal menganalisis hubungan antarpasal.');
      }
      setCrossClauseAnalysis(data);
    } catch (error) {
      setCrossClauseError(error.message || 'Terjadi kendala saat menganalisis antarpasal.');
    } finally {
      setCrossClauseLoading(false);
    }
  };


  const handleSimulateScenario = async (event) => {
    event.preventDefault();
    if (!doc?.document_id || scenarioLoading || scenarioInput.trim().length < 8) return;
    setScenarioLoading(true);
    setScenarioError('');
    setScenarioResult(null);
    try {
      const response = await fetch(`/api/documents/${doc.document_id}/simulate`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scenario: scenarioInput.trim() }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || 'Gagal menyimulasikan skenario kontrak.');
      }
      setScenarioResult(data);
    } catch (error) {
      setScenarioError(error.message || 'Terjadi kendala saat menyimulasikan skenario.');
    } finally {
      setScenarioLoading(false);
    }
  };

  if (!doc) return null;

  const filteredClauses = sortedClauses.filter((c) => {
    if (filter === 'all') return true;
    return c.level === filter;
  });

  // Risk styling tokens per design.md
  const getRiskMeta = (level) => {
    if (level === 'merah') {
      return { dot: 'bg-rose-500', text: 'text-rose-700', label: 'Berisiko' };
    }
    if (level === 'kuning') {
      return { dot: 'bg-amber-500', text: 'text-amber-700', label: 'Perlu teliti' };
    }
    return { dot: 'bg-emerald-500', text: 'text-emerald-700', label: 'Aman' };
  };

  // Teks asli pasal dengan bagian berisiko disorot (posisi start/end dari backend)
  const renderHighlightedText = (c) => {
    const spans = (c.sorotan || [])
      .filter((h) => Number.isInteger(h.start) && Number.isInteger(h.end) && h.end > h.start && h.end <= (c.isi || '').length)
      .sort((a, b) => a.start - b.start);
    if (spans.length === 0) return c.isi;
    const markClass = c.level === 'merah'
      ? 'bg-rose-100 text-rose-900 decoration-rose-400'
      : 'bg-amber-100 text-amber-900 decoration-amber-400';
    const parts = [];
    let cursor = 0;
    spans.forEach((h, i) => {
      if (h.start < cursor) return; // abaikan yang tumpang tindih
      if (h.start > cursor) parts.push(c.isi.slice(cursor, h.start));
      parts.push(
        <mark
          key={`h-${i}`}
          title={h.keterangan || 'Bagian berisiko'}
          className={`${markClass} underline decoration-2 underline-offset-2 rounded-sm px-0.5`}
        >
          {c.isi.slice(h.start, h.end)}
          <sup className="ml-0.5 text-[10px] font-bold not-italic no-underline">{i + 1}</sup>
        </mark>
      );
      cursor = h.end;
    });
    if (cursor < c.isi.length) parts.push(c.isi.slice(cursor));
    return parts;
  };

  // Score bar color
  const score = doc.overall_score || 0;
  let scoreBarColor = 'bg-emerald-500';
  if (score >= 60) scoreBarColor = 'bg-rose-500';
  else if (score >= 35) scoreBarColor = 'bg-amber-500';

  return (
    <div className="max-w-3xl mx-auto px-4 sm:px-6 py-8">
      
      {/* Peringatan bila sebagian/seluruh pasal tidak dianalisis AI */}
      {doc.analysis_mode && doc.analysis_mode !== 'ai' && (
        <div className="mb-5 flex items-start gap-2.5 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
          <span className="material-symbols-outlined text-[20px] shrink-0">warning</span>
          <p className="leading-relaxed">
            {doc.analysis_mode === 'heuristik'
              ? 'Layanan AI sedang tidak tersedia, jadi pasal-pasal di bawah hanya dinilai dengan pencocokan kata kunci. '
              : 'Sebagian pasal tidak berhasil dianalisis AI dan hanya dinilai dengan pencocokan kata kunci (ditandai "Kata kunci"). '}
            Hasilnya kurang akurat. Coba analisis ulang beberapa saat lagi.
          </p>
        </div>
      )}

      {/* Header Meta & Title */}
      <div className="mb-6">
        <div className="text-xs text-slate-500 mb-1 flex items-center gap-1.5 flex-wrap">
          <span className="capitalize">{doc.contract_type?.replace('_', ' ') || 'Perjanjian'}</span>
          <span>·</span>
          <span>{doc.clauses?.length || 0} pasal</span>
          <span>·</span>
          <span>{doc.created_at ? doc.created_at.substring(0, 10) : 'Hari ini'}</span>
        </div>

        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4 mt-1">
          <h1 className="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight leading-snug">
            {doc.title}
          </h1>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => window.open(`/api/documents/${doc.document_id}/export`, '_blank')}
              className="h-9 px-3 border border-slate-200 hover:bg-slate-50 text-slate-700 rounded text-xs font-medium transition-colors cursor-pointer"
            >
              Ekspor PDF
            </button>
            <button
              type="button"
              onClick={onOpenRevision}
              className="h-9 px-3 border border-slate-200 hover:bg-slate-50 text-slate-700 rounded text-xs font-medium transition-colors cursor-pointer"
            >
              Revisi kontrak
            </button>
            <button
              type="button"
              onClick={onOpenChat}
              className="h-9 px-3 bg-accent hover:bg-accent-hover text-white rounded text-xs font-medium transition-colors cursor-pointer"
            >
              Tanya AI
            </button>
          </div>
        </div>
      </div>

      {/* Ringkasan draf revisi (fitur modifikasi kontrak) */}
      {draft && (draft.changes?.length || 0) > 0 && (
        <div className="mb-6 flex items-center justify-between gap-3 rounded-lg border border-accent/30 bg-accent/5 px-4 py-3 text-sm">
          <span className="text-slate-800">
            Draf revisi berisi{' '}
            <strong>
              {draft.clauses.filter((x) => x.status !== 'asli').length + (draft.deleted_original?.length || 0)} perubahan
            </strong>
            . Lanjutkan menyunting atau unduh kontrak barunya.
          </span>
          <button type="button" onClick={onOpenRevision} className="text-accent font-medium hover:underline cursor-pointer shrink-0">
            Buka draf →
          </button>
        </div>
      )}

      {/* Score Block */}
      <div className="border-t border-slate-200 pt-6 mb-6">
        <div className="flex items-baseline gap-3">
          <span className="text-4xl sm:text-5xl font-bold text-slate-900 tabular-nums">
            {score}
          </span>
          <span className="text-xl sm:text-2xl text-slate-400 font-normal">/ 100</span>
          <span className="text-base sm:text-lg font-semibold text-slate-700 ml-2">
            {doc.risk_label || (score >= 60 ? 'Rentan Sengketa' : score >= 35 ? 'Perlu Kehati-hatian' : 'Cukup Aman')}
          </span>
        </div>

        {/* Thin 4px Progress Bar */}
        <div className="w-full h-1 bg-slate-200 rounded-full overflow-hidden mt-3 mb-4">
          <div
            className={`h-full ${scoreBarColor} transition-all duration-300`}
            style={{ width: `${Math.min(100, Math.max(0, score))}%` }}
          />
        </div>

        {/* AI Summary */}
        <p className="text-sm text-slate-700 leading-relaxed mb-4">
          <strong className="font-semibold text-slate-900">Kesimpulan: </strong>
          {doc.overall_summary}
        </p>

        {/* 3 Counts as Text with Dots */}
        <div className="flex flex-wrap items-center gap-4 sm:gap-6 text-xs sm:text-sm font-medium pt-1">
          <span className="inline-flex items-center gap-1.5 text-rose-700">
            <span className="w-2 h-2 rounded-full bg-rose-500 inline-block" />
            <span>{doc.counts?.merah || 0} Berisiko</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-amber-700">
            <span className="w-2 h-2 rounded-full bg-amber-500 inline-block" />
            <span>{doc.counts?.kuning || 0} Perlu teliti</span>
          </span>
          <span className="inline-flex items-center gap-1.5 text-emerald-700">
            <span className="w-2 h-2 rounded-full bg-emerald-500 inline-block" />
            <span>{doc.counts?.hijau || 0} Aman</span>
          </span>
        </div>
      </div>

      {/* Contract Obligation Intelligence */}
      <section className="mb-8 border border-slate-200 rounded-xl p-5 bg-white">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Hak dan kewajiban dalam kontrak</h2>
            <p className="text-xs text-slate-500 mt-1 leading-relaxed">
              Ekstrak siapa yang memiliki hak dan siapa yang harus melakukan sesuatu, beserta nominal,
              tenggat waktu, kondisi, dan pasal sumbernya.
            </p>
          </div>
          <button
            type="button"
            onClick={handleExtractObligations}
            disabled={obligationsLoading}
            className="h-9 px-3 bg-accent hover:bg-accent-hover disabled:opacity-50 text-white rounded text-xs font-medium transition-colors cursor-pointer shrink-0"
          >
            {obligationsLoading ? 'Mengekstrak…' : obligations ? 'Analisis ulang' : 'Ekstrak hak & kewajiban'}
          </button>
        </div>

        {obligationsError && (
          <p role="alert" className="mt-3 text-xs text-rose-700">{obligationsError}</p>
        )}

        {obligations && (
          <div className="mt-5 border-t border-slate-100 pt-4">
            {obligations.analysis_mode !== 'ai' && (
              <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                Hasil ini menggunakan {obligations.analysis_mode === 'heuristik' ? 'pencocokan pola lokal' : 'campuran AI dan pencocokan pola lokal'}.
                Periksa kembali kutipan dan isi kontrak sebelum mengambil keputusan.
              </div>
            )}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-slate-600 mb-3">
              <span><strong className="text-slate-900">{obligations.items?.filter((item) => item.kind === 'kewajiban').length || 0}</strong> kewajiban</span>
              <span><strong className="text-slate-900">{obligations.items?.filter((item) => item.kind === 'hak').length || 0}</strong> hak</span>
              <span className="text-slate-400">Model: {obligations.model_used}</span>
            </div>
            <p className="text-xs text-slate-700 leading-relaxed mb-4">{obligations.summary}</p>

            {!obligations.items?.length ? (
              <p className="text-xs text-slate-500 bg-slate-50 rounded-lg p-3">
                Belum ada butir yang berhasil dibuktikan. Ini bukan berarti kontrak tidak memiliki hak atau kewajiban.
              </p>
            ) : (
              <div className="space-y-3">
                {obligations.items.map((item, index) => (
                  <article key={`${item.kind}-${item.party}-${index}`} className="rounded-lg border border-slate-200 p-3">
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <span className={`text-[10px] uppercase tracking-wide font-semibold rounded px-2 py-1 ${item.kind === 'hak' ? 'bg-sky-50 text-sky-700' : 'bg-violet-50 text-violet-700'}`}>
                        {item.kind}
                      </span>
                      <span className="text-xs font-semibold text-slate-900">{item.party}</span>
                      {(item.clause_numbers || []).map((number) => (
                        <button
                          key={number}
                          type="button"
                          onClick={() => document.getElementById(`clause-card-${number}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })}
                          className="text-[10px] text-accent hover:underline cursor-pointer"
                        >
                          Pasal {number}
                        </button>
                      ))}
                    </div>
                    <p className="text-sm text-slate-800 leading-relaxed">{item.description}</p>
                    {(item.amount || item.deadline || item.condition || item.consequence) && (
                      <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-4 gap-y-2 mt-3 text-xs">
                        {item.amount && <div><dt className="text-slate-500">Nominal</dt><dd className="text-slate-800 font-medium">{item.amount}</dd></div>}
                        {item.deadline && <div><dt className="text-slate-500">Tenggat waktu</dt><dd className="text-slate-800 font-medium">{item.deadline}</dd></div>}
                        {item.condition && <div><dt className="text-slate-500">Kondisi</dt><dd className="text-slate-800">{item.condition}</dd></div>}
                        {item.consequence && <div><dt className="text-slate-500">Konsekuensi</dt><dd className="text-slate-800">{item.consequence}</dd></div>}
                      </dl>
                    )}
                    <blockquote className="mt-3 border-l-2 border-slate-300 pl-3 text-xs text-slate-600 leading-relaxed">
                      “{item.evidence}”
                    </blockquote>
                  </article>
                ))}
              </div>
            )}
            <p className="mt-4 text-[11px] text-slate-400 leading-relaxed">{obligations.disclaimer}</p>
          </div>
        )}
      </section>

      {/* Cross-Clause Intelligence */}
      <section className="mb-8 border border-slate-200 rounded-xl p-5 bg-white">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Analisis hubungan antarpasal</h2>
            <p className="text-xs text-slate-500 mt-1 leading-relaxed">
              Bandingkan beberapa pasal untuk menemukan potensi kontradiksi, ketidakseimbangan,
              ketergantungan, atau ketidakjelasan lintas ketentuan.
            </p>
          </div>
          <button
            type="button"
            onClick={handleAnalyzeCrossClauses}
            disabled={crossClauseLoading || (doc.clauses?.length || 0) < 2}
            className="h-9 px-3 bg-accent hover:bg-accent-hover disabled:opacity-50 text-white rounded text-xs font-medium transition-colors cursor-pointer shrink-0"
          >
            {crossClauseLoading ? 'Membandingkan pasal…' : crossClauseAnalysis ? 'Analisis ulang' : 'Analisis antarpasal'}
          </button>
        </div>

        {(doc.clauses?.length || 0) < 2 && (
          <p className="mt-3 text-xs text-slate-500">Dokumen perlu memiliki minimal dua pasal untuk dianalisis secara lintas pasal.</p>
        )}
        {crossClauseError && (
          <p role="alert" className="mt-3 text-xs text-rose-700">{crossClauseError}</p>
        )}

        {crossClauseAnalysis && (
          <div className="mt-5 border-t border-slate-100 pt-4">
            {crossClauseAnalysis.analysis_mode !== 'ai' && (
              <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                Analisis AI tidak tersedia. Sistem tidak menyimpulkan bahwa kontrak bebas konflik.
                Periksa hubungan antarpasal secara manual.
              </div>
            )}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-slate-600 mb-3">
              <span><strong className="text-slate-900">{crossClauseAnalysis.finding_count || 0}</strong> temuan</span>
              <span><strong className="text-slate-900">{crossClauseAnalysis.clauses_reviewed || 0}</strong> pasal dibandingkan</span>
              <span className="text-slate-400">Model: {crossClauseAnalysis.model_used}</span>
            </div>
            <p className="text-xs text-slate-700 leading-relaxed mb-4">{crossClauseAnalysis.summary}</p>

            {crossClauseAnalysis.notes?.length > 0 && (
              <ul className="mb-4 space-y-1 text-xs text-amber-800 list-disc pl-4">
                {crossClauseAnalysis.notes.map((note, index) => <li key={index}>{note}</li>)}
              </ul>
            )}

            {!crossClauseAnalysis.findings?.length ? (
              <p className="text-xs text-slate-500 bg-slate-50 rounded-lg p-3">
                Belum ada temuan lintas pasal yang dapat ditampilkan dengan bukti yang terverifikasi.
                Ini bukan jaminan bahwa kontrak bebas dari masalah.
              </p>
            ) : (
              <div className="space-y-3">
                {crossClauseAnalysis.findings.map((finding) => {
                  const severityMeta = {
                    tinggi: { label: 'Perlu perhatian tinggi', className: 'bg-rose-50 text-rose-700' },
                    sedang: { label: 'Perlu diperhatikan', className: 'bg-amber-50 text-amber-800' },
                    perlu_ditinjau: { label: 'Perlu ditinjau', className: 'bg-slate-100 text-slate-700' },
                  }[finding.severity] || { label: 'Perlu ditinjau', className: 'bg-slate-100 text-slate-700' };
                  const categoryLabels = {
                    kontradiksi: 'Kontradiksi',
                    ketidakseimbangan: 'Potensi ketidakseimbangan',
                    ketergantungan: 'Ketergantungan antarpasal',
                    ketidakjelasan_lintas_pasal: 'Ketidakjelasan lintas pasal',
                  };
                  return (
                    <article key={finding.id} className="rounded-lg border border-slate-200 p-3">
                      <div className="flex flex-wrap items-center gap-2 mb-2">
                        <span className={`text-[10px] uppercase tracking-wide font-semibold rounded px-2 py-1 ${severityMeta.className}`}>
                          {severityMeta.label}
                        </span>
                        <span className="text-[10px] text-slate-500">{categoryLabels[finding.category] || finding.category}</span>
                        {(finding.clause_numbers || []).map((number) => (
                          <button
                            key={number}
                            type="button"
                            onClick={() => document.getElementById(`clause-card-${number}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })}
                            className="text-[10px] text-accent hover:underline cursor-pointer"
                          >
                            Pasal {number}
                          </button>
                        ))}
                      </div>
                      <h3 className="text-sm font-semibold text-slate-900">{finding.title}</h3>
                      <p className="text-xs text-slate-700 leading-relaxed mt-2">{finding.explanation}</p>
                      <div className="mt-3 space-y-2 text-xs">
                        <div>
                          <span className="font-semibold text-slate-900">Dampak yang mungkin terjadi: </span>
                          <span className="text-slate-700">{finding.potential_impact}</span>
                        </div>
                        <div>
                          <span className="font-semibold text-slate-900">Hal yang perlu diklarifikasi: </span>
                          <span className="text-slate-700">{finding.recommendation}</span>
                        </div>
                      </div>
                      <div className="mt-3 space-y-2">
                        <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Bukti dari teks kontrak</div>
                        {(finding.evidence || []).map((evidence, index) => (
                          <blockquote key={`${evidence.clause_number}-${index}`} className="border-l-2 border-slate-300 pl-3 text-xs text-slate-600 leading-relaxed">
                            <span className="font-semibold text-slate-800">Pasal {evidence.clause_number}: </span>
                            “{evidence.quote}”
                          </blockquote>
                        ))}
                      </div>
                    </article>
                  );
                })}
              </div>
            )}
            <p className="mt-4 text-[11px] text-slate-400 leading-relaxed">{crossClauseAnalysis.disclaimer}</p>
          </div>
        )}
      </section>


      {/* Contract Scenario Simulator */}
      <section className="mb-8 border border-slate-200 rounded-xl p-5 bg-white">
        <div className="mb-4">
          <h2 className="text-sm font-semibold text-slate-900">Simulasi skenario kontrak</h2>
          <p className="text-xs text-slate-500 mt-1 leading-relaxed">
            Tanyakan situasi yang mungkin terjadi. Agen AI akan mencari dan membaca pasal terkait,
            menghitung angka dengan kalkulator, lalu menjelaskan kemungkinan dampaknya beserta kutipan sumber.
          </p>
        </div>

        <form onSubmit={handleSimulateScenario} className="space-y-3">
          <label htmlFor="scenario-input" className="block text-xs font-medium text-slate-700">
            Skenario yang ingin disimulasikan
          </label>
          <textarea
            id="scenario-input"
            value={scenarioInput}
            onChange={(event) => setScenarioInput(event.target.value)}
            maxLength={1500}
            rows={3}
            minLength={8}
            placeholder="Contoh: Bagaimana jika saya ingin mengakhiri kontrak sebelum masa sewa berakhir?"
            className="w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-800 placeholder:text-slate-400 focus:border-accent focus:outline-none focus:ring-2 focus:ring-accent/15 resize-y"
            required
          />
          <div className="flex flex-wrap gap-2">
            {[
              'Bagaimana jika saya mengakhiri kontrak sebelum masa perjanjian berakhir?',
              'Bagaimana jika saya terlambat membayar selama 10 hari?',
              'Bagaimana jika fasilitas atau barang rusak selama masa kontrak?',
            ].map((example) => (
              <button
                key={example}
                type="button"
                onClick={() => setScenarioInput(example)}
                className="text-[11px] px-2.5 py-1 rounded-full border border-slate-200 text-slate-600 hover:border-accent hover:text-accent cursor-pointer"
              >
                {example.replace('Bagaimana jika ', '').replace('?', '')}
              </button>
            ))}
          </div>
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
            <span className="text-[11px] text-slate-400">{scenarioInput.length}/1500 karakter</span>
            <button
              type="submit"
              disabled={scenarioLoading || scenarioInput.trim().length < 8}
              className="h-9 px-3 bg-accent hover:bg-accent-hover disabled:opacity-50 text-white rounded text-xs font-medium transition-colors cursor-pointer"
            >
              {scenarioLoading ? 'Agen sedang menelusuri pasal…' : 'Simulasikan skenario'}
            </button>
          </div>
        </form>

        {scenarioError && (
          <p role="alert" className="mt-3 text-xs text-rose-700">{scenarioError}</p>
        )}

        {scenarioResult && (
          <div className="mt-5 border-t border-slate-100 pt-4">
            {scenarioResult.analysis_mode !== 'ai' && (
              <div className="mb-4 rounded-md border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                Simulasi AI belum tersedia. Sistem tidak membuat prediksi otomatis.
                Coba kembali saat layanan AI tersedia.
              </div>
            )}
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-slate-600 mb-3">
              <span><strong className="text-slate-900">{scenarioResult.findings?.length || 0}</strong> kemungkinan dampak teridentifikasi</span>
              <span>{scenarioResult.clauses_considered?.length || 0} pasal dibaca</span>
              <span>{scenarioResult.agent_steps?.length || 0} langkah agen</span>
              <span className="text-slate-400">Model: {scenarioResult.model_used}</span>
            </div>
            <div className="rounded-lg bg-slate-50 p-3 mb-4">
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 mb-1">Skenario</div>
              <p className="text-xs text-slate-800 leading-relaxed">{scenarioResult.scenario}</p>
              <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500 mt-3 mb-1">Interpretasi</div>
              <p className="text-sm text-slate-800 leading-relaxed">{scenarioResult.interpretation}</p>
            </div>

            {scenarioResult.calculations?.length > 0 && (
              <div className="mb-4 rounded-lg border border-sky-100 bg-sky-50/60 p-3">
                <div className="text-[10px] font-semibold uppercase tracking-wide text-sky-800 mb-2">
                  Perhitungan (dihitung ulang oleh sistem, bukan oleh AI)
                </div>
                <ul className="space-y-1.5">
                  {scenarioResult.calculations.map((calc, index) => (
                    <li key={index} className="flex flex-wrap items-baseline justify-between gap-2 text-xs text-slate-700">
                      <span>
                        {calc.description}
                        {calc.clause_numbers?.length > 0 && (
                          <span className="text-slate-400"> · Pasal {calc.clause_numbers.join(', ')}</span>
                        )}
                      </span>
                      <span className="font-mono text-slate-900">
                        {calc.expression} = <strong>{calc.result_text}</strong>
                      </span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {scenarioResult.agent_steps?.length > 0 && (
              <details className="mb-4 rounded-lg border border-slate-200 p-3">
                <summary className="text-xs font-semibold text-slate-800 cursor-pointer">
                  Langkah agen ({scenarioResult.agent_steps.length} pemanggilan alat)
                </summary>
                <ol className="mt-2 space-y-1.5">
                  {scenarioResult.agent_steps.map((step, index) => (
                    <li key={index} className="text-xs text-slate-600 leading-relaxed">
                      <span className="text-slate-400">Giliran {step.step} · </span>
                      <span className="font-mono text-slate-900">{step.tool}</span>
                      {step.input && <span className="font-mono">({step.input})</span>}
                      <span className="text-slate-400"> → </span>
                      {step.output}
                    </li>
                  ))}
                </ol>
              </details>
            )}

            {scenarioResult.notes?.length > 0 && (
              <ul className="mb-4 space-y-1 text-xs text-amber-800 list-disc pl-4">
                {scenarioResult.notes.map((note, index) => <li key={index}>{note}</li>)}
              </ul>
            )}

            {!scenarioResult.findings?.length ? (
              <p className="text-xs text-slate-500 bg-slate-50 rounded-lg p-3">
                Tidak ada dampak yang dapat ditampilkan dengan bukti kutipan terverifikasi.
                Ini tidak berarti skenario tersebut pasti tidak memiliki konsekuensi.
              </p>
            ) : (
              <div className="space-y-3">
                {scenarioResult.findings.map((finding) => (
                  <article key={finding.id} className="rounded-lg border border-slate-200 p-3">
                    <div className="flex flex-wrap items-center gap-2 mb-2">
                      <span className={finding.certainty === 'ketentuan_tertulis' ? 'text-[10px] uppercase tracking-wide font-semibold rounded px-2 py-1 bg-sky-50 text-sky-700' : 'text-[10px] uppercase tracking-wide font-semibold rounded px-2 py-1 bg-amber-50 text-amber-800'}>
                        {finding.certainty === 'ketentuan_tertulis' ? 'Tertulis dalam kontrak' : 'Kemungkinan dampak'}
                      </span>
                      <span className="text-xs font-semibold text-slate-900">{finding.party}</span>
                      {(finding.clause_numbers || []).map((number) => (
                        <button
                          key={number}
                          type="button"
                          onClick={() => document.getElementById('clause-card-' + number)?.scrollIntoView({ behavior: 'smooth', block: 'center' })}
                          className="text-[10px] text-accent hover:underline cursor-pointer"
                        >
                          Pasal {number}
                        </button>
                      ))}
                    </div>
                    <p className="text-sm font-semibold text-slate-900">{finding.effect}</p>
                    <p className="text-xs text-slate-700 leading-relaxed mt-2">{finding.reasoning}</p>
                    <div className="mt-3 space-y-2">
                      <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Dasar dari teks kontrak</div>
                      {(finding.evidence || []).map((evidence, index) => (
                        <blockquote key={evidence.clause_number + '-' + index} className="border-l-2 border-slate-300 pl-3 text-xs text-slate-600 leading-relaxed">
                          <span className="font-semibold text-slate-800">Pasal {evidence.clause_number}: </span>
                          “{evidence.quote}”
                        </blockquote>
                      ))}
                    </div>
                  </article>
                ))}
              </div>
            )}

            {scenarioResult.questions_to_clarify?.length > 0 && (
              <div className="mt-4">
                <h3 className="text-xs font-semibold text-slate-900 mb-2">Hal yang perlu diklarifikasi</h3>
                <ul className="space-y-1.5 list-disc pl-4 text-xs text-slate-700">
                  {scenarioResult.questions_to_clarify.map((question, index) => <li key={index}>{question}</li>)}
                </ul>
              </div>
            )}

            {scenarioResult.practical_steps?.length > 0 && (
              <div className="mt-4">
                <h3 className="text-xs font-semibold text-slate-900 mb-2">Langkah yang dapat dipertimbangkan</h3>
                <ol className="space-y-1.5 list-decimal pl-4 text-xs text-slate-700">
                  {scenarioResult.practical_steps.map((step, index) => <li key={index}>{step}</li>)}
                </ol>
              </div>
            )}
            <p className="mt-4 text-[11px] text-slate-400 leading-relaxed">{scenarioResult.disclaimer}</p>
          </div>
        )}
      </section>

      {/* Filter Segmented Control */}
      <div className="flex items-center gap-1 bg-slate-100 p-1 rounded-lg mb-6 overflow-x-auto">
        <button
          type="button"
          onClick={() => setFilter('all')}
          className={`px-3 py-1.5 rounded text-xs font-medium transition-colors shrink-0 cursor-pointer ${
            filter === 'all'
              ? 'bg-white text-slate-900 shadow-2xs'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Semua ({doc.clauses?.length || 0})
        </button>
        <button
          type="button"
          onClick={() => setFilter('merah')}
          className={`px-3 py-1.5 rounded text-xs font-medium transition-colors shrink-0 cursor-pointer ${
            filter === 'merah'
              ? 'bg-white text-rose-700 shadow-2xs font-semibold'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Berisiko ({doc.counts?.merah || 0})
        </button>
        <button
          type="button"
          onClick={() => setFilter('kuning')}
          className={`px-3 py-1.5 rounded text-xs font-medium transition-colors shrink-0 cursor-pointer ${
            filter === 'kuning'
              ? 'bg-white text-amber-700 shadow-2xs font-semibold'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Perlu teliti ({doc.counts?.kuning || 0})
        </button>
        <button
          type="button"
          onClick={() => setFilter('hijau')}
          className={`px-3 py-1.5 rounded text-xs font-medium transition-colors shrink-0 cursor-pointer ${
            filter === 'hijau'
              ? 'bg-white text-emerald-700 shadow-2xs font-semibold'
              : 'text-slate-600 hover:text-slate-900'
          }`}
        >
          Aman ({doc.counts?.hijau || 0})
        </button>
      </div>

      {/* Clause Accordion List */}
      <div className="divide-y divide-slate-200 border-y border-slate-200 mb-10">
        {filteredClauses.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-500">
            Tidak ada pasal dalam kategori filter ini.
          </div>
        ) : (
          filteredClauses.map((c, idx) => {
            const risk = getRiskMeta(c.level);
            const isOpen = !!openMap[c.nomor_pasal];

            return (
              <div
                key={`${c.nomor_pasal}-${idx}`}
                id={`clause-card-${c.nomor_pasal}`}
                className="py-3.5 transition-colors"
              >
                {/* Accordion Header */}
                <button
                  type="button"
                  onClick={() => toggleAccordion(c.nomor_pasal)}
                  className="w-full flex items-center justify-between gap-3 text-left focus:outline-none cursor-pointer py-1 group"
                  aria-expanded={isOpen}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <span className={`w-2 h-2 rounded-full ${risk.dot} shrink-0`} />
                    <span className={`text-xs font-semibold ${risk.text} shrink-0`}>
                      {risk.label}
                    </span>
                    <span className="text-slate-300">·</span>
                    <span className="text-sm font-semibold text-slate-900 truncate group-hover:text-accent transition-colors">
                      Pasal {c.nomor_pasal} {c.judul ? `· ${c.judul}` : ''}
                    </span>
                    {c.model_used === 'heuristic' && (
                      <span
                        className="text-[10px] font-medium uppercase tracking-wide text-amber-800 bg-amber-100 border border-amber-200 rounded px-1.5 py-0.5 shrink-0"
                        title="Pasal ini tidak dianalisis AI, hanya pencocokan kata kunci"
                      >
                        Kata kunci
                      </span>
                    )}
                  </div>

                  <span className="material-symbols-outlined text-[20px] text-slate-400 group-hover:text-slate-700 shrink-0">
                    {isOpen ? 'expand_less' : 'expand_more'}
                  </span>
                </button>

                {/* Accordion Body (Stacked Vertically) */}
                {isOpen && (
                  <div className="mt-3 pl-4 sm:pl-5 space-y-4 text-sm text-slate-800">
                    
                    {/* 1. Teks Asli Pasal (Gaya Legal) */}
                    <div>
                      <div className="text-xs font-medium text-slate-500 mb-1">Teks asli pasal:</div>
                      <div className="text-[15px] leading-[26px] text-slate-800 bg-slate-50 border border-slate-200 rounded p-3 font-normal whitespace-pre-line">
                        {renderHighlightedText(c)}
                      </div>
                    </div>

                    {/* Daftar bagian yang disorot + artinya */}
                    {c.sorotan && c.sorotan.length > 0 && (
                      <div>
                        <div className="text-xs font-semibold text-slate-900 mb-1">Bagian yang disorot:</div>
                        <ol className="space-y-1.5">
                          {c.sorotan.map((h, i) => (
                            <li key={`ket-${i}`} className="flex gap-2 text-sm text-slate-700 leading-relaxed">
                              <span className={`shrink-0 mt-0.5 inline-flex items-center justify-center w-5 h-5 rounded-full text-[11px] font-bold ${c.level === 'merah' ? 'bg-rose-100 text-rose-800' : 'bg-amber-100 text-amber-800'}`}>
                                {i + 1}
                              </span>
                              <span>{h.keterangan || 'Bagian ini menjadi sumber risiko.'}</span>
                            </li>
                          ))}
                        </ol>
                      </div>
                    )}

                    {c.model_used && (
                      <div className="text-xs text-slate-500">
                        Dianalisis oleh: {c.model_used === 'heuristic' ? 'pencocokan kata kunci (cadangan offline)' : c.model_used}
                      </div>
                    )}

                    {/* 2. Kenapa Berisiko */}
                    {c.alasan && (
                      <div>
                        <div className="text-xs font-semibold text-slate-900 mb-0.5">
                          {c.level === 'merah' ? 'Kenapa berisiko:' : c.level === 'kuning' ? 'Kenapa perlu diteliti:' : 'Alasan penilaian:'}
                        </div>
                        <p className="text-sm text-slate-700 leading-relaxed">{c.alasan}</p>
                      </div>
                    )}

                    {/* 3. Artinya dalam Bahasa Sehari-hari */}
                    {c.penjelasan_awam && (
                      <div>
                        <div className="text-xs font-semibold text-slate-900 mb-0.5">Artinya dalam bahasa sehari-hari:</div>
                        <p className="text-sm text-slate-700 leading-relaxed">{c.penjelasan_awam}</p>
                      </div>
                    )}

                    {/* 4. Usulan Revisi (Kotak bg-subtle + Tombol Salin) */}
                    {c.saran_revisi && (() => {
                      const approved = draft?.applied_suggestions?.includes(c.nomor_pasal);
                      const removed = draft?.deleted_original?.includes(c.nomor_pasal);
                      const applying = draftBusy === `saran-asal:${c.nomor_pasal}`;
                      return (
                        <div className="bg-slate-50 border border-slate-200 rounded-lg p-3 flex flex-col sm:flex-row sm:items-start gap-3">
                          <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-3 mb-1.5">
                              <span className="text-xs font-semibold text-slate-900">Usulan revisi</span>
                              <button
                                type="button"
                                onClick={() => onCopy(c.saran_revisi)}
                                className="text-xs font-medium text-accent hover:underline cursor-pointer"
                              >
                                Salin
                              </button>
                            </div>
                            <p className="text-sm text-slate-800 leading-relaxed italic">
                              "{c.saran_revisi}"
                            </p>
                          </div>
                          <div className="shrink-0 sm:w-32 flex sm:flex-col sm:items-stretch items-center gap-2">
                            {approved ? (
                              <>
                                <span className="text-xs font-semibold text-emerald-700">✓ Disetujui</span>
                                <button
                                  type="button"
                                  onClick={onOpenRevision}
                                  className="text-xs text-accent hover:underline cursor-pointer text-left"
                                >
                                  Lihat di draf →
                                </button>
                              </>
                            ) : removed ? (
                              <span className="text-xs text-slate-500">Pasal dihapus dari draf</span>
                            ) : (
                              <button
                                type="button"
                                onClick={() => onApproveSuggestion(c.nomor_pasal)}
                                disabled={!draft || !!draftBusy}
                                title="AI menulis ulang pasal ini dengan saran tersebut ke draf kontrak baru"
                                className="h-8 px-3 bg-accent hover:bg-accent-hover text-white rounded text-xs font-medium transition-colors cursor-pointer disabled:opacity-50"
                              >
                                {applying ? 'Menerapkan…' : 'Setuju'}
                              </button>
                            )}
                          </div>
                        </div>
                      );
                    })()}

                  </div>
                )}
              </div>
            );
          })
        )}
      </div>

      {/* Pertanyaan Negosiasi: Bagian di Bawah Daftar */}
      {doc.recommended_questions && doc.recommended_questions.length > 0 && (
        <div className="border border-slate-200 rounded-xl p-5 bg-slate-50/50 mb-8">
          <div className="mb-3">
            <h2 className="text-sm font-semibold text-slate-900">
              Pertanyaan negosiasi yang disarankan
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Ajukan poin-poin ini kepada pihak kedua sebelum menyepakati kontrak.
            </p>
          </div>

          <div className="space-y-2">
            {doc.recommended_questions.map((q, idx) => (
              <div
                key={idx}
                className="bg-white border border-slate-200 rounded p-3 flex items-start justify-between gap-3"
              >
                <div className="text-xs sm:text-sm text-slate-800 leading-relaxed">
                  <span className="font-semibold text-slate-500 mr-2">{idx + 1}.</span>
                  {q}
                </div>
                <button
                  type="button"
                  onClick={() => onCopy(q)}
                  className="text-xs text-accent hover:underline font-medium shrink-0 cursor-pointer pt-0.5"
                >
                  Salin
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Bottom Action: Analisis Kontrak Lain */}
      <div className="text-center pt-2">
        <button
          type="button"
          onClick={onNewAnalysis}
          className="text-xs text-slate-500 hover:text-slate-900 underline cursor-pointer"
        >
          ← Analisis kontrak lain
        </button>
      </div>

    </div>
  );
}
