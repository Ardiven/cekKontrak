import asyncio
import json

import pytest

from backend.app.core.config import settings
from backend.app.models.schemas import (
    ClauseAnalysis,
    DocumentAnalysisResponse,
    ObligationAnalysisResponse,
    RiskLevel,
)
from backend.app.services.obligation_extractor import ObligationExtractor
from backend.app.services.scenario_simulator import ScenarioSimulator
from backend.app.services.scenario_tools import CalculatorError, ScenarioToolbox, format_number, safe_calculate

SIM = "backend.app.services.scenario_simulator"


def clause(number, text, title="Ketentuan"):
    return ClauseAnalysis(
        nomor_pasal=number, judul=title, isi=text, level=RiskLevel.KUNING,
        alasan="Perlu diperhatikan", penjelasan_awam="Periksa.", model_used="heuristic",
    )


def document(clauses, doc_id="agent-doc"):
    return DocumentAnalysisResponse(
        document_id=doc_id, doc_hash="h", title="Kontrak Uji", contract_type="sewa_kos",
        overall_score=40, risk_level="Sedang", summary="uji",
        counts={"merah": 0, "kuning": len(clauses), "hijau": 0},
        clauses=clauses, questions=[], created_at="2026-12-15T00:00:00+00:00",
    )


DENDA = "Keterlambatan pembayaran sewa dikenakan denda sebesar Rp 50.000 untuk setiap hari keterlambatan."


def long_contract():
    filler = [
        clause(str(i), f"Ketentuan umum nomor {i} mengenai tata tertib kebersihan lingkungan kos dan fasilitas bersama.")
        for i in range(1, 8)
    ]
    return document(filler + [clause("8", DENDA, "Denda")])


def no_obligations(monkeypatch):
    async def _none(doc):
        return ObligationAnalysisResponse(
            document_id=doc.document_id, title=doc.title, items=[], summary="-",
            analysis_mode="heuristik", model_used="heuristic",
        )
    monkeypatch.setattr(f"{SIM}.obligation_extractor.extract_document", _none)


# ---------------- kalkulator ----------------
def test_safe_calculator_handles_indonesian_numbers_and_blocks_code():
    assert safe_calculate("Rp 50.000 x 10") == 500000
    assert safe_calculate("2,5% * 1.000.000") == 25000
    assert safe_calculate("(1.500.000 - 500.000) / 2") == 500000
    assert format_number(1500000) == "1.500.000"
    assert format_number(2.5) == "2,5"
    for bad in ["__import__('os').system('ls')", "1/0", "2**999999", "abc"]:
        with pytest.raises(CalculatorError):
            safe_calculate(bad)


# ---------------- loop agen ----------------
def test_agent_reads_clause_and_uses_calculator(monkeypatch):
    no_obligations(monkeypatch)
    prompts = []

    async def fake_gemini(prompt, model, system_prompt):
        prompts.append(prompt)
        if "RIWAYAT ALAT" not in prompt:
            return json.dumps({
                "pikiran": "Perlu pasal denda dan menghitung 10 hari.",
                "alat": [
                    {"nama": "baca_pasal", "argumen": {"nomor": "8"}},
                    {"nama": "hitung", "argumen": {"ekspresi": "50000*10"}},
                ],
            })
        assert "50000*10 = 500.000" in prompt  # hasil kalkulator masuk ke riwayat
        return json.dumps({
            "interpretation": "Telat 10 hari memicu denda harian.",
            "findings": [{
                "party": "Penyewa", "certainty": "ketentuan_tertulis",
                "effect": "Denda Rp 500.000 untuk keterlambatan 10 hari.",
                "reasoning": "Pasal 8 menetapkan denda per hari.",
                "evidence": [{"clause_number": "8", "quote": DENDA}],
            }],
            "calculations": [{"description": "Denda 10 hari", "expression": "50000*10", "clause_numbers": ["8"]}],
            "questions_to_clarify": [], "practical_steps": [],
        })

    monkeypatch.setattr(f"{SIM}.llm_service._providers", lambda: [("gemini", "m1")])
    monkeypatch.setattr(f"{SIM}.llm_service._call_gemini", fake_gemini)

    result = asyncio.run(ScenarioSimulator().simulate(long_contract(), "Kalau saya telat bayar 10 hari bagaimana?"))

    assert result.analysis_mode == "ai"
    assert len(prompts) == 2
    assert [s.tool for s in result.agent_steps] == ["baca_pasal", "hitung"]
    assert result.calculations[0].result == 500000
    assert result.calculations[0].result_text == "500.000"
    assert result.findings and result.findings[0].clause_numbers == ["8"]
    assert "8" in result.clauses_considered
    assert result.model_used == "gemini/m1"


def test_agent_rejects_quotes_from_clauses_it_never_saw(monkeypatch):
    no_obligations(monkeypatch)
    doc = long_contract()

    async def fake_gemini(prompt, model, system_prompt):
        return json.dumps({
            "interpretation": "Langsung menjawab tanpa membaca pasal 8.",
            "findings": [{
                "party": "Penyewa", "certainty": "ketentuan_tertulis", "effect": "Ada denda.",
                "reasoning": "Mengutip pasal yang belum dibaca.",
                "evidence": [{"clause_number": "8", "quote": DENDA}],
            }],
        })

    # Pasal 8 sengaja tidak masuk konteks awal: skenario tidak mirip dengan pasal denda.
    monkeypatch.setattr(ScenarioSimulator, "INITIAL_CONTEXT", 2)
    monkeypatch.setattr(f"{SIM}.llm_service._providers", lambda: [("gemini", "m1")])
    monkeypatch.setattr(f"{SIM}.llm_service._call_gemini", fake_gemini)

    result = asyncio.run(ScenarioSimulator().simulate(doc, "Bagaimana aturan kebersihan fasilitas bersama?"))
    assert "8" not in result.clauses_considered
    assert result.findings == []
    assert any("tidak cocok" in n for n in result.notes)


