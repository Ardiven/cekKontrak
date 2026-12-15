import asyncio

from backend.app.models.schemas import (
    ClauseAnalysis,
    DocumentAnalysisResponse,
    RiskLevel,
)
from backend.app.services.obligation_extractor import ObligationExtractor


def make_document(clauses):
    return DocumentAnalysisResponse(
        document_id="test-obligation-doc",
        doc_hash="test-obligation-hash",
        title="Kontrak Uji",
        contract_type="lainnya",
        overall_score=10,
        risk_level="Rendah",
        summary="Dokumen uji",
        counts={"merah": 0, "kuning": 1, "hijau": 0},
        clauses=clauses,
        questions=[],
        created_at="2026-12-15T00:00:00+00:00",
    )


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


def test_ai_obligation_items_require_exact_clause_evidence():
    extractor = ObligationExtractor()
    clause = make_clause(
        "2",
        "Pihak Kedua wajib membayar sewa sebesar Rp 2.000.000 setiap tanggal 5.",
    )
    raw_items = [
        {
            "party": "Pihak Kedua",
            "kind": "kewajiban",
            "description": "Membayar sewa bulanan.",
            "amount": "Rp 2.000.000",
            "deadline": "setiap tanggal 5",
            "condition": None,
            "consequence": "Kontrak dapat diputus",
            "clause_numbers": ["2"],
            "evidence": "Pihak Kedua wajib membayar sewa sebesar Rp 2.000.000 setiap tanggal 5.",
        },
        {
            "party": "Pihak Ketiga",
            "kind": "kewajiban",
            "description": "Membayar biaya administrasi.",
            "amount": "Rp 500.000",
            "deadline": None,
            "condition": None,
            "consequence": None,
            "clause_numbers": ["2"],
            "evidence": "Pihak Ketiga wajib membayar biaya administrasi.",
        },
    ]

    items = extractor._validate_items(raw_items, [clause])

    assert len(items) == 1
    assert items[0].party == "Pihak Kedua"
    assert items[0].amount == "Rp 2.000.000"
    assert items[0].deadline == "setiap tanggal 5"
    assert items[0].consequence is None
    assert items[0].clause_numbers == ["2"]


def test_heuristic_fallback_extracts_explicit_party_amount_and_deadline():
    extractor = ObligationExtractor()
    clause = make_clause(
        "3",
        "Pihak Kedua wajib membayar sewa sebesar Rp 2.000.000 setiap tanggal 5.",
    )

    items = extractor._heuristic_extract([clause])

    assert len(items) == 1
    assert items[0].party == "Pihak Kedua"
    assert items[0].kind == "kewajiban"
    assert "membayar sewa" in items[0].description.lower()
    assert items[0].amount == "Rp 2.000.000"
    assert items[0].deadline == "setiap tanggal 5"
    assert items[0].evidence == items[0].description


def test_extract_document_uses_fallback_and_caches_result(monkeypatch):
    extractor = ObligationExtractor()
    clause = make_clause(
        "4",
        "Penyewa wajib membayar uang sewa sebesar Rp 1.500.000 dalam 3 hari kerja.",
    )
    document = make_document([clause])
    monkeypatch.setattr("backend.app.services.obligation_extractor.llm_service._providers", lambda: [])

    first = asyncio.run(extractor.extract_document(document))
    second = asyncio.run(extractor.extract_document(document))

    assert first.analysis_mode == "heuristik"
    assert first.model_used == "heuristic"
    assert first.items
    assert first.items[0].amount == "Rp 1.500.000"
    assert second.model_used == first.model_used
    assert second.items == first.items


def test_no_guess_when_clause_does_not_name_a_responsible_party():
    extractor = ObligationExtractor()
    clause = make_clause(
        "5",
        "Pembayaran dilakukan setelah dokumen diterima. Tenggat waktu ditentukan kemudian.",
    )

    assert extractor._heuristic_extract([clause]) == []
