"""
Alat (tools) yang dapat dipanggil agen Contract Scenario Simulator.

Agen tidak menjalankan kode bebas: setiap alat adalah fungsi Python biasa dengan
masukan terbatas. Teks kontrak tetap diperlakukan sebagai data.

- cari_pasal(kueri)      : pencarian hibrida (embedding RAG + kecocokan kata)
- baca_pasal(nomor)      : teks lengkap satu pasal
- lihat_kewajiban(pihak) : hasil Contract Obligation Intelligence (terstruktur)
- hitung(ekspresi)       : kalkulator aritmetika aman (tanpa eval)
"""
import ast
import asyncio
import logging
import math
import operator
import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.app.models.schemas import ClauseAnalysis, DocumentAnalysisResponse

logger = logging.getLogger(__name__)

STOP_WORDS = {
    "yang", "dan", "atau", "dari", "dengan", "untuk", "pada", "dalam", "oleh",
    "jika", "kalau", "saat", "ketika", "saya", "aku", "kami", "kita", "anda",
    "dia", "mereka", "pihak", "apa", "bagaimana", "apabila", "akan", "sudah",
    "belum", "tidak", "bukan", "bisa", "dapat", "harus", "wajib", "boleh",
    "menjadi", "sebagai", "setiap", "tersebut", "ini", "itu", "ada", "karena",
    "maka", "sehingga", "terhadap", "antara", "lebih", "kurang", "suatu",
}


# ------------------------------------------------------------------
# Kalkulator aman
# ------------------------------------------------------------------
_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
}
_UNARY_OPS = {ast.USub: operator.neg, ast.UAdd: operator.pos}


class CalculatorError(ValueError):
    pass


def normalize_expression(expression: str) -> str:
    """Ubah gaya penulisan angka Indonesia ('Rp 1.500.000', '2,5%') menjadi ekspresi Python."""
    text = (expression or "").strip()
    if len(text) > 200:
        raise CalculatorError("Ekspresi terlalu panjang.")
    text = re.sub(r"(?i)\brp\.?", "", text)
    text = text.replace("×", "*").replace("x", "*").replace("X", "*").replace("÷", "/")
    # 2,5% -> (2,5/100)
    text = re.sub(r"(\d[\d.,]*)\s*%", r"(\1/100)", text)
    # Pemisah ribuan: 1.500.000 -> 1500000
    text = re.sub(r"\d{1,3}(?:\.\d{3})+(?!\d)", lambda m: m.group(0).replace(".", ""), text)
    # Desimal koma: 2,5 -> 2.5
    text = re.sub(r"(\d),(\d)", r"\1.\2", text)
    text = text.replace(" ", "")
    if not re.fullmatch(r"[0-9+\-*/%().]+", text or "x"):
        raise CalculatorError("Ekspresi hanya boleh berisi angka dan operator + - * / % ( ).")
    return text


def safe_calculate(expression: str) -> float:
    """Hitung ekspresi aritmetika tanpa eval()."""
    normalized = normalize_expression(expression)
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError as exc:
        raise CalculatorError("Ekspresi tidak valid.") from exc

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, (ast.Div, ast.Mod)) and right == 0:
                raise CalculatorError("Pembagian dengan nol.")
            return _BIN_OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](walk(node.operand))
        raise CalculatorError("Bagian ekspresi tidak diizinkan.")

    result = walk(tree)
    if not math.isfinite(result) or abs(result) > 1e15:
        raise CalculatorError("Hasil di luar batas.")
    return result


def format_number(value: float) -> str:
    """Format angka gaya Indonesia: 1500000 -> '1.500.000', 2.5 -> '2,5'."""
    if abs(value - round(value)) < 1e-9:
        return f"{int(round(value)):,}".replace(",", ".")
    text = f"{value:,.2f}".rstrip("0").rstrip(".")
    return text.replace(",", "#").replace(".", ",").replace("#", ".")


