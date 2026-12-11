"""商品名の整形、JANコードの検査、表示用の書式。"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

# 括弧の中にこれらが含まれていたら販促文句とみなして括弧ごと消す
_PROMO_HINTS = (
    "送料", "ポイント", "倍", "クーポン", "セール", "sale", "在庫", "即納", "即日", "当日", "翌日",
    "あす楽", "発送", "出荷", "正規", "代理店", "国内", "保証", "新品", "未開封", "限定", "特価",
    "最安", "激安", "値下", "off", "オフ", "メール便", "ネコポス", "宅配", "代引", "離島", "沖縄",
    "レビュー", "特典", "おまけ", "返品", "エントリー", "マラソン", "ランキング", "1位", "受賞",
    "お取り寄せ", "取寄", "予約", "納期", "数量", "おひとり", "お一人", "期間", "p+", "lyp",
)

_BRACKETS = [("[", "]"), ("(", ")"), ("〔", "〕"), ("<", ">"), ("{", "}")]

_PROMO_PATTERNS = [
    r"送料無料",
    r"送料込み?",
    r"ポイント\s*\d+\s*倍",
    r"\bP\s*\d+\s*倍",
    r"\d+\s*%\s*OFF",
    r"国内正規(代理店)?品",
    r"正規(代理店)?品",
    r"あす楽(対応)?",
    r"即納",
    r"即日(発送|出荷)",
    r"在庫あり",
    r"新品(未開封)?",
    r"メール便",
    r"ネコポス",
    r"宅配便",
    r"代引(き)?不可",
]
_PROMO_RE = re.compile("|".join(_PROMO_PATTERNS), re.IGNORECASE)
_DECOR_RE = re.compile(r"[★☆◆◇■□●○▲△▼▽♪♡♥※!！]+")
_SPACE_RE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """全角英数を半角にそろえ、空白を1つにまとめる。"""
    text = unicodedata.normalize("NFKC", text or "")
    return _SPACE_RE.sub(" ", text).strip()


def _strip_bracket_groups(text: str) -> str:
    # 【】《》≪≫ は中身を問わず販促用なので消す
    text = re.sub(r"【[^】]*】", " ", text)
    text = re.sub(r"《[^》]*》", " ", text)
    text = re.sub(r"≪[^≫]*≫", " ", text)
    for left, right in _BRACKETS:
        pattern = re.compile(re.escape(left) + r"([^" + re.escape(left + right) + r"]*)" + re.escape(right))

        def repl(m: re.Match) -> str:
            inner = m.group(1).lower()
            return " " if any(h in inner for h in _PROMO_HINTS) else m.group(0)

        text = pattern.sub(repl, text)
    return text


def clean_name(raw: str, max_len: int = 80) -> str:
    """ショップごとに飾り付けされた商品名から販促文句を取り除く。"""
    text = normalize(raw)
    text = _strip_bracket_groups(text)
    text = _PROMO_RE.sub(" ", text)
    text = _DECOR_RE.sub(" ", text)
    text = _SPACE_RE.sub(" ", text)
    text = re.sub(r"^[\s/|・:\-,、]+|[\s/|・:\-,、]+$", "", text)
    if len(text) > max_len:
        cut = text[:max_len]
        space = cut.rfind(" ")
        text = (cut[:space] if space > max_len * 0.6 else cut).rstrip(" /|・-")
    return text


def pick_name(names: list[str]) -> str:
    """同じ商品の複数の出品名から、いちばんすっきりした名前を選ぶ。"""
    cleaned = [c for c in (clean_name(n) for n in names) if c]
    if not cleaned:
        return ""
    good = [c for c in cleaned if len(c) >= 15]
    if good:
        return min(good, key=lambda c: (len(c), c))
    return max(cleaned, key=len)


def contains_any(text: str, words) -> bool:
    if not words:
        return False
    t = normalize(text).lower()
    return any(normalize(w).lower() in t for w in words if w)


def _ean_ok(code: str) -> bool:
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = sum(d * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def valid_jan(code: str | None, *, allow_instore: bool = False) -> bool:
    """JAN/EANコードとして正しいか。店内用コード(20-29始まり)は既定で除外。"""
    if not code or not code.isdigit() or len(code) not in (8, 13):
        return False
    if set(code) == {"0"}:
        return False
    if len(code) == 13 and code[:2] in {str(n) for n in range(20, 30)} and not allow_instore:
        return False
    return _ean_ok(code)


_MODEL_RE = re.compile(r"\b(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9][A-Z0-9-]{5,}\b")
_NOT_MODEL = [
    re.compile(p)
    for p in (
        r"\d+(GB|TB|MB|W|MHZ|GHZ|MM|CM)",
        r"\d+(GB|TB)X\d+",
        r"(DDR|LPDDR|PCIE|GEN|USB|SATA|NVME|M2|PC)\d[0-9.-]*",
        r"[\d-]+",
    )
]


def model_number(name: str) -> str | None:
    """商品名から型番らしき文字列（英大文字と数字の混在、6文字以上）を拾う。"""
    for m in _MODEL_RE.finditer(normalize(name).upper()):
        token = m.group(0).strip("-")
        if len(token) < 6 or any(p.fullmatch(token) for p in _NOT_MODEL):
            continue
        return token
    return None


def search_keyword(name: str, brand: str = "") -> str:
    """他のショップで探すためのキーワード（メーカー名＋型番、なければ商品名の先頭）。"""
    model = model_number(name)
    if model:
        return f"{brand} {model}".strip() if brand and brand.lower() not in model.lower() else model
    words = clean_name(name).split(" ")
    out = ""
    for w in words:
        if len(out) + len(w) + 1 > 40:
            break
        out = f"{out} {w}".strip()
    return out or clean_name(name)[:40]


def yen(value: int | float | None) -> str:
    if value is None:
        return "—"
    return f"{round(value):,}円"


def yen_signed(value: int | float) -> str:
    v = round(value)
    if v > 0:
        return f"+{v:,}円"
    if v < 0:
        return f"−{abs(v):,}円"
    return "±0円"


def pct_signed(value: float) -> str:
    if value > 0:
        return f"+{value:.1f}%"
    if value < 0:
        return f"−{abs(value):.1f}%"
    return "±0.0%"


_WEEKDAYS = "月火水木金土日"


def jp_date(d: date, *, weekday: bool = False, year: bool = True) -> str:
    s = f"{d.year}年{d.month}月{d.day}日" if year else f"{d.month}月{d.day}日"
    if weekday:
        s += f"（{_WEEKDAYS[d.weekday()]}）"
    return s
