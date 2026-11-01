"""Mã hoá âm tiết thành 7 ID cho model: 5 thành phần + boundary + punctuation.

Xem `docs/MODEL_FLOW.md` §2 để hiểu ý nghĩa từng vị trí và vocab size.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from _vifasttts.types import ParsedSyllable

#: Phiên bản vocab (con người đọc). Đổi token/thứ tự phải tăng version.
VOCAB_VERSION = "vi-q25-v1"


def _map(values: list[str]) -> dict[str, int]:
    """Tạo ánh xạ {giá trị: id} theo đúng thứ tự danh sách."""
    return {value: i for i, value in enumerate(values)}


@dataclass(frozen=True)
class ComponentVocabs:
    """Bộ 7 vocab thành phần; `encode` biến `ParsedSyllable` thành list 7 ID."""

    onset: dict[str, int]
    medial: dict[str, int]
    nucleus: dict[str, int]
    coda: dict[str, int]
    tone: dict[str, int]
    boundary: dict[str, int]
    punctuation: dict[str, int]

    @classmethod
    def default(cls) -> ComponentVocabs:
        """Bộ vocab chuẩn của tiếng Việt: 25/2/15/11/6 + 4 boundary + 6 punctuation.

        Q đứng cuối để ID cũ 0–23 không đổi; Q là onset của chữ ``qu`` (chuẩn bị
        cho đa phương ngữ). Danh sách này là nguồn canonical cho ``vocab_hash``.
        """
        return cls(
            onset=_map(["NONE", "B", "M", "PH", "V", "T", "TH", "Đ", "N", "D", "GI", "R", "X", "S", "CH", "TR", "NH", "L", "K", "KH", "NG", "G", "H", "P", "Q"]),
            medial=_map(["NONE", "W"]),
            nucleus=_map(["A", "Ă", "Â", "E", "Ê", "I", "O", "Ô", "Ơ", "U", "Ư", "IÊ", "UÔ", "ƯƠ", "OO"]),
            coda=_map(["NONE", "M", "N", "NG", "NH", "P", "T", "C", "CH", "J", "W"]),
            tone=_map(["NGANG", "HUYEN", "SAC", "HOI", "NGA", "NANG"]),
            boundary=_map(["NONE", "WORD", "PHRASE", "SENTENCE"]),
            punctuation=_map(["NONE", "COMMA", "PERIOD", "QUESTION", "EXCLAMATION", "OTHER"]),
        )

    def encode(self, item: ParsedSyllable) -> list[int]:
        """ParsedSyllable → [onset, medial, nucleus, coda, tone, boundary, punctuation]."""
        boundary = "SENTENCE" if item.boundaries.sentence_end else "PHRASE" if item.boundaries.phrase_end else "WORD"
        p = item.punctuation or ""
        punct = "QUESTION" if "?" in p else "EXCLAMATION" if "!" in p else "COMMA" if "," in p else "PERIOD" if "." in p else "OTHER" if p else "NONE"
        a = item.abstract
        return [
            self.onset[a.onset], self.medial[a.medial], self.nucleus[a.nucleus],
            self.coda[a.coda], self.tone[a.tone.value], self.boundary[boundary],
            self.punctuation[punct],
        ]


def vocab_payload() -> dict[str, list[str]]:
    """Trả 7 danh sách token theo đúng thứ tự ID (nguồn canonical cho hash)."""
    vocabs = ComponentVocabs.default()
    return {
        "onset": list(vocabs.onset),
        "medial": list(vocabs.medial),
        "nucleus": list(vocabs.nucleus),
        "coda": list(vocabs.coda),
        "tone": list(vocabs.tone),
        "boundary": list(vocabs.boundary),
        "punctuation": list(vocabs.punctuation),
    }


def vocab_hash() -> str:
    """SHA256 của vocab canonical; đổi token hoặc thứ tự là đổi hash."""
    canonical = json.dumps(vocab_payload(), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


#: Hash của vocab hiện hành; ghi vào checkpoint/ONNX và kiểm tra khi nạp.
VOCAB_HASH = vocab_hash()


def verify_vocab_hash(state: dict, source: str) -> None:
    """Kiểm tra ``vocab_hash`` nếu artifact có.

    Artifact cũ thiếu hash được bỏ qua trong giai đoạn chuyển tiếp; artifact mới luôn ghi
    hash và runtime Rust sẽ kiểm tra package.
    """
    value = state.get("vocab_hash") if isinstance(state, dict) else None
    if value is None:
        return
    if str(value) != VOCAB_HASH:
        raise ValueError(
            f"{source}: vocab_hash không khớp (artifact {value!s} vs frontend {VOCAB_HASH}). "
            f"vocab_version hiện tại: {VOCAB_VERSION}."
        )
