from fastapi import APIRouter
from backend.app.api.endpoints import analyze, chat, cross_clause, documents, export, obligations, revisions, sample, scenarios

api_router = APIRouter()

api_router.include_router(analyze.router, tags=["Analisis Kontrak"])
api_router.include_router(chat.router, tags=["Chatbot RAG"])
api_router.include_router(obligations.router, tags=["Hak dan Kewajiban"])
api_router.include_router(cross_clause.router, tags=["Analisis Antarpasal"])
api_router.include_router(scenarios.router, tags=["Simulasi Skenario Kontrak"])
api_router.include_router(revisions.router, tags=["Revisi Kontrak"])
api_router.include_router(documents.router, tags=["Riwayat Dokumen"])
api_router.include_router(export.router, tags=["Ekspor PDF"])
api_router.include_router(sample.router, tags=["Contoh Kontrak"])