def test_agent_is_forced_to_answer_after_step_limit(monkeypatch):
    no_obligations(monkeypatch)
    monkeypatch.setattr(settings, "SCENARIO_AGENT_MAX_STEPS", 2)
    calls = {"n": 0}

    async def fake_gemini(prompt, model, system_prompt):
        calls["n"] += 1
        if "BATAS PEMAKAIAN ALAT" in prompt:
            return json.dumps({"interpretation": "Jawaban akhir setelah batas.", "findings": []})
        return json.dumps({"alat": [{"nama": "cari_pasal", "argumen": {"kueri": "denda"}}]})

    monkeypatch.setattr(f"{SIM}.llm_service._providers", lambda: [("gemini", "m1")])
    monkeypatch.setattr(f"{SIM}.llm_service._call_gemini", fake_gemini)

    result = asyncio.run(ScenarioSimulator().simulate(long_contract(), "Kalau telat bayar sewa bagaimana?"))
    assert result.analysis_mode == "ai"
    assert calls["n"] == 3  # 2 giliran alat + 1 jawaban akhir
    assert len(result.agent_steps) == 2


def test_agent_switches_provider_when_model_busy(monkeypatch):
    no_obligations(monkeypatch)
    busy = []

    async def fake_gemini(prompt, model, system_prompt):
        raise RuntimeError("503 UNAVAILABLE high demand")

    async def fake_groq(prompt, system_prompt):
        return json.dumps({"interpretation": "Dijawab model cadangan.", "findings": []})

    monkeypatch.setattr(f"{SIM}.llm_service._providers", lambda: [("gemini", "sibuk"), ("groq", "cadangan")])
    monkeypatch.setattr(f"{SIM}.llm_service._call_gemini", fake_gemini)
    monkeypatch.setattr(f"{SIM}.llm_service._call_groq", fake_groq)
    monkeypatch.setattr(f"{SIM}.llm_service.handle_error", lambda model, msg: busy.append(model))

    result = asyncio.run(ScenarioSimulator().simulate(long_contract(), "Bagaimana jika saya telat bayar?"))
    assert result.model_used == "groq/cadangan"
    assert busy == ["sibuk"]


# ---------------- pencarian & cache ----------------
def test_hybrid_search_finds_relevant_clause():
    doc = long_contract()
    toolbox = ScenarioToolbox(doc, __import__("backend.app.services.rag_service", fromlist=["rag_service"]).rag_service, None)
    found = asyncio.run(toolbox.search("denda keterlambatan pembayaran", top_k=2))
    assert found[0].nomor_pasal == "8"


def test_scenario_result_survives_restart(monkeypatch):
    no_obligations(monkeypatch)
    calls = {"n": 0}

    async def fake_gemini(prompt, model, system_prompt):
        calls["n"] += 1
        return json.dumps({"interpretation": "Hasil AI.", "findings": []})

    monkeypatch.setattr(f"{SIM}.llm_service._providers", lambda: [("gemini", "m1")])
    monkeypatch.setattr(f"{SIM}.llm_service._call_gemini", fake_gemini)

    doc = long_contract()
    asyncio.run(ScenarioSimulator().simulate(doc, "Bagaimana jika saya telat bayar?"))
    # Instance baru = seolah server restart; hasil diambil dari SQLite tanpa memanggil LLM.
    again = asyncio.run(ScenarioSimulator().simulate(doc, "Bagaimana jika saya telat bayar?"))
    assert calls["n"] == 1
    assert again.interpretation == "Hasil AI."


def test_obligation_ai_result_is_persisted_but_fallback_is_not():
    doc = long_contract()
    extractor = ObligationExtractor()
    key = (doc.document_id, extractor._signature(doc.clauses))
    ai = ObligationAnalysisResponse(
        document_id=doc.document_id, title=doc.title, items=[], summary="dari AI",
        analysis_mode="ai", model_used="gemini/m1",
    )
    extractor._remember(key, ai)
    assert ObligationExtractor()._cache.get(*key).summary == "dari AI"

    other = (doc.document_id, "tanda-lain")
    fallback = ai.model_copy(update={"analysis_mode": "heuristik", "summary": "cadangan"})
    extractor._remember(other, fallback)
    assert ObligationExtractor()._cache.get(*other) is None


def test_hanging_gemini_call_times_out_and_falls_back(monkeypatch):
    """Kalau Gemini tidak membalas, analisis tidak boleh menggantung: timeout lalu pindah ke cadangan."""
    from types import SimpleNamespace
    from backend.app.services.llm_service import LLMService

    async def hang(**kwargs):
        await asyncio.sleep(30)

    svc = LLMService()
    svc.client = SimpleNamespace(aio=SimpleNamespace(models=SimpleNamespace(generate_content=hang)))
    svc.gemini_ready, svc.groq_ready = True, False
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 1)
    monkeypatch.setattr(settings, "GEMINI_MODEL", "utama")
    monkeypatch.setattr(settings, "GEMINI_FALLBACK_MODEL", None)

    import time
    start = time.monotonic()
    res = asyncio.run(svc.analyze_clauses([("1", None, "Deposit hangus tanpa syarat apabila penyewa keluar lebih awal.")]))
    assert time.monotonic() - start < 5
    assert res[0]["model_used"] == "heuristic"
    assert not svc.is_available("utama")  # model yang timeout dilewati sementara
