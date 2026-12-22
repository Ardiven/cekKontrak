from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Literal
from enum import Enum
from datetime import datetime


class RiskLevel(str, Enum):
    MERAH = "merah"
    KUNING = "kuning"
    HIJAU = "hijau"


class ContractType(str, Enum):
    SEWA_KOS = "sewa_kos"
    KERJA_MAGANG = "kerja_magang"
    PINJAMAN = "pinjaman"
    SNK_APLIKASI = "snk_aplikasi"
    LAINNYA = "lainnya"


class Highlight(BaseModel):
    start: int = Field(description="Posisi awal kutipan di teks asli pasal (indeks karakter)")
    end: int = Field(description="Posisi akhir kutipan (eksklusif)")
    kutipan: str = Field(description="Kalimat/frasa asli yang berisiko")
    keterangan: str = Field(default="", description="Penjelasan singkat dalam bahasa Indonesia")


class ClauseAnalysis(BaseModel):
    nomor_pasal: str = Field(description="Nomor pasal, misal '1', '2', 'IV'")
    judul: Optional[str] = Field(default=None, description="Judul pasal bila ada, misal 'UANG JAMINAN'")
    isi: str = Field(description="Teks asli dari pasal")
    level: RiskLevel = Field(description="Tingkat risiko: merah, kuning, atau hijau")
    alasan: str = Field(description="Alasan penilaian risiko secara obyektif")
    penjelasan_awam: str = Field(description="Penjelasan dalam bahasa santai dan mudah dipahami orang awam")
    saran_revisi: Optional[str] = Field(default=None, description="Usulan redaksional alternatif yang lebih adil dan seimbang")
    sorotan: List[Highlight] = Field(default_factory=list, description="Bagian teks asli yang menjadi sumber risiko")
    model_used: Optional[str] = Field(default=None, description="Model yang menganalisis pasal ini, misal 'gemini/gemini-3.8-flash', 'groq/...', atau 'heuristic'")


def get_analysis_mode(clauses: List["ClauseAnalysis"]) -> str:
    """
    'ai'                 : semua pasal dianalisis LLM (Gemini/Groq)
    'heuristik'          : semua pasal hanya dianalisis aturan kata kunci (LLM tidak tersedia)
    'sebagian_heuristik' : campuran, atau ada pasal yang modelnya tidak tercatat (data lama)
    """
    if not clauses:
        return "ai"
    used = [c.model_used for c in clauses]
    if all(m and m != "heuristic" for m in used):
        return "ai"
    if all(m == "heuristic" for m in used):
        return "heuristik"
    return "sebagian_heuristik"


class QuestionItem(BaseModel):
    id: str
    nomor_pasal: Optional[str] = None
    pertanyaan: str
    tujuan: str
    target_pihak: Optional[str] = "Pihak Kedua / Pengelola"


class DocumentMetadata(BaseModel):
    document_id: str
    doc_hash: str
    title: str
    contract_type: str
    overall_score: int
    risk_level: str
    created_at: str
    total_clauses: int


class DocumentAnalysisResponse(BaseModel):
    document_id: str
    doc_hash: str
    title: str
    contract_type: str
    overall_score: int
    risk_level: str
    summary: str
    counts: Dict[str, int]
    clauses: List[ClauseAnalysis]
    questions: List[QuestionItem]
    created_at: str
    from_cache: bool = False
    segmentation_fallback: bool = False
    analysis_mode: str = "ai"
    disclaimer: str = (
        "Analisis ini bersifat edukatif dan BUKAN merupakan nasihat hukum resmi. "
        "Untuk kepastian hukum dalam hal-hal berisiko tinggi, silakan berkonsultasi dengan ahli hukum."
    )


class AnalyzeTextRequest(BaseModel):
    text: str = Field(..., min_length=20, description="Isi teks kontrak yang ingin dianalisis")
    title: Optional[str] = Field(default="Kontrak Tanpa Judul", description="Judul atau label dokumen")
    contract_type: Optional[ContractType] = Field(default=ContractType.LAINNYA)


class ChatMessage(BaseModel):
    role: str
    content: str
    cited_clauses: Optional[List[str]] = []


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=2, description="Pertanyaan seputar kontrak")
    history: Optional[List[ChatMessage]] = Field(default=[], description="Riwayat obrolan sebelumnya")


class ChatResponse(BaseModel):
    reply: str
    cited_clauses: List[str] = []
    is_grounded: bool = True
    model_used: str = "heuristic"  # 'gemini', 'groq', or 'heuristic'
    disclaimer: str = "Jawaban didasarkan pada isi kontrak yang dianalisis dan bukan nasihat hukum."


