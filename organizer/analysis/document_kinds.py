"""Optional document-type hints for files left outside relationship groups.

These hints never create folders or change a file's placement.
"""
import re

from organizer.analysis import readers


CERTIFICATE = re.compile(
    r"(?:재학|휴학|졸업|성적|재직|경력|수료|학위|어학|소득금액|납세|"
    r"가족관계|혼인관계|건강보험\s*자격득실|사업자등록|인감)\s*(?:확인서|증명서|증명)|"
    r"주민등록(?:표)?\s*(?:등본|초본)|"
    r"\b(?:certificate\s+of\s+(?:enrollment|employment|graduation|completion|degree|income)|"
    r"academic\s+transcript|official\s+transcript|employment\s+verification)\b", re.I,
)
CERTIFICATE_EXCLUDE = re.compile(
    r"(?:신청|제출|발급|작성)\s*(?:안내|방법|절차|가이드|신청서)|"
    r"(?:신청서|양식|서식|샘플|예시|작성법|이용\s*안내|서비스\s*안내|체크\s*리스트|제출\s*(?:서류|목록))|"
    r"\b(?:application|guide|instructions?|template|sample|request|form|check\s*list|checklist|onboarding)\b", re.I)
CERTIFICATE_TITLE = re.compile(
    r"(?:재학|휴학|졸업|성적|재직|경력|수료|학위|어학|소득금액|납세|"
    r"가족관계|혼인관계|건강보험\s*자격득실|사업자등록|인감)\s*(?:증명서|확인서|증명)|"
    r"주민등록(?:표)?\s*(?:등본|초본)|(?:증명서|확인서)|"
    r"\b(?:certificate\s+of\s+(?:enrollment|employment|graduation|completion|degree|income)|official\s+transcript|"
    r"academic\s+transcript|employment\s+verification)\b", re.I,
)
CERTIFICATE_ISSUER = re.compile(
    r"(?:발급기관|발행기관|발급처|발급자|학교장|총장|교육부|국세청|"
    r"정부24|주민센터|구청장|시장|군수|대학교|대학장)|"
    r"\b(?:issued\s+by|registrar|university|institution|department\s+of\s+education)\b", re.I,
)
CERTIFICATE_ISSUANCE = re.compile(
    r"(?:발급일(?:자)?|발행일(?:자)?|증명번호|문서번호|발급번호|직인|"
    r"위\s*사실을\s*증명|상기\s*사실을\s*증명)|"
    r"\b(?:date\s+of\s+issue|issue\s+date|certificate\s*(?:no\.?|number)|"
    r"document\s*(?:no\.?|number)|hereby\s+certif(?:y|ies))\b", re.I,
)
COPY_SUFFIX = re.compile(
    r"(?:\s*(?:[（(]\s*\d{1,3}\s*[)）]|[-–—]\s*(?:copy|복사본)(?:\s*[（(]\s*\d{1,3}\s*[)）])?))+\s*$",
    re.I,
)
LANG_TRANSLATION = r"(?:english|korean|japanese|chinese|french|german|spanish)\s+translation"
DERIVATIVE_NAME = re.compile(
    rf"[（(\[]\s*{LANG_TRANSLATION}\s*[)）\]]\s*$|"
    r"(?:국문|한글|한국어|영문|영어)\s*(?:번역|해설|요약)|"
    r"(?:번역본|번역문|완역|논문\s*(?:리뷰|해설|요약|발표|정리))|"
    rf"\b(?:translated\s+(?:by|from|version|copy|paper|article)\b|"
    rf"{LANG_TRANSLATION}\s*(?:of\b|[:：])|"
    r"translation\s+of\s*(?:[:：]|(?:the\s+|this\s+)?(?:paper|article|original|manuscript)\b)|"
    r"(?:paper|article)\s+translation\b|summary\s+of\b|"
    r"(?:paper|article)\s+summary\b|review\s+slides\b)", re.I,
)
DERIVATIVE_COVER = re.compile(
    rf"^\s*(?:[（(\[]\s*)?{LANG_TRANSLATION}(?:\s*[)）\]])?\s*$|"
    r"(?:국문|한글|한국어|영문|영어)\s*(?:번역|해설|요약)|"
    r"(?:번역본|번역문|완역|논문\s*(?:리뷰|해설|요약|발표|정리))|"
    rf"\b(?:translated\s+(?:by|from)\b|"
    rf"{LANG_TRANSLATION}\s*(?:of\b|[:：])|"
    r"translation\s+of\s*(?:[:：]|(?:the\s+|this\s+)?(?:paper|article|original|manuscript)\b)|"
    r"summary\s+of\b|review\s+slides\b)", re.I | re.M,
)
ABSTRACT = re.compile(r"\babstract\b|(?<![가-힣])초록\s*[:：]", re.I)
VENUE = re.compile(
    r"\b(?:journal|proceedings|conference|transactions|research\s+article|"
    r"original\s+article|scientific\s+reports|article\s+info|article\s+history)\b|"
    r"\bcitation\s*[:：]|\bdigital\s+object\s+identifier\b|학술지|학술대회", re.I,
)
IDENTIFIER = re.compile(r"\b(?:doi\s*[:：]?\s*10\.\d{4,9}/|10\.\d{4,9}/\S+|arxiv\s*[:：]\s*\d|issn\s*[:：]?\s*\d)", re.I)
PAPER_NAME = re.compile(r"(?:논문|paper|article|journal|arxiv|1-s2\.0-|[a-z]+-\d{2}-\d{4,})", re.I)
AUTHORS = re.compile(r"\b(?:authors?|affiliations?|corresponding\s+author|department\s+of|university)\b", re.I)
CERTIFICATE_GUIDANCE = re.compile(
    r"체크\s*리스트|제출\s*(?:서류|목록)|\b(?:check\s*list|checklist|onboarding|"
    r"please|verify|attach|submit|ensure|check\s+the)\b", re.I)


