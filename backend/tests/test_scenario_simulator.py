import asyncio

from backend.app.models.schemas import (
    ClauseAnalysis,
    DocumentAnalysisResponse,
    ObligationAnalysisResponse,
    RiskLevel,
)
from backend.app.services.scenario_simulator import ScenarioSimulator


def make_clause(number, text, level=RiskLevel.KUNING):
    return ClauseAnalysis(
        nomor_pasal=number,
        judul="Ketentuan",
        isi=text,
        level=level,
        alasan="Perlu diperhatikan",
        penjelasan_awam="Periksa ketentuan ini.",
        model_used="heuristic",
    )


def make_document(clauses, document_id="scenario-test"):
    return DocumentAnalysisResponse(
        document_id=document_id,
        doc_hash="scenario-hash",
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


def test_scenario_finding_requires_verified_evidence():
    simulator = ScenarioSimulator()
    clauses = [
        make_clause(
            "3",
            "Pihak Kedua dapat mengakhiri perjanjian dengan pemberitahuan tertulis 30 hari sebelumnya.",
        ),
        make_clause(
            "7",
            "Apabila Pihak Kedua mengakhiri perjanjian sebelum masa berakhir, uang jaminan tidak dapat dikembalikan.",
        ),
    ]
    raw = [
        {
            "party": "Pihak Kedua",
            "certainty": "ketentuan_tertulis",
            "effect": "Uang jaminan berisiko tidak dikembalikan jika pengakhiran dilakukan sebelum masa berakhir.",
            "reasoning": "Pasal 7 secara eksplisit menyebut konsekuensi tersebut.",
            "clause_numbers": ["7"],
            "evidence": [{
                "clause_number": "7",
                "quote": "Apabila Pihak Kedua mengakhiri perjanjian sebelum masa berakhir, uang jaminan tidak dapat dikembalikan.",
            }],
        },
        {
            "party": "Pihak Pertama",
            "certainty": "kemungkinan_dampak",
            "effect": "Pihak Pertama wajib mengembalikan semua uang.",
            "reasoning": "Klaim ini tidak didukung teks.",
            "clause_numbers": ["3"],
            "evidence": [{
                "clause_number": "3",
                "quote": "Pihak Pertama wajib mengembalikan semua uang.",
            }],
        },
        {
            "party": "Pihak Kedua",
            "certainty": "kemungkinan_dampak",
            "effect": "Penyewa dapat langsung berhenti tanpa konsekuensi.",
            "reasoning": "Rujukan pasal tidak benar.",
            "clause_numbers": ["99"],
            "evidence": [{
                "clause_number": "99",
                "quote": "Pihak Kedua dapat berhenti kapan saja tanpa konsekuensi.",
            }],
        },
    ]

    findings, discarded = simulator._validate_findings(raw, clauses)

    assert len(findings) == 1
    assert discarded == 2
    assert findings[0].clause_numbers == ["7"]
    assert findings[0].evidence[0].quote == clauses[1].isi


def test_scenario_rejects_findings_without_evidence():
    simulator = ScenarioSimulator()
    clause = make_clause("1", "Penyewa wajib membayar sewa setiap tanggal 5.")
    raw = [{
        "party": "Penyewa",
        "certainty": "kemungkinan_dampak",
        "effect": "Pembayaran terlambat.",
        "reasoning": "Skenario menyebut pembayaran terlambat.",
        "clause_numbers": ["1"],
        "evidence": [],
    }]

    findings, discarded = simulator._validate_findings(raw, [clause])

    assert findings == []
    assert discarded == 1


def test_simulator_returns_unavailable_without_ai_and_does_not_guess(monkeypatch):
    simulator = ScenarioSimulator()
    document = make_document([
        make_clause("1", "Penyewa wajib membayar sewa setiap tanggal 5."),
        make_clause("2", "Pemilik wajib menyerahkan kunci pada awal masa sewa."),
    ])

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
        "backend.app.services.scenario_simulator.llm_service._providers",
        lambda: [],
    )
    monkeypatch.setattr(
        "backend.app.services.scenario_simulator.obligation_extractor.extract_document",
        no_obligations,
    )

    result = asyncio.run(
        simulator.simulate(document, "Bagaimana jika saya terlambat membayar sewa?")
    )

    assert result.analysis_mode == "tidak_tersedia"
    assert result.findings == []
    assert "belum dapat dibuat" in result.interpretation.lower()
    assert result.clauses_considered == ["1", "2"]


def test_scenario_cache_is_separated_by_scenario(monkeypatch):
    simulator = ScenarioSimulator()
    document = make_document([
        make_clause("1", "Penyewa wajib membayar sewa setiap tanggal 5."),
        make_clause("2", "Pemilik wajib menyerahkan kunci pada awal masa sewa."),
    ])

    async def no_obligations(_document):
        return ObligationAnalysisResponse(
            document_id=_document.document_id,
            title=_document.title,
            items=[],
            summary="Tidak ada hasil ekstraksi.",
            analysis_mode="heuristik",
            model_used="heuristic",
        )

    calls = {"count": 0}

    async def fake_gemini(_prompt, model, system_prompt):
        calls["count"] += 1
        return (
            '{"interpretation":"Berdasarkan ketentuan pembayaran.",'
            '"findings":[{"party":"Penyewa","certainty":"ketentuan_tertulis",'
            '"effect":"Pembayaran jatuh tempo setiap tanggal 5.",'
            '"reasoning":"Pasal 1 mengatur tanggal pembayaran.",'
            '"evidence":[{"clause_number":"1","quote":"Penyewa wajib membayar sewa setiap tanggal 5."}]}],'
            '"questions_to_clarify":[],"practical_steps":[]}'
        )

    monkeypatch.setattr(
        "backend.app.services.scenario_simulator.llm_service._providers",
        lambda: [("gemini", "test-model")],
    )
    monkeypatch.setattr(
        "backend.app.services.scenario_simulator.llm_service._call_gemini",
        fake_gemini,
    )
    monkeypatch.setattr(
        "backend.app.services.scenario_simulator.obligation_extractor.extract_document",
        no_obligations,
    )

    first = asyncio.run(simulator.simulate(document, "Bagaimana jika sewa jatuh tempo?"))
    second = asyncio.run(simulator.simulate(document, "Bagaimana jika sewa jatuh tempo?"))
    third = asyncio.run(simulator.simulate(document, "Bagaimana jika kunci tidak diserahkan?"))

    assert first.findings
    assert second.findings == first.findings
    assert calls["count"] == 2
