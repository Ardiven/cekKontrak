import asyncio
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.app.models.schemas import (
    ClauseAnalysis,
    CrossClauseAnalysisResponse,
    CrossClauseEvidence,
    CrossClauseFinding,
    DocumentAnalysisResponse,
)
from backend.app.services.llm_service import llm_service
from backend.app.services.feature_cache import FeatureCache
from backend.app.services.obligation_extractor import obligation_extractor

logger = logging.getLogger(__name__)

SYSTEM_CROSS_CLAUSE_PROMPT = """
Anda adalah analis hubungan antarpasal untuk aplikasi CekKontrak.
Tugas Anda bukan menilai satu pasal secara terpisah, tetapi membandingkan beberapa pasal
untuk menemukan hubungan yang relevan: ketentuan saling bertentangan, pembagian hak dan
kewajiban yang berpotensi tidak seimbang, satu ketentuan yang bergantung pada/ mengubah
ketentuan lain, atau rujukan lintas pasal yang tidak jelas.

PRINSIP ANALISIS:
1. Laporkan temuan hanya jika hubungan tersebut dapat dibuktikan oleh kutipan dari MINIMAL
   dua pasal yang berbeda. Jangan menyimpulkan konflik hanya karena dua pasal membahas topik sama.
2. Jangan mengarang isi, hak, kewajiban, nominal, batas waktu, atau akibat hukum.
3. Perhatikan pihak yang mendapat hak dan pihak yang menanggung kewajiban. Jelaskan alasan
   ketidakseimbangan secara netral dan tunjukkan ketentuan yang mungkin menjadi pengimbang.
4. Bedakan kontradiksi langsung dari ketentuan yang sebenarnya saling melengkapi.
5. Jangan menyebut suatu klausul ilegal, batal, atau tidak sah. Analisis ini bukan opini hukum.
6. Pilih kategori tepat satu:
   - "kontradiksi": dua ketentuan tidak dapat berjalan bersama atau memberi aturan yang berlawanan.
   - "ketidakseimbangan": hak, kewenangan, tanggung jawab, atau konsekuensi tampak tidak sebanding.
   - "ketergantungan": makna/konsekuensi satu pasal bergantung pada ketentuan pasal lain.
   - "ketidakjelasan_lintas_pasal": rujukan atau batas antar ketentuan tidak jelas ketika dibaca bersama.
7. Tingkat "tinggi" hanya untuk konflik/ketidakseimbangan yang jelas dan berdampak besar.
   "sedang" untuk potensi masalah yang didukung bukti, dan "perlu_ditinjau" untuk hubungan yang
   belum cukup jelas tetapi layak dikonfirmasi.
8. "potential_impact" harus menjelaskan dampak praktis yang mungkin terjadi, bukan kepastian.
9. "recommendation" berisi hal spesifik yang perlu diklarifikasi atau diseimbangkan kedua pihak.
10. "evidence" wajib berupa array kutipan VERBATIM. Setiap kutipan harus berasal dari pasal yang
    disebut, minimal dua nomor pasal berbeda. Jangan gunakan elipsis atau parafrasa.
11. "clause_numbers" hanya berisi nomor pasal sumber kutipan. Tulis sesuai nomor masukan.
12. Jangan membuat temuan umum seperti "kontrak perlu diperjelas" tanpa hubungan lintas pasal.
13. Jika tidak ada temuan yang dapat dibuktikan, kembalikan "findings": [].

Kembalikan JSON murni:
{
  "findings": [
    {
      "category": "kontradiksi",
      "severity": "tinggi",
      "title": "Judul singkat hubungan antarpasal",
      "explanation": "Penjelasan hubungan dua atau lebih ketentuan dan mengapa perlu diperhatikan.",
      "potential_impact": "Dampak praktis yang mungkin terjadi.",
      "recommendation": "Hal spesifik yang perlu diklarifikasi atau dinegosiasikan.",
      "clause_numbers": ["3", "7"],
      "evidence": [
        {"clause_number": "3", "quote": "Kutipan asli dari Pasal 3."},
        {"clause_number": "7", "quote": "Kutipan asli dari Pasal 7."}
      ]
    }
  ]
}
"""


