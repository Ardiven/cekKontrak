import asyncio
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.app.core.config import settings
from backend.app.models.schemas import (
    ClauseAnalysis,
    ContractObligation,
    DocumentAnalysisResponse,
    ObligationAnalysisResponse,
)
from backend.app.services.llm_service import llm_service
from backend.app.services.feature_cache import FeatureCache

logger = logging.getLogger(__name__)

SYSTEM_OBLIGATION_PROMPT = """
Anda adalah modul ekstraksi hak dan kewajiban untuk CekKontrak.
Ekstrak hanya hal yang secara eksplisit tertulis di teks kontrak. Tujuannya membantu pembaca
mengetahui SIAPA melakukan apa, SIAPA memiliki hak apa, nominal, tenggat waktu, kondisi,
dan konsekuensinya.

ATURAN WAJIB:
1. Jangan membuat hak/kewajiban yang tidak tertulis atau hanya lazim menurut hukum.
2. Jenis hanya "hak" atau "kewajiban". Kewajiban mencakup tindakan wajib, larangan, dan
   tanggung jawab yang secara eksplisit dibebankan kepada pihak tertentu.
3. Sebut pihak sebagaimana dikenali dalam kontrak. Jangan mengasumsikan siapa yang dimaksud
   dengan "Anda".
4. "evidence" wajib berupa kutipan verbatim dari salah satu klausul sumber, bukan parafrasa.
5. "clause_numbers" wajib memakai nomor yang diberikan pada masukan. Jangan membuat nomor.
6. "amount" dan "deadline" hanya diisi jika tertulis. Pertahankan nominal, angka, satuan,
   tanggal, batas waktu, pengecualian, dan kata pembatas sesuai teks.
7. "condition" dan "consequence" hanya diisi jika disebut eksplisit. Selain itu gunakan null.
8. Satu klausul dapat menghasilkan beberapa butir. Hindari duplikasi.
9. Jika tidak ada butir yang dapat dibuktikan, kembalikan items sebagai [].
10. Jangan menilai sah/tidak sah dan jangan memberi nasihat hukum.

Kembalikan JSON murni:
{
  "items": [
    {
      "party": "Pihak yang terkait",
      "kind": "hak atau kewajiban",
      "description": "Ringkasan tindakan/hak yang mudah dipahami",
      "amount": "nominal persis atau null",
      "deadline": "tenggat/frekuensi persis atau null",
      "condition": "kondisi eksplisit atau null",
      "consequence": "konsekuensi eksplisit atau null",
      "clause_numbers": ["1"],
      "evidence": "kutipan persis dari teks sumber"
    }
  ]
}
"""

PARTY_PATTERN = (
    r"Pihak\s+(?:Pertama|Kedua|Ketiga|Kesatu)|"
    r"Penyewa|Pemilik|Pengelola|Pemberi\s+Pinjaman|Peminjam|"
    r"Pemberi\s+Kerja|Perusahaan|Karyawan|Pekerja|Freelancer|"
    r"Pengguna|Penyedia|Konsumen|Penjual|Pembeli"
)
ACTION_PATTERN = r"berkewajiban|bertanggung\s+jawab|wajib|harus|berhak|dilarang|dapat"
PARTY_ACTION_RE = re.compile(
    rf"(?P<party>{PARTY_PATTERN})\s+(?P<verb>{ACTION_PATTERN})\b",
    re.IGNORECASE,
)
AMOUNT_RE = re.compile(
    r"(?:Rp\.?\s*[0-9][0-9.,]*(?:\s*(?:ribu|juta|miliar))?|"
    r"(?:USD|US\$|\$)\s*[0-9][0-9.,]*|[0-9]+\s*persen)",
    re.IGNORECASE,
)
DEADLINE_RE = re.compile(
    r"(?:dalam\s+\d+\s+(?:hari|minggu|bulan|tahun)(?:\s+kerja)?|"
    r"(?:paling lambat|selambat-lambatnya|maksimal)\s+[^,.;]+|"
    r"setiap\s+(?:tanggal\s+)?\d{1,2}(?:\s+[^,.;]+)?)",
    re.IGNORECASE,
)


