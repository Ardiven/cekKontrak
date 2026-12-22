"""
Revisi / modifikasi kontrak.

Pengguna menyusun DRAF BARU di atas kontrak yang sudah dianalisis:
- "Setuju" pada saran revisi  -> AI menulis ulang pasal dengan menerapkan saran tersebut.
- Tambah pasal (teks sendiri atau dibuatkan AI dari instruksi) -> langsung ditelaah risikonya.
- Ubah / hapus pasal, batalkan langkah terakhir, kembalikan ke kontrak asli, rapikan penomoran.
- Asisten chat mengusulkan perubahan (ubah/tambah/hapus) yang baru diterapkan setelah pengguna setuju.

Draf disimpan di SQLite (tabel contract_drafts) beserta riwayat untuk fitur "Batalkan".
Panggilan AI dilakukan DI LUAR kunci, lalu perubahan diterapkan ke draf terbaru di dalam kunci,
sehingga beberapa klik "Setuju" berturut-turut tidak saling menimpa.
"""
import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.app.db.storage import storage_service
from backend.app.models.schemas import (
    ClauseReview,
    ContractDraft,
    DocumentAnalysisResponse,
    DraftChange,
    DraftClause,
    DraftOperation,
    RevisionChatResponse,
    RiskLevel,
)
from backend.app.services.llm_service import llm_service, progress_log

logger = logging.getLogger(__name__)

UNDO_LIMIT = 30
MAX_ASSISTANT_OPERATIONS = 3
ASSISTANT_CONTEXT_CHARS = 30_000

RISK_RULES = """
Penilaian risiko untuk pihak pengguna (penyewa, pekerja/magang, peminjam, atau pengguna aplikasi):
- "merah": denda/penalti tidak wajar, deposit hangus tanpa syarat jelas, klausul sepihak, pelepasan hak total.
- "kuning": ketentuan ambigu, batas waktu/biaya tidak jelas, perpanjangan otomatis, beban biaya tidak dirinci.
- "hijau": wajar dan berimbang bagi kedua pihak.
"""

DRAFTING_RULES = """
ATURAN PENULISAN PASAL (WAJIB):
- Tulis dalam bahasa Indonesia formal yang lazim dipakai di kontrak, kalimat lengkap, tanpa markdown.
- Pertahankan istilah pihak yang dipakai kontrak (mis. "Pihak Pertama", "Pihak Kedua"), nama, objek, tanggal,
  dan angka yang tidak berkaitan dengan perubahan.
- JANGAN mengarang nominal, persentase, atau jangka waktu baru yang tidak disebut pengguna/saran. Jika perlu
  angka yang belum ditentukan, tulis placeholder dalam kurung siku, mis. [jumlah hari] atau [nominal].
- Jangan menulis kata "Pasal", nomor pasal, atau judul pasal di dalam "isi".
- Pecah ayat dengan baris baru dan beri nomor (1), (2), ... bila pasal memuat lebih dari satu ketentuan.
"""

REWRITE_SYSTEM_PROMPT = f"""
Anda adalah perancang kontrak (legal drafter) di aplikasi "CekKontrak".
Tugas: menulis ulang SATU pasal kontrak dengan menerapkan saran perbaikan sehingga lebih adil dan seimbang.
{DRAFTING_RULES}
{RISK_RULES}
Kembalikan JSON murni:
{{
  "judul": "<judul pasal, boleh sama seperti semula>",
  "isi_baru": "<teks lengkap pasal setelah direvisi>",
  "ringkasan_perubahan": "<1 kalimat: apa yang berubah>",
  "telaah": {{"level": "merah" | "kuning" | "hijau", "alasan": "<maks 2 kalimat, jujur menilai isi_baru>",
             "penjelasan_awam": "<maks 2 kalimat bahasa sehari-hari>",
             "saran_revisi": "<saran lanjutan bila masih kuning/merah, atau null>"}}
}}
"""

NEW_CLAUSE_SYSTEM_PROMPT = f"""
Anda adalah perancang kontrak (legal drafter) di aplikasi "CekKontrak".
Tugas: menyusun SATU pasal BARU untuk ditambahkan ke kontrak berdasarkan permintaan pengguna. Sesuaikan istilah
dengan kontrak yang ada (lihat <kontrak>) dan buat ketentuannya adil bagi kedua pihak.
{DRAFTING_RULES}
{RISK_RULES}
Kembalikan JSON murni:
{{
  "judul": "<judul pasal singkat, huruf kapital>",
  "isi_baru": "<teks lengkap pasal baru>",
  "ringkasan_perubahan": "<1 kalimat>",
  "telaah": {{"level": "merah" | "kuning" | "hijau", "alasan": "...", "penjelasan_awam": "...", "saran_revisi": "... atau null"}}
}}
"""

