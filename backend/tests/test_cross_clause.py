import asyncio

from backend.app.models.schemas import (
    ClauseAnalysis,
    DocumentAnalysisResponse,
    RiskLevel,
)
from backend.app.services.cross_clause_analyzer import CrossClauseAnalyzer


def make_clause(number, text):
    return ClauseAnalysis(
        nomor_pasal=number,
        judul="Ketentuan",
        isi=text,
        level=RiskLevel.KUNING,
        alasan="Perlu diperhatikan",
        penjelasan_awam="Periksa ketentuan ini.",
        model_used="heuristic",
    )


def make_document(clauses, document_id="cross-clause-test"):
    return DocumentAnalysisResponse(
        document_id=document_id,
        doc_hash="cross-clause-hash",
        title="Kontrak Uji",
        contract_type="lainnya",
        overall_score=20,
        risk_level="Rendah",
        summary="Dokumen uji",
        counts={"merah": 0, "kuning": len(clauses), "hijau": 0},
        clauses=clauses,
        questions=[],
        created_at="2026-12-15T00:00:00+00:00",
    )


def test_cross_clause_finding_requires_verified_quotes_from_two_clauses():
    analyzer = CrossClauseAnalyzer()
    clauses = [
        make_clause(
            "3",
            "Pihak Pertama dapat mengakhiri perjanjian sewaktu-waktu dengan pemberitahuan tertulis.",
        ),
        make_clause(
            "7",
            "Pihak Kedua yang mengakhiri perjanjian sebelum waktunya wajib membayar denda sebesar Rp 5.000.000.",
        ),
        make_clause("8", "Para pihak sepakat menjaga kerahasiaan dokumen."),
    ]
    raw = [
        {
            "category": "ketidakseimbangan",
            "severity": "tinggi",
            "title": "Ketentuan pengakhiran berpotensi tidak seimbang",
            "explanation": "Pasal 3 memberi kewenangan pengakhiran kepada Pihak Pertama, sedangkan Pasal 7 memberi denda kepada Pihak Kedua.",
            "potential_impact": "Pihak Kedua dapat menanggung konsekuensi finansial yang tidak setara.",
            "recommendation": "Klarifikasi apakah konsekuensi pengakhiran berlaku setara bagi kedua pihak.",
            "clause_numbers": ["3", "7"],
            "evidence": [
                {
                    "clause_number": "3",
                    "quote": "Pihak Pertama dapat mengakhiri perjanjian sewaktu-waktu dengan pemberitahuan tertulis.",
                },
                {
                    "clause_number": "7",
                    "quote": "Pihak Kedua yang mengakhiri perjanjian sebelum waktunya wajib membayar denda sebesar Rp 5.000.000.",
                },
            ],
        },
        {
            "category": "kontradiksi",
            "severity": "tinggi",
            "title": "Temuan palsu tanpa bukti",
            "explanation": "Kutipan ini tidak tertulis di kontrak.",
            "potential_impact": "Dampak yang dibuat-buat.",
            "recommendation": "Rekomendasi yang dibuat-buat.",
            "clause_numbers": ["3", "7"],
            "evidence": [
                {"clause_number": "3", "quote": "Pihak Pertama bebas melakukan apa pun tanpa batas."},
                {"clause_number": "7", "quote": "Semua pembayaran otomatis dibatalkan."},
            ],
        },
    ]

    findings, discarded = analyzer._validate_findings(raw, clauses)

    assert len(findings) == 1
    assert discarded == 1
    assert findings[0].category == "ketidakseimbangan"
    assert findings[0].clause_numbers == ["3", "7"]
    assert len(findings[0].evidence) == 2


def test_cross_clause_finding_is_rejected_when_only_one_clause_is_cited():
    analyzer = CrossClauseAnalyzer()
    clauses = [
        make_clause("1", "Penyewa wajib membayar sewa setiap tanggal 5."),
        make_clause("2", "Pemilik wajib menyerahkan kunci pada awal masa sewa."),
    ]
    raw = [{
        "category": "ketergantungan",
        "severity": "sedang",
        "title": "Hanya satu pasal",
        "explanation": "Temuan tidak benar-benar lintas pasal.",
        "potential_impact": "Tidak dapat dibuktikan.",
        "recommendation": "Periksa ulang.",
        "clause_numbers": ["1"],
        "evidence": [{
            "clause_number": "1",
            "quote": "Penyewa wajib membayar sewa setiap tanggal 5.",
        }],
    }]

    findings, discarded = analyzer._validate_findings(raw, clauses)

    assert findings == []
    assert discarded == 1


def test_cross_clause_analysis_fallback_does_not_claim_contract_is_conflict_free(monkeypatch):
    from backend.app.models.schemas import ObligationAnalysisResponse

    analyzer = CrossClauseAnalyzer()
    document = make_document([
        make_clause("1", "Pihak Pertama dapat mengakhiri perjanjian sewaktu-waktu."),
        make_clause("2", "Pihak Kedua wajib membayar denda jika mengakhiri sebelum waktunya."),
    ], document_id="cross-clause-no-provider")

    async def no_obligations(_document):
        return ObligationAnalysisResponse(
            document_id=_document.document_id,
            title=_document.title,
            items=[],
            summary="Tidak ada hasil ekstraksi.",
            analysis_mode="heuristik",
            model_used="heuristic",
        )

    monkeypatch.setattr(
        "backend.app.services.cross_clause_analyzer.llm_service._providers",
        lambda: [],
    )
    monkeypatch.setattr(
        "backend.app.services.cross_clause_analyzer.obligation_extractor.extract_document",
        no_obligations,
    )

    result = asyncio.run(analyzer.analyze_document(document))

    assert result.analysis_mode == "heuristik"
    assert result.findings == []
    assert any("tidak menyimpulkan" in note.lower() for note in result.notes)