class ObligationExtractor:
    """Ekstraksi hak/kewajiban berbasis LLM dengan validasi bukti dan fallback lokal."""

    def __init__(self):
        self._cache = FeatureCache("obligations", ObligationAnalysisResponse)

    async def extract_document(
        self, document: DocumentAnalysisResponse
    ) -> ObligationAnalysisResponse:
        signature = self._signature(document.clauses)
        cache_key = (document.document_id, signature)
        cached = self._cache.get(*cache_key)
        if cached:
            return cached

        if not document.clauses:
            return self._response(document, [], "heuristik", "heuristic")

        batch_size = max(1, settings.LLM_BATCH_SIZE)
        batches = [
            document.clauses[index : index + batch_size]
            for index in range(0, len(document.clauses), batch_size)
        ]
        semaphore = asyncio.Semaphore(max(1, settings.LLM_PARALLEL_BATCHES))

        async def run_batch(batch: Sequence[ClauseAnalysis]):
            async with semaphore:
                return await self._extract_batch(batch)

        results = await asyncio.gather(*(run_batch(batch) for batch in batches))
        items: List[ContractObligation] = []
        modes: List[str] = []
        models: List[str] = []
        for batch_items, mode, model in results:
            items.extend(batch_items)
            modes.append(mode)
            if model not in models:
                models.append(model)

        items = self._deduplicate(items)
        mode = "ai" if all(x == "ai" for x in modes) else (
            "heuristik" if all(x == "heuristik" for x in modes) else "sebagian_heuristik"
        )
        model_used = models[0] if len(models) == 1 else "campuran: " + ", ".join(models)
        response = self._response(document, items, mode, model_used)
        self._remember(cache_key, response)
        return response

    async def _extract_batch(
        self, clauses: Sequence[ClauseAnalysis]
    ) -> Tuple[List[ContractObligation], str, str]:
        prompt = self._build_prompt(clauses)
        for provider, model in llm_service._providers():
            try:
                if provider == "gemini":
                    raw = await llm_service._call_gemini(
                        prompt, model=model, system_prompt=SYSTEM_OBLIGATION_PROMPT
                    )
                else:
                    raw = await llm_service._call_groq(
                        prompt, system_prompt=SYSTEM_OBLIGATION_PROMPT
                    )
                data = self._parse_json(raw)
                raw_items = data.get("items", [])
                if not isinstance(raw_items, list):
                    raise ValueError("Properti 'items' harus berupa daftar.")
                return self._validate_items(raw_items, clauses), "ai", f"{provider}/{model}"
            except Exception as exc:
                logger.warning(
                    "Ekstraksi kewajiban dengan %s/%s gagal: %s",
                    provider, model, str(exc)[:300]
                )
                llm_service.handle_error(model, str(exc))

        return self._heuristic_extract(clauses), "heuristik", "heuristic"

    @staticmethod
    def _build_prompt(clauses: Sequence[ClauseAnalysis]) -> str:
        parts = []
        for clause in clauses:
            parts.append(
                f"### Nomor pasal: {clause.nomor_pasal}\n"
                f"Judul: {clause.judul or '-'}\nTeks asli:\n{clause.isi}"
            )
        return (
            "Ekstrak hak dan kewajiban dari klausul berikut. Gunakan nomor pasal secara persis.\n\n"
            + "\n\n".join(parts)
        )

    @staticmethod
    def _parse_json(raw: str) -> Dict[str, Any]:
        cleaned = (raw or "").strip()
        fence = chr(96) * 3
        if cleaned.startswith(fence):
            cleaned = cleaned.split("\n", 1)[-1]
        if cleaned.endswith(fence):
            cleaned = cleaned[:-len(fence)]
        data = json.loads(cleaned.strip())
        if not isinstance(data, dict):
            raise ValueError("Respons AI harus berupa object JSON.")
        return data

    def _validate_items(
        self, raw_items: Sequence[Dict[str, Any]], clauses: Sequence[ClauseAnalysis]
    ) -> List[ContractObligation]:
        clause_map = {clause.nomor_pasal: clause for clause in clauses}
        validated: List[ContractObligation] = []
        for raw in raw_items:
            if not isinstance(raw, dict):
                continue
            party = str(raw.get("party") or "").strip()
            description = str(raw.get("description") or "").strip()
            evidence = str(raw.get("evidence") or "").strip()
            kind = str(raw.get("kind") or "").strip().lower()
            if kind in {"right", "rights"}:
                kind = "hak"
            elif kind in {"obligation", "duty", "duties"}:
                kind = "kewajiban"
            if not party or not description or not evidence or kind not in {"hak", "kewajiban"}:
                continue

            normalized_evidence = self._normalize_quote(evidence)
            if len(normalized_evidence) < 12:
                continue

            supplied_refs = raw.get("clause_numbers") or []
            if isinstance(supplied_refs, str):
                supplied_refs = [supplied_refs]
            matching_refs: List[str] = []
            for ref in supplied_refs if isinstance(supplied_refs, list) else []:
                ref_text = str(ref).strip()
                for number, clause in clause_map.items():
                    allowed_refs = {number.lower(), f"pasal {number}".lower(), f"poin {number}".lower()}
                    if ref_text.lower() in allowed_refs and normalized_evidence in self._normalize_quote(clause.isi):
                        matching_refs.append(number)

            # Pulihkan nomor rujukan dari teks bukti jika model mengembalikan nomor yang keliru.
            if not matching_refs:
                matching_refs = [
                    number for number, clause in clause_map.items()
                    if normalized_evidence in self._normalize_quote(clause.isi)
                ]
            matching_refs = list(dict.fromkeys(matching_refs))
            if not matching_refs:
                continue

            source_text = " ".join(clause_map[number].isi for number in matching_refs)
            # Pastikan label pihak, kondisi, dan konsekuensi juga punya dukungan teks.
            verified_party = self._verified_detail(party, source_text)
            if not verified_party:
                continue
            try:
                validated.append(ContractObligation(
                    party=verified_party,
                    kind=kind,
                    description=description,
                    amount=self._verified_detail(raw.get("amount"), source_text),
                    deadline=self._verified_detail(raw.get("deadline"), source_text),
                    condition=self._verified_detail(raw.get("condition"), source_text),
                    consequence=self._verified_detail(raw.get("consequence"), source_text),
                    clause_numbers=matching_refs,
                    evidence=evidence,
                ))
            except Exception:
                continue
        return self._deduplicate(validated)

    @staticmethod
    def _optional_text(value: Any) -> Optional[str]:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @classmethod
    def _verified_detail(cls, value: Any, source: str) -> Optional[str]:
        text = cls._optional_text(value)
        if not text:
            return None
        value_key = cls._normalize_compact(text)
        source_key = cls._normalize_compact(source)
        return text if value_key and value_key in source_key else None

    @staticmethod
    def _normalize_quote(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip().casefold()

    @staticmethod
    def _normalize_compact(value: str) -> str:
        return re.sub(r"[^\w]", "", value.casefold(), flags=re.UNICODE)

    @staticmethod
    def _signature(clauses: Sequence[ClauseAnalysis]) -> str:
        content = "\n".join(f"{clause.nomor_pasal}:{clause.isi}" for clause in clauses)
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    def _heuristic_extract(
        self, clauses: Sequence[ClauseAnalysis]
    ) -> List[ContractObligation]:
        """Fallback konservatif yang hanya menangkap pola eksplisit yang dikenali."""
        items: List[ContractObligation] = []
        for clause in clauses:
            sentences = re.split(
                r"(?<=[!?;])\s+|(?<=\.)\s+(?=[A-ZP])|\n+",
                clause.isi,
            )
            for sentence in sentences:
                candidate = sentence.strip().strip('"“”')
                if len(candidate) < 15:
                    continue
                match = PARTY_ACTION_RE.search(candidate)
                if not match:
                    continue

                party = re.sub(r"\s+", " ", match.group("party")).strip()
                verb = re.sub(r"\s+", " ", match.group("verb")).lower()
                kind = "hak" if verb in {"berhak", "dapat"} else "kewajiban"
                amount = AMOUNT_RE.search(candidate)
                deadline = DEADLINE_RE.search(candidate)
                condition = re.search(
                    r"\b(?:apabila|jika|ketika|dalam hal)\b[^,.;]*",
                    candidate, re.IGNORECASE
                )
                consequence = re.search(
                    r"[^,.;]*(?:denda|penalti|hangus|ganti rugi|diputus|pemutusan)[^,.;]*",
                    candidate, re.IGNORECASE
                )
                try:
                    items.append(ContractObligation(
                        party=party,
                        kind=kind,
                        description=candidate,
                        amount=amount.group(0) if amount else None,
                        deadline=deadline.group(0) if deadline else None,
                        condition=condition.group(0) if condition else None,
                        consequence=consequence.group(0).strip() if consequence else None,
                        clause_numbers=[clause.nomor_pasal],
                        evidence=candidate,
                    ))
                except Exception:
                    continue
        return self._deduplicate(items)

    @staticmethod
    def _deduplicate(items: Sequence[ContractObligation]) -> List[ContractObligation]:
        seen = set()
        unique: List[ContractObligation] = []
        for item in items:
            key = (
                item.party.casefold(), item.kind, item.description.casefold(),
                tuple(item.clause_numbers)
            )
            if key not in seen:
                seen.add(key)
                unique.append(item)
        return unique[:200]

    @staticmethod
    def _response(
        document: DocumentAnalysisResponse,
        items: List[ContractObligation],
        mode: str,
        model_used: str,
    ) -> ObligationAnalysisResponse:
        obligations = sum(1 for item in items if item.kind == "kewajiban")
        rights = sum(1 for item in items if item.kind == "hak")
        source_count = len({number for item in items for number in item.clause_numbers})
        if items:
            summary = (
                f"Teridentifikasi {obligations} kewajiban dan {rights} hak "
                f"dari {source_count} pasal sumber. Setiap butir dilengkapi kutipan "
                "untuk membantu pemeriksaan ulang."
            )
        else:
            summary = (
                "Belum ditemukan hak atau kewajiban yang dapat diekstrak secara meyakinkan. "
                "Ini tidak berarti kontrak tidak memiliki hak atau kewajiban; periksa kembali teks asli."
            )
        return ObligationAnalysisResponse(
            document_id=document.document_id,
            title=document.title,
            items=items,
            summary=summary,
            analysis_mode=mode,
            model_used=model_used,
        )

    def _remember(
        self, key: Tuple[str, str], response: ObligationAnalysisResponse
    ) -> None:
        # Hasil AI disimpan permanen (memori + SQLite). Hasil cadangan tidak di-cache
        # agar permintaan berikutnya dapat mencoba AI lagi.
        if response.analysis_mode == "ai":
            self._cache.put(*key, response, persist=True)


obligation_extractor = ObligationExtractor()