ASSISTANT_SYSTEM_PROMPT = f"""
Anda adalah asisten revisi kontrak di aplikasi "CekKontrak". Pengguna sedang menyusun draf revisi kontrak
(lihat <draf>). Anda dapat:
1. Menjawab pertanyaan tentang draf atau cara merevisinya.
2. MENGUSULKAN perubahan: "ubah" pasal, "tambah" pasal baru, atau "hapus" pasal.
Usulan TIDAK langsung diterapkan; pengguna akan menekan tombol Setuju untuk setiap usulan.

ATURAN:
- Rujuk pasal memakai nomor PERSIS seperti di <draf>. Jangan mengarang isi kontrak yang tidak ada.
- Untuk "ubah": tulis ulang SELURUH isi pasal (bukan hanya potongan) di "isi".
- Untuk "tambah": "pasal" = nomor pasal yang menjadi tempat sisip (pasal baru diletakkan SETELAHNYA),
  atau null untuk menaruh di akhir. Isi "judul" dan "isi" lengkap.
- Untuk "hapus": cukup "pasal" dan "alasan".
- Maksimal {MAX_ASSISTANT_OPERATIONS} usulan. Jika pengguna hanya bertanya, "usulan" = [].
- "balasan" singkat (maks 4 kalimat), ramah, sebut nomor pasal yang dibahas. Ingatkan bahwa ini bukan nasihat
  hukum bila menyangkut sengketa.
{DRAFTING_RULES}
Kembalikan JSON murni:
{{
  "balasan": "...",
  "usulan": [
    {{"aksi": "ubah" | "tambah" | "hapus", "pasal": "<nomor atau null>", "judul": "<judul atau null>",
      "isi": "<teks pasal lengkap atau null untuk hapus>", "alasan": "<1 kalimat>"}}
  ]
}}
"""

