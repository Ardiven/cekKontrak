from fastapi import APIRouter, HTTPException, status

from backend.app.models.schemas import ObligationAnalysisResponse
from backend.app.services.obligation_extractor import obligation_extractor
from backend.app.db.storage import storage_service

router = APIRouter()


@router.post(
    "/documents/{doc_id}/obligations",
    response_model=ObligationAnalysisResponse,
)
async def extract_document_obligations(doc_id: str):
    """
    Ekstrak hak dan kewajiban dari klausul-klausul dokumen yang sudah dianalisis.
    Analisis dilakukan saat diminta; hasil AI disimpan di cache (memori + SQLite).
    """
    document = storage_service.get_by_id(doc_id)
    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dokumen dengan ID {doc_id} tidak ditemukan.",
        )

    return await obligation_extractor.extract_document(document)
