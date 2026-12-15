"""Regression checks against the four built-in CekKontrak sample contracts.

These tests verify segmentation and deterministic evidence guards. They deliberately do
not claim to measure LLM recall/precision; those require a live-provider evaluation.
"""
import pytest

from backend.app.models.schemas import ClauseAnalysis, RiskLevel
from backend.app.services.clause_segmenter import ClauseSegmenter
from backend.app.services.cross_clause_analyzer import CrossClauseAnalyzer
from backend.app.services.obligation_extractor import ObligationExtractor
from backend.app.services.sample_contracts import SAMPLE_CONTRACTS
from backend.app.services.scenario_simulator import ScenarioSimulator


def _sample_clauses(sample_key):
    sample = SAMPLE_CONTRACTS[sample_key]
    raw_clauses, used_fallback = ClauseSegmenter.segment(sample["text"])
    clauses = {
        item.number: ClauseAnalysis(
            nomor_pasal=item.number,
            judul=item.title,
            isi=item.content,
            level=RiskLevel.KUNING,
            alasan="Klausul untuk regresi pengujian.",
            penjelasan_awam="Konten contoh untuk pengujian.",
            model_used="heuristic",
        )
        for item in raw_clauses
    }
    return clauses, used_fallback


@pytest.mark.parametrize("sample_key", list(SAMPLE_CONTRACTS))
def test_each_builtin_sample_contract_is_segmented_into_unique_clauses(sample_key):
    clauses, _ = _sample_clauses(sample_key)

    assert len(clauses) >= 4
    assert len(clauses) == len(set(clauses))
    assert all(clause.isi.strip() for clause in clauses.values())


@pytest.mark.parametrize(
    (
        "sample_key",
        "clause_number",
        "party",
        "kind",
        "description",
        "amount",
        "deadline",
        "condition",
        "evidence",
    ),
    [
        (
            "sewa_kos",
            "3",
            "Pihak Kedua",
            "kewajiban",
            "Menyerahkan uang deposit",
            "Rp 1.500.000,-",
            "pada saat penandatanganan perjanjian",
            None,
            "Pihak Kedua wajib menyerahkan uang deposit sebesar Rp 1.500.000,- pada saat penandatanganan perjanjian.",
        ),
        (
            "kerja_magang",
            "3",
            "Pihak Kedua",
            "kewajiban",
            "Tidak menerima pekerjaan lain di bidang teknologi informasi",
            None,
            "hingga 2 (dua) tahun setelah kontrak ini berakhir",
            "Selama masa magang",
            "Selama masa magang dan hingga 2 (dua) tahun setelah kontrak ini berakhir, Pihak Kedua dilarang keras menerima pekerjaan magang, freelance, proyek sampingan, atau bekerja di perusahaan mana pun dalam bidang teknologi informasi.",
        ),
        (
            "pinjaman",
            "5",
            "Pemberi Pinjaman",
            "hak",
            "Menyita dan menjual barang berharga milik Penerima Pinjaman",
            None,
            None,
            "apabila terjadi gagal bayar",
            "Pemberi Pinjaman berhak menyita dan menjual barang berharga milik Penerima Pinjaman secara sepihak tanpa melalui putusan pengadilan apabila terjadi gagal bayar.",
        ),
        (
            "snk_aplikasi",
            "3",
            "Pengelola",
            "hak",
            "Mengubah, menambah, atau mengurangi ketentuan",
            None,
            "setiap saat",
            "tanpa pemberitahuan terlebih dahulu kepada Pengguna",
            "Pengelola berhak setiap saat mengubah, menambah, atau mengurangi ketentuan ini secara sepihak tanpa pemberitahuan terlebih dahulu kepada Pengguna.",
        ),
    ],
)
def test_mvp1_accepts_sample_obligation_only_with_source_evidence(
    sample_key,
    clause_number,
    party,
    kind,
    description,
    amount,
    deadline,
    condition,
    evidence,
):
    clauses, _ = _sample_clauses(sample_key)
    source_clause = clauses[clause_number]
    extractor = ObligationExtractor()

    items = extractor._validate_items(
        [
            {
                "party": party,
                "kind": kind,
                "description": description,
                "amount": amount,
                "deadline": deadline,
                "condition": condition,
                "consequence": None,
                "clause_numbers": [clause_number],
                "evidence": evidence,
            }
        ],
        [source_clause],
    )

    assert len(items) == 1
    item = items[0]
    assert item.party == party
    assert item.clause_numbers == [clause_number]
    assert item.evidence == evidence
    assert item.amount == amount
    assert item.deadline == deadline
    assert item.condition == condition


