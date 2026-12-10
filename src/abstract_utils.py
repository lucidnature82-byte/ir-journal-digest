"""PubMed 초록을 섹션(BACKGROUND, METHODS, RESULTS ...)별로 나누는 공용 함수."""
import re

# 문장 끝(". ") 뒤에 오는 대문자 섹션 라벨 (예: "PURPOSE:", "MATERIALS AND METHODS:")
_SECTION_RE = re.compile(r"(?:^|(?<=[.!?)\]] ))([A-Z][A-Z0-9 &/,\-]{1,}[A-Z]):\s")


def split_abstract(text: str) -> list[dict]:
    """'LABEL: text LABEL2: text' 형태의 초록을 [{'label', 'text'}, ...] 로 나눈다.

    섹션 라벨이 없으면 전체를 label='' 하나로 돌려준다.
    """
    text = (text or "").strip()
    if not text:
        return []

    matches = list(_SECTION_RE.finditer(text))
    if not matches:
        return [{"label": "", "text": text}]

    sections: list[dict] = []
    head = text[: matches[0].start()].strip()
    if head:
        sections.append({"label": "", "text": head})

    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections.append({"label": m.group(1).strip(), "text": text[m.end():end].strip()})
    return sections