def certificate_title(line):
    if CERTIFICATE_TITLE.fullmatch(line):
        return True
    bilingual = re.fullmatch(r"(.+?)\s*[（(]\s*(.+?)\s*[)）]", line)
    return bool(bilingual and all(CERTIFICATE_TITLE.fullmatch(part.strip()) for part in bilingual.groups()))


def classify(name, text=""):
    """Return (kind, reason). Empty kind means there is insufficient evidence."""
    raw_stem = COPY_SUFFIX.sub("", name.rsplit(".", 1)[0])
    stem = raw_stem.replace("_", " ").replace("-", " ").strip()
    if CERTIFICATE_EXCLUDE.search(stem) and CERTIFICATE_TITLE.search(stem):
        return "", ""
    if CERTIFICATE.search(stem):
        return "증명서", "파일명에 증명서 종류가 명시됨"
    if DERIVATIVE_NAME.search(stem) and PAPER_NAME.search(stem + " " + text):
        return "논문 관련 자료", "파일명에 번역·해설·요약 등 2차 자료가 명시됨"
    if not text:
        return "", ""
    # Translation files often reproduce the original DOI and abstract. Check the
    # cover before looking for positive scholarly evidence.
    cover = text[:1000]
    cover_heading = "\n".join(cover.splitlines()[:3])
    if DERIVATIVE_COVER.search(cover_heading) and (PAPER_NAME.search(stem + " " + cover) or IDENTIFIER.search(text)):
        return "논문 관련 자료", "첫 페이지에 번역·해설·요약 표시가 있음"
    heading_lines = [re.sub(r"\s+", " ", line).strip() for line in text[:450].splitlines() if line.strip()]
    title_line = next((line for line in heading_lines[:3] if certificate_title(line)), "")
    # A checklist item is not the document's title. Instruction sentences do
    # not establish an issuer or an actual issuance event either.
    evidence_lines = [line for line in text.splitlines() if not CERTIFICATE_GUIDANCE.search(line)]
    issuance_text = "\n".join(evidence_lines)
    if (title_line and not CERTIFICATE_EXCLUDE.search(" ".join(heading_lines[:3]))
            and CERTIFICATE_ISSUER.search(issuance_text) and CERTIFICATE_ISSUANCE.search(issuance_text)):
        return "증명서", "첫 페이지: 증명서 제목 · 발급기관 · 발급정보"
    clues = []
    if ABSTRACT.search(text):
        clues.append("초록")
    if VENUE.search(text):
        clues.append("학술지·학술대회")
    if IDENTIFIER.search(text):
        clues.append("DOI·논문 식별자")
    if AUTHORS.search(text):
        clues.append("저자·소속")
    if "초록" in clues and ("학술지·학술대회" in clues or "DOI·논문 식별자" in clues) and len(clues) >= 3:
        return "논문 원본", "첫 페이지: " + " · ".join(clues)
    return "", ""


def annotate_unclassified(study, stop=lambda: None, status=lambda text: None):
    """Read the first page only for unclassified PDFs after the move plan settles."""
    held = getattr(getattr(study, "rules", None), "hold", set())
    candidates = [f for f in study.files if f.group is None and not f.hold_reason
                  and f.duplicate_of is None and getattr(f, "index", None) not in held]
    if not candidates:
        return
    pdfs = [f for f in candidates if study.deep and f.ext == "pdf" and not classify(f.name)[0]]
    if pdfs:
        status("미분류 PDF 첫 페이지 확인 중")
    for f in candidates:
        stop()
        f.document_kind, f.document_kind_reason = classify(f.name)
        if f.document_kind:
            continue
        text = ""
        if study.deep and f.ext == "pdf":
            text, _ = readers.read_pdf_cover(f, getattr(study, "pdf_cover_cache", None))
        f.document_kind, f.document_kind_reason = classify(f.name, text)