def test_mvp1_drops_unverified_amount_and_deadline_from_sample_obligation():
    clauses, _ = _sample_clauses("sewa_kos")
    source_clause = clauses["2"]
    extractor = ObligationExtractor()
    evidence = (
        "Biaya sewa ditetapkan sebesar Rp 1.500.000,- (Satu Juta Lima Ratus "
        "Ribu Rupiah) per bulan, wajib dibayarkan selambat-lambatnya tanggal 5 setiap bulannya."
    )

    items = extractor._validate_items(
        [
            {
                "party": "Pihak Kedua",
                "kind": "kewajiban",
                "description": "Membayar biaya sewa bulanan.",
                "amount": "Rp 500.000",
                "deadline": "tanggal 20 setiap bulan",
                "condition": None,
                "consequence": None,
                "clause_numbers": ["2"],
                "evidence": evidence,
            }
        ],
        [source_clause],
    )

    assert len(items) == 1
    assert items[0].amount is None
    assert items[0].deadline is None


@pytest.mark.parametrize(
    ("sample_key", "left_number", "right_number", "category"),
    [
        ("sewa_kos", "3", "5", "ketergantungan"),
        ("kerja_magang", "3", "5", "ketidakseimbangan"),
        ("pinjaman", "2", "3", "ketergantungan"),
        ("snk_aplikasi", "3", "5", "ketidakseimbangan"),
    ],
)
def test_mvp2_accepts_sample_cross_clause_finding_with_two_exact_sources(
    sample_key, left_number, right_number, category
):
    clauses, _ = _sample_clauses(sample_key)
    left = clauses[left_number]
    right = clauses[right_number]
    analyzer = CrossClauseAnalyzer()

    findings, discarded = analyzer._validate_findings(
        [
            {
                "category": category,
                "severity": "sedang",
                "title": "Hubungan antarpasal yang perlu ditinjau",
                "explanation": "Kedua ketentuan perlu dibaca bersama karena mengatur keadaan yang saling berkaitan.",
                "potential_impact": "Penerapan kedua ketentuan secara bersamaan dapat menambah beban atau membatasi pilihan salah satu pihak.",
                "recommendation": "Konfirmasikan bagaimana kedua ketentuan diterapkan pada keadaan yang sama.",
                "clause_numbers": [left_number, right_number],
                "evidence": [
                    {"clause_number": left_number, "quote": left.isi},
                    {"clause_number": right_number, "quote": right.isi},
                ],
            }
        ],
        list(clauses.values()),
    )

    assert discarded == 0
    assert len(findings) == 1
    assert findings[0].clause_numbers == [left_number, right_number]
    assert {item.clause_number for item in findings[0].evidence} == {
        left_number,
        right_number,
    }


