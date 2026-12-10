import logging
import re
from typing import Optional

from pydantic import BaseModel, ValidationError

from .abstract_utils import split_abstract

logger = logging.getLogger(__name__)

# ── Pydantic schemas ──────────────────────────────────────────────────────────

class Section(BaseModel):
    label: str = ""
    text: str


class TranslationResult(BaseModel):
    """초록 번역 결과 (현재 사용하는 형식)."""
    title_ko: str
    sections: list[Section]


# 예전 요약 형식: 기존 데이터와의 호환을 위해 남겨 둠 (새로 생성하지는 않음)
class BasicSummary(BaseModel):
    title_ko: str
    one_line: str
    design: str
    subjects: str
    intervention: str
    results: str
    implication: str


class DetailedSummary(BasicSummary):
    detailed_results: str
    critique: str
    clinical_application: str


# ── Prompts ───────────────────────────────────────────────────────────────────

_SCHEMA = """{
  "title_ko": "논문 제목의 한국어 번역",
  "sections": [
    {"label": "섹션 이름의 한국어 번역", "text": "해당 섹션의 한국어 번역"}
  ]
}"""

# 용어집: (영어, 한국어). 긴 표현이 우선 적용됩니다. 여기에 줄을 추가하거나 고치면
# 다음 번역부터 바로 반영됩니다.
_GLOSSARY = [
    # ── 혈관 해부·병변 ──
    ("true lumen collapse", "진강 허탈"),
    ("true lumen", "진강"),
    ("false lumen", "가강"),
    ("aortic lumen", "대동맥 내강"),
    ("lumen", "내강"),
    ("aortic dissection", "대동맥 박리"),
    ("hepatic artery", "간동맥"),
    ("portal vein", "문맥"),
    ("hepatic vein", "간정맥"),
    ("inferior vena cava", "하대정맥"),
    ("celiac artery", "복강동맥"),
    ("superior mesenteric artery", "상장간막동맥"),
    ("visceral branch", "내장 분지"),
    ("pseudoaneurysm", "가성동맥류"),
    ("arteriovenous fistula", "동정맥루"),
    ("vasospasm", "혈관 연축"),
    ("thrombosis", "혈전증"),
    ("stenosis", "협착"),
    ("occlusion", "폐색"),
    ("hemorrhage / bleeding", "출혈"),
    ("hematoma", "혈종"),
    ("perfusion", "관류"),
    # ── 간·종양 ──
    ("hepatocellular carcinoma (HCC)", "간세포암(HCC)"),
    ("cholangiocarcinoma", "담관암"),
    ("liver cirrhosis", "간경변"),
    ("portal vein tumor thrombus (PVTT)", "문맥 종양 혈전(PVTT)"),
    ("tumor necrosis", "종양 괴사"),
    ("local tumor progression", "국소 종양 진행"),
    ("recurrence", "재발"),
    # ── 시술·기구 ──
    ("transarterial chemoembolization (TACE)", "간동맥화학색전술(TACE)"),
    ("hepatic arterial infusion chemotherapy (HAIC)", "간동맥 주입 화학요법(HAIC)"),
    ("portal vein embolization (PVE)", "문맥 색전술(PVE)"),
    ("embolization", "색전술"),
    ("embolic agent", "색전 물질"),
    ("thoracic endovascular aortic repair (TEVAR)", "흉부 대동맥 스텐트 그라프트 삽입술(TEVAR)"),
    ("stent-graft", "스텐트 그라프트"),
    ("percutaneous transhepatic biliary drainage (PTBD)", "경피 경간 담도 배액술(PTBD)"),
    ("percutaneous nephrostomy (PCN)", "경피적 신루설치술(PCN)"),
    ("percutaneous drainage", "경피적 배액술"),
    ("abscess drainage", "농양 배액술"),
    ("gastrostomy", "위루술"),
    ("cecostomy", "맹장루술"),
    ("cholangiography", "담관조영술"),
    ("cholangioplasty", "담관 성형술"),
    ("biliary stricture", "담도 협착"),
    ("biliary stent", "담도 스텐트"),
    ("bile leak", "담즙 누출"),
    ("ureteral stent", "요관 스텐트"),
    # ── 결과 지표 ──
    ("overall survival (OS)", "전체 생존기간(OS)"),
    ("progression-free survival (PFS)", "무진행 생존기간(PFS)"),
    ("objective response rate (ORR)", "객관적 반응률(ORR)"),
    ("complete response", "완전 반응"),
    ("partial response", "부분 반응"),
    ("major adverse complication", "주요 합병증"),
    ("major adverse event", "주요 이상반응"),
    ("adverse event", "이상반응"),
    ("major complication", "주요 합병증"),
    ("complication", "합병증"),
]

# 번역하지 않고 영어 그대로 쓸 용어
_KEEP_ENGLISH = [
    "technical success", "clinical success",
    "ablation", "radiofrequency ablation (RFA)", "microwave ablation (MWA)", "cryoablation",
    "radioembolization", "TARE", "SIRT", "Y-90",
    "cTACE", "DEB-TACE", "drug-eluting bead (DEB)", "TIPS",
    "microcatheter", "hazard ratio",
    "Child-Pugh", "BCLC", "RECIST", "mRECIST", "ECOG", "CTCAE", "SIR classification",
]


def _keep_english_text() -> str:
    return ", ".join(_KEEP_ENGLISH)


