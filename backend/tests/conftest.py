import pytest

from backend.app.db.storage import storage_service


@pytest.fixture(autouse=True)
def offline_llm(monkeypatch):
    """
    Test tidak boleh memanggil Gemini/Groq sungguhan walaupun file .env berisi API key
    (kalau tidak, test menjadi lambat, menghabiskan kuota, dan hasilnya tidak menentu).
    Test yang butuh LLM memakai mock sendiri.
    """
    from backend.app.core.config import settings
    from backend.app.services.llm_service import llm_service
    from backend.app.services.rag_service import rag_service
    monkeypatch.setattr(settings, "GEMINI_API_KEY", None)
    monkeypatch.setattr(settings, "GROQ_API_KEY", None)
    monkeypatch.setattr(llm_service, "gemini_ready", False)
    monkeypatch.setattr(llm_service, "groq_ready", False)
    monkeypatch.setattr(llm_service, "client", None)
    monkeypatch.setattr(rag_service, "client", None)


@pytest.fixture(autouse=True)
def isolated_database(tmp_path):
    """Setiap test memakai database SQLite sementara agar cache tidak bocor antar-test/antar-run."""
    original = storage_service.db_path
    storage_service.db_path = str(tmp_path / "test_cekkontrak.db")
    storage_service._init_db()

    from backend.app.services.cross_clause_analyzer import cross_clause_analyzer
    from backend.app.services.obligation_extractor import obligation_extractor
    from backend.app.services.scenario_simulator import scenario_simulator
    for service in (obligation_extractor, cross_clause_analyzer, scenario_simulator):
        service._cache.clear_memory()
    from backend.app.services.contract_reviser import contract_reviser
    contract_reviser._locks.clear()

    yield
    storage_service.db_path = original
