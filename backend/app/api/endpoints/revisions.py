"""Revisi / modifikasi kontrak: draf baru, tombol Setuju, asisten edit, dan unduh hasil."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response

from backend.app.db.storage import storage_service
from backend.app.models.schemas import (
    AddClauseRequest,
    ApplyOperationsRequest,
    ApplySuggestionRequest,
    ContractDraft,
    DocumentAnalysisResponse,
    EditClauseRequest,
    RevisionChatRequest,
    RevisionChatResponse,
)
from backend.app.services import draft_exporter
from backend.app.services.contract_reviser import contract_reviser

router = APIRouter()


def _document(doc_id: str) -> DocumentAnalysisResponse:
    doc = storage_service.get_by_id(doc_id)
    if not doc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Dokumen dengan ID {doc_id} tidak ditemukan.")
    return doc


async def _run(coro):
    try:
        return await coro
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc))


@router.get("/documents/{doc_id}/draft", response_model=ContractDraft)
def get_draft(doc_id: str):
    """Ambil draf revisi (dibuat dari kontrak asli bila belum ada)."""
    return contract_reviser.get_draft(_document(doc_id))


@router.post("/documents/{doc_id}/draft/apply-suggestion", response_model=ContractDraft)
async def apply_suggestion(doc_id: str, payload: ApplySuggestionRequest):
    """Tombol "Setuju": AI menulis ulang pasal dengan menerapkan saran perbaikannya."""
    if not payload.clause_id and not payload.nomor_pasal:
        raise HTTPException(status_code=422, detail="clause_id atau nomor_pasal wajib diisi.")
    return await _run(contract_reviser.apply_suggestion(_document(doc_id), payload.clause_id, payload.nomor_pasal))


@router.post("/documents/{doc_id}/draft/clauses", response_model=ContractDraft)
async def add_clause(doc_id: str, payload: AddClauseRequest):
    """Tambah pasal baru (teks sendiri atau disusun AI dari instruksi), lalu ditelaah risikonya."""
    return await _run(contract_reviser.add_clause(
        _document(doc_id), payload.judul, payload.isi, payload.instruksi, payload.setelah_id
    ))


@router.put("/documents/{doc_id}/draft/clauses/{clause_id}", response_model=ContractDraft)
async def edit_clause(doc_id: str, clause_id: str, payload: EditClauseRequest):
    return await _run(contract_reviser.edit_clause(_document(doc_id), clause_id, payload.judul, payload.isi, payload.telaah))


@router.delete("/documents/{doc_id}/draft/clauses/{clause_id}", response_model=ContractDraft)
async def delete_clause(doc_id: str, clause_id: str):
    return await _run(contract_reviser.delete_clause(_document(doc_id), clause_id))


@router.post("/documents/{doc_id}/draft/clauses/{clause_id}/review", response_model=ContractDraft)
async def review_clause(doc_id: str, clause_id: str):
    """Telaah ulang risiko teks pasal di draf (mendapat saran perbaikan baru)."""
    return await _run(contract_reviser.review_clause(_document(doc_id), clause_id))


@router.post("/documents/{doc_id}/draft/renumber", response_model=ContractDraft)
async def renumber(doc_id: str):
    return await _run(contract_reviser.renumber(_document(doc_id)))


@router.post("/documents/{doc_id}/draft/undo", response_model=ContractDraft)
async def undo(doc_id: str):
    return await _run(contract_reviser.undo(_document(doc_id)))


@router.post("/documents/{doc_id}/draft/reset", response_model=ContractDraft)
async def reset(doc_id: str):
    return await _run(contract_reviser.reset(_document(doc_id)))


@router.post("/documents/{doc_id}/draft/assistant", response_model=RevisionChatResponse)
async def revision_assistant(doc_id: str, payload: RevisionChatRequest):
    """Chat AI untuk mengedit kontrak. Mengembalikan usulan yang BELUM diterapkan."""
    return await _run(contract_reviser.assistant(_document(doc_id), payload.message, payload.history))


@router.post("/documents/{doc_id}/draft/operations", response_model=ContractDraft)
async def apply_operations(doc_id: str, payload: ApplyOperationsRequest):
    """Terapkan usulan asisten yang disetujui pengguna."""
    return await _run(contract_reviser.apply_operations(_document(doc_id), payload.operations))


MEDIA = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "txt": "text/plain; charset=utf-8",
}


@router.get("/documents/{doc_id}/draft/download")
def download_draft(
    doc_id: str,
    format: Literal["docx", "pdf", "txt"] = Query("docx"),
    tandai: bool = Query(False, description="Beri catatan pada pasal yang diubah/ditambahkan"),
):
    """Unduh kontrak hasil revisi."""
    draft = contract_reviser.get_draft(_document(doc_id))
    builder = {"docx": draft_exporter.to_docx, "pdf": draft_exporter.to_pdf, "txt": draft_exporter.to_txt}[format]
    filename = f"{draft_exporter.safe_filename(draft.title)}.{format}"
    return Response(
        content=builder(draft, mark_changes=tandai),
        media_type=MEDIA[format],
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