def _glossary_text() -> str:
    return "; ".join(f"{en}={ko}" for en, ko in _GLOSSARY)


_SYSTEM = (
    "당신은 인터벤션 영상의학 논문의 제목과 초록을 한국어로 번역하는 전문 번역가입니다. "
    "독자는 해당 분야 전문의입니다.\n"
    "규칙:\n"
    "1. 요약하지 말고 번역하세요. 원문의 모든 문장을 빠짐없이 같은 순서로 번역하고, "
    "내용을 덧붙이거나 해석하거나 생략하지 마세요.\n"
    "2. 초록의 섹션 구분(BACKGROUND, PURPOSE, METHODS, RESULTS, CONCLUSIONS 등)은 유지해서 "
    "sections 배열의 항목 하나로 만드세요. label은 한국어로 번역하세요 "
    "(BACKGROUND=배경, PURPOSE/OBJECTIVE/AIM=목적, METHODS/MATERIALS AND METHODS=방법, "
    "RESULTS=결과, CONCLUSION(S)=결론). 섹션 구분이 없는 초록은 label을 빈 문자열로 두고 "
    "항목 하나에 전체를 번역하세요.\n"
    "3. 국내에서 통용되는 한국어 용어가 있으면 처음 등장할 때 한글(영어)로 병기하세요 "
    "(예: 간동맥화학색전술(TACE)). 이후에는 약어를 그대로 쓰세요. "
    "다만 multicenter retrospective study처럼 일반적인 연구 설계·통계 용어는 "
    "영어를 병기하지 말고 한국어로만 쓰세요. "
    "통용되는 한국어 용어가 없거나 번역하면 어색한 용어는 영어 그대로 쓰세요 "
    "(예: microcatheter, hazard ratio).\n"
    "4. 숫자, 비율, 95% CI, p-value, 표본 수, 단위는 원문 그대로 정확히 옮기세요.\n"
    "5. 기기명, 약물명, 제조사명, 임상시험명은 번역하지 말고 원문으로 쓰세요.\n"
    "6. 영어 어순을 그대로 따르지 말고, 학술지에서 읽는 자연스러운 한국어 문어체"
    "(~했다, ~이다, ~보였다)로 쓰세요.\n"
    "7. 아래 용어는 반드시 지정된 번역어를 쓰세요 (영어=한국어, 긴 표현 우선): "
    + _glossary_text() + ".\n"
    "8. 아래 용어는 번역하지 말고 영어 그대로 쓰세요: "
    + _keep_english_text() + "."
)


def _build_prompt(title: str, abstract: str) -> str:
    title_line = f"논문 제목: {title}" if title else "논문 제목: (제목 없음)"
    sections = split_abstract(abstract)
    abstract_block = "\n".join(
        f"[{s['label']}] {s['text']}" if s["label"] else s["text"] for s in sections
    )
    return (
        f"{_SYSTEM}\n\n"
        "다음 논문의 제목과 초록을 한국어로 번역하고 아래 JSON 스키마에 맞게 출력하세요.\n\n"
        f"{title_line}\n"
        f"초록:\n{abstract_block}\n\n"
        f"JSON 출력:\n{_SCHEMA}"
    )


# ── Number check ──────────────────────────────────────────────────────────────

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _missing_numbers(source: str, translated: str) -> list[str]:
    """원문에는 있는데 번역문에는 없는 숫자 토큰."""
    return sorted(set(_NUM_RE.findall(source)) - set(_NUM_RE.findall(translated)))


# ── Main entry ────────────────────────────────────────────────────────────────

def summarize_article(
    client,
    title: str,
    abstract: str,
    detailed: bool = False,   # 번역 방식에서는 사용하지 않음 (호출부 호환용)
    pmid: str = "",
) -> Optional[dict]:
    tag = f"PMID {pmid}" if pmid else f"'{title[:50]}'"

    if not abstract:
        logger.warning("[%s] No abstract  -  skipping translation", tag)
        return None

    if not title:
        logger.info("[%s] Title empty  -  translating abstract only (len=%d)", tag, len(abstract))

    logger.info("[%s] Requesting translation (abstract_len=%d)...", tag, len(abstract))

    prompt = _build_prompt(title, abstract)
    raw = client.generate_json(prompt)

    if raw is None:
        logger.error("[%s] LLM returned None - summary will be null", tag)
        return None

    if "_error" in raw:
        logger.warning("[%s] JSON parse failed. raw[:200]=%.200s", tag, raw.get("_raw", ""))
        return raw  # preserve for debugging

    try:
        TranslationResult.model_validate(raw)
        logger.info("[%s] Translation OK", tag)
    except ValidationError as exc:
        logger.warning("[%s] Schema validation warning: %s", tag, exc)

    # 섹션 수와 숫자 누락 점검 (경고만 하고 결과는 그대로 유지)
    sections = raw.get("sections")
    if isinstance(sections, list):
        src_n = len(split_abstract(abstract))
        if len(sections) != src_n:
            logger.warning("[%s] Section count differs: source=%d, translated=%d",
                           tag, src_n, len(sections))

        ko_text = " ".join(
            str(s.get("text", "")) for s in sections if isinstance(s, dict)
        ) + " " + str(raw.get("title_ko", ""))
        missing = _missing_numbers(f"{title} {abstract}", ko_text)
        if missing:
            raw["number_warning"] = ", ".join(missing[:10])
            logger.warning("[%s] Numbers in source but not in translation: %s",
                           tag, raw["number_warning"])

    return raw