class ContractObligation(BaseModel):
    """Hak atau kewajiban yang diekstrak dari satu atau lebih klausul kontrak."""
    party: str = Field(description="Pihak yang memiliki hak atau menjalankan kewajiban")
    kind: Literal["hak", "kewajiban"] = Field(description="Jenis butir yang ditemukan")
    description: str = Field(description="Ringkasan tindakan atau hak dalam bahasa Indonesia")
    amount: Optional[str] = Field(default=None, description="Nominal atau nilai yang tertulis dalam kontrak")
    deadline: Optional[str] = Field(default=None, description="Tenggat atau frekuensi waktu yang tertulis")
    condition: Optional[str] = Field(default=None, description="Kondisi berlakunya hak atau kewajiban")
    consequence: Optional[str] = Field(default=None, description="Konsekuensi yang secara eksplisit disebutkan")
    clause_numbers: List[str] = Field(default_factory=list, description="Nomor pasal sumber")
    evidence: str = Field(description="Kutipan persis dari teks asli sebagai bukti ekstraksi")


class ObligationAnalysisResponse(BaseModel):
    document_id: str
    title: str
    items: List[ContractObligation] = Field(default_factory=list)
    summary: str
    analysis_mode: Literal["ai", "sebagian_heuristik", "heuristik"]
    model_used: str
    disclaimer: str = (
        "Ekstraksi ini membantu memahami isi kontrak dan bukan nasihat hukum. "
        "Periksa kembali kutipan sumber sebelum mengambil keputusan."
    )


class CrossClauseEvidence(BaseModel):
    clause_number: str = Field(description="Nomor pasal tempat kutipan ditemukan")
    quote: str = Field(description="Kutipan verbatim dari teks asli pasal")


class CrossClauseFinding(BaseModel):
    id: str
    category: Literal[
        "kontradiksi",
        "ketidakseimbangan",
        "ketergantungan",
        "ketidakjelasan_lintas_pasal",
    ]
    severity: Literal["tinggi", "sedang", "perlu_ditinjau"]
    title: str
    explanation: str
    potential_impact: str
    recommendation: str
    clause_numbers: List[str] = Field(default_factory=list)
    evidence: List[CrossClauseEvidence] = Field(default_factory=list)


class CrossClauseAnalysisResponse(BaseModel):
    document_id: str
    title: str
    clauses_reviewed: int
    obligations_used: int = 0
    finding_count: int
    findings: List[CrossClauseFinding] = Field(default_factory=list)
    summary: str
    analysis_mode: Literal["ai", "heuristik"]
    model_used: str
    notes: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Analisis hubungan antarpasal bersifat edukatif, bukan nasihat hukum. "
        "Periksa kembali seluruh ketentuan dan konsultasikan kepada ahli hukum untuk keputusan penting."
    )


class ScenarioSimulationRequest(BaseModel):
    scenario: str = Field(
        ...,
        min_length=8,
        max_length=1500,
        description="Situasi atau skenario yang ingin disimulasikan berdasarkan kontrak",
    )


class ScenarioEvidence(BaseModel):
    clause_number: str = Field(description="Nomor pasal sumber kutipan")
    quote: str = Field(description="Kutipan persis dari teks pasal asli")


class ScenarioFinding(BaseModel):
    id: str
    party: str = Field(description="Pihak yang paling terdampak, jika dapat diidentifikasi")
    certainty: Literal["ketentuan_tertulis", "kemungkinan_dampak"]
    effect: str = Field(description="Dampak skenario yang didukung ketentuan kontrak")
    reasoning: str = Field(description="Penjelasan hubungan skenario dengan ketentuan yang dikutip")
    clause_numbers: List[str] = Field(default_factory=list)
    evidence: List[ScenarioEvidence] = Field(default_factory=list)


class ScenarioAgentStep(BaseModel):
    step: int = Field(description="Giliran agen ke-berapa")
    tool: str = Field(description="Nama alat yang dipanggil agen")
    input: str = Field(default="", description="Argumen alat (ringkas)")
    output: str = Field(default="", description="Ringkasan hasil alat")


class ScenarioCalculation(BaseModel):
    description: str = Field(description="Apa yang dihitung")
    expression: str = Field(description="Ekspresi aritmetika yang dihitung sistem")
    result: float = Field(description="Hasil perhitungan oleh sistem (bukan oleh LLM)")
    result_text: str = Field(description="Hasil dalam format mudah dibaca")
    clause_numbers: List[str] = Field(default_factory=list)