class CrossClauseAnalyzer:
    """Menganalisis relasi antarpasal dan hanya menerima temuan dengan bukti kutipan lintas pasal."""

    def __init__(self):
        self._cache = FeatureCache("cross_clause", CrossClauseAnalysisResponse)

    async def analyze_document(
        self, document: DocumentAnalysisResponse
    ) -> CrossClauseAnalysisResponse:
        signature = self._signature(document.clauses)
        cache_key = (document.document_id, signature)
        cached = self._cache.get(*cache_key)
        if cached:
            return cached

        if len(document.clauses) < 2:
            response = self._build_response(
                document=document,
                findings=[],
                obligations_used=0,
                mode="heuristik",
                model_used="heuristic",
                notes=["Analisis hubungan antarpasal memerlukan sedikitnya dua pasal."],
            )
            self._remember(cache_key, response)
            return response

        notes: List[str] = []
        try:
            obligation_result = await obligation_extractor.extract_document(document)
            obligations = obligation_result.items
        except Exception as exc:
            logger.warning("Tidak dapat mengambil hasil ekstraksi kewajiban: %s", exc)
            obligations = []
            notes.append(
                "Ekstraksi hak dan kewajiban tidak tersedia; analisis hanya memakai teks pasal."
            )

        prompt = self._build_prompt(document.clauses, obligations)
        for provider, model in llm_service._providers():
            try:
                if provider == "gemini":
                    raw = await llm_service._call_gemini(
                        prompt,
                        model=model,
                        system_prompt=SYSTEM_CROSS_CLAUSE_PROMPT,
                    )
                else:
                    raw = await llm_service._call_groq(
                        prompt,
                        system_prompt=SYSTEM_CROSS_CLAUSE_PROMPT,
                    )

                data = self._parse_json(raw)
                raw_findings = data.get("findings", [])
                if not isinstance(raw_findings, list):
                    raise ValueError("Properti 'findings' harus berupa daftar.")

                findings, discarded = self._validate_findings(
                    raw_findings, document.clauses
                )
                if discarded:
                    notes.append(
                        f"{discarded} temuan AI tidak ditampilkan karena kutipan atau rujukan "
                        "tidak dapat diverifikasi pada teks asli."
                    )
                response = self._build_response(
                    document=document,
                    findings=findings,
                    obligations_used=len(obligations),
                    mode="ai",
                    model_used=f"{provider}/{model}",
                    notes=notes,
                )
                self._remember(cache_key, response)
                return response
            except Exception as exc:
                logger.warning(
                    "Analisis antarpasal dengan %s/%s gagal: %s",
                    provider,
                    model,
                    str(exc)[:300],
                )
                llm_service.handle_error(model, str(exc))

        notes.append(
            "Layanan AI tidak tersedia. Sistem tidak menyimpulkan bahwa kontrak bebas dari "
            "konflik atau ketidakseimbangan; periksa pasal-pasal terkait secara manual."
        )
        response = self._build_response(
            document=document,
            findings=[],
            obligations_used=len(obligations),
            mode="heuristik",
            model_used="heuristic",
            notes=notes,
        )
        self._remember(cache_key, response)
        return response

    @staticmethod
    def _build_prompt(clauses: Sequence[ClauseAnalysis], obligations) -> str:
        clause_parts = []
        for clause in clauses:
            clause_parts.append(
                f"### Nomor pasal: {clause.nomor_pasal}\n"
                f"Judul: {clause.judul or '-'}\n"
                f"Level analisis per pasal (konteks saja): {clause.level.value}\n"
                f"Teks asli:\n{clause.isi}"
            )

        obligation_parts = []
        for item in obligations[:100]:
            obligation_parts.append(
                f"- Pihak: {item.party}; jenis: {item.kind}; "
                f"uraian: {item.description}; "
                f"pasal sumber: {', '.join(item.clause_numbers)}; "
                f"bukti: {item.evidence}"
            )

        obligation_context = (
            "\n".join(obligation_parts)
            if obligation_parts
            else "Belum ada butir hak/kewajiban terstruktur yang tersedia."
        )
        return (
            "Bandingkan seluruh pasal berikut. Jangan menilai setiap pasal secara terisolasi. "
            "Gunakan ekstraksi hak/kewajiban hanya sebagai petunjuk; teks pasal asli adalah sumber utama.\n\n"
            "## PASAL KONTRAK\n"
            + "\n\n".join(clause_parts)
            + "\n\n## PETUNJUK HAK DAN KEWAJIBAN\n"
            + obligation_context
            + "\n\nKembalikan hanya temuan lintas pasal yang didukung kutipan asli dari minimal "
            "dua pasal berbeda."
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

    def _validate_findings(
        self,
        raw_findings: Sequence[Dict[str, Any]],
        clauses: Sequence[ClauseAnalysis],
    ) -> Tuple[List[CrossClauseFinding], int]:
        clause_map = {clause.nomor_pasal: clause for clause in clauses}
        findings: List[CrossClauseFinding] = []
        discarded = 0

        category_aliases = {
            "contradiction": "kontradiksi",
            "imbalance": "ketidakseimbangan",
            "dependency": "ketergantungan",
            "cross_clause_ambiguity": "ketidakjelasan_lintas_pasal",
        }
        severity_aliases = {
            "high": "tinggi",
            "medium": "sedang",
            "low": "perlu_ditinjau",
            "review": "perlu_ditinjau",
        }

        for raw in raw_findings:
            if not isinstance(raw, dict):
                discarded += 1
                continue

            category = str(raw.get("category") or "").strip().lower()
            category = category_aliases.get(category, category)
            severity = str(raw.get("severity") or "").strip().lower()
            severity = severity_aliases.get(severity, severity)

            evidence_input = raw.get("evidence")
            if not isinstance(evidence_input, list):
                discarded += 1
                continue

            valid_evidence: List[CrossClauseEvidence] = []
            invalid_evidence = False
            for evidence in evidence_input:
                if not isinstance(evidence, dict):
                    invalid_evidence = True
                    break
                number = str(evidence.get("clause_number") or "").strip()
                quote = str(evidence.get("quote") or "").strip()
                clause = clause_map.get(number)
                if not clause or len(self._normalize_quote(quote)) < 12:
                    invalid_evidence = True
                    break
                if self._normalize_quote(quote) not in self._normalize_quote(clause.isi):
                    invalid_evidence = True
                    break
                valid_evidence.append(
                    CrossClauseEvidence(clause_number=number, quote=quote)
                )

            evidence_numbers = list(
                dict.fromkeys(item.clause_number for item in valid_evidence)
            )
            if (
                invalid_evidence
                or category not in {
                    "kontradiksi",
                    "ketidakseimbangan",
                    "ketergantungan",
                    "ketidakjelasan_lintas_pasal",
                }
                or severity not in {"tinggi", "sedang", "perlu_ditinjau"}
                or len(evidence_numbers) < 2
            ):
                discarded += 1
                continue

            title = str(raw.get("title") or "").strip()
            explanation = str(raw.get("explanation") or "").strip()
            impact = str(raw.get("potential_impact") or "").strip()
            recommendation = str(raw.get("recommendation") or "").strip()
            if not all([title, explanation, impact, recommendation]):
                discarded += 1
                continue

            try:
                findings.append(
                    CrossClauseFinding(
                        id=f"cross_{len(findings) + 1}",
                        category=category,
                        severity=severity,
                        title=title,
                        explanation=explanation,
                        potential_impact=impact,
                        recommendation=recommendation,
                        clause_numbers=evidence_numbers,
                        evidence=valid_evidence,
                    )
                )
            except Exception:
                discarded += 1

        return self._deduplicate(findings), discarded

    @staticmethod
    def _normalize_quote(value: str) -> str:
        return re.sub(r"\s+", " ", value).strip().casefold()

    @staticmethod
    def _signature(clauses: Sequence[ClauseAnalysis]) -> str:
        text = "\n".join(
            f"{clause.nomor_pasal}:{clause.judul or ''}:{clause.isi}"
            for clause in clauses
        )
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @staticmethod
    def _deduplicate(
        findings: Sequence[CrossClauseFinding],
    ) -> List[CrossClauseFinding]:
        seen = set()
        unique: List[CrossClauseFinding] = []
        for finding in findings:
            key = (
                finding.category,
                tuple(sorted(finding.clause_numbers)),
                finding.title.casefold(),
            )
            if key not in seen:
                seen.add(key)
                unique.append(finding)
        return unique[:30]

    @staticmethod
    def _build_response(
        document: DocumentAnalysisResponse,
        findings: List[CrossClauseFinding],
        obligations_used: int,
        mode: str,
        model_used: str,
        notes: Optional[List[str]] = None,
    ) -> CrossClauseAnalysisResponse:
        if findings:
            summary = (
                f"Ditemukan {len(findings)} hubungan antarpasal yang perlu diperhatikan. "
                "Setiap temuan dilengkapi kutipan dari minimal dua pasal agar dapat diperiksa kembali."
            )
        elif mode == "ai":
            summary = (
                "Tidak ditemukan hubungan antarpasal yang memenuhi kriteria bukti dalam analisis ini. "
                "Hasil tersebut tidak menjamin kontrak bebas dari konflik atau ketidakseimbangan."
            )
        else:
            summary = (
                "Analisis otomatis antarpasal belum dapat dilakukan secara memadai. "
                "Tidak adanya temuan bukan berarti kontrak bebas konflik."
            )

        return CrossClauseAnalysisResponse(
            document_id=document.document_id,
            title=document.title,
            clauses_reviewed=len(document.clauses),
            obligations_used=obligations_used,
            finding_count=len(findings),
            findings=findings,
            summary=summary,
            analysis_mode=mode,
            model_used=model_used,
            notes=notes or [],
        )

    def _remember(
        self,
        key: Tuple[str, str],
        response: CrossClauseAnalysisResponse,
    ) -> None:
        # Jangan simpan fallback tanpa AI secara permanen; permintaan berikutnya
        # harus dapat mencoba lagi ketika provider AI sudah pulih.
        if response.analysis_mode != "ai":
            return
        self._cache.put(*key, response, persist=True)


cross_clause_analyzer = CrossClauseAnalyzer()
