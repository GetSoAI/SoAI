"""SoAI - Explicit multilingual chat preview requests [backend/features/api/runtime/preview_request_intent.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from unicodedata import normalize

from core.formatting.markdown_code_segments import (
    split_inline_code_segments,
    strip_fenced_code_blocks,
)

__all__ = ("PreviewRequest", "resolve_explicit_preview_request")

_CLAUSE_BOUNDARY = r"[,;!?¿¡。！？،؛؟।\n]|\.(?=\s|$)|\s+(?:and then|and(?=\s+(?:a|another|one more)\s+preview\b)|then|but|puis|mais)\s+"
_REQUEST_FORMS = (
    (
        "one two|both three four five six seven eight nine ten",
        (
            r"(?:(?:please|can you|could you|would you)\s+)*preview\s+(?:(?:the|these|those)\s+)?(?:@\s+(?:(?:distinct|different|the)\s+)?(?:files?|images?|documents?|items?|photos?|pictures?)\b|(?:(?:file explorer|workspace)\s+)?(?:image|photo|chart|file|document|report|notes|picture|pdf)s?\b|(?:this|that|my|our|your|these|those)\s+\S|[`\x22\x27/]\S|[^\s]+\.[\w]{1,12}\b)",
            r"(?:(?:please|could you|can you|would you)\s+)*(?:(?:show|give|display|provide|include|render|create|generate)(?:\s+(?:me|us))?|(?:can|could|would|may)\s+(?:i|we)\s+(?:see|view|get|have)|(?:i|we)\s+(?:would like|want)\s+to\s+(?:see|view|get|have))\s+(?:(?:the|a|an|these|those|this)\s+)?(?:@\s+)?(?:(?:distinct|different|separate)\s+)?(?:(?:inline|image|photo|picture)\s+previews?|preview cards?|previews?(?=\s+(?:of|for|please)\b|$))\b(?:\s+(?:of|for)\s+(?:(?:the|these|those)\s+)?@\s+(?:files?|images?|documents?|items?|photos?|pictures?)\b)?",
            r"(?:(?:please|could you|can you|would you)\s+)*(?:render|show|display)\s+.+?\s+(?:as|in)\s+(?:(?:a|an)\s+)?(?:@\s+)?(?:preview cards?|inline previews?)\b",
        ),
    ),
    (
        "un|une deux trois quatre cinq six sept huit neuf dix",
        (
            r"(?:(?:veuillez|peux-tu|pouvez-vous|est-ce que tu peux)\s+)?prévisualis(?:e|er|ez)\s+(?:(?:les|ces)\s+)?(?:@\s+(?:fichiers?|images?|documents?|photos?)\b|\S)",
            r"(?:(?:veuillez|peux-tu|pouvez-vous|est-ce que tu peux)\s+)?(?:affiche(?:r|z)?|montre(?:r|z)?|donne(?:r|z)?)(?:-(?:moi|nous))?\s+(?:(?:moi|nous|un|une|des)\s+)*(?:@\s+)?aperçus?\b(?:\s+(?:de|des)\s+(?:ces\s+)?@\s+(?:fichiers?|images?|documents?|photos?)\b)?",
        ),
    ),
    (
        "een twee drie vier vyf ses sewe agt nege tien",
        (r"(?:wys|gee|vertoon)\s+(?:my\s+)?(?:'n\s+|die\s+)?(?:@\s+)?voorskoue?\b",),
    ),
    (
        "واحد|واحدة اثنين|اثنتين|اثنان ثلاثة|ثلاث أربع|أربعة خمس|خمسة ست|ستة سبع|سبعة ثمان|ثمانية تسع|تسعة عشر|عشرة",
        (r"(?:يرجى\s+)?(?:أرني|اعرض|عرض|أظهر|أعرض)\s+(?:لي\s+)?(?:@\s+)?(?:معاينة|معاينات)\b",),
    ),
    (
        "eins|ein|eine zwei drei vier fünf sechs sieben acht neun zehn",
        (
            r"(?:bitte\s+)?(?:zeige|zeig|zeigen)\s+(?:\bsie\s+)?(?:mir\s+)?(?:(?:eine|die)\s+)?(?:@\s+)?(?:vorschau|vorschauen|vorschaukarten)\b",
            r"(?:kannst du|könntest du|können \bsie)\s+(?:mir\s+)?(?:bitte\s+)?(?:(?:eine|die)\s+)?(?:@\s+)?(?:vorschau|vorschauen|vorschaukarten)\s+(?:(?:davon|der datei)\s+)?zeigen\b",
        ),
    ),
    (
        "uno|una dos tres cuatro cinco seis siete ocho nueve diez",
        (
            r"(?:(?:por favor|(?:me\s+)?(?:puedes|podrías))\s+)*(?:muéstrame|muestra|mostrarme|mostrar|enséñame|dame|genera)\s+(?:una\s+|las?\s+)?(?:@\s+)?(?:vistas? previas?|previsualizaciones?)\b",
        ),
    ),
    (
        "یک دو سه چهار پنج شش هفت هشت نه ده",
        (
            r"(?:لطفاً?\s+)?(?:@\s+)?پیش[\s‌-]?نمایش\s+.+?\s+(?:را\s+)?(?:نشان|نمایش)\s+(?:بده(?:ید)?|دهید)\b",
        ),
    ),
    (
        "एक दो तीन चार पाँच|पांच छह सात आठ नौ दस",
        (
            r"(?:कृपया\s+)?(?:[^।]*?\s+(?:का|की|के)\s+)?(?:@\s+)?(?:पूर्वावलोकन|प्रीव्यू)\s+(?:दिखाएँ|दिखाएं|दिखाओ)",
        ),
    ),
    (
        "satu dua tiga empat lima enam tujuh delapan sembilan sepuluh",
        (r"(?:tolong\s+)?(?:tampilkan|tunjukkan|berikan)\s+(?:saya\s+)?(?:@\s+)?pratinjau\b",),
    ),
    (
        r"uno|una due \btre quattro cinque sei sette otto nove dieci",
        (
            r"(?:per favore\s+)?(?:mostra(?:mi)?|visualizza|fammi vedere)\s+(?:(?:un['’]|l['’])|(?:le|una)\s+)?(?:@\s+)?anteprim[ae]\b",
        ),
    ),
    (
        "一 二 三 四 五 六 七 八 九 十",
        (
            r"(?:この|その)?(?:@\s*(?:つ|枚|個|件)(?:の)?)?(?:画像|ファイル|文書|写真)?(?:の|を)?プレビュー(?:を)?(?:表示(?:して(?:ください)?|してください)|して(?:ください)?|してください|見せて(?:ください)?)",
        ),
    ),
    (
        "한|하나 두|둘 세|셋 네|넷 다섯 여섯 일곱 여덟 아홉 열",
        (
            r"(?:이\s+)?(?:이미지|파일|문서|사진)?(?:를|을|의)?\s*(?:미리보기|미리\s+보기)(?:를)?\s*(?:@\s*(?:개|장)\s*)?(?:보여\s*주(?:세요|십시오)|표시해\s*주(?:세요|십시오))",
        ),
    ),
    (
        "een twee drie vier vijf zes zeven acht negen tien",
        (
            r"(?:(?:kun|kan|zou)\s+je\s+)?(?:toon|laat)\s+(?:me\s+|mij\s+)?(?:een\s+|de\s+)?(?:@\s+)?(?:voorvertoning(?:en)?|preview(?:s)?)\b(?:\s+zien\b)?",
        ),
    ),
    (
        "jeden|jedną dwa|dwie trzy cztery pięć sześć siedem osiem dziewięć dziesięć",
        (r"(?:proszę\s+)?(?:pokaż|wyświetl)\s+(?:mi\s+)?(?:@\s+)?podgląd(?:y|ów)?\b",),
    ),
    (
        "um|uma dois|duas três quatro cinco seis sete oito nove dez",
        (
            r"(?:por favor\s+)?(?:mostre|mostra|exiba|exibe|dê)(?:-me)?\s+(?:uma\s+|as?\s+)?(?:@\s+)?(?:prévia(?:s)?|pré[ -]visualiza(?:ção|ções))\b",
        ),
    ),
    (
        "один|одну|одно два|две три четыре пять шесть семь восемь девять десять",
        (
            r"(?:пожалуйста\s+)?(?:покажи(?:те)?|отобрази(?:те)?)\s+(?:мне\s+)?(?:@\s+)?(?:предпросмотр(?:а|ов)?|превью)\b",
        ),
    ),
    (
        "หนึ่ง สอง สาม สี่ ห้า หก เจ็ด แปด เก้า สิบ",
        (
            r"(?:โปรด|ช่วย)?\s*(?:แสดง|ขอดู)\s*(?:ภาพตัวอย่าง|ตัวอย่าง(?:ไฟล์|เอกสาร|รูปภาพ))\s*(?:@\s*(?:รายการ|ภาพ|ไฟล์))?",
        ),
    ),
    (
        "bir iki üç dört beş altı yedi sekiz dokuz on",
        (
            r"(?:lütfen\s+)?(?:(?:\bbu\s+)?(?:resmin|görselin|dosyanın|belgenin)\s+)?(?:@\s+)?ön\s*izleme(?:sini|lerini|yi)?\s+(?:göster(?:in|ir misin)?|görüntüle(?:yin)?)\b",
        ),
    ),
    (
        "один|одну|одне два|дві три чотири п'ять|п’ять шість сім вісім дев'ять|дев’ять десять",
        (
            r"(?:будь ласка\s+)?(?:покажи|покажіть|відобрази|відобразіть)\s+(?:мені\s+)?(?:@\s+)?(?:попередн(?:ій|і) перегляд(?:и|ів)?|прев['’]ю)\b",
        ),
    ),
    (
        "một hai ba bốn năm sáu bảy tám chín mười",
        (
            r"(?:vui lòng\s+)?(?:cho (?:tôi|mình) xem|hiển thị)\s+(?:@\s+)?(?:bản\s+)?xem trước\b",
            r"(?:vui lòng\s+)?cho (?:tôi|mình) xem trước\b",
        ),
    ),
    (
        "一 二|两 三 四 五 六 七 八 九 十",
        (
            r"(?:请\s*)?(?:显示|展示|给我看)\s*(?:@\s*(?:个|张|份|项|幅)\s*)?(?:(?:这|该|这些)?(?:图片|图像|文件|文档)(?:的)?)?预览(?:卡片)?",
            r"(?:请\s*)?预览\s*(?:这|该|这些|一下|图片|图像|文件|文档)",
        ),
    ),
    (
        "一 二|兩 三 四 五 六 七 八 九 十",
        (
            r"(?:請\s*)?(?:顯示|展示|給我看)\s*(?:@\s*(?:個|張|份|項|幅)\s*)?(?:(?:這|該|這些)?(?:圖片|圖像|檔案|文件)(?:的)?)?預覽(?:卡片)?",
            r"(?:請\s*)?預覽\s*(?:這|該|這些|一下|圖片|圖像|檔案|文件)",
        ),
    ),
)
_QUANTITY_GROUP_COUNT = 11
_NEGATED_REQUEST = r"(?:しないで|하지\s*마)|\b(?:gösterme(?:yin)?|görüntüleme(?:yin)?)\b"


@lru_cache(maxsize=1)
def _compiled_request_forms() -> tuple[tuple[re.Pattern[str], ...], ...]:
    compiled_forms: list[tuple[re.Pattern[str], ...]] = []
    for words_by_value, forms in _REQUEST_FORMS:
        quantities = (r"\d{1,6}", *words_by_value.split())
        alternatives = "|".join(f"({pattern})" for pattern in quantities)
        quantity = f"(?:{alternatives})"
        compiled_forms.append(tuple(re.compile(form.replace("@", quantity)) for form in forms))
    return tuple(compiled_forms)


@dataclass(frozen=True, slots=True)
class PreviewRequest:
    count: int
    image_count: int = 0
    workspace_file_count: int = 0
    workspace_image_count: int = 0
    allow_plain_urls: bool = False


_ENGLISH_PREVIEW_OBJECT = r"\bpreviews?(?: cards?)?\s+(?:(?:of|for)\s+)?(?:(?:the|this|that|these|those|my|our|a|an|both|distinct|different|separate|\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s+)*(?:(?P<workspace>file explorer|workspace)\s+)?(?P<target>images?|photos?|pictures?|files?)\b"
_ENGLISH_IMAGE_AS_PREVIEW = r"\b(?:image|photo|picture)s?\s+(?:as|in)\s+(?:(?:a|an|\d+|one|two|three)\s+)?(?:preview cards?|inline previews?)\b"
_ENGLISH_IMAGE_PREVIEW = r"\b(?:image|photo|picture)\s+previews?\b"
_ENGLISH_PREVIEW_CONTINUATION = (
    r"(?:(?:and(?: then)?|then)\s+)?(?:a|another|one more)\s+preview\s+(?:of|for)\b"
)
_PLAIN_URL_REQUEST = r"(?:please\s+)?(?:show|give|return|provide|include|leave|keep|paste|send|output|list)\s+(?:(?:me|us)\s+)?(?:(?:the|a|an)\s+)?(?:.*?\b(?:raw|plain(?:-text)?)\s+(?:links?|urls?)\b|.*?\b(?:links?|urls?|https?://\S+?|second|other|last|rest)\s+(?:as|in)\s+plain(?:\s+text|-text)\b)"


def _match_preview_clause(clause: str) -> tuple[int, str]:
    for forms in _compiled_request_forms():
        for form in forms:
            match = form.match(clause)
            if match is None:
                continue
            for group_index, quantity in enumerate(match.groups()):
                if quantity is not None:
                    value = group_index % _QUANTITY_GROUP_COUNT
                    return (value if value else int(quantity)), match.group()
            return 1, match.group()
    return 0, ""


def resolve_explicit_preview_request(text: str) -> PreviewRequest | None:
    normalized = normalize("NFKC", strip_fenced_code_blocks(text)).casefold()
    prose = re.sub(r"(?m)^[ \t]*>.*$", "", normalized)
    prose = "".join(
        "`target`" if is_code else segment for is_code, segment in split_inline_code_segments(prose)
    )
    prose = re.sub(r'"[^"\n]*"|“[^”\n]*”', '"target"', prose)
    count = image_count = workspace_file_count = workspace_image_count = 0
    previous_preview = allow_plain_urls = False
    for segment in re.split(_CLAUSE_BOUNDARY, prose):
        clause = segment.strip()
        if not clause:
            continue
        allow_plain_urls = allow_plain_urls or any(
            re.match(_PLAIN_URL_REQUEST, directive) for directive in re.split(r"\s+and\s+", clause)
        )
        clause_count, request_head = 0, ""
        if not re.search(_NEGATED_REQUEST, clause):
            clause_count, request_head = _match_preview_clause(clause)
            if (
                not clause_count
                and previous_preview
                and re.match(_ENGLISH_PREVIEW_CONTINUATION, clause)
            ):
                clause_count = 1
        previous_preview = bool(clause_count)
        if not clause_count:
            continue
        count += clause_count
        target_match = re.search(_ENGLISH_PREVIEW_OBJECT, clause)
        if target_match is not None and not target_match.group("target").startswith("file"):
            image_count += clause_count
            if target_match.group("workspace"):
                workspace_image_count += clause_count
        elif target_match is not None and target_match.group("workspace"):
            workspace_file_count += clause_count
        elif re.search(_ENGLISH_IMAGE_PREVIEW, request_head) or re.search(
            _ENGLISH_IMAGE_AS_PREVIEW, clause
        ):
            image_count += clause_count
    if not count:
        return None
    return PreviewRequest(
        count=count,
        image_count=image_count,
        workspace_file_count=workspace_file_count,
        workspace_image_count=workspace_image_count,
        allow_plain_urls=allow_plain_urls,
    )