ADVISORY_PREFIXES = (
    "sebaiknya", "perlu", "disarankan", "pastikan", "tambahkan", "minta", "usulkan", "negosiasikan",
    "pertimbangkan", "hapus", "ubah", "ganti", "batasi", "berikan", "tegaskan", "cantumkan",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clean_text(value: Any, limit: int = 6000) -> str:
    text = str(value or "").replace("\r\n", "\n").strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text[:limit].strip()


def _norm_number(value: Any) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^(pasal|poin|butir|ayat)\s+", "", text, flags=re.IGNORECASE)
    return text.strip(" .:").upper()


class ContractReviser:
    def __init__(self) -> None:
        self._locks: Dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------------
    # Penyimpanan
    # ------------------------------------------------------------------
    def _lock(self, doc_id: str) -> asyncio.Lock:
        if doc_id not in self._locks:
            self._locks[doc_id] = asyncio.Lock()
        return self._locks[doc_id]

    @staticmethod
    def _fresh_draft(doc: DocumentAnalysisResponse) -> ContractDraft:
        return ContractDraft(
            document_id=doc.document_id,
            title=doc.title,
            clauses=[
                DraftClause(
                    id=f"p{i}",
                    nomor_pasal=c.nomor_pasal,
                    judul=c.judul,
                    isi=c.isi,
                    status="asli",
                    asal_pasal=c.nomor_pasal,
                )
                for i, c in enumerate(doc.clauses)
            ],
            updated_at=_now(),
        )

    def _load(self, doc: DocumentAnalysisResponse) -> Tuple[ContractDraft, List[str]]:
        stored = storage_service.get_draft(doc.document_id)
        if stored:
            try:
                draft = ContractDraft.model_validate_json(stored[0])
                stack = json.loads(stored[1] or "[]")
                return draft, stack if isinstance(stack, list) else []
            except Exception as exc:  # data rusak -> mulai ulang dari kontrak asli
                logger.warning("Draf %s tidak terbaca, dibuat ulang: %s", doc.document_id, exc)
        return self._fresh_draft(doc), []

    def _save(self, draft: ContractDraft, stack: List[str]) -> ContractDraft:
        stack = stack[-UNDO_LIMIT:]
        draft.can_undo = bool(stack)
        draft.updated_at = _now()
        draft.notice = None
        storage_service.save_draft(draft.document_id, draft.model_dump_json(), json.dumps(stack))
        return draft

    def get_draft(self, doc: DocumentAnalysisResponse) -> ContractDraft:
        draft, stack = self._load(doc)
        draft.can_undo = bool(stack)
        return draft

    async def _mutate(
        self,
        doc: DocumentAnalysisResponse,
        change: Callable[[ContractDraft], Optional[DraftChange]],
        notice: Optional[str] = None,
    ) -> ContractDraft:
        """Terapkan perubahan ke draf TERBARU di bawah kunci; simpan snapshot untuk Batalkan."""
        async with self._lock(doc.document_id):
            draft, stack = self._load(doc)
            before = draft.model_dump_json()
            record = change(draft)
            if record is None:  # tidak ada perubahan
                draft.can_undo = bool(stack)
                draft.notice = notice
                return draft
            draft.changes.append(record)
            draft.changes = draft.changes[-100:]
            stack.append(before)
            saved = self._save(draft, stack)
            saved.notice = notice
            return saved

    # ------------------------------------------------------------------
    # Utilitas draf
    # ------------------------------------------------------------------
    @staticmethod
    def _find(draft: ContractDraft, clause_id: Optional[str] = None, nomor: Optional[str] = None) -> Optional[DraftClause]:
        if clause_id:
            for clause in draft.clauses:
                if clause.id == clause_id:
                    return clause
        if nomor:
            key = _norm_number(nomor)
            for clause in draft.clauses:
                if _norm_number(clause.nomor_pasal) == key:
                    return clause
            for clause in draft.clauses:
                if clause.asal_pasal and _norm_number(clause.asal_pasal) == key:
                    return clause
        return None

    @staticmethod
    def _next_number(draft: ContractDraft, after: Optional[DraftClause]) -> str:
        numbers = {_norm_number(c.nomor_pasal) for c in draft.clauses}
        is_last = after is None or (draft.clauses and draft.clauses[-1].id == after.id)
        if is_last:
            ints = [int(n) for n in numbers if n.isdigit()]
            candidate = str(max(ints) + 1) if ints else str(len(draft.clauses) + 1)
            while candidate in numbers:
                candidate = str(int(candidate) + 1)
            return candidate
        base = re.sub(r"[A-Z]+$", "", _norm_number(after.nomor_pasal)) or _norm_number(after.nomor_pasal)
        for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            candidate = f"{base}{letter}"
            if candidate not in numbers:
                return candidate
        return f"{base}-{uuid.uuid4().hex[:3]}"

    @staticmethod
    def _insert(draft: ContractDraft, clause: DraftClause, after: Optional[DraftClause]) -> None:
        if after is None:
            draft.clauses.append(clause)
            return
        for i, existing in enumerate(draft.clauses):
            if existing.id == after.id:
                draft.clauses.insert(i + 1, clause)
                return
        draft.clauses.append(clause)

    @staticmethod
    def _original(doc: DocumentAnalysisResponse, nomor: Optional[str]):
        if not nomor:
            return None
        for clause in doc.clauses:
            if clause.nomor_pasal == nomor:
                return clause
        return None

    def _suggestion_for(self, doc: DocumentAnalysisResponse, clause: DraftClause) -> Optional[str]:
        if clause.review is not None:
            return clause.review.saran_revisi or None
        original = self._original(doc, clause.asal_pasal)
        if original is not None and clause.status == "asli":
            return original.saran_revisi or None
        return None

    # ------------------------------------------------------------------
    # Pemanggilan AI
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_json(raw: str) -> Dict[str, Any]:
        cleaned = (raw or "").strip()
        cleaned = re.sub(r"^```(?:json)?", "", cleaned).strip()
        cleaned = re.sub(r"```$", "", cleaned).strip()
        data = json.loads(cleaned)
        if not isinstance(data, dict):
            raise ValueError("Respons AI harus berupa object JSON.")
        return data

    async def _call_json(self, prompt: str, system_prompt: str, task: str) -> Tuple[Optional[Dict[str, Any]], str]:
        """Coba penyedia AI berurutan (Gemini -> cadangan -> Groq). Return (json, model) atau (None, '')."""
        for provider, model in llm_service._providers():
            try:
                progress_log.info("AI: %s dengan %s/%s ...", task, provider, model)
                if provider == "gemini":
                    raw = await llm_service._call_gemini(prompt, model=model, system_prompt=system_prompt)
                else:
                    raw = await llm_service._call_groq(prompt, system_prompt=system_prompt)
            except Exception as exc:
                logger.warning("Revisi (%s) dengan %s/%s gagal: %s", task, provider, model, str(exc)[:300])
                llm_service.handle_error(model, str(exc))
                continue
            try:
                return self._parse_json(raw), f"{provider}/{model}"
            except Exception as exc:
                logger.warning("Revisi (%s): JSON dari %s/%s tidak valid: %s", task, provider, model, exc)
        return None, ""

    @staticmethod
    def _review_from(data: Any, model: str) -> Optional[ClauseReview]:
        if not isinstance(data, dict):
            return None
        level = str(data.get("level", "")).lower().strip()
        if level not in ("merah", "kuning", "hijau"):
            return None
        saran = data.get("saran_revisi")
        saran = _clean_text(saran, 1500) if saran and str(saran).strip().lower() not in ("null", "none", "-") else None
        return ClauseReview(
            level=RiskLevel(level),
            alasan=_clean_text(data.get("alasan"), 800) or "Pasal sudah ditelaah.",
            penjelasan_awam=_clean_text(data.get("penjelasan_awam"), 800),
            saran_revisi=None if level == "hijau" else saran,
            model_used=model,
        )

    async def _review_texts(self, items: Sequence[Tuple[str, Optional[str], str]]) -> List[ClauseReview]:
        """Telaah risiko beberapa pasal sekaligus memakai analisis batch yang sudah ada."""
        if not items:
            return []
        results = await llm_service.analyze_clauses(list(items))
        reviews: List[ClauseReview] = []
        for res in results:
            level = res.get("level", "kuning")
            reviews.append(ClauseReview(
                level=RiskLevel(level if level in ("merah", "kuning", "hijau") else "kuning"),
                alasan=res.get("alasan") or "Pasal sudah ditelaah.",
                penjelasan_awam=res.get("penjelasan_awam") or "",
                saran_revisi=None if level == "hijau" else res.get("saran_revisi"),
                model_used=res.get("model_used") or "heuristic",
            ))
        return reviews

    @staticmethod
    def _contract_outline(draft: ContractDraft, limit: int = 6000) -> str:
        lines = []
        for clause in draft.clauses:
            lines.append(f"[Pasal {clause.nomor_pasal}] {clause.judul or ''}\n{clause.isi[:400]}")
        return "\n\n".join(lines)[:limit]

    # ------------------------------------------------------------------
    # Aksi pengguna
    # ------------------------------------------------------------------
    async def apply_suggestion(
        self, doc: DocumentAnalysisResponse, clause_id: Optional[str], nomor_pasal: Optional[str]
    ) -> ContractDraft:
        draft = self.get_draft(doc)
        clause = self._find(draft, clause_id=clause_id, nomor=None if clause_id else nomor_pasal)
        if clause is None:
            raise LookupError("Pasal tidak ditemukan di draf (mungkin sudah dihapus).")
        suggestion = self._suggestion_for(doc, clause)
        if not suggestion:
            raise ValueError(f"Pasal {clause.nomor_pasal} tidak memiliki saran perbaikan untuk diterapkan.")

        prompt = (
            f"Judul kontrak: {draft.title}\n"
            f"<pasal nomor=\"{clause.nomor_pasal}\" judul=\"{clause.judul or '-'}\">\n{clause.isi}\n</pasal>\n\n"
            f"<saran_perbaikan>\n{suggestion}\n</saran_perbaikan>\n\n"
            "Tulis ulang pasal di atas dengan menerapkan saran perbaikan."
        )
        data, model = await self._call_json(prompt, REWRITE_SYSTEM_PROMPT, f"menerapkan saran Pasal {clause.nomor_pasal}")
        new_text = _clean_text(data.get("isi_baru")) if data else ""
        notice = None
        if data and new_text and len(new_text) >= 20:
            new_title = _clean_text(data.get("judul"), 200) or clause.judul
            summary = _clean_text(data.get("ringkasan_perubahan"), 400) or "Saran perbaikan diterapkan."
            review = self._review_from(data.get("telaah"), model)
            if review is None:
                review = (await self._review_texts([(clause.nomor_pasal, new_title, new_text)]))[0]
            source = "ai"
        else:
            # AI tidak tersedia: pakai teks saran apa adanya agar pengguna tetap bisa melanjutkan.
            new_text, new_title, source = suggestion, clause.judul, "pengguna"
            summary = "Teks saran dipakai apa adanya (AI tidak tersedia)."
            review = (await self._review_texts([(clause.nomor_pasal, new_title, new_text)]))[0]
            notice = (
                "AI sedang tidak tersedia, jadi teks saran dipakai apa adanya. "
                "Periksa dan sunting pasalnya di halaman Revisi."
            )
            if suggestion.lower().startswith(ADVISORY_PREFIXES):
                notice += " Saran ini berupa anjuran, bukan teks pasal, jadi perlu disunting."

        target_id = clause.id
        original_number = clause.asal_pasal

        def change(d: ContractDraft) -> Optional[DraftChange]:
            target = self._find(d, clause_id=target_id)
            if target is None:
                return None
            target.isi = new_text
            target.judul = new_title
            target.review = review
            target.catatan = summary
            if target.status == "asli":
                target.status = "diubah"
            if original_number and original_number not in d.applied_suggestions and target.asal_pasal:
                d.applied_suggestions.append(original_number)
            return DraftChange(
                waktu=_now(), aksi="terapkan_saran", ringkasan=summary,
                nomor_pasal=target.nomor_pasal, sumber=source,  # type: ignore[arg-type]
            )

        return await self._mutate(doc, change, notice)

    async def add_clause(
        self,
        doc: DocumentAnalysisResponse,
        judul: Optional[str],
        isi: Optional[str],
        instruksi: Optional[str],
        setelah_id: Optional[str],
    ) -> ContractDraft:
        judul = _clean_text(judul, 200) or None
        isi = _clean_text(isi)
        instruksi = _clean_text(instruksi, 1500)
        if not isi and not instruksi:
            raise ValueError("Isi pasal atau instruksi untuk AI wajib diisi.")

        draft = self.get_draft(doc)
        notice = None
        source = "pengguna"
        summary = "Pasal baru ditambahkan."
        review: Optional[ClauseReview] = None

        if not isi:
            prompt = (
                f"Judul kontrak: {draft.title}\n<kontrak>\n{self._contract_outline(draft)}\n</kontrak>\n\n"
                f"<permintaan_pengguna>\n{instruksi}\n</permintaan_pengguna>\n"
                + (f"Judul yang diinginkan: {judul}\n" if judul else "")
                + "Susun satu pasal baru sesuai permintaan."
            )
            data, model = await self._call_json(prompt, NEW_CLAUSE_SYSTEM_PROMPT, "menyusun pasal baru")
            isi = _clean_text(data.get("isi_baru")) if data else ""
            if not isi:
                raise RuntimeError(
                    "AI sedang tidak tersedia untuk menyusun pasal. Tulis isi pasal sendiri, "
                    "lalu sistem tetap akan menelaahnya."
                )
            judul = judul or (_clean_text(data.get("judul"), 200) or None)
            summary = _clean_text(data.get("ringkasan_perubahan"), 400) or "Pasal baru disusun AI."
            review = self._review_from(data.get("telaah"), model)
            source = "ai"

        if review is None:
            review = (await self._review_texts([("baru", judul, isi)]))[0]
            if review.model_used == "heuristic" and (llm_service.gemini_ready or llm_service.groq_ready):
                notice = "AI sedang sibuk; pasal ditelaah dengan kata kunci saja. Coba 'Telaah ulang' nanti."

        new_id = f"n{uuid.uuid4().hex[:8]}"

        def change(d: ContractDraft) -> Optional[DraftChange]:
            after = self._find(d, clause_id=setelah_id) if setelah_id else None
            nomor = self._next_number(d, after)
            self._insert(d, DraftClause(
                id=new_id, nomor_pasal=nomor, judul=judul, isi=isi, status="baru",
                review=review, catatan=summary,
            ), after)
            return DraftChange(
                waktu=_now(), aksi="tambah", ringkasan=f"Pasal {nomor} ditambahkan. {summary}".strip(),
                nomor_pasal=nomor, sumber=source,  # type: ignore[arg-type]
            )

        return await self._mutate(doc, change, notice)

    async def edit_clause(
        self, doc: DocumentAnalysisResponse, clause_id: str, judul: Optional[str], isi: str, telaah: bool = True
    ) -> ContractDraft:
        isi = _clean_text(isi)
        if len(isi) < 3:
            raise ValueError("Isi pasal terlalu pendek.")
        draft = self.get_draft(doc)
        clause = self._find(draft, clause_id=clause_id)
        if clause is None:
            raise LookupError("Pasal tidak ditemukan di draf.")
        new_title = _clean_text(judul, 200) or None if judul is not None else clause.judul
        if isi == clause.isi and new_title == clause.judul:
            return draft
        review = (await self._review_texts([(clause.nomor_pasal, new_title, isi)]))[0] if telaah else None

        def change(d: ContractDraft) -> Optional[DraftChange]:
            target = self._find(d, clause_id=clause_id)
            if target is None:
                return None
            target.isi, target.judul, target.review = isi, new_title, review
            target.catatan = "Disunting manual."
            if target.status == "asli":
                target.status = "diubah"
            return DraftChange(waktu=_now(), aksi="ubah", ringkasan=f"Pasal {target.nomor_pasal} disunting.",
                               nomor_pasal=target.nomor_pasal)

        return await self._mutate(doc, change)

    async def review_clause(self, doc: DocumentAnalysisResponse, clause_id: str) -> ContractDraft:
        draft = self.get_draft(doc)
        clause = self._find(draft, clause_id=clause_id)
        if clause is None:
            raise LookupError("Pasal tidak ditemukan di draf.")
        review = (await self._review_texts([(clause.nomor_pasal, clause.judul, clause.isi)]))[0]
        snapshot = clause.isi

        async with self._lock(doc.document_id):  # telaah tidak mengubah teks -> tidak masuk riwayat Batalkan
            d, stack = self._load(doc)
            target = self._find(d, clause_id=clause_id)
            if target is not None and target.isi == snapshot:
                target.review = review
                return self._save(d, stack)
            d.can_undo = bool(stack)
            return d

    async def delete_clause(self, doc: DocumentAnalysisResponse, clause_id: str) -> ContractDraft:
        def change(d: ContractDraft) -> Optional[DraftChange]:
            target = self._find(d, clause_id=clause_id)
            if target is None:
                return None
            d.clauses = [c for c in d.clauses if c.id != clause_id]
            if target.asal_pasal and target.asal_pasal not in d.deleted_original:
                d.deleted_original.append(target.asal_pasal)
            return DraftChange(waktu=_now(), aksi="hapus", ringkasan=f"Pasal {target.nomor_pasal} dihapus.",
                               nomor_pasal=target.nomor_pasal)

        if self._find(self.get_draft(doc), clause_id=clause_id) is None:
            raise LookupError("Pasal tidak ditemukan di draf.")
        return await self._mutate(doc, change)

    async def renumber(self, doc: DocumentAnalysisResponse) -> ContractDraft:
        """Nomori ulang 1..N dan perbarui rujukan 'Pasal X' di dalam teks."""
        def change(d: ContractDraft) -> Optional[DraftChange]:
            mapping = {}
            for i, clause in enumerate(d.clauses, start=1):
                if clause.nomor_pasal != str(i):
                    mapping[_norm_number(clause.nomor_pasal)] = str(i)
            if not mapping:
                return None
            pattern = re.compile(r"\b(Pasal)\s+([0-9]+[A-Za-z]?|[IVXLCDM]+)\b")

            def swap(match: "re.Match[str]") -> str:
                new = mapping.get(_norm_number(match.group(2)))
                return f"{match.group(1)} {new}" if new else match.group(0)

            for i, clause in enumerate(d.clauses, start=1):
                new_text = pattern.sub(swap, clause.isi)
                if new_text != clause.isi:
                    clause.isi = new_text
                    if clause.status == "asli":
                        clause.status = "diubah"
                        clause.catatan = "Rujukan nomor pasal diperbarui."
                clause.nomor_pasal = str(i)
            return DraftChange(waktu=_now(), aksi="ubah", ringkasan="Penomoran pasal dirapikan menjadi 1 sampai "
                               f"{len(d.clauses)}.")

        return await self._mutate(doc, change)

    async def undo(self, doc: DocumentAnalysisResponse) -> ContractDraft:
        async with self._lock(doc.document_id):
            draft, stack = self._load(doc)
            if not stack:
                draft.can_undo = False
                draft.notice = "Tidak ada perubahan yang bisa dibatalkan."
                return draft
            previous = ContractDraft.model_validate_json(stack.pop())
            previous.changes.append(DraftChange(waktu=_now(), aksi="batal", ringkasan="Perubahan terakhir dibatalkan."))
            return self._save(previous, stack)

    async def reset(self, doc: DocumentAnalysisResponse) -> ContractDraft:
        def change(d: ContractDraft) -> Optional[DraftChange]:
            fresh = self._fresh_draft(doc)
            d.clauses = fresh.clauses
            d.applied_suggestions = []
            d.deleted_original = []
            return DraftChange(waktu=_now(), aksi="reset", ringkasan="Draf dikembalikan ke kontrak asli.")

        return await self._mutate(doc, change)

    # ------------------------------------------------------------------
    # Asisten chat (mengusulkan perubahan)
    # ------------------------------------------------------------------
    def _draft_context(self, draft: ContractDraft) -> str:
        parts = [f"[Pasal {c.nomor_pasal}] {c.judul or ''}\n{c.isi}" for c in draft.clauses]
        text = "\n\n".join(parts)
        if len(text) <= ASSISTANT_CONTEXT_CHARS:
            return text
        per = max(300, ASSISTANT_CONTEXT_CHARS // max(1, len(draft.clauses)) - 40)
        return "\n\n".join(
            f"[Pasal {c.nomor_pasal}] {c.judul or ''}\n{c.isi[:per]}{'…' if len(c.isi) > per else ''}"
            for c in draft.clauses
        )

    def _validate_operations(self, draft: ContractDraft, raw_ops: Any) -> Tuple[List[DraftOperation], int]:
        operations: List[DraftOperation] = []
        dropped = 0
        seen = set()
        for item in raw_ops if isinstance(raw_ops, list) else []:
            if not isinstance(item, dict) or len(operations) >= MAX_ASSISTANT_OPERATIONS:
                dropped += 1
                continue
            aksi = str(item.get("aksi", "")).lower().strip()
            nomor = item.get("pasal")
            nomor = None if nomor in (None, "", "null") else str(nomor)
            target = self._find(draft, nomor=nomor) if nomor else None
            isi = _clean_text(item.get("isi"))
            judul = _clean_text(item.get("judul"), 200) or None
            alasan = _clean_text(item.get("alasan"), 500)
            if aksi in ("ubah", "hapus") and target is None:
                dropped += 1
                continue
            if aksi == "ubah":
                if len(isi) < 10 or isi == target.isi:
                    dropped += 1
                    continue
                op = DraftOperation(aksi="ubah", clause_id=target.id, nomor_pasal=target.nomor_pasal,
                                    judul=judul or target.judul, isi=isi, isi_lama=target.isi, alasan=alasan)
            elif aksi == "hapus":
                op = DraftOperation(aksi="hapus", clause_id=target.id, nomor_pasal=target.nomor_pasal,
                                    judul=target.judul, isi_lama=target.isi, alasan=alasan)
            elif aksi == "tambah":
                if len(isi) < 10:
                    dropped += 1
                    continue
                op = DraftOperation(aksi="tambah", clause_id=target.id if target else None,
                                    nomor_pasal=target.nomor_pasal if target else None,
                                    judul=judul, isi=isi, alasan=alasan)
            else:
                dropped += 1
                continue
            key = (op.aksi, op.clause_id, op.isi)
            if key in seen:
                continue
            seen.add(key)
            operations.append(op)
        return operations, dropped

    def _heuristic_assistant(self, draft: ContractDraft, message: str) -> RevisionChatResponse:
        match = re.search(r"\bhapus(?:kan)?\s+pasal\s+([0-9]+[A-Za-z]?|[IVXLCDM]+)\b", message, re.IGNORECASE)
        if match:
            target = self._find(draft, nomor=match.group(1))
            if target:
                return RevisionChatResponse(
                    reply=f"AI sedang tidak tersedia, tapi permintaan menghapus Pasal {target.nomor_pasal} bisa "
                          "langsung diusulkan. Tekan Setuju bila yakin.",
                    operations=[DraftOperation(aksi="hapus", clause_id=target.id, nomor_pasal=target.nomor_pasal,
                                               judul=target.judul, isi_lama=target.isi,
                                               alasan="Diminta pengguna.")],
                )
        return RevisionChatResponse(
            reply="Maaf, AI sedang tidak tersedia sehingga belum bisa menyusun usulan perubahan. "
                  "Anda tetap bisa mengubah, menambah, atau menghapus pasal secara manual di halaman Revisi.",
        )

    async def assistant(self, doc: DocumentAnalysisResponse, message: str, history: Sequence[Any]) -> RevisionChatResponse:
        draft = self.get_draft(doc)
        convo = []
        for turn in list(history)[-6:]:
            role = getattr(turn, "role", "user")
            content = _clean_text(getattr(turn, "content", ""), 1200)
            if content:
                convo.append(f"{'Pengguna' if role == 'user' else 'Asisten'}: {content}")
        prompt = (
            f"Judul kontrak: {draft.title}\n<draf>\n{self._draft_context(draft)}\n</draf>\n\n"
            + ("<riwayat_obrolan>\n" + "\n".join(convo) + "\n</riwayat_obrolan>\n\n" if convo else "")
            + f"<pesan_pengguna>\n{message}\n</pesan_pengguna>"
        )
        data, model = await self._call_json(prompt, ASSISTANT_SYSTEM_PROMPT, "asisten revisi")
        if not data:
            return self._heuristic_assistant(draft, message)
        operations, dropped = self._validate_operations(draft, data.get("usulan"))
        reply = _clean_text(data.get("balasan"), 2000) or (
            "Berikut usulan perubahan untuk draf Anda." if operations else "Tidak ada perubahan yang diusulkan."
        )
        if dropped:
            reply += f"\n\n_{dropped} usulan diabaikan karena merujuk pasal yang tidak ada atau isinya tidak lengkap._"
        return RevisionChatResponse(reply=reply, operations=operations, model_used=model)

    async def apply_operations(self, doc: DocumentAnalysisResponse, operations: Sequence[DraftOperation]) -> ContractDraft:
        draft = self.get_draft(doc)
        # Telaah dulu (di luar kunci) semua teks baru dalam satu request batch.
        to_review: List[Tuple[str, Optional[str], str]] = []
        for op in operations:
            if op.aksi in ("ubah", "tambah"):
                if not op.isi or len(op.isi.strip()) < 3:
                    raise ValueError("Usulan perubahan tidak memiliki isi pasal.")
                if op.aksi == "ubah" and self._find(draft, clause_id=op.clause_id) is None:
                    raise LookupError(f"Pasal {op.nomor_pasal or ''} sudah tidak ada di draf.")
                to_review.append((op.nomor_pasal or "baru", op.judul, _clean_text(op.isi)))
        reviews = iter(await self._review_texts(to_review))
        prepared = [(op, next(reviews) if op.aksi in ("ubah", "tambah") else None) for op in operations]

        def change(d: ContractDraft) -> Optional[DraftChange]:
            done = []
            for op, review in prepared:
                if op.aksi == "hapus":
                    target = self._find(d, clause_id=op.clause_id)
                    if target is None:
                        continue
                    d.clauses = [c for c in d.clauses if c.id != target.id]
                    if target.asal_pasal and target.asal_pasal not in d.deleted_original:
                        d.deleted_original.append(target.asal_pasal)
                    done.append(f"hapus Pasal {target.nomor_pasal}")
                elif op.aksi == "ubah":
                    target = self._find(d, clause_id=op.clause_id)
                    if target is None:
                        continue
                    target.isi = _clean_text(op.isi)
                    target.judul = op.judul or target.judul
                    target.review = review
                    target.catatan = op.alasan or "Diubah lewat asisten AI."
                    if target.status == "asli":
                        target.status = "diubah"
                    done.append(f"ubah Pasal {target.nomor_pasal}")
                else:
                    after = self._find(d, clause_id=op.clause_id) if op.clause_id else None
                    nomor = self._next_number(d, after)
                    self._insert(d, DraftClause(
                        id=f"n{uuid.uuid4().hex[:8]}", nomor_pasal=nomor, judul=op.judul,
                        isi=_clean_text(op.isi), status="baru", review=review,
                        catatan=op.alasan or "Ditambahkan lewat asisten AI.",
                    ), after)
                    done.append(f"tambah Pasal {nomor}")
            if not done:
                return None
            return DraftChange(waktu=_now(), aksi="asisten", sumber="ai",
                               ringkasan="Usulan asisten disetujui: " + ", ".join(done) + ".")

        return await self._mutate(doc, change)


contract_reviser = ContractReviser()
