"""
Cache dua lapis untuk fitur lanjutan (kewajiban, antarpasal, simulasi skenario).

Lapis 1: memori proses (cepat). Lapis 2: tabel SQLite `feature_cache`, sehingga hasil
AI tetap tersedia setelah server restart (misalnya di gpu3) dan kuota gratis LLM tidak
terbuang untuk menganalisis ulang dokumen yang sama.

Hanya hasil yang benar-benar berasal dari AI yang disimpan permanen; hasil cadangan
(heuristik / layanan tidak tersedia) tidak disimpan agar permintaan berikutnya bisa
mencoba AI lagi.
"""
import logging
from collections import OrderedDict
from typing import Generic, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel

from backend.app.db.storage import storage_service

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class FeatureCache(Generic[T]):
    def __init__(self, feature: str, model_cls: Type[T], version: int = 1, max_memory: int = 100):
        self.feature = f"{feature}:v{version}"
        self.model_cls = model_cls
        self.max_memory = max_memory
        self._memory: "OrderedDict[Tuple[str, str], T]" = OrderedDict()

    def get(self, doc_id: str, key: str) -> Optional[T]:
        mem_key = (doc_id, key)
        if mem_key in self._memory:
            self._memory.move_to_end(mem_key)
            return self._memory[mem_key].model_copy(deep=True)
        try:
            payload = storage_service.get_feature_cache(doc_id, self.feature, key)
        except Exception as exc:  # database tidak boleh mematikan fitur
            logger.warning("Gagal membaca cache %s: %s", self.feature, exc)
            payload = None
        if not payload:
            return None
        try:
            value = self.model_cls.model_validate_json(payload)
        except Exception as exc:
            logger.warning("Cache %s tidak valid, diabaikan: %s", self.feature, exc)
            return None
        self._remember_memory(mem_key, value)
        return value.model_copy(deep=True)

    def put(self, doc_id: str, key: str, value: T, persist: bool = True) -> None:
        self._remember_memory((doc_id, key), value.model_copy(deep=True))
        if not persist:
            return
        try:
            storage_service.save_feature_cache(doc_id, self.feature, key, value.model_dump_json())
        except Exception as exc:
            logger.warning("Gagal menyimpan cache %s: %s", self.feature, exc)

    def clear_memory(self) -> None:
        self._memory.clear()

    def _remember_memory(self, key: Tuple[str, str], value: T) -> None:
        self._memory[key] = value
        self._memory.move_to_end(key)
        while len(self._memory) > self.max_memory:
            self._memory.popitem(last=False)