def test_mvp2_detects_evidence_for_an_intentionally_contradictory_test_contract():
    clauses = [
        ClauseAnalysis(
            nomor_pasal="5",
            judul="Pengakhiran oleh Pihak Pertama",
            isi="Pihak Pertama dapat mengakhiri perjanjian sebelum masa berakhir dengan pemberitahuan tertulis 30 hari sebelumnya.",
            level=RiskLevel.KUNING,
            alasan="Uji kontradiksi.",
            penjelasan_awam="Uji kontradiksi.",
            model_used="heuristic",
        ),
        ClauseAnalysis(
            nomor_pasal="9",
            judul="Larangan Pengakhiran",
            isi="Pihak Pertama tidak dapat mengakhiri perjanjian sebelum seluruh masa perjanjian berakhir.",
            level=RiskLevel.KUNING,
            alasan="Uji kontradiksi.",
            penjelasan_awam="Uji kontradiksi.",
            model_used="heuristic",
        ),
    ]
    analyzer = CrossClauseAnalyzer()

    findings, discarded = analyzer._validate_findings(
        [
            {
                "category": "kontradiksi",
                "severity": "tinggi",
                "title": "Dua aturan pengakhiran saling bertentangan",
                "explanation": "Pasal 5 memperbolehkan pengakhiran lebih awal, sedangkan Pasal 9 melarangnya.",
                "potential_impact": "Para pihak dapat berbeda pendapat mengenai apakah pengakhiran lebih awal diperbolehkan.",
                "recommendation": "Tentukan satu aturan yang berlaku dan jelaskan pengecualian secara eksplisit.",
                "clause_numbers": ["5", "9"],
                "evidence": [
                    {"clause_number": "5", "quote": clauses[0].isi},
                    {"clause_number": "9", "quote": clauses[1].isi},
                ],
            }
        ],
        clauses,
    )

    assert discarded == 0
    assert len(findings) == 1
    assert findings[0].category == "kontradiksi"
    assert len(findings[0].evidence) == 2


@pytest.mark.parametrize(
    ("sample_key", "scenario", "clause_number"),
    [
        ("sewa_kos", "Bagaimana jika saya mengakhiri sewa sebelum waktunya?", "5"),
        ("kerja_magang", "Bagaimana jika saya menerima proyek freelance selama magang?", "3"),
        ("pinjaman", "Apa dampaknya jika saya terlambat membayar angsuran?", "3"),
        ("snk_aplikasi", "Apa yang terjadi jika data pribadi pengguna dibagikan?", "2"),
    ],
)
def test_mvp3_sample_scenario_can_only_show_a_finding_with_exact_clause_quote(
    sample_key, scenario, clause_number
):
    clauses, _ = _sample_clauses(sample_key)
    simulator = ScenarioSimulator()
    selected = simulator._select_relevant_clauses(list(clauses.values()), scenario)
    target = clauses[clause_number]

    findings, discarded = simulator._validate_findings(
        [
            {
                "party": "Pihak terkait",
                "certainty": "ketentuan_tertulis",
                "effect": "Ketentuan dalam pasal ini relevan terhadap skenario yang ditanyakan.",
                "reasoning": "Skenario dicocokkan dengan ketentuan yang dikutip.",
                "clause_numbers": [clause_number],
                "evidence": [
                    {"clause_number": clause_number, "quote": target.isi}
                ],
            }
        ],
        selected,
    )

    assert discarded == 0
    assert len(findings) == 1
    assert clause_number in [item.clause_number for item in findings[0].evidence]


def test_mvp3_rejects_a_hallucinated_consequence_quote_on_sample_contract():
    clauses, _ = _sample_clauses("sewa_kos")
    simulator = ScenarioSimulator()

    findings, discarded = simulator._validate_findings(
        [
            {
                "party": "Pihak Kedua",
                "certainty": "ketentuan_tertulis",
                "effect": "Deposit pasti dikembalikan penuh.",
                "reasoning": "Klaim yang tidak tertulis di dalam sumber.",
                "evidence": [
                    {
                        "clause_number": "3",
                        "quote": "Pihak Pertama wajib mengembalikan seluruh deposit kepada Pihak Kedua.",
                    }
                ],
            }
        ],
        list(clauses.values()),
    )

    assert findings == []
    assert discarded == 1
