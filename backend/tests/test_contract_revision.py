import io
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend.app.db.storage import storage_service
from backend.app.main import app
from backend.app.models.schemas import ClauseAnalysis, DocumentAnalysisResponse, RiskLevel
from backend.app.services.contract_reviser import contract_reviser

REV = "backend.app.services.contract_reviser"
DEPOSIT = (
    "Apabila Pihak Kedua berhenti menyewa sebelum masa kontrak berakhir, maka seluruh uang deposit "
    "dianggap hangus dan tidak dapat dikembalikan dengan alasan apapun."
)


def make_doc(doc_id="rev-doc"):
    clauses = [
        ClauseAnalysis(nomor_pasal="1", judul="OBJEK SEWA", isi="Pihak Pertama menyewakan kamar No. B-04 kepada Pihak Kedua.",
                       level=RiskLevel.HIJAU, alasan="Wajar", penjelasan_awam="Aman", model_used="gemini/x"),
        ClauseAnalysis(nomor_pasal="2", judul="DEPOSIT", isi=DEPOSIT, level=RiskLevel.MERAH, alasan="Deposit hangus",
                       penjelasan_awam="Uang bisa hilang", model_used="gemini/x",
                       saran_revisi="Deposit dikembalikan paling lambat 7 hari setelah masa sewa berakhir, dikurangi biaya kerusakan yang dibuktikan."),
        ClauseAnalysis(nomor_pasal="3", judul="PERSELISIHAN", isi="Perselisihan diselesaikan secara musyawarah sesuai Pasal 2.",
                       level=RiskLevel.HIJAU, alasan="Wajar", penjelasan_awam="Aman", model_used="gemini/x"),
    ]
    doc = DocumentAnalysisResponse(
        document_id=doc_id, doc_hash=f"hash-{doc_id}", title="Perjanjian Sewa Kos", contract_type="sewa_kos",
        overall_score=50, risk_level="Sedang", summary="uji", counts={"merah": 1, "kuning": 0, "hijau": 2},
        clauses=clauses, questions=[], created_at="2026-12-22T00:00:00+00:00",
    )
    storage_service.save_document(doc)
    return doc


def fake_llm(monkeypatch, responses):
    """Ganti panggilan AI dengan respons berurutan; catat prompt yang dikirim."""
    calls = []

    async def _call(self, prompt, system_prompt, task):
        calls.append({"prompt": prompt, "task": task})
        item = responses.pop(0) if responses else None
        return (item, "gemini/fake") if item is not None else (None, "")

    monkeypatch.setattr(f"{REV}.ContractReviser._call_json", _call)
    return calls


@pytest.fixture
def client():
    return TestClient(app)


def test_draft_starts_as_copy_of_original(client):
    doc = make_doc()
    data = client.get(f"/api/documents/{doc.document_id}/draft").json()
    assert [c["nomor_pasal"] for c in data["clauses"]] == ["1", "2", "3"]
    assert all(c["status"] == "asli" for c in data["clauses"])
    assert data["can_undo"] is False


def test_setuju_rewrites_clause_with_ai_and_records_review(client, monkeypatch):
    doc = make_doc()
    calls = fake_llm(monkeypatch, [{
        "judul": "UANG JAMINAN (DEPOSIT)",
        "isi_baru": "(1) Deposit dikembalikan kepada Pihak Kedua paling lambat 7 (tujuh) hari setelah masa sewa berakhir.\n"
                    "(2) Deposit hanya dapat dipotong untuk biaya kerusakan yang dibuktikan dengan nota.",
        "ringkasan_perubahan": "Deposit tidak lagi hangus; dikembalikan dalam 7 hari.",
        "telaah": {"level": "hijau", "alasan": "Seimbang.", "penjelasan_awam": "Uangmu kembali.", "saran_revisi": "abaikan"},
    }])
    res = client.post(f"/api/documents/{doc.document_id}/draft/apply-suggestion", json={"nomor_pasal": "2"})
    assert res.status_code == 200, res.text
    data = res.json()
    pasal2 = data["clauses"][1]
    assert pasal2["status"] == "diubah" and pasal2["isi"].startswith("(1) Deposit dikembalikan")
    assert pasal2["review"]["level"] == "hijau" and pasal2["review"]["saran_revisi"] is None  # hijau -> tanpa saran
    assert data["applied_suggestions"] == ["2"] and data["can_undo"] is True
    assert "7 hari" in calls[0]["prompt"] and DEPOSIT in calls[0]["prompt"]
    # tersimpan permanen
    assert client.get(f"/api/documents/{doc.document_id}/draft").json()["clauses"][1]["status"] == "diubah"


