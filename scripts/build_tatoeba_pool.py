"""Пополняет data/pool.json фразами из Tatoeba с оценкой сложности по HSK.

Берём весь китайский Tatoeba (≈89 тыс. предложений), оставляем простые целые предложения:
  - только иероглифы и знаки 。，！？、; длина 4..16 иероглифов;
  - все знаки есть в Make Me a Hanzi, не «чисто традиционные», входят в топ-N по частоте корпуса;
  - есть английский перевод (русский желателен: с ним фраза в приоритете).
Каждой фразе ставим hsk = максимальный уровень слов (см. hsk.py). Отбираем по квотам на уровень,
внутри уровня: есть ru, длина 6..12, частотные знаки. Старые записи Tatoeba в пуле заменяются,
Wiktionary / Common Voice остаются. Курируемые фразы (data/phrases.json) пропускаем как дубли.

--keep-old: старые записи не удаляются, к пулу добавляются только новые фразы из тех, что выбрала бы пересборка.
Так у старых фраз остаются страницы /p/<sha1> и место в «виденных» у посетителей (по ним считается номер фразы).
PINNED: фразы для знаков HSK 1–3, которых не было ни в одной фразе; добавляются при любой пересборке.

  python3 -I scripts/build_tatoeba_pool.py [--top 1300] [--keep-old] [--dry-run]
После: python3 -I scripts/clean_pool.py && python3 -I scripts/breakdown.py data/phrases.json site/phrase.json data/pool.json
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import hsk  # noqa: E402
from breakdown import load_cedict, segment  # noqa: E402
from fetch_phrases import HAN, ALLOWED, MMH, read_tsv, traditional_only_chars  # noqa: E402

POOL = ROOT / "data/pool.json"
PHRASES = ROOT / "data/phrases.json"
# тяжёлые темы для учебной ленты: самоубийство, насилие, секс, наркотики
BLOCK = re.compile("自杀|杀|强奸|性交|妓|毒品|吸毒|死刑|尸|血腥|恐怖分子")
QUOTA = {1: 300, 2: 400, 3: 500, 4: 500, 5: 450, 6: 400, 7: 450}
# прочитаны вручную и не годятся для учебной ленты (номера предложений Tatoeba)
SKIP_IDS = {
    "509684",     # 他为什么看上去很黑？ — оскорбительный русский перевод
    "13949073",   # 什么是非死不可？ — шутка-транслитерация «Фейсбук»
    "5096730",    # 最不一样的的是什么？ — опечатка 的的
    "9535995",    # 你最喜欢的甜点是什么？ — русский перевод «у них» вместо «твой»
    "5685890",    # 汤姆不知道该做什么吗？ — русский перевод «Том знал»
    "334418",     # 妈的！真不错！ — брань
    "411253",     # 要么你去，要么我去。 — разбивается как 要么|我去 со сленговым «what the...!»
}
# Знаки HSK 1–3, которых не было ни в одной фразе: предложения выбраны и прочитаны вручную.
# Знак в обычном чтении и значении (по возможности в слове HSK 1–3; 层 — в 外层空间, 币 — в 硬币, 采 — в 采访),
# перевод сверен с китайским, разбиение на слова проверено (не 读经|济, 我等|不及, 层楼 «многоэтажное здание»).
# Им не нужен топ-N по частоте, остальные фильтры те же.
# Добавляются при любой пересборке. 媒 нет: единственное подходящее предложение (媒体抹黑了他的名誉) переведено
# «stuck a shiv into his reputation».
PINNED = {
    "6956997": "净", "8932580": "楼", "5660517": "层", "334262": "爷", "11837314": "绍", "409456": "页",
    "389376": "检", "1363308": "级", "1695420": "称", "1289054": "饱", "1020422": "绿颜", "333218": "态",
    "13889025": "段", "343433": "绩", "10258113": "吹", "9958369": "篮", "471112": "组", "866754": "脏", "689562": "喊",
    "405263": "凉", "2309573": "饺", "5911762": "筷", "2680376": "晨", "717310": "亿", "4625757": "阴",
    "1743571": "录", "9958252": "及", "461682": "补", "2629584": "华", "9969966": "采", "10871959": "彩",
    "2255509": "厂", "4621040": "朝", "10182717": "衬衫", "405042": "功", "476609": "乡", "4267327": "初",
    "1411666": "输", "5091518": "积", "1670395": "调", "7773214": "调",   # diào (调查) и tiáo (空调)
    "389806": "势技", "1883635": "范", "5581693": "订", "817296": "裤", "817374": "防", "13953446": "胖",
    "10054257": "沙", "472272": "状", "811274": "娘", "8869384": "挂", "380863": "庆", "344205": "武",
    "2027916": "伟", "3377875": "龙", "466153": "币", "782129": "础", "465873": "烈", "9956384": "训",
    "10340656": "济", "616207": "营", "345956": "齐", "2938685": "宣", "3685211": "猪",
}
# русские переводы для PINNED, у которых в Tatoeba его нет: свои, сверены с китайским
PINNED_RU = {
    "8932580": "Библиотека наверху.", "5660517": "Вы бывали в космосе?",
    "11837314": "Расскажи, пожалуйста, о своей семье.", "389376": "Полиция проверяет их сумки.",
    "1363308": "Она учится во втором классе.", "1695420": "Сто лет называют веком.",
    "333218": "Моё отношение к нему изменилось.", "13889025": "С твоего прошлого визита прошло уже немало времени.",
    "343433": "У неё хорошие оценки по английскому.",
    "10258113": "Ветер сдул с неё шляпу.", "689562": "Кто-то крикнул моё имя.", "405263": "Сегодня прохладно.",
    "2309573": "Вечером пойдём есть пельмени, хорошо?", "5911762": "Есть палочками трудно?",
    "717310": "Население Китая уже превысило 1,3 миллиарда.", "4625757": "Сегодня пасмурно.",
    "9958252": "Времени почти не осталось.", "2629584": "Я китайского происхождения.",
    "10871959": "Мы живём в замечательное время.", "2255509": "Мой отец работает на заводе.",
    "4621040": "Он бросил собаке кусок мяса.", "10182717": "Моя рубашка ещё не высохла.",
    "405042": "Меня очень радует, что у вас всё получилось.", "4267327": "Надо было тогда купить билет на концерт.",
    "1411666": "Мы проиграли матч.", "5091518": "Тебе нужно проявлять инициативу.",
    "1670395": "Полиция выясняет причину аварии.", "7773214": "Кондиционер сломался.",
    "389806": "В чём преимущество этой технологии?", "1883635": "Он пытался расширить сферу своего влияния.",
    "817296": "Я купил две пары брюк.", "817374": "Мой фотоаппарат водонепроницаемый.",
    "13953446": "Тот кот довольно толстый.", "10054257": "Этот диван очень удобный.",
    "472272": "То облако по форме похоже на рыбу.", "811274": "А вот и невеста!",
    "8869384": "Карта висит на стене.", "344205": "Положите оружие.", "2027916": "Это великий момент.",
    "3377875": "Год Дракона закончился.", "466153": "Монеты делают из металла.",
    "782129": "Математика — основа всех наук.", "465873": "Мне оказали тёплый приём.",
    "9956384": "Тренироваться с ними — это не игра.", "10340656": "Как обстоят дела в экономике?",
    "616207": "Его родители держат гостиницу.", "345956": "В комнате моей младшей сестры всегда порядок.",
    "2938685": "Прежде всего позвольте объявить о нескольких новых правилах.", "3685211": "Я вчера купил эту свинью.",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=1300)
    ap.add_argument("--keep-old", action="store_true", help="не удалять старые фразы Tatoeba, только добавить новые")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    norm = lambda t: "".join(c for c in t if HAN.match(c))
    pool = json.loads(POOL.read_text(encoding="utf-8"))
    keep = [x for x in pool if not (x.get("source") or "").startswith("tatoeba")]
    have = {norm(p["zh"]) for p in json.loads(PHRASES.read_text(encoding="utf-8"))} | {norm(p["zh"]) for p in keep}
    have_sets = {frozenset(t) for t in have}

    levels = hsk.load_levels()
    words = load_cedict()
    mmh_chars = {json.loads(l)["character"] for l in MMH.read_text(encoding="utf-8").splitlines()}
    trad = traditional_only_chars()

    cmn = {i: t for i, lang, t in read_tsv("cmn_sentences.tsv.bz2")}
    freq = Counter(c for t in cmn.values() for c in t if HAN.match(c) and c not in trad)
    rank = {c: i for i, (c, _) in enumerate(freq.most_common())}
    allowed = {c for c, r in rank.items() if r < a.top}

    links_eng, links_rus = {}, {}
    for cid, tid in read_tsv("cmn-eng_links.tsv.bz2"):
        links_eng.setdefault(cid, []).append(tid)
    for cid, tid in read_tsv("cmn-rus_links.tsv.bz2"):
        links_rus.setdefault(cid, []).append(tid)
    need_e = {t for v in links_eng.values() for t in v}
    need_r = {t for v in links_rus.values() for t in v}
    eng = {i: t for i, lang, t in read_tsv("eng_sentences.tsv.bz2") if i in need_e}
    rus = {i: t for i, lang, t in read_tsv("rus_sentences.tsv.bz2") if i in need_r}
    shortest = lambda ids, tab: min((tab[i] for i in ids if i in tab), key=len, default=None)

    by_level = {n: [] for n in QUOTA}
    pinned = {}
    for cid, text in cmn.items():
        if cid in SKIP_IDS or not ALLOWED.match(text) or BLOCK.search(text):
            continue
        han = [c for c in text if HAN.match(c)]
        if not 4 <= len(han) <= 16 or any(c in trad or c not in mmh_chars for c in han):
            continue
        if cid in PINNED and all(c in text for c in PINNED[cid]) and links_eng.get(cid):
            pinned[cid] = text
        if any(c not in allowed for c in han):
            continue
        key = norm(text)
        if key in have or frozenset(key) in have_sets:
            continue
        en = shortest(links_eng.get(cid, []), eng)
        if not en:
            continue
        ru = shortest(links_rus.get(cid, []), rus)
        ws = [w for w in segment(text, words) if HAN.match(w[0])]
        lv = hsk.sentence_level(ws, levels)
        avg_rank = sum(rank[c] for c in han) / len(han)
        ideal = abs(len(han) - 9)
        by_level[lv].append(((0 if ru else 1), ideal, avg_rank, cid, text, ru, en, key))

    picked = []
    for lv, items in by_level.items():
        items.sort()
        n = 0
        for _, _, _, cid, text, ru, en, key in items:
            if n >= QUOTA[lv]:
                break
            fs = frozenset(key)
            if key in have or fs in have_sets:
                continue
            have.add(key); have_sets.add(fs); n += 1
            picked.append({"zh": text, "ru": ru or None, "en": en, "source": f"tatoeba #{cid}"})
        print(f"HSK {lv}: кандидатов {len(items)}, взято {n}, с ru {sum(1 for p in picked[-n:] if p['ru']) if n else 0}")
    lost = sorted(set(PINNED) - set(pinned))
    if lost:
        sys.exit(f"PINNED не прошли фильтры или пропали из Tatoeba: {lost}")
    for cid in PINNED:   # в порядке таблицы, после квот
        text, key = pinned[cid], norm(pinned[cid])
        if key in have or frozenset(key) in have_sets:
            continue
        en = shortest(links_eng[cid], eng)
        if not en:
            sys.exit(f"PINNED #{cid}: нет английского перевода")
        have.add(key); have_sets.add(frozenset(key))
        ru = shortest(links_rus.get(cid, []), rus) or PINNED_RU.get(cid)
        if not ru:
            sys.exit(f"PINNED #{cid}: нет русского перевода, добавьте в PINNED_RU")
        picked.append({"zh": text, "ru": ru, "en": en, "source": f"tatoeba #{cid}"})
    print(f"Tatoeba: {len(picked)}; остальные в пуле: {len(keep)}")
    if a.dry_run:
        for p in picked[::150]:
            print(" ", p["zh"], "|", p["ru"], "|", p["en"])
        return
    for p in picked:
        if not p["ru"]:
            del p["ru"]
    if a.keep_old:
        old = {norm(x["zh"]) for x in pool}
        old_sets = {frozenset(k) for k in old}
        keep, picked = pool, [p for p in picked if norm(p["zh"]) not in old and frozenset(norm(p["zh"])) not in old_sets]
        print(f"--keep-old: добавлено {len(picked)}")
    POOL.write_text(json.dumps(keep + picked, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"записано {len(keep) + len(picked)}")


if __name__ == "__main__":
    main()
