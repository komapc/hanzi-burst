"""Убирает из data/pool.json фразы из REJECT и «не фразы»: именные группы и обрывки (Wiktionary / Common Voice).

Фраза = предложение. Tatoeba оставляем как есть. Остальные оставляем, если
  - перевод не начинается с «to …» / строчной буквы (признак глоссы-словаря), и
  - китайский текст кончается на 。！？ или в английском переводе есть подлежащее/вспомогательный глагол.
Запуск после fetch_*.py: python3 -I scripts/clean_pool.py
"""
import json
import re
from pathlib import Path

POOL = Path(__file__).resolve().parent.parent / "data/pool.json"
V = set("""i you he she we they it me him her us them my your his our their is are was were be been am isn't aren't
wasn't weren't have has had do does did don't doesn't didn't will won't would can can't cannot could should must
may might let please there here what who where when why how this that these those not no""".split())
CONTR = re.compile(r"^(i|you|he|she|we|they|it|that|there|what|who)('m|'re|'s|'ll|'ve|'d)$")
END = re.compile(r"[。！？!?]$")
# Прочитаны вручную и не годятся для учебной ленты: {фраза: причина}. Для Tatoeba — SKIP_IDS в build_tatoeba_pool.py.
# fetch_wiktionary.py и fetch_commonvoice.py их не предлагают.
REJECT = {
    # брань, в том числе прикрытая; переводы её скрывали
    "信不信我干你？": "干你 — матерная угроза, в переводе «разберусь»",
    "谁干走了我的笔？！": "干 «стащить» — грубый сленг",
    "你识条毛！": "кантонская брань, в переводе «ты ничего не знаешь»",
    "看三小？": "三小 — грубое слово из южноминьского",
    "这部电影好看的一比！": "一比 — замена матерного слова, в переводе «просто класс»",
    "这部电影好看的一米！": "то же, что 一比",
    "你很机车。": "机车 «занудный» — смягчённая брань",
    # оскорбления
    "你不是个东西！": "оскорбление",
    "他脑子有病。": "оскорбление",
    "那个美女是个飞机场。": "насмешка над внешностью",
    # смерть, угрозы, самоубийство. «不能杀掉这些人» («нельзя убивать этих людей») оставлена: она не грубая,
    # и это единственная фраза с 杀 (HSK 5), без неё у знака пропадёт страница /c/6740
    "你去死吧！": "пожелание смерти, в переводе «иди к чёрту»",
    "你会死得很难看。": "угроза",
    "干掉他！": "«убей его»",
    "他们都射一射就死了": "смерть; 射 здесь двусмысленно",
    "他去年自杀了。": "самоубийство",
    # не то значение
    "所以我跟你同房吗？": "同房 — «заниматься сексом», а в переводе «жить в одной комнате»",
}


def is_phrase(x):
    if x["zh"] in REJECT:
        return False
    if (x.get("source") or "").startswith("tatoeba"):
        return True
    en = (x.get("en") or "").strip()
    if not en or re.match(r"^to ", en, re.I) or en[:1].islower():
        return False
    if END.search(x["zh"]):
        return True
    toks = re.findall(r"[a-z']+", en.lower())
    return any(t in V or CONTR.match(t) for t in toks)


def main():
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    keep = [x for x in pool if is_phrase(x)]
    POOL.write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"pool: {len(pool)} -> {len(keep)}")


if __name__ == "__main__":
    main()