def test_setuju_without_ai_uses_suggestion_text_and_warns(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    data = client.post(f"/api/documents/{doc.document_id}/draft/apply-suggestion", json={"nomor_pasal": "2"}).json()
    assert data["clauses"][1]["isi"].startswith("Deposit dikembalikan paling lambat 7 hari")
    assert data["clauses"][1]["review"]["model_used"] == "heuristic"
    assert "tidak tersedia" in data["notice"]


def test_setuju_on_clause_without_suggestion_is_rejected(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    res = client.post(f"/api/documents/{doc.document_id}/draft/apply-suggestion", json={"nomor_pasal": "1"})
    assert res.status_code == 422


def test_add_clause_from_instruction_inserts_after_and_numbers_with_letter(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [{
        "judul": "PENGEMBALIAN KUNCI", "isi_baru": "Pihak Kedua mengembalikan kunci kamar pada hari terakhir masa sewa.",
        "ringkasan_perubahan": "Pasal baru tentang kunci.",
        "telaah": {"level": "hijau", "alasan": "Wajar.", "penjelasan_awam": "Biasa saja.", "saran_revisi": None},
    }])
    draft = client.get(f"/api/documents/{doc.document_id}/draft").json()
    res = client.post(f"/api/documents/{doc.document_id}/draft/clauses",
                      json={"instruksi": "tambahkan pasal soal pengembalian kunci", "setelah_id": draft["clauses"][1]["id"]})
    assert res.status_code == 200, res.text
    clauses = res.json()["clauses"]
    assert [c["nomor_pasal"] for c in clauses] == ["1", "2", "2A", "3"]
    assert clauses[2]["status"] == "baru" and clauses[2]["judul"] == "PENGEMBALIAN KUNCI"


def test_add_own_clause_is_reviewed_and_appended(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    res = client.post(f"/api/documents/{doc.document_id}/draft/clauses",
                      json={"judul": "DENDA", "isi": "Keterlambatan dikenakan denda Rp 100.000 per hari dan deposit hangus."})
    clause = res.json()["clauses"][-1]
    assert clause["nomor_pasal"] == "4" and clause["review"]["level"] in ("merah", "kuning")


def test_add_clause_without_ai_and_without_text_returns_503(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    res = client.post(f"/api/documents/{doc.document_id}/draft/clauses", json={"instruksi": "pasal tentang wifi"})
    assert res.status_code == 503


def test_edit_delete_undo_reset_flow(client):
    doc = make_doc()
    base = f"/api/documents/{doc.document_id}/draft"
    first_id = client.get(base).json()["clauses"][0]["id"]
    edited = client.put(f"{base}/clauses/{first_id}", json={"isi": "Kamar No. B-05 disewakan.", "telaah": False}).json()
    assert edited["clauses"][0]["status"] == "diubah"
    deleted = client.delete(f"{base}/clauses/{first_id}").json()
    assert [c["nomor_pasal"] for c in deleted["clauses"]] == ["2", "3"] and deleted["deleted_original"] == ["1"]
    undone = client.post(f"{base}/undo").json()
    assert undone["clauses"][0]["isi"] == "Kamar No. B-05 disewakan."
    reset = client.post(f"{base}/reset").json()
    assert reset["clauses"][0]["status"] == "asli" and reset["can_undo"] is True


def test_renumber_updates_references(client):
    doc = make_doc()
    base = f"/api/documents/{doc.document_id}/draft"
    first_id = client.get(base).json()["clauses"][0]["id"]
    client.delete(f"{base}/clauses/{first_id}")
    data = client.post(f"{base}/renumber").json()
    assert [c["nomor_pasal"] for c in data["clauses"]] == ["1", "2"]
    assert data["clauses"][1]["isi"].endswith("sesuai Pasal 1.")  # rujukan Pasal 2 ikut berubah


def test_assistant_returns_validated_proposals_and_apply(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [{
        "balasan": "Saya usulkan mengubah Pasal 2 dan menambah pasal kunci.",
        "usulan": [
            {"aksi": "ubah", "pasal": "Pasal 2", "judul": "DEPOSIT", "isi": "Deposit dikembalikan penuh paling lambat [jumlah hari] hari.", "alasan": "Lebih adil"},
            {"aksi": "hapus", "pasal": "9", "alasan": "tidak ada"},
            {"aksi": "tambah", "pasal": None, "judul": "KUNCI", "isi": "Kunci dikembalikan pada hari terakhir sewa.", "alasan": "Kejelasan"},
        ],
    }])
    base = f"/api/documents/{doc.document_id}/draft"
    chat = client.post(f"{base}/assistant", json={"message": "tolong perbaiki pasal deposit dan tambah pasal kunci"}).json()
    ops = chat["operations"]
    assert [o["aksi"] for o in ops] == ["ubah", "tambah"]
    assert ops[0]["isi_lama"] == DEPOSIT and "diabaikan" in chat["reply"]
    # belum diterapkan
    assert client.get(base).json()["clauses"][1]["isi"] == DEPOSIT
    applied = client.post(f"{base}/operations", json={"operations": ops}).json()
    assert applied["clauses"][1]["isi"].startswith("Deposit dikembalikan penuh")
    assert applied["clauses"][-1]["nomor_pasal"] == "4" and applied["changes"][-1]["aksi"] == "asisten"


def test_assistant_offline_can_still_propose_delete(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    chat = client.post(f"/api/documents/{doc.document_id}/draft/assistant", json={"message": "hapus pasal 3"}).json()
    assert chat["operations"][0]["aksi"] == "hapus" and chat["operations"][0]["nomor_pasal"] == "3"


def test_download_docx_pdf_txt(client, monkeypatch):
    doc = make_doc()
    fake_llm(monkeypatch, [])
    base = f"/api/documents/{doc.document_id}/draft"
    client.post(f"{base}/clauses", json={"judul": "KUNCI & AKSES", "isi": "Kunci <cadangan> dipegang Pihak Pertama."})
    docx = client.get(f"{base}/download?format=docx&tandai=true")
    assert docx.status_code == 200 and "Revisi.docx" in docx.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(docx.content)) as zf:
        xml = zf.read("word/document.xml").decode()
    assert "PASAL 4" in xml and "KUNCI &amp; AKSES" in xml and "&lt;cadangan&gt;" in xml
    assert "ditambahkan dalam revisi" in xml
    pdf = client.get(f"{base}/download?format=pdf")
    assert pdf.content.startswith(b"%PDF")
    txt = client.get(f"{base}/download?format=txt").text
    assert txt.startswith("PERJANJIAN SEWA KOS") and "ditambahkan dalam revisi" not in txt


def test_concurrent_setuju_do_not_overwrite_each_other(monkeypatch):
    import asyncio
    doc = make_doc()
    doc.clauses[0].saran_revisi = "Sebutkan alamat lengkap kamar."
    storage_service.save_document(doc)

    async def _call(self, prompt, system_prompt, task):
        await asyncio.sleep(0.01)
        nomor = "1" if "nomor=\"1\"" in prompt else "2"
        return {"isi_baru": f"Teks baru pasal {nomor} yang sudah direvisi.", "ringkasan_perubahan": "ok",
                "telaah": {"level": "hijau", "alasan": "ok", "penjelasan_awam": "ok"}}, "gemini/fake"

    monkeypatch.setattr(f"{REV}.ContractReviser._call_json", _call)

    async def both():
        await asyncio.gather(
            contract_reviser.apply_suggestion(doc, None, "1"),
            contract_reviser.apply_suggestion(doc, None, "2"),
        )
    asyncio.run(both())
    draft = contract_reviser.get_draft(doc)
    assert draft.clauses[0].isi.startswith("Teks baru pasal 1") and draft.clauses[1].isi.startswith("Teks baru pasal 2")
    assert sorted(draft.applied_suggestions) == ["1", "2"]


def test_deleting_document_removes_draft(client):
    doc = make_doc()
    client.get(f"/api/documents/{doc.document_id}/draft")
    client.post(f"/api/documents/{doc.document_id}/draft/reset")
    assert storage_service.get_draft(doc.document_id) is not None
    client.delete(f"/api/documents/{doc.document_id}")
    assert storage_service.get_draft(doc.document_id) is None
