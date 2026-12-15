from fastapi import APIRouter, HTTPException, status

from backend.app.db.storage import storage_service
from backend.app.models.schemas import CrossClauseAnalysisResponse
from backend.app.services.cross_clause_analyzer import cross_clause_analyzer

router = APIRouter()


@router.post(
    "/documents/{doc_id}/cross-clause-analysis",
    response_model=CrossClauseAnalysisResponse,
)
async def analyze_cross_clause_relationships(doc_id: str):
    """
    Analisis hubungan antarpasal pada dokumen yang sudah dianalisis.
    Setiap temuan harus memiliki kutipan terverifikasi dari minimal dua pasal.
    """
    document = storage_service.get_by_id(doc_id)
    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dokumen dengan ID {doc_id} tidak ditemukan.",
        )

    return await cross_clause_analyzer.analyze_document(document)