# ------------------------------------------------------------------
# Kotak alat untuk satu dokumen
# ------------------------------------------------------------------
class ScenarioToolbox:
    MAX_OUTPUT_CHARS = 6000

    def __init__(self, document: DocumentAnalysisResponse, rag_service, obligation_extractor):
        self.document = document
        self.clauses: List[ClauseAnalysis] = list(document.clauses)
        self.clause_map: Dict[str, ClauseAnalysis] = {c.nomor_pasal: c for c in self.clauses}
        self.rag_service = rag_service
        self.obligation_extractor = obligation_extractor
        self.shown: List[str] = []  # nomor pasal yang teks lengkapnya sudah dilihat agen
        self.obligation_note: Optional[str] = None

    # ---- utilitas ----
    @staticmethod
    def tokens(text: str) -> Set[str]:
        return {
            token for token in re.findall(r"[a-z0-9]+", (text or "").lower())
            if len(token) >= 3 and token not in STOP_WORDS
        }

    def mark_shown(self, numbers: Sequence[str]) -> None:
        for number in numbers:
            if number in self.clause_map and number not in self.shown:
                self.shown.append(number)

    def clause_full_text(self, clause: ClauseAnalysis) -> str:
        return (
            f"### Nomor pasal: {clause.nomor_pasal}\n"
            f"Judul: {clause.judul or '-'}\n"
            f"Status analisis pasal (konteks saja): {clause.level.value}\n"
            f"Teks asli:\n{clause.isi}"
        )

    def catalog(self, max_items: int = 80) -> str:
        lines = []
        for clause in self.clauses[:max_items]:
            preview = " ".join(clause.isi.split())[:90]
            lines.append(f"- {clause.nomor_pasal} | {clause.judul or '-'} | {preview}…")
        if len(self.clauses) > max_items:
            lines.append(f"- … dan {len(self.clauses) - max_items} pasal lain (gunakan cari_pasal)")
        return "\n".join(lines)

    # ---- pencarian hibrida ----
    async def search(self, query: str, top_k: int = 4) -> List[ClauseAnalysis]:
        query = " ".join((query or "").split())[:300]
        if not query or not self.clauses:
            return []

        semantic_rank: Dict[str, int] = {}
        try:
            await asyncio.to_thread(self.rag_service.index_document, self.document.document_id, self.clauses)
            hits = await asyncio.to_thread(
                self.rag_service.retrieve_relevant_clauses,
                self.document.document_id,
                query,
                min(len(self.clauses), max(top_k * 2, 6)),
            )
            semantic_rank = {c.nomor_pasal: i for i, c in enumerate(hits)}
        except Exception as exc:
            logger.warning("Pencarian semantik gagal, memakai kecocokan kata saja: %s", exc)

        query_tokens = self.tokens(query)
        scored: List[Tuple[float, int, ClauseAnalysis]] = []
        for index, clause in enumerate(self.clauses):
            clause_tokens = self.tokens(f"{clause.judul or ''} {clause.isi}")
            lexical = len(query_tokens & clause_tokens) / max(1.0, len(query_tokens) ** 0.5)
            rank = semantic_rank.get(clause.nomor_pasal)
            semantic = (1.0 / (1 + rank)) if rank is not None else 0.0
            score = semantic + 0.5 * lexical
            if score > 0:
                scored.append((score, index, clause))
        scored.sort(key=lambda item: (-item[0], item[1]))
        return [clause for _, _, clause in scored[:top_k]]

    # ---- alat yang dipanggil agen ----
    async def run(self, name: str, args: Dict[str, Any]) -> Tuple[str, str, str]:
        """Jalankan satu alat. Return (input_ringkas, hasil_untuk_model, ringkasan_untuk_UI)."""
        args = args if isinstance(args, dict) else {}
        try:
            if name == "cari_pasal":
                query = str(args.get("kueri") or args.get("query") or "")
                found = await self.search(query, top_k=4)
                if not found:
                    return query, "Tidak ada pasal yang cocok.", "tidak ada pasal cocok"
                self.mark_shown([c.nomor_pasal for c in found])
                body = "\n\n".join(self.clause_full_text(c) for c in found)
                return query, body[: self.MAX_OUTPUT_CHARS], "pasal " + ", ".join(c.nomor_pasal for c in found)

            if name == "baca_pasal":
                number = str(args.get("nomor") or args.get("nomor_pasal") or "").strip()
                clause = self.clause_map.get(number)
                if not clause:
                    available = ", ".join(list(self.clause_map)[:40])
                    return number, f"Pasal '{number}' tidak ada. Nomor yang tersedia: {available}", "nomor tidak ditemukan"
                self.mark_shown([number])
                return number, self.clause_full_text(clause)[: self.MAX_OUTPUT_CHARS], f"pasal {number}"

            if name == "lihat_kewajiban":
                party = str(args.get("pihak") or "").strip()
                result = await self.obligation_extractor.extract_document(self.document)
                if result.analysis_mode != "ai":
                    self.obligation_note = (
                        "Data hak dan kewajiban memakai hasil cadangan; teks pasal asli tetap sumber utama."
                    )
                items = result.items
                if party:
                    items = [i for i in items if party.lower() in i.party.lower()] or result.items
                lines = [
                    f"- [{i.kind}] {i.party}: {i.description} (pasal {', '.join(i.clause_numbers)})"
                    for i in items[:40]
                ]
                body = "\n".join(lines) or "Tidak ada hak/kewajiban yang terekstrak."
                return party or "semua pihak", body[: self.MAX_OUTPUT_CHARS], f"{len(items)} butir hak/kewajiban"

            if name == "hitung":
                expression = str(args.get("ekspresi") or args.get("expression") or "")
                value = safe_calculate(expression)
                return expression, f"{expression} = {format_number(value)}", format_number(value)

            return name, f"Alat '{name}' tidak dikenal. Alat yang tersedia: cari_pasal, baca_pasal, lihat_kewajiban, hitung.", "alat tidak dikenal"
        except CalculatorError as exc:
            return str(args)[:120], f"Gagal menghitung: {exc}", f"gagal: {exc}"
        except Exception as exc:
            logger.warning("Alat %s gagal: %s", name, exc)
            return str(args)[:120], f"Alat gagal dijalankan: {exc}", "gagal"