class ScenarioSimulationResponse(BaseModel):
    document_id: str
    title: str
    scenario: str
    interpretation: str
    findings: List[ScenarioFinding] = Field(default_factory=list)
    questions_to_clarify: List[str] = Field(default_factory=list)
    practical_steps: List[str] = Field(default_factory=list)
    clauses_considered: List[str] = Field(default_factory=list)
    calculations: List[ScenarioCalculation] = Field(default_factory=list)
    agent_steps: List[ScenarioAgentStep] = Field(default_factory=list)
    analysis_mode: Literal["ai", "tidak_tersedia"]
    model_used: str
    notes: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Simulasi ini merupakan ilustrasi edukatif berdasarkan teks kontrak yang tersedia, "
        "bukan prediksi pasti atau nasihat hukum. Hasilnya tidak menggantikan penilaian ahli hukum."
    )


# ---------------------------------------------------------------------------
# Revisi / modifikasi kontrak (draf baru yang bisa diunduh)
# ---------------------------------------------------------------------------
class ClauseReview(BaseModel):
    """Telaah AI untuk pasal baru atau pasal yang sudah diubah di draf."""
    level: RiskLevel
    alasan: str
    penjelasan_awam: str = ""
    saran_revisi: Optional[str] = None
    model_used: str = "heuristic"


class DraftClause(BaseModel):
    id: str = Field(description="ID stabil pasal di dalam draf")
    nomor_pasal: str
    judul: Optional[str] = None
    isi: str
    status: Literal["asli", "diubah", "baru"] = "asli"
    asal_pasal: Optional[str] = Field(default=None, description="Nomor pasal di kontrak asli (None untuk pasal baru)")
    review: Optional[ClauseReview] = Field(default=None, description="Telaah AI untuk teks draf saat ini")
    catatan: Optional[str] = Field(default=None, description="Ringkasan perubahan terakhir")


class DraftChange(BaseModel):
    waktu: str
    aksi: Literal["terapkan_saran", "ubah", "tambah", "hapus", "asisten", "reset", "batal"]
    ringkasan: str
    nomor_pasal: Optional[str] = None
    sumber: Literal["pengguna", "ai"] = "pengguna"


class ContractDraft(BaseModel):
    document_id: str
    title: str
    clauses: List[DraftClause] = Field(default_factory=list)
    changes: List[DraftChange] = Field(default_factory=list)
    applied_suggestions: List[str] = Field(default_factory=list, description="Nomor pasal asli yang sarannya sudah disetujui")
    deleted_original: List[str] = Field(default_factory=list, description="Nomor pasal asli yang dihapus dari draf")
    can_undo: bool = False
    updated_at: str = ""
    notice: Optional[str] = Field(default=None, description="Pesan untuk pengguna terkait aksi terakhir")
    disclaimer: str = (
        "Draf revisi disusun dengan bantuan AI dan bersifat usulan. Rundingkan dengan pihak lain "
        "dan periksa kembali seluruh isi sebelum ditandatangani; bukan nasihat hukum."
    )


class ApplySuggestionRequest(BaseModel):
    clause_id: Optional[str] = Field(default=None, description="ID pasal di draf")
    nomor_pasal: Optional[str] = Field(default=None, description="Atau nomor pasal di kontrak asli (dari halaman Analisis)")


class AddClauseRequest(BaseModel):
    judul: Optional[str] = Field(default=None, max_length=200)
    isi: Optional[str] = Field(default=None, max_length=6000, description="Teks pasal; kosongkan untuk dibuatkan AI dari instruksi")
    instruksi: Optional[str] = Field(default=None, max_length=1500, description="Permintaan dalam bahasa biasa, mis. 'pasal tentang pengembalian deposit 7 hari'")
    setelah_id: Optional[str] = Field(default=None, description="Sisipkan setelah pasal ini; kosong = di akhir")


class EditClauseRequest(BaseModel):
    judul: Optional[str] = Field(default=None, max_length=200)
    isi: str = Field(..., min_length=3, max_length=6000)
    telaah: bool = Field(default=True, description="Minta AI menelaah risiko teks baru")


class DraftOperation(BaseModel):
    """Satu usulan perubahan (dari asisten chat) yang menunggu persetujuan pengguna."""
    aksi: Literal["ubah", "tambah", "hapus"]
    clause_id: Optional[str] = Field(default=None, description="Pasal yang diubah/dihapus, atau acuan sisip untuk 'tambah'")
    nomor_pasal: Optional[str] = None
    judul: Optional[str] = None
    isi: Optional[str] = None
    isi_lama: Optional[str] = None
    alasan: str = ""


class ApplyOperationsRequest(BaseModel):
    operations: List[DraftOperation] = Field(..., min_length=1, max_length=10)


class RevisionChatRequest(BaseModel):
    message: str = Field(..., min_length=2, max_length=1500)
    history: List[ChatMessage] = Field(default_factory=list)


class RevisionChatResponse(BaseModel):
    reply: str
    operations: List[DraftOperation] = Field(default_factory=list)
    model_used: str = "heuristic"
    disclaimer: str = "Usulan perubahan belum diterapkan sampai Anda menekan Setuju."
