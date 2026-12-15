from fastapi import APIRouter, HTTPException, status

from backend.app.db.storage import storage_service
from backend.app.models.schemas import (
    ScenarioSimulationRequest,
    ScenarioSimulationResponse,
)
from backend.app.services.scenario_simulator import scenario_simulator

router = APIRouter()


@router.post(
    "/documents/{doc_id}/simulate",
    response_model=ScenarioSimulationResponse,
)
async def simulate_contract_scenario(
    doc_id: str,
    payload: ScenarioSimulationRequest,
):
    """
    Simulasikan kemungkinan dampak sebuah situasi berdasarkan klausul kontrak.
    Setiap dampak yang ditampilkan wajib disertai kutipan sumber terverifikasi.
    """
    document = storage_service.get_by_id(doc_id)
    if not document:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dokumen dengan ID {doc_id} tidak ditemukan.",
        )

    try:
        return await scenario_simulator.simulate(document, payload.scenario)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
