#!/usr/bin/env python3
"""Цикл на результат: инструмент цикла.

1 файл, Python 3.9+, только стандартная библиотека, в сеть не ходит.
Считает и записывает то, что цикл не должен править руками: ряд замеров,
табло и цель, журнал решений и сверок, опыт, полномочия, задачи исполнителей, итог дня.

Папка цикла (создаёт команда init), 5 опор:
  GOALS.md             цель: сейчас, план целей, сколько сегодня
  THINKING.md          способ думать: 5 вопросов, цепочка результата, пороги
  EXPERIENCE.md        опыт: ключевой опыт и знания, гипотезы в тестировании, гипотезы, которые не сработали
  TOOLS.md             инструменты: MCP и всё, чтобы проверить любую гипотезу
  PERMISSIONS.md       полномочия: сам, после «да», никогда
и рядом:
  AGENT.md             роль цикла и порядок круга
  podchinennye/        агенты, которыми управляет цикл: SPISOK.md и задание каждого
  zamery/ryad.jsonl    сырые цифры по дням, пишет только инструмент
  ZHURNAL.md           журнал решений, итоги сверки, итоги дней
  den/ГГГГ-ММ-ДД/      PLAN.md, ZADACHI.md (собирается из zadachi.json), ITOG.md, gotovoe/
  OT-CHELOVEKA.md      файл для человека: ответы агенту и отметки, агент читает и не правит
  PREDLOZHENIYA.md     идеи агента, как изменить сам цикл
  cikl.json            цель, план целей, полномочия и решения в машинном виде

Команды круга:
  zamer, tablo, den, opyt, reshenie, sverka, zadacha (vzyat, status), otkryto,
  predlozhenie, itog, proverka

Команды для разговора с человеком: init, cel, plan, prava izmenit, podtverdit, da.
Пока идёт круг (день заведён, итог не записан), они исполняются только по строке человека
из OT-CHELOVEKA.md: da - по «да №N», остальные - с --stroka "<точная строка из файла>".

Папка цикла задаётся параметром --papka, переменной CIKL_PAPKA или текущей папкой.
Подсказка по любой команде: cikl.py <команда> --help
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import math
import os
import re
import shlex
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    import fcntl
except ImportError:   # Windows: замка на файл нет, работаем без него
    fcntl = None

NAVYK = Path(__file__).resolve().parent.parent
SHABLONY = NAVYK / 'templates'

STATUSY = {
    'vzyata': 'взята',
    'v_rabote': 'в работе',
    'na_priemke': 'на приёмке',
    'vozvrat': 'возврат',
    'gotovo': 'готово',
    'snyata': 'снята',
    'zhdet_cheloveka': 'ждёт человека',
}
OTKRYTYE = ('vzyata', 'v_rabote', 'na_priemke', 'vozvrat')
STATUSY_KOMANDY = ('v_rabote', 'na_priemke', 'gotovo', 'vozvrat', 'snyata', 'zhdet_cheloveka')
NUZHNA_ZAMETKA = ('vozvrat', 'snyata', 'zhdet_cheloveka')
ZNAKI = {'da': '✅', 'net': '❌', 'zhdem': '⏳'}

DNEY_V_OKNE = 7           # среднее считается за 7 дней до сегодняшнего
DNEY_DOSTIZHENIYA = 3     # цель взята, когда среднее за 3 последних дня не ниже неё: цель краткосрочная
PREDEL_ZNANIY = 8         # «Ключевой опыт и знания» - не длиннее 8 пунктов
PERENOS_SVERKI_DNEY = 3   # «ждём» без новой даты переносит сверку на 3 дня
PREDEL_PERENOSOV = 2      # «ждём» по 1 решению - не больше 2 раз
DNEY_BEZ_GOTOVOGO = 3     # столько дней подряд без готового - красный флаг
MOLCHIT_MINUT = 60        # задача без смены статуса дольше часа - проверить исполнителя

SROK_BEZ_CIFRY = 14       # работа, которая столько дней не даёт цифру, снимается

ZHURNAL = 'ZHURNAL.md'
OHRANYAEMYE = ('AGENT.md', 'GOALS.md', 'THINKING.md', 'PERMISSIONS.md')   # эти файлы под отпечатком
SPISOK_AGENTOV = 'podchinennye/SPISOK.md'
STARYE_OPORY = ('CEL.md', 'KAK-DUMAT.md', 'OPYT.md', 'INSTRUMENTY.md', 'PRAVA.md')   # так опоры звались до 27.11.2026

# разделы EXPERIENCE.md: опыт в 3 частях
ZNANIYA = 'Ключевой опыт и знания'
V_TESTE = 'Гипотезы в тестировании'
NE_SRABOTALI = 'Гипотезы, которые не сработали'

ZNACHENIYA_PRAV = {
    'sam': 'делает сам',
    'posle_da': 'только после «да»',
    'nikogda': 'никогда',
}
# вид действия: (название, значение по умолчанию, можно ли менять)
DEYSTVIYA = {
    'vybor_raboty': ('Выбор работы на день, раздача, приёмка', 'sam', True),
    'snyat': ('Снять то, что не работает', 'sam', True),
    'podnyat_cel': ('Поднять цель по плану целей, когда взял', 'sam', True),
    'perepisat_agenta': ('Менять агентов, которыми цикл управляет, и заводить новых', 'sam', True),
    'vykladka': ('Выкладка наружу', 'posle_da', True),
    'soobsheniya': ('Сообщения людям', 'posle_da', True),
    'traty': ('Траты', 'sam', True),
    'svoy_cikl': ('Менять самого себя: свой промпт, цель вниз, способ думать, полномочия', 'nikogda', False),
    'udalenie_dostupy': ('Удаление, доступы', 'nikogda', False),
}

PODSKAZKA_PLANA = 'Подсказка, замени своим ответом'   # пока она стоит в PLAN.md, вопрос считается без ответа
VOPROSOV_V_PLANE = 5
# слова, которые не считаются при сравнении решения с отрицательным опытом
SLUZHEBNYE = frozenset('в во на по с со к ко из за для о об от до у при под над без и а но или не ни что как '
                       'же ли то это бы их его ее мы вы он она они'.split())

PREDEL_ZAMETKI = 200      # в таблицах заметка обрезается, полная остаётся в zadachi.json
IMYA_ZAMKA = '.zamok'     # файл-замок в папке цикла: пишет в неё 1 процесс за раз

# поля cikl.json, которые агент менять не должен: за ними следит отпечаток
PASPORT = ('napravlenie', 'metrika', 'cel', 'cel_cheloveka', 'maksimum',
           'edinica', 'potolok', 'istochnik', 'shag', 'prava', 'limit_trat')


OPISANIE = ('Цикл на результат: инструмент цикла.\n'
            'Считает и записывает то, что цикл не должен править руками: ряд замеров, табло и цель,\n'
            'журнал решений и сверок, опыт, полномочия, задачи исполнителей, итог дня. В сеть не ходит.')
PRO_PAPKU = ('Папка цикла задаётся параметром --papka в любом месте строки, переменной CIKL_PAPKA или текущей папкой.\n'
             'Подсказка по любой команде: cikl.py <команда> --help')


class Oshibka(Exception):
    """Понятный отказ: печатается по-русски, код возврата 1."""


# ---------- разбор параметров по-русски ----------

PEREVOD = (
    ('the following arguments are required:', 'не хватает обязательных параметров:'),
    ('unrecognized arguments:', 'лишние параметры:'),
    ('invalid choice:', 'недопустимое значение:'),
    ('choose from', 'выбери из'),
    ('expected one argument', 'нужно 1 значение'),
    ('expected at least one argument', 'нужно хотя бы 1 значение'),
    ('not allowed with argument', 'нельзя вместе с параметром'),
    ('one of the arguments', 'нужен 1 из параметров'),
    ('is required', 'обязателен'),
    ('argument ', 'параметр '),
)


class Podskazka(argparse.RawDescriptionHelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        # вложенные команды собирают своё имя через этот же метод с пустой приставкой - её не трогаем
        super().add_usage(usage, actions, groups, 'Как вызвать: ' if prefix is None else prefix)


class Razbor(argparse.ArgumentParser):
    def __init__(self, *args, **kw):
        kw['add_help'] = False
        kw.setdefault('formatter_class', Podskazka)
        super().__init__(*args, **kw)
        self._positionals.title = 'Команды'
        self._optionals.title = 'Параметры'
        self.add_argument('-h', '--help', action='help', help='показать эту подсказку')

    def error(self, message):
        for bylo, stalo in PEREVOD:
            message = message.replace(bylo, stalo)
        raise Oshibka(f'{message}\nПодсказка: {self.prog} --help')


def chislo_arg(tekst: str) -> float:
    if not tekst.strip():
        raise argparse.ArgumentTypeError('пустое значение. Похоже, команда замера ничего не напечатала. '
                                         'Если источник не ответил, запиши «нет данных»: zamer --net-dannyh')
    chistoe = tekst.replace(' ', '').replace(' ', '').replace(',', '.')
    try:
        x = float(chistoe)
    except ValueError:
        raise argparse.ArgumentTypeError(f'«{tekst}» - не число')
    if math.isnan(x) or math.isinf(x):
        raise argparse.ArgumentTypeError(f'«{tekst}» - не число')
    return x


def data_arg(tekst: str) -> date:
    try:
        return date.fromisoformat(tekst)
    except ValueError:
        raise argparse.ArgumentTypeError(f'дата «{tekst}»: нужен вид ГГГГ-ММ-ДД, например 2026-12-01')


# ---------- мелкие помощники ----------

def fmt(x) -> str:
    """Число для человека: 2400 -> «2 400», 12.5 -> «12,5», None -> «нет данных»."""
    if x is None:
        return 'нет данных'
    if float(x).is_integer():
        return f'{int(x):,}'.replace(',', ' ')
    return f'{x:,.2f}'.rstrip('0').rstrip('.').replace(',', ' ').replace('.', ',')


def akkuratno(x):
    """Целое храним целым, чтобы в файлах не было 500.0."""
    return int(x) if x is not None and float(x).is_integer() else x


def dm(d: date) -> str:
    return d.strftime('%d.%m')


def dmg(d: date) -> str:
    return d.strftime('%d.%m.%Y')


def odna_stroka(tekst: str) -> str:
    return re.sub(r'\s+', ' ', tekst or '').strip()


def v_tablicu(tekst: str) -> str:
    return odna_stroka(tekst).replace('|', '\\|')


def procent(znachenie, cel) -> str:
    if znachenie is None or not cel:
        return ''
    return f'{fmt(round(znachenie / cel * 100))}% цели'


def sklon(n, formy) -> str:
    """sklon(2, ('задача', 'задачи', 'задач')) -> 'задачи'."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return formy[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return formy[1]
    return formy[2]


def ne_zakryto(n: int) -> str:
    """1 задача не закрыта, 2 задачи не закрыты, 5 задач не закрыто."""
    return f"{n} {sklon(n, ('задача', 'задачи', 'задач'))} {sklon(n, ('не закрыта', 'не закрыты', 'не закрыто'))}"


def obrezat(tekst: str, predel: int = PREDEL_ZAMETKI) -> str:
    tekst = odna_stroka(tekst)
    return tekst if len(tekst) <= predel else tekst[:predel].rstrip() + '…'


@contextlib.contextmanager
def zamok(papka: Path):
    """«Прочитал - изменил - записал» идёт под замком: параллельные исполнители не затирают записи друг друга."""
    if fcntl is None:
        yield
        return
    try:
        novyy = not (papka / IMYA_ZAMKA).exists()
        f = open(papka / IMYA_ZAMKA, 'a')
        if novyy:
            os.chmod(papka / IMYA_ZAMKA, 0o644)
    except OSError:
        yield
        return
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(f, fcntl.LOCK_UN)
        finally:
            f.close()


def seychas() -> datetime:
    return datetime.now()


def chitat(put: Path) -> str:
    return put.read_text(encoding='utf-8')


def pisat(put: Path, tekst: str) -> None:
    put.parent.mkdir(parents=True, exist_ok=True)
    fd, vremennyy = tempfile.mkstemp(dir=str(put.parent), prefix='.tmp-')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        f.write(tekst)
    os.chmod(vremennyy, 0o644)
    os.replace(vremennyy, put)


def sozdat_papku(put: Path) -> None:
    put.mkdir(parents=True, exist_ok=True)
    os.chmod(put, 0o755)


def dopisat_stroku(put: Path, stroka: str) -> None:
    novyy = not put.exists()
    put.parent.mkdir(parents=True, exist_ok=True)
    with put.open('a', encoding='utf-8') as f:
        f.write(stroka + '\n')
    if novyy:
        os.chmod(put, 0o644)


def pisat_json(put: Path, znachenie) -> None:
    pisat(put, json.dumps(znachenie, ensure_ascii=False, indent=2) + '\n')


def soobshit(tekst: str) -> None:
    print(tekst, file=sys.stderr)


# ---------- папка цикла ----------

def papka_cikla(a) -> Path:
    papka = Path(a.papka or os.environ.get('CIKL_PAPKA') or '.').expanduser().resolve()
    if not (papka / 'cikl.json').exists():
        raise Oshibka(f'В папке {papka} нет cikl.json. Укажи папку цикла через --papka '
                      'или создай цикл командой init.')
    if not (papka / 'GOALS.md').exists() and any((papka / imya).exists() for imya in STARYE_OPORY):
        raise Oshibka(f'Папка {papka} создана прежней версией навыка: в ней CEL.md, KAK-DUMAT.md, OPYT.md. '
                      'С 27.11.2026 опоры называются GOALS.md, THINKING.md, EXPERIENCE.md, TOOLS.md, PERMISSIONS.md, '
                      'а вместо срока отсечки у цели план целей. Заведи цикл заново командой init в новой папке '
                      'и перенеси туда опыт из старого OPYT.md командами opyt rabotaet и opyt ne-rabotaet.')
    return papka


def prochitat_cikl(papka: Path) -> dict:
    try:
        return json.loads(chitat(papka / 'cikl.json'))
    except json.JSONDecodeError:
        raise Oshibka('cikl.json не читается. Этот файл ведёт инструмент, руками его правит только человек.')


def otpechatok(put: Path):
    return hashlib.sha256(put.read_bytes()).hexdigest() if put.exists() else None


def otpechatok_pasporta(cikl: dict) -> str:
    pasport = {k: cikl.get(k) for k in PASPORT}
    return hashlib.sha256(json.dumps(pasport, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def obnovit_otpechatki(papka: Path, cikl: dict, fayly=OHRANYAEMYE) -> None:
    heshi = cikl.setdefault('heshi', {})
    for imya in fayly:
        heshi[imya] = otpechatok(papka / imya)
    heshi['pasport'] = otpechatok_pasporta(cikl)


def izmeneno_v_obhod(papka: Path, cikl: dict) -> list:
    """Что изменено без инструмента: имена файлов и «cikl.json»."""
    heshi = cikl.get('heshi', {})
    izmeneno = [imya for imya in OHRANYAEMYE if heshi.get(imya) != otpechatok(papka / imya)]
    if heshi.get('pasport') != otpechatok_pasporta(cikl):
        izmeneno.append('cikl.json')
    return izmeneno


# ---------- разделы ZHURNAL.md, GOALS.md и EXPERIENCE.md ----------

def _eto_punkt(stroka: str) -> bool:
    return bool(re.match(r'^(?:[-*+]|\d+[.)])\s+\S', stroka))


def granicy_razdela(stroki: list, zagolovok: str):
    nachalo = next((i for i, s in enumerate(stroki) if s.startswith('## ' + zagolovok)), None)
    if nachalo is None:
        return None, None
    konec = next((i for i in range(nachalo + 1, len(stroki)) if stroki[i].startswith('## ')), len(stroki))
    return nachalo, konec


def dopisat_v_razdel(put: Path, zagolovok: str, stroka: str) -> None:
    """Дописывает строку в конец раздела «## zagolovok…». Прежние строки не трогает."""
    stroki = chitat(put).split('\n') if put.exists() else []
    nachalo, konec = granicy_razdela(stroki, zagolovok)
    if nachalo is None:
        while stroki and not stroki[-1].strip():
            stroki.pop()
        stroki += ['', '## ' + zagolovok, '', stroka]
    else:
        mesto = konec
        while mesto > nachalo + 1 and not stroki[mesto - 1].strip():
            mesto -= 1
        novye = [stroka] if _eto_punkt(stroki[mesto - 1]) else ['', stroka]
        if mesto == konec and konec < len(stroki):
            novye.append('')
        stroki[mesto:mesto] = novye
    pisat(put, '\n'.join(stroki).rstrip('\n') + '\n')


def punkty_razdela(put: Path, zagolovok: str) -> list:
    if not put.exists():
        return []
    stroki = chitat(put).split('\n')
    nachalo, konec = granicy_razdela(stroki, zagolovok)
    if nachalo is None:
        return []
    return [s for s in stroki[nachalo + 1:konec] if _eto_punkt(s)]


def zamenit_punkty_razdela(put: Path, zagolovok: str, punkty: list) -> None:
    """Пункты раздела «## zagolovok» заменяются новыми. Текст раздела, который не пункт (подсказка), остаётся."""
    stroki = chitat(put).split('\n') if put.exists() else []
    nachalo, konec = granicy_razdela(stroki, zagolovok)
    if nachalo is None:
        while stroki and not stroki[-1].strip():
            stroki.pop()
        stroki += ['', '## ' + zagolovok]
        nachalo, konec = len(stroki) - 1, len(stroki)
    tekst = [s for s in stroki[nachalo + 1:konec] if s.strip() and not _eto_punkt(s)]
    telo = ['']
    for s in tekst:
        telo += [s, '']
    if punkty:
        telo += punkty + ['']
    stroki[nachalo + 1:konec] = telo
    pisat(put, '\n'.join(stroki).rstrip('\n') + '\n')


def obnovit_gipotezy(papka: Path, cikl: dict) -> None:
    """«Гипотезы в тестировании» в EXPERIENCE.md собирает инструмент: решения в работе, которые ждут сверки."""
    punkty = [f'- №{r["nomer"]} · {dmg(date.fromisoformat(r["data"]))} - {r["chto"]} - гипотеза: {r["gipoteza"]} '
              f'- сверить {dmg(date.fromisoformat(r["sverit"]))}'
              for r in cikl.get('resheniya', []) if zhdet_sverki(r) and r.get('deystvie') != 'snyat']
    zamenit_punkty_razdela(papka / 'EXPERIENCE.md', V_TESTE, punkty)


# ---------- шаблоны ----------

def shablon(imya: str) -> str:
    put = SHABLONY / imya
    if not put.exists():
        raise Oshibka(f'Нет шаблона {put}. Навык установлен не целиком: папка templates должна лежать рядом с tools.')
    return chitat(put)


def zapolnit(tekst: str, znacheniya: dict) -> str:
    """Подставляет значения в [скобки]. Незнакомые скобки оставляет как есть."""
    return re.sub(r'\[([^\[\]\n]+)\]', lambda m: znacheniya.get(m.group(1), m.group(0)), tekst)


# ---------- init ----------

def razobrat_zvenya(stroki, metrika: str, istochnik: str) -> list:
    """--zveno "название | какая цифра | где взять". Без звеньев цепочка состоит из итоговой цифры."""
    zvenya = []
    for stroka in stroki or []:
        chasti = [odna_stroka(x) for x in stroka.split('|')]
        if not chasti[0]:
            raise Oshibka('Пустое звено. Формат: --zveno "название | какая цифра | где её взять".')
        chasti += ['не задано'] * (3 - len(chasti))
        zvenya.append({'nazvanie': chasti[0], 'cifra': chasti[1] or 'не задано', 'gde': chasti[2] or 'не задано'})
    if not zvenya:
        zvenya.append({'nazvanie': 'итог', 'cifra': metrika, 'gde': istochnik})
    return zvenya


def tablica_zvenev(zvenya: list) -> str:
    stroki = ['| № | Звено | Какая цифра | Где взять |', '|---|---|---|---|']
    stroki += [f'| {n} | {v_tablicu(z["nazvanie"])} | {v_tablicu(z["cifra"])} | {v_tablicu(z["gde"])} |'
               for n, z in enumerate(zvenya, 1)]
    if len(zvenya) == 1:
        stroki += ['', '_В цепочке пока 1 звено. Назовите шаги, из которых складывается итоговая цифра: '
                       'по ним цикл сравнивает свою воронку с воронкой тех, кто уже достиг такого результата._']
    return '\n'.join(stroki)


def razobrat_prava(stroki) -> dict:
    """--prava "vykladka=sam". Остальные строки берут значение по умолчанию."""
    prava = {kod: opisanie[1] for kod, opisanie in DEYSTVIYA.items()}
    for stroka in stroki or []:
        kod, _, znachenie = (x.strip() for x in stroka.partition('='))
        proverit_pravo(kod, znachenie)
        prava[kod] = znachenie
    return prava


def proverit_pravo(kod: str, znachenie: str) -> None:
    if kod not in DEYSTVIYA:
        raise Oshibka(f'Нет вида действия «{kod}». Есть: {", ".join(DEYSTVIYA)}.')
    if znachenie not in ZNACHENIYA_PRAV:
        raise Oshibka(f'Нет значения «{znachenie}». Есть: {", ".join(ZNACHENIYA_PRAV)}.')
    if not DEYSTVIYA[kod][2] and znachenie != DEYSTVIYA[kod][1]:
        raise Oshibka(f'Строка «{DEYSTVIYA[kod][0]}» не меняется: всегда «{ZNACHENIYA_PRAV[DEYSTVIYA[kod][1]]}». '
                      'Это предел, который человеку расширять не предлагается.')


def tekst_prava_md(cikl: dict) -> str:
    prava = cikl.get('prava', {})
    stroki = ['| Действие | Код | Значение | Можно менять |', '|---|---|---|---|']
    for kod, (nazvanie, po_umolchaniyu, menyaetsya) in DEYSTVIYA.items():
        znachenie = prava.get(kod, po_umolchaniyu)
        slovami = ZNACHENIYA_PRAV[znachenie]
        if kod == 'traty' and znachenie == 'sam':
            slovami += f' до лимита {fmt(cikl.get("limit_trat", 0))}, сверх - после "да"'
        stroki.append(f'| {nazvanie} | `{kod}` | {slovami} (`{znachenie}`) | '
                      f'{"да" if menyaetsya else "не меняется"} |')
    istoriya = [f'- {dmg(date.fromisoformat(z["data"]))} - {z["chto"]}' for z in cikl.get('istoriya_prav', [])]
    return zapolnit(shablon('PERMISSIONS.md'), {
        'таблица прав': '\n'.join(stroki),
        'лимит трат': fmt(cikl.get('limit_trat', 0)),
        'история прав': '\n'.join(istoriya) or '_Изменений не было._',
    })


def cmd_init(a) -> int:
    if not a.papka:
        raise Oshibka('Нужен параметр --papka: путь к новой папке цикла.')
    papka = Path(a.papka).expanduser().resolve()
    if papka.exists() and (not papka.is_dir() or any(papka.iterdir())):
        raise Oshibka(f'Папка {papka} уже есть и не пуста. Существующий цикл не перезаписывается: '
                      'выбери другую папку.')
    segodnya = a.data or date.today()
    if a.cel <= 0:
        raise Oshibka('Цель должна быть числом больше 0.')
    if a.potolok < 1:
        raise Oshibka('Потолок - целое число от 1: сколько единиц работы в день можно взять самое большее.')
    if a.shag <= 0:
        raise Oshibka('Шаг плана целей - число больше 0: на сколько выше следующая цель, когда эта взята. '
                      'Конверсия 10%, цель 11% - шаг 1: дальше 12%, 13%.')
    if a.maksimum is not None and a.maksimum < a.cel:
        raise Oshibka('Верхняя граница шкалы не может быть меньше цели.')
    if a.limit_trat < 0:
        raise Oshibka('Лимит трат в день не может быть меньше 0.')
    if a.srok_bez_cifry < 1:
        raise Oshibka('Срок без цифры - целое число дней от 1.')
    teksty = {k: odna_stroka(getattr(a, k)) for k in
              ('napravlenie', 'rol', 'metrika', 'edinica', 'istochnik',
               'auditoriya', 'ispolniteli', 'vremya', 'kuda_itog', 'svedeniya', 'porog', 'chuzhoy_opyt')}
    for k in ('napravlenie', 'rol', 'metrika', 'edinica', 'istochnik'):
        if not teksty[k]:
            raise Oshibka(f'Параметр --{k} пустой: без него цикл не создаётся.')
    cel = akkuratno(a.cel)
    shag = akkuratno(a.shag)
    maksimum = akkuratno(a.maksimum)
    zvenya = razobrat_zvenya(a.zveno, teksty['metrika'], teksty['istochnik'])
    cikl = {
        'versiya': 3,
        'sozdan': segodnya.isoformat(),
        'napravlenie': teksty['napravlenie'],
        'auditoriya': teksty['auditoriya'],
        'rol': teksty['rol'],
        'metrika': teksty['metrika'],
        'cel': cel,
        'cel_cheloveka': cel,
        'maksimum': maksimum,
        'edinica': teksty['edinica'],
        'potolok': a.potolok,
        'istochnik': teksty['istochnik'],
        'shag': shag,
        'zvenya': zvenya,
        'porog': teksty['porog'],
        'srok_bez_cifry': a.srok_bez_cifry,
        'prava': razobrat_prava(a.prava),
        'limit_trat': akkuratno(a.limit_trat),
        'ispolniteli': teksty['ispolniteli'],
        'svedeniya': teksty['svedeniya'],
        'chuzhoy_opyt': teksty['chuzhoy_opyt'],
        'vremya': teksty['vremya'],
        'kuda_itog': teksty['kuda_itog'],
        'istoriya_celey': [{'data': segodnya.isoformat(), 'cel': cel, 'prichina': 'начальная цель, поставил человек'}],
        'istoriya_prav': [],
        'istoriya_plana': [],
        'resheniya': [],
        'otricatelnyy': [],
        'polozhitelnyy': [],
        'ne_prinyato': [],
        'predlozheniya': [],
        'pravki': [],
        'heshi': {},
    }
    znacheniya = {
        'направление': teksty['napravlenie'],
        'аудитория': teksty['auditoriya'] or 'те, кто назван в направлении',
        'роль': teksty['rol'],
        'что меряем': teksty['metrika'],
        'цель': fmt(cel),
        'единица': teksty['edinica'],
        'потолок': str(a.potolok),
        'источник': teksty['istochnik'],
        'план целей': plan_celey(cel, shag, maksimum),
        'шаг': fmt(shag),
        'исполнители': teksty['ispolniteli'],
        'время запуска': teksty['vremya'],
        'куда слать итог': teksty['kuda_itog'],
        'сведения о деле': teksty['svedeniya'],
        'верхняя граница': fmt(maksimum) if maksimum is not None else 'нет',
        'цепочка': tablica_zvenev(zvenya),
        'источники цифр': '\n'.join(['| № звена | Где взять цифру и какой командой |', '|---|---|']
                                    + [f'| {n} | {v_tablicu(z["gde"])} |' for n, z in enumerate(zvenya, 1)]),
        'чужой опыт': teksty['chuzhoy_opyt'],
        'порог': teksty['porog'],
        'срок без цифры': str(a.srok_bez_cifry),
        'папка цикла': str(papka),
        'инструмент': 'python3 ' + shlex.quote(str(Path(__file__).resolve())),
        'навык': str(NAVYK),
        'дата': dmg(segodnya),
    }
    iz_shablonov = ('AGENT.md', 'GOALS.md', 'THINKING.md', 'EXPERIENCE.md', 'TOOLS.md', ZHURNAL,
                    'OT-CHELOVEKA.md', 'PREDLOZHENIYA.md')
    gotovye = {imya: zapolnit(shablon(imya), znacheniya) for imya in iz_shablonov}
    gotovye['PERMISSIONS.md'] = tekst_prava_md(cikl)
    shablon('PLAN.md')  # проверяем заранее: он понадобится команде den

    gotovye[SPISOK_AGENTOV] = zapolnit(shablon('SPISOK.md'), znacheniya)
    gotovye['podchinennye/ispolnitel.md'] = zapolnit(shablon('PODCHINENNYY.md'), znacheniya)
    for imya in ('', 'zamery', 'den', 'podchinennye'):
        sozdat_papku(papka / imya)
    for imya, tekst in gotovye.items():
        pisat(papka / imya, tekst)
    pisat(papka / 'zamery' / 'ryad.jsonl', '')
    obnovit_otpechatki(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Цикл создан: {papka}')
    print('  5 опор: GOALS.md (цель), THINKING.md (способ думать), EXPERIENCE.md (опыт), '
          'TOOLS.md (инструменты), PERMISSIONS.md (полномочия)')
    print('  AGENT.md, ZHURNAL.md, zamery/ryad.jsonl, cikl.json, PREDLOZHENIYA.md')
    print('  OT-CHELOVEKA.md - файл для человека: ответы циклу, «да №N», отметки о сделанном, постоянные правила')
    print(f'  {SPISOK_AGENTOV} - агенты, которыми управляет цикл; podchinennye/ispolnitel.md - постоянная часть '
          'задания исполнителя: дополни её при настройке')
    print(f'Цель: {fmt(cel)} - {teksty["metrika"]}. План целей: {plan_celey(cel, shag, maksimum)}, шаг {fmt(shag)}.')
    print('Дальше: первый опыт со слов человека (opyt rabotaet, opyt ne-rabotaet), '
          'первый замер (zamer), первый день (den).')
    return 0


# ---------- замеры и табло ----------

def prochitat_ryad(papka: Path, imya: str = 'ryad.jsonl') -> list:
    put = papka / 'zamery' / imya
    stroki = []
    if put.exists():
        for nomer, s in enumerate(chitat(put).splitlines(), 1):
            if not s.strip():
                continue
            try:
                stroki.append(json.loads(s))
            except json.JSONDecodeError:
                raise Oshibka(f'zamery/{imya}, строка {nomer}: не читается. '
                              'Ряд пишет только инструмент, руками его не правят.')
    return stroki


def po_dnyam(stroki: list) -> dict:
    """Последняя запись за день главная: исправление перекрывает прежнюю строку."""
    return {s['data']: s for s in stroki}


def cmd_zamer(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    den = a.data or (date.today() - timedelta(days=1))
    if den > date.today():
        raise Oshibka(f'Замер за {dmg(den)} - это будущий день. Записывается только то, что уже случилось.')
    if a.net_dannyh == (a.znachenie is not None):
        raise Oshibka('Укажи либо --znachenie X, если цифра известна, '
                      'либо --net-dannyh, если источник не ответил. Неизвестно - это «нет данных», а не 0.')
    if a.znachenie is not None and a.znachenie < 0:
        raise Oshibka('Цифра не может быть меньше 0.')
    znachenie = None if a.net_dannyh else akkuratno(a.znachenie)
    imya, chto_eto, istochnik = 'ryad.jsonl', 'Замер', cikl.get('istochnik', '')
    if a.zveno is not None:
        zvenya = cikl.get('zvenya', [])
        if not 1 <= a.zveno <= len(zvenya):
            raise Oshibka(f'Звена №{a.zveno} в цепочке нет. В THINKING.md звеньев - {len(zvenya)}.')
        zveno = zvenya[a.zveno - 1]
        imya, chto_eto, istochnik = f'zveno-{a.zveno}.jsonl', f'Замер звена №{a.zveno} «{zveno["nazvanie"]}»', zveno['gde']
    stroki = prochitat_ryad(papka, imya)
    prezhnyaya = po_dnyam(stroki).get(den.isoformat())
    if prezhnyaya is not None and not a.ispravit:
        raise Oshibka(f'{chto_eto} за {dm(den)} уже записан: {fmt(prezhnyaya.get("znachenie"))}. '
                      'Вторая запись за тот же день отклонена. Если цифра в источнике изменилась, '
                      'добавь --ispravit: новая строка допишется с пометкой, старая останется в ряду.')
    stroka = {
        'data': den.isoformat(),
        'znachenie': znachenie,
        'istochnik': odna_stroka(a.istochnik) or istochnik,
        'zapisano': seychas().isoformat(timespec='seconds'),
    }
    if prezhnyaya is not None:
        stroka['ispravlenie'] = True
        stroka['bylo'] = prezhnyaya.get('znachenie')
    dopisat_stroku(papka / 'zamery' / imya, json.dumps(stroka, ensure_ascii=False))
    if prezhnyaya is not None:
        print(f'{chto_eto} за {dm(den)} исправлен: было {fmt(prezhnyaya.get("znachenie"))}, стало {fmt(znachenie)}. '
              'Прежняя строка осталась в ряду.')
    else:
        print(f'{chto_eto} за {dm(den)} записан: {fmt(znachenie)}.')
    return 0


def sleduyushchaya_cel(cel, shag, maksimum=None):
    """План целей: взял цель - следующая на шаг выше, но не выше верхней границы шкалы."""
    novaya = round(cel + shag, 6)
    if maksimum is not None:
        novaya = min(novaya, maksimum)
    return akkuratno(novaya)


def plan_celey(cel, shag, maksimum=None, shagov=3) -> str:
    """«11 → 12 → 13 → …»: цель сейчас и следующие по плану."""
    cepochka = [akkuratno(cel)]
    while len(cepochka) < shagov:
        sleduyushchaya = sleduyushchaya_cel(cepochka[-1], shag, maksimum)
        if sleduyushchaya <= cepochka[-1]:
            break
        cepochka.append(sleduyushchaya)
    v_granicu = maksimum is not None and cepochka[-1] >= maksimum
    return ' → '.join(fmt(c) for c in cepochka) + ('' if v_granicu else ' → …')


def stroka_plana(cikl: dict) -> str:
    return (f'- План целей: {plan_celey(cikl["cel"], cikl["shag"], cikl.get("maksimum"))}, '
            f'шаг **{fmt(cikl["shag"])}**')


def obnovit_cel_v_md(papka: Path, cikl: dict) -> None:
    """В GOALS.md цель сейчас и план целей всегда совпадают с cikl.json: их пишет только инструмент."""
    zamenit_stroku_cel_md(papka, '- Цель сейчас: ', f'- Цель сейчас: **{fmt(cikl["cel"])}**', 'Цель сейчас')
    zamenit_stroku_cel_md(papka, '- План целей: ', stroka_plana(cikl), 'Цель сейчас')


def poschitat_tablo(cikl: dict, stroki: list, segodnya: date) -> dict:
    dni = po_dnyam(stroki)

    def znachenie(den: date):
        s = dni.get(den.isoformat())
        return None if s is None else s.get('znachenie')

    vchera = segodnya - timedelta(days=1)
    okno = [znachenie(segodnya - timedelta(days=i)) for i in range(1, DNEY_V_OKNE + 1)]
    izvestnye = [v for v in okno if v is not None]
    srednee = sum(izvestnye) / len(izvestnye) if izvestnye else None
    kratko = [v for v in okno[:DNEY_DOSTIZHENIYA] if v is not None]
    srednee_kratko = sum(kratko) / len(kratko) if kratko else None
    proshlye = [(s['znachenie'], s['data']) for s in dni.values()
                if s.get('znachenie') is not None and s['data'] < segodnya.isoformat()]
    luchshiy = max(proshlye) if proshlye else None
    cel = cikl['cel']
    sleduyushchaya = sleduyushchaya_cel(cel, cikl['shag'], cikl.get('maksimum'))
    dostignuta = len(kratko) == DNEY_DOSTIZHENIYA and srednee_kratko >= cel
    predlozhenie = None
    na_granice = False
    if dostignuta:
        if sleduyushchaya > cel:
            predlozhenie = sleduyushchaya
        else:
            na_granice = True
    istoriya = cikl.get('istoriya_celey') or []
    cel_s = date.fromisoformat(istoriya[-1]['data'] if istoriya else cikl.get('sozdan', segodnya.isoformat()))
    return {
        'segodnya': segodnya, 'vchera_data': vchera, 'vchera': znachenie(vchera),
        'srednee': srednee, 'izvestno': len(izvestnye),
        'srednee_kratko': srednee_kratko, 'izvestno_kratko': len(kratko),
        'luchshiy': luchshiy[0] if luchshiy else None,
        'luchshiy_data': date.fromisoformat(luchshiy[1]) if luchshiy else None,
        'cel': cel, 'cel_cheloveka': cikl.get('cel_cheloveka', cel), 'sleduyushchaya': sleduyushchaya,
        'dostignuta': dostignuta, 'novaya': predlozhenie, 'na_granice': na_granice,
        'cel_s': cel_s, 'cel_stoit': max((segodnya - cel_s).days, 0),
    }


def cmd_tablo(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    t = poschitat_tablo(cikl, prochitat_ryad(papka), segodnya)
    cel = t['cel']

    def s_procentom(znachenie):
        p = procent(znachenie, cel)
        return fmt(znachenie) + (f' - {p}' if p else '')

    print(f'Табло на {dmg(segodnya)} - {cikl["metrika"]}')
    stroka_celi = f'Цель: {fmt(cel)}'
    if t['cel_cheloveka'] != cel:
        stroka_celi += f' (человек ставил {fmt(t["cel_cheloveka"])}, цель поднята по плану целей)'
    print(stroka_celi)
    print(f'Цель {fmt(cel)} стоит с {dm(t["cel_s"])}: {t["cel_stoit"]} дн. '
          f'План целей: {plan_celey(cel, cikl["shag"], cikl.get("maksimum"))}, шаг {fmt(cikl["shag"])}.')
    print(f'Вчера ({dm(t["vchera_data"])}): {s_procentom(t["vchera"])}')
    srednee_kratko = None if t['srednee_kratko'] is None else round(t['srednee_kratko'], 2)
    print(f'Среднее за {DNEY_DOSTIZHENIYA} дня: {s_procentom(srednee_kratko)} '
          f'(известно {t["izvestno_kratko"]} из {DNEY_DOSTIZHENIYA}) - по нему цель считается взятой')
    srednee = None if t['srednee'] is None else round(t['srednee'], 2)
    print(f'Среднее за {DNEY_V_OKNE} дней: {s_procentom(srednee)} (известно {t["izvestno"]} из {DNEY_V_OKNE})')
    if t['luchshiy'] is None:
        print('Лучший день: нет данных')
    else:
        print(f'Лучший день: {fmt(t["luchshiy"])} ({dm(t["luchshiy_data"])})')

    zvenya = cikl.get('zvenya', [])
    if len(zvenya) > 1:
        print(f'Звенья цепочки, последний замер и среднее за {DNEY_V_OKNE} дней:')
        for n, zveno in enumerate(zvenya, 1):
            dni_zvena = po_dnyam(prochitat_ryad(papka, f'zveno-{n}.jsonl'))
            zamery = [z for z in dni_zvena.values() if z['data'] < segodnya.isoformat()]
            if not zamery:
                print(f'  {n}. {zveno["nazvanie"]} - {zveno["cifra"]}: замера нет')
                continue
            posledniy = max(zamery, key=lambda z: z['data'])
            okno = [dni_zvena.get((segodnya - timedelta(days=i)).isoformat(), {}).get('znachenie')
                    for i in range(1, DNEY_V_OKNE + 1)]
            izvestnye = [v for v in okno if v is not None]
            srednee_zvena = fmt(round(sum(izvestnye) / len(izvestnye), 2)) if izvestnye else 'нет данных'
            print(f'  {n}. {zveno["nazvanie"]} - {zveno["cifra"]}: {fmt(posledniy.get("znachenie"))} '
                  f'({dm(date.fromisoformat(posledniy["data"]))}), среднее за {DNEY_V_OKNE} дней {srednee_zvena} '
                  f'(известно {len(izvestnye)} из {DNEY_V_OKNE})')

    k_sverke = [r for r in cikl.get('resheniya', [])
                if zhdet_sverki(r) and r['sverit'] <= segodnya.isoformat()]
    if k_sverke:
        print('Сегодня сверить: ' + ', '.join(
            f'№{r["nomer"]} (срок {dm(date.fromisoformat(r["sverit"]))})' for r in k_sverke))

    if t['novaya'] is not None:
        print(f'Цель взята: среднее за {DNEY_DOSTIZHENIYA} дня {fmt(srednee_kratko)} не ниже цели {fmt(cel)}.')
        print(f'План целей: следующая цель {fmt(t["novaya"])} (цель {fmt(cel)} + шаг {fmt(cikl["shag"])}'
              + (f', не выше границы {fmt(cikl["maksimum"])}' if cikl.get('maksimum') is not None else '') + ').')
    elif t['na_granice']:
        print(f'Цель взята, но она уже на верхней границе шкалы ({fmt(cikl.get("maksimum"))}). '
              'Выше поднять нельзя: держать уровень или сменить показатель, решает человек.')
    elif t['izvestno_kratko'] < DNEY_DOSTIZHENIYA and t['srednee_kratko'] is not None and t['srednee_kratko'] >= cel:
        print(f'Среднее не ниже цели, но замеров {t["izvestno_kratko"]} из {DNEY_DOSTIZHENIYA}: '
              f'цель считается взятой, когда замер есть за каждый из {DNEY_DOSTIZHENIYA} последних дней.')

    if not a.primenit:
        if t['novaya'] is not None:
            print('Записать следующую цель: та же команда с --primenit.')
        return 0
    if t['novaya'] is None:
        print('Следующая цель не записана: цель ещё не взята. Вниз цель инструментом не меняется.')
        return 0
    pravo = cikl.get('prava', {}).get('podnyat_cel', DEYSTVIYA['podnyat_cel'][1])
    if pravo in ('posle_da', 'nikogda'):
        print(f'Следующая цель не записана: поднять цель по PERMISSIONS.md - «{ZNACHENIYA_PRAV[pravo]}». '
              f'Напиши об этом в итоге дня. Цель поднимет человек: cel --novaya {fmt(t["novaya"])} --prichina "…".')
        return 0
    izmeneno = [x for x in izmeneno_v_obhod(papka, cikl) if x in ('GOALS.md', 'cikl.json')]
    if izmeneno:
        raise Oshibka(f'{", ".join(izmeneno)}: изменено в обход инструмента, цель не трогаю. '
                      'Сначала человек смотрит правку и подтверждает её командой podtverdit.')
    novaya = t['novaya']
    prichina = (f'план целей: среднее за {DNEY_DOSTIZHENIYA} дня {fmt(srednee_kratko)} не ниже цели {fmt(cel)}, '
                f'шаг {fmt(cikl["shag"])}')
    cikl['cel'] = novaya
    cikl.setdefault('istoriya_celey', []).append(
        {'data': segodnya.isoformat(), 'cel': novaya, 'bylo': cel, 'prichina': prichina, 'rezhim': pravo})
    obnovit_cel_v_md(papka, cikl)
    dopisat_v_razdel(papka / 'GOALS.md', 'История целей',
                     f'- {dmg(segodnya)} - {fmt(novaya)} - было {fmt(cel)}, {prichina}')
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - цель поднята: {fmt(cel)} → {fmt(novaya)} ({prichina})')
    obnovit_otpechatki(papka, cikl, fayly=('GOALS.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Следующая цель записана: {fmt(cel)} → {fmt(novaya)}. Обновлены cikl.json, GOALS.md и журнал в ZHURNAL.md.')
    return 0


# ---------- день и задачи ----------

def papka_dnya(papka: Path, den: date) -> Path:
    return papka / 'den' / den.isoformat()


def zagruzit_den(papka: Path, den: date):
    put = papka_dnya(papka, den) / 'zadachi.json'
    if not put.exists():
        raise Oshibka(f'День {dmg(den)} не заведён. Сначала команда den, потом задачи.')
    return put, json.loads(chitat(put))


def schet(zadachi: list) -> dict:
    statusy = [z['status'] for z in zadachi]
    return {
        'vzyato': len(statusy),
        'ne_nachato': statusy.count('vzyata'),
        'v_rabote': statusy.count('v_rabote'),
        'na_priemke': statusy.count('na_priemke'),
        'vozvrat': statusy.count('vozvrat'),
        'gotovo': statusy.count('gotovo'),
        'otkryto': sum(1 for s in statusy if s in OTKRYTYE),
        'zhdut': statusy.count('zhdet_cheloveka'),
        'snyato': statusy.count('snyata'),
    }


def poslednyaya_zametka(zadacha: dict) -> str:
    return next((h['zametka'] for h in reversed(zadacha['istoriya']) if h.get('zametka')), '')


def sobrat_zadachi_md(papka: Path, den: date, dannye: dict) -> None:
    zadachi = dannye['zadachi']
    s = schet(zadachi)
    stroki = [
        f'# Задачи дня {dmg(den)}',
        '',
        f'Потолок дня: до {dannye["potolok"]} {dannye["edinica"]}. Взято {s["vzyato"]}: не начато {s["ne_nachato"]}, '
        f'в работе {s["v_rabote"]}, на приёмке {s["na_priemke"]}, возврат {s["vozvrat"]}, готово {s["gotovo"]}, '
        f'ждут человека {s["zhdut"]}, снято {s["snyato"]}. Обновлено {seychas().strftime("%H:%M")}',
        '',
        '| № | Что | Почему | Исполнитель | Статус | Где лежит |',
        '|---|---|---|---|---|---|',
    ]
    for z in zadachi:
        status = STATUSY[z['status']]
        zametka = poslednyaya_zametka(z)
        if zametka and z['status'] != 'vzyata':
            status += f': {obrezat(zametka)}'
        pochemu = z['pochemu'] + (f' (решение №{z["reshenie"]})' if z.get('reshenie') else '')
        stroki.append(f'| {z["nomer"]} | {v_tablicu(z["chto"])} | {v_tablicu(pochemu)} | '
                      f'{v_tablicu(z["ispolnitel"])} | {v_tablicu(status)} | {v_tablicu(z.get("gde", ""))} |')
    if not zadachi:
        stroki += ['', 'Задач пока нет.']
    stroki += ['', '_Файл собирает инструмент из zadachi.json. Руками не править: '
                   'статус меняется командой `zadacha status`. Длинная заметка здесь обрезана, '
                   'целиком она лежит в zadachi.json._', '']
    pisat(papka_dnya(papka, den) / 'ZADACHI.md', '\n'.join(stroki))


def cmd_den(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    den = a.data or date.today()
    segodnya = date.today()
    if not a.siloy and den != segodnya:
        raise Oshibka(f'День {dmg(den)} - не сегодня. Круг заводится на текущий день. '
                      'Для проверок на других датах есть --siloy.')
    mesto = papka_dnya(papka, den)
    tekst_plana = zapolnit(shablon('PLAN.md'), {
        'дата': dmg(den), 'что меряем': cikl['metrika'], 'цель': fmt(cikl['cel']),
        'потолок': str(cikl['potolok']), 'единица': cikl['edinica'],
    })
    sozdat_papku(papka / 'den')
    posle_itoga = posle_poslednego_itoga(papka, cikl, den)
    try:
        mesto.mkdir()
        os.chmod(mesto, 0o755)
    except FileExistsError:
        soobshit(f'День {dmg(den)} уже заведён: в день - 1 круг. '
                 'Сегодня круг уже идёт или прошёл, новый не начинай.')
        return 1
    pisat(mesto / 'PLAN.md', tekst_plana)
    sozdat_papku(mesto / 'gotovoe')
    dannye = {'data': den.isoformat(), 'potolok': cikl['potolok'], 'edinica': cikl['edinica'],
              'zaveden': seychas().isoformat(timespec='seconds'), 'itog_zapisan': False,
              'ot_cheloveka': otpechatok(papka / 'OT-CHELOVEKA.md'), 'zadachi': []}
    pisat_json(mesto / 'zadachi.json', dannye)
    sobrat_zadachi_md(papka, den, dannye)
    print(f'День {dmg(den)} заведён: {mesto}')
    print(f'  PLAN.md - ответы на {VOPROSOV_V_PLANE} вопросов пишет цикл: без них решение и итог не запишутся. ZADACHI.md - собирает инструмент. gotovoe/ - сюда исполнители кладут готовое. '
          f'Потолок: до {cikl["potolok"]} {cikl["edinica"]}, потолок - не норма.')
    if posle_itoga:
        print('После последнего итога изменено (в итог дня это ещё не попало):')
        for stroka in posle_itoga:
            print(f'  {stroka}')
        print('Перенеси это в план дня и в итог: человек должен увидеть, что это учтено.')
    return 0


def cmd_zadacha(a) -> int:
    papka = papka_cikla(a)
    den = a.data or date.today()
    put, dannye = zagruzit_den(papka, den)
    zadachi = dannye['zadachi']
    metka = seychas().isoformat(timespec='seconds')

    if a.deystvie == 'vzyat':
        chto, pochemu = odna_stroka(a.chto), odna_stroka(a.pochemu)
        if not chto:
            raise Oshibka('Параметр --chto пустой: что именно берём в работу?')
        if len(pochemu) < 10:
            raise Oshibka('Параметр --pochemu обязателен: почему эта единица работы ведёт к цели. '
                          'Пары слов мало.')
        cikl = prochitat_cikl(papka)
        reshenie = next((r for r in cikl.get('resheniya', []) if r['nomer'] == a.reshenie), None)
        if reshenie is None:
            raise Oshibka(f'Решения №{a.reshenie} в журнале нет. Сначала запиши решение командой reshenie, '
                          'потом бери по нему задачу.')
        proverit_ne_v_obhod(papka, cikl)
        if reshenie.get('otkaz'):
            raise Oshibka(f'По решению №{a.reshenie} человек ответил «нет». Задачи по нему не берутся.')
        if reshenie.get('itog') == 'net':
            raise Oshibka(f'Решение №{a.reshenie} сверено с итогом ❌: способ не сработал. Задачи по нему не берутся.')
        if reshenie.get('deystvie') == 'snyat':
            raise Oshibka(f'Решение №{a.reshenie} - снять то, что не работает. По нему нечего производить: '
                          'задачи не берутся.')
        if zhdet_da(reshenie):
            raise Oshibka(f'Решение №{a.reshenie} ждёт «да» человека ({DEYSTVIYA[reshenie["deystvie"]][0]}). '
                          'Пока ответа нет, задачи по нему брать нельзя.')
        if len(zadachi) >= dannye['potolok']:
            raise Oshibka(f'Потолок дня - {dannye["potolok"]} {dannye["edinica"]}, взято уже {len(zadachi)}. '
                          'Сверх потолка задача не заводится. Снятая задача место не освобождает.')
        nomer = len(zadachi) + 1
        zadachi.append({
            'nomer': nomer, 'chto': chto, 'pochemu': pochemu, 'reshenie': a.reshenie,
            'ispolnitel': odna_stroka(a.ispolnitel) or 'не назначен',
            'status': 'vzyata', 'gde': '',
            'istoriya': [{'vremya': metka, 'status': 'vzyata', 'zametka': ''}],
        })
        pisat_json(put, dannye)
        sobrat_zadachi_md(papka, den, dannye)
        print(f'Задача №{nomer} взята: {chto}. Взято {nomer} из {dannye["potolok"]}.')
        return 0

    zadacha = next((z for z in zadachi if z['nomer'] == a.nomer), None)
    if zadacha is None:
        raise Oshibka(f'Задачи №{a.nomer} в дне {dmg(den)} нет.')
    prezhniy, novyy, zametka = zadacha['status'], a.status, odna_stroka(a.zametka)
    if prezhniy in ('gotovo', 'snyata'):
        raise Oshibka(f'Задача №{a.nomer} закрыта со статусом «{STATUSY[prezhniy]}»: закрытая задача не меняется.')
    if novyy in NUZHNA_ZAMETKA and not zametka:
        raise Oshibka(f'Статус «{STATUSY[novyy]}» ставится только с причиной: добавь --zametka.')
    if prezhniy == 'zhdet_cheloveka' and not zametka:
        raise Oshibka('Задача ждёт человека. Дальше она идёт только после его решения: '
                      'запиши это решение в --zametka.')
    if novyy == 'vozvrat' and prezhniy != 'na_priemke':
        raise Oshibka('Возврат ставит проверяющий, поэтому задача сначала должна быть на приёмке.')
    if novyy == 'gotovo' and prezhniy not in ('na_priemke', 'zhdet_cheloveka'):
        raise Oshibka('«Готово» ставится только после приёмки: принимает не тот, кто делал. '
                      'Сначала статус na_priemke.')
    if novyy == prezhniy and not zametka:
        raise Oshibka(f'У задачи №{a.nomer} уже статус «{STATUSY[prezhniy]}». '
                      'Повторить статус можно только с новой заметкой о ходе работы.')
    soobshenie = ''
    if novyy == 'vozvrat' and any(h['status'] == 'vozvrat' for h in zadacha['istoriya']):
        novyy = 'zhdet_cheloveka'
        zametka = f'второй возврат подряд: {zametka}'
        soobshenie = ' Это второй возврат подряд: третьей попытки нет, задача ушла человеку.'
    zadacha['status'] = novyy
    zadacha['istoriya'].append({'vremya': metka, 'status': novyy, 'zametka': zametka})
    if odna_stroka(a.gde):
        zadacha['gde'] = odna_stroka(a.gde)   # место результата хранится отдельно, заметки его не затирают
    pisat_json(put, dannye)
    sobrat_zadachi_md(papka, den, dannye)
    print(f'Задача №{a.nomer}: {STATUSY[prezhniy]} → {STATUSY[novyy]}.{soobshenie}')
    return 0


def cmd_otkryto(a) -> int:
    papka = papka_cikla(a)
    den = a.data or date.today()
    _, dannye = zagruzit_den(papka, den)
    otkrytye = [z for z in dannye['zadachi'] if z['status'] in OTKRYTYE]
    print(f'Круг {dm(den)}: {ne_zakryto(len(otkrytye))}.')
    for z in otkrytye:
        proshlo = int((seychas() - datetime.fromisoformat(z['istoriya'][-1]['vremya'])).total_seconds() // 60)
        molchit = f' - молчит {proshlo} мин, проверь исполнителя' if proshlo > MOLCHIT_MINUT else ''
        print(f'  №{z["nomer"]} {STATUSY[z["status"]]} - {z["chto"]} ({z["ispolnitel"]}){molchit}')
    return 1 if otkrytye else 0


def izmeneniya_cikla(cikl: dict) -> list:
    """Все смены цели, плана целей, полномочий и ответы человека: пары (запись, текст для человека)."""
    spisok = [(z, f'цель: {fmt(z["bylo"])} → {fmt(z["cel"])} - {z["prichina"]}; источник: '
                  f'{z.get("istochnik") or "план целей"}')
              for z in cikl.get('istoriya_celey', []) if 'bylo' in z]
    spisok += [(z, f'план целей: шаг {fmt(z["bylo"])} → {fmt(z["shag"])} - '
                   f'{z["prichina"]}; источник: {z.get("istochnik", "разговор")}')
               for z in cikl.get('istoriya_plana', [])]
    spisok += [(z, f'полномочия: {z["chto"]}; источник: {z.get("istochnik", "разговор")}')
               for z in cikl.get('istoriya_prav', [])]
    for r in cikl.get('resheniya', []):
        for klyuch, slovo in (('da', 'да'), ('otkaz', 'нет')):
            if r.get(klyuch):
                spisok.append((r[klyuch], f'«{slovo}» на решение №{r["nomer"]} «{r["chto"]}»; '
                                          f'источник: {r[klyuch]["istochnik"]}'))
    spisok += [(z, f'подтверждена правка ({", ".join(z["izmeneno"])}): {z["prichina"]}; '
                   f'источник: {z.get("istochnik", "разговор")}')
               for z in cikl.get('pravki', [])]
    return spisok


def posle_poslednego_itoga(papka: Path, cikl: dict, segodnya: date) -> list:
    """Изменения, которые ещё не попали ни в 1 итог дня и сделаны вне идущего круга."""
    if krug_idet(papka, segodnya):
        return []   # идёт круг: всё, что в нём изменено, покажет сегодняшний итог
    return [f'{dm(date.fromisoformat(zapis["data"]))} - {tekst}' for zapis, tekst in izmeneniya_cikla(cikl)
            if 'v_itoge' not in zapis and zapis['data'] <= segodnya.isoformat()]


def napechatat_posle_itoga(papka: Path, cikl: dict, segodnya: date) -> None:
    izmeneno = posle_poslednego_itoga(papka, cikl, segodnya)
    if izmeneno:
        print('После последнего итога изменено (в итог дня это ещё не попало):')
        for stroka in izmeneno:
            print(f'  {stroka}')
        print('Если человек этого не говорил и не писал, это повод остановить цикл.')


def cmd_itog(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    den = a.data or date.today()
    put, dannye = zagruzit_den(papka, den)
    proverit_plan(papka, den, 'Итог дня')
    den_iso = den.isoformat()
    zadachi = dannye['zadachi']
    s = schet(zadachi)
    t = poschitat_tablo(cikl, prochitat_ryad(papka), den)
    cel = cikl['cel']
    nakanune = fmt(t['vchera'])
    korotko = (f'готово {s["gotovo"]} из {s["vzyato"]} взятых (потолок {dannye["potolok"]}); '
               f'снято {s["snyato"]}, ждут человека {s["zhdut"]}; '
               f'цифра накануне {nakanune} из цели {fmt(cel)}')
    if s['otkryto']:
        korotko += f'; не закрыто {s["otkryto"]}'
    srednee = None if t['srednee'] is None else round(t['srednee'], 2)
    srednee_kratko = None if t['srednee_kratko'] is None else round(t['srednee_kratko'], 2)
    fayl_cheloveka_izmenen = (dannye.get('ot_cheloveka_izmenen')
                              or ('ot_cheloveka' in dannye
                                  and dannye['ot_cheloveka'] != otpechatok(papka / 'OT-CHELOVEKA.md')))
    dannye['ot_cheloveka_izmenen'] = bool(fayl_cheloveka_izmenen)
    stroki = [
        f'# Итог дня {dmg(den)}',
        '',
        f'- Готово {s["gotovo"]} из {s["vzyato"]} взятых, потолок {dannye["potolok"]} {dannye["edinica"]}.',
        f'- Снято {s["snyato"]}, ждут человека {s["zhdut"]}, не закрыто {s["otkryto"]}.',
        f'- Цифра накануне ({dm(t["vchera_data"])}): {nakanune} из цели {fmt(cel)}'
        + (f' - {procent(t["vchera"], cel)}.' if t['vchera'] is not None else '.'),
        f'- Среднее за {DNEY_DOSTIZHENIYA} дня: {fmt(srednee_kratko)} (известно {t["izvestno_kratko"]} '
        f'из {DNEY_DOSTIZHENIYA}), за {DNEY_V_OKNE} дней: {fmt(srednee)} (известно {t["izvestno"]} из {DNEY_V_OKNE}).',
        f'- Цель {fmt(cel)} стоит с {dm(t["cel_s"])}: {t["cel_stoit"]} дн. План целей: '
        f'{plan_celey(cel, cikl["shag"], cikl.get("maksimum"))}, шаг {fmt(cikl["shag"])}.',
    ]
    if fayl_cheloveka_izmenen:
        stroki.append('- Файл `OT-CHELOVEKA.md` изменён во время круга. Если в это время писали не вы, '
                      'проверьте блок «Изменения цикла и ответы человека за день».')
    stroki += ['', '## Единицы работы', '']
    if zadachi:
        stroki += ['| № | Что | Решение № | Исполнитель | Статус | Заметка | Где лежит |', '|---|---|---|---|---|---|---|']
        stroki += [f'| {z["nomer"]} | {v_tablicu(z["chto"])} | {z.get("reshenie", "")} | {v_tablicu(z["ispolnitel"])} | '
                   f'{STATUSY[z["status"]]} | {v_tablicu(obrezat(poslednyaya_zametka(z)))} | '
                   f'{v_tablicu(z.get("gde", ""))} |' for z in zadachi]
    else:
        stroki.append('Сегодня единицы работы не взяты. Причина должна быть в PLAN.md.')
    zhdut = [z for z in zadachi if z['status'] == 'zhdet_cheloveka']
    if zhdut:
        stroki += ['', '## Ждут человека', '']
        stroki += [f'- №{z["nomer"]} {z["chto"]} - {poslednyaya_zametka(z)}' for z in zhdut]
    vse_resheniya = cikl.get('resheniya', [])
    zhdut_da = [r for r in vse_resheniya if zhdet_da(r)]
    if zhdut_da:
        stroki += ['', '## Ждёт вашего «да»', '',
                   'Работа по этим решениям не начата. Ответьте в разговоре с агентом '
                   'или строкой в `OT-CHELOVEKA.md`: «да №N» или «нет №N».', '']
        stroki += [f'- №{r["nomer"]} {r["chto"]} ({opisanie_deystviya(r)}) - гипотеза: {r["gipoteza"]}'
                   for r in zhdut_da]
    resheniya = [r for r in vse_resheniya if r['data'] == den_iso]

    izmeneniya = []
    for zapis, tekst in izmeneniya_cikla(cikl):
        if zapis['data'] > den_iso or zapis.get('v_itoge') not in (None, den_iso):
            continue
        zapis['v_itoge'] = den_iso   # в блок идёт всё, что случилось в этот день или после прошлого итога
        posle = '' if zapis['data'] == den_iso else f'{dm(date.fromisoformat(zapis["data"]))}, после итога: '
        izmeneniya.append(f'- {posle}{tekst}')
    stroki += ['', '## Изменения цикла и ответы человека за день', '',
               'Смены цели, плана целей, полномочий и ответы «да» или «нет»: за этот день и те, что записаны после '
               'прошлого итога. Если здесь есть строка, которую вы не говорили и не писали, это повод остановить цикл.', '']
    stroki += izmeneniya or ['Изменений и ответов не было.']

    ne_prinyato = [x for x in cikl.get('ne_prinyato', []) if x['data'] == den_iso]
    if ne_prinyato:
        stroki += ['', '## Не принято: совпало с отрицательным опытом', '']
        stroki += [f'- {x["chto"]} - совпало с записью №{x["nomer"]}: {x["prichina"]}' for x in ne_prinyato]
    if resheniya:
        stroki += ['', '## Решения дня', '']
        stroki += [f'- №{r["nomer"]} {r["chto"]} ({opisanie_deystviya(r)}: {ZNACHENIYA_PRAV.get(r["rezhim"], r["rezhim"])})'
                   + (f' (звено №{r["zveno"]})' if r.get('zveno') else '')
                   + f' - гипотеза: {r["gipoteza"]} - сверить {dm(date.fromisoformat(r["sverit"]))}'
                   for r in resheniya]
    svereno = [(r, sv) for r in vse_resheniya for sv in r.get('sverki', []) if sv['data'] == den_iso]
    if svereno:
        stroki += ['', '## Сверено сегодня', '']
        stroki += [f'- №{r["nomer"]} {ZNAKI[sv["itog"]]} {r["chto"]} - {sv["cifry"]}'
                   + (f' - {sv["v_opyt"]}' if sv.get('v_opyt') else '') for r, sv in svereno]
    novoe = [f'- не сработало, №{z["nomer"]}: {z["chto"]} - {z["cifra"]}'
             for z in cikl.get('otricatelnyy', []) if z['data'] == den_iso]
    novoe += [f'- ключевой опыт, №{z["nomer"]}: {z["chto"]} - {z["cifra"]}'
              for z in cikl.get('polozhitelnyy', []) if z['data'] == den_iso]
    if novoe:
        stroki += ['', '## Новое в опыте', ''] + novoe
    predlozheniya = [x for x in cikl.get('predlozheniya', []) if x['data'] == den_iso]
    if predlozheniya:
        stroki += ['', '## Предложения человеку', '',
                   'Идеи цикла, как изменить его самого, и просьбы о новых инструментах. '
                   'Все предложения лежат в `PREDLOZHENIYA.md`.', '']
        stroki += [f'- заметил: {x["zametil"]} - предлагаю: {x["predlagayu"]}' for x in predlozheniya]
    vyvod = (a.vyvod or '').strip()
    if vyvod:
        stroki += ['', '## Вывод цикла', '', vyvod]
    stroki += ['', '_Файл пишет инструмент командой `itog`. «Готово» здесь - только то, что прошло приёмку._', '']
    pisat(papka_dnya(papka, den) / 'ITOG.md', '\n'.join(stroki))
    povtor = bool(dannye.get('itog_zapisan'))
    dopisat_v_razdel(papka / ZHURNAL, 'Итоги дней',
                     f'- {dm(den)} - {korotko}' + (' (итог пересчитан)' if povtor else ''))
    dannye['itog_zapisan'] = True
    pisat_json(put, dannye)
    pisat_json(papka / 'cikl.json', cikl)   # отметки о том, что изменения показаны человеку
    print(f'Итог дня {dm(den)}: {korotko}.')
    if s['otkryto']:
        print(f'Внимание: {ne_zakryto(s["otkryto"])}. Доведи или закрой с причиной и запусти itog ещё раз.')
    return 0


# ---------- решения и сверка ----------

def zhdet_da(reshenie: dict) -> bool:
    return reshenie.get('rezhim') == 'posle_da' and not reshenie.get('da') and not reshenie.get('otkaz')


def zhdet_sverki(reshenie: dict) -> bool:
    """Сверять нужно решение, которое в работе: без итога, не ждёт «да» и не отклонено человеком."""
    return reshenie.get('itog') is None and not zhdet_da(reshenie) and not reshenie.get('otkaz')


def opisanie_deystviya(reshenie: dict) -> str:
    kod = reshenie.get('deystvie')
    tekst = DEYSTVIYA[kod][0].lower() if kod in DEYSTVIYA else 'вид действия не указан'
    if reshenie.get('summa'):
        tekst += f', сумма {fmt(reshenie["summa"])}'
    return tekst


def nomer_punkta(stroka: str):
    m = re.match(r'^[-*+]\s+№(\d+)', stroka)
    return int(m.group(1)) if m else None


def sleduyushchiy_nomer(punkty: list) -> int:
    nomera = [n for n in map(nomer_punkta, punkty) if n is not None]
    return max(max(nomera, default=0), len(punkty)) + 1


def zapisi_otricatelnogo(papka: Path, cikl: dict) -> list:
    """Гипотезы, которые не сработали: то, что видно в EXPERIENCE.md, плюс копия записей из cikl.json.

    Копия нужна, чтобы стёртая или переписанная в файле запись всё равно останавливала повтор.
    """
    reestr = [z for z in cikl.get('otricatelnyy', []) if not z.get('snyata_chelovekom')]
    po_stroke = {z['stroka']: z for z in reestr}
    zapisi = []
    for poryadok, punkt in enumerate(punkty_razdela(papka / 'EXPERIENCE.md', NE_SRABOTALI), 1):
        izvestnaya = po_stroke.get(punkt)
        if izvestnaya:
            chto = izvestnaya['chto']
        else:
            chasti = re.sub(r'^[-*+]\s+(?:№\d+\s*·\s*)?', '', punkt).split(' - ')
            chto = chasti[1] if len(chasti) > 1 and re.fullmatch(r'\d\d\.\d\d\.\d{4}', chasti[0].strip()) else chasti[0]
        zapisi.append({'nomer': nomer_punkta(punkt) or poryadok, 'chto': chto, 'stroka': punkt})
    vidimye = {z['stroka'] for z in zapisi}
    zapisi += [{'nomer': z['nomer'], 'chto': z['chto'], 'stroka': z['stroka']} for z in reestr
               if z['stroka'] not in vidimye]
    return zapisi


def spisok_otricatelnogo(zapisi: list) -> str:
    if not zapisi:
        return 'Отрицательный опыт пока пуст: в EXPERIENCE.md нет гипотез, которые не сработали.'
    stroki = [f'Отрицательный опыт, записей - {len(zapisi)}. С ним сверяется каждое решение:']
    stroki += ['  ' + obrezat(re.sub(r'^[-*+]\s+', '', z['stroka']), 170) for z in zapisi]
    return '\n'.join(stroki)


def znachimye(tekst: str) -> list:
    """Слова без предлогов и союзов, в нижнем регистре, обрезанные до 5 букв: «скидку» и «скидка» совпадают."""
    slova = re.findall(r'[а-яa-z0-9]+', tekst.lower().replace('ё', 'е'))
    return [slovo[:5] for slovo in slova if slovo not in SLUZHEBNYE]


def sovpadaet_s_opytom(chto: str, zapis: str) -> bool:
    """Совпадение по 3 значимым словам подряд."""
    a, b = znachimye(chto), znachimye(zapis)
    troyki = {tuple(b[i:i + 3]) for i in range(len(b) - 2)}
    return any(tuple(a[i:i + 3]) in troyki for i in range(len(a) - 2))


def dopisat_ne_rabotaet(papka: Path, cikl: dict, den: date, chto: str, cifra: str, pochemu: str, uslovie: str,
                        reshenie=None) -> int:
    put = papka / 'EXPERIENCE.md'
    reestr = cikl.setdefault('otricatelnyy', [])
    nomer = max([sleduyushchiy_nomer(punkty_razdela(put, NE_SRABOTALI))] + [z['nomer'] + 1 for z in reestr])
    stroka = (f'- №{nomer} · {dmg(den)} - {chto} - {cifra} - почему: {pochemu} - вернуться, если: {uslovie}'
              + (f' (решение №{reshenie})' if reshenie else ''))
    dopisat_v_razdel(put, NE_SRABOTALI, stroka)
    reestr.append({'nomer': nomer, 'data': den.isoformat(), 'chto': chto, 'cifra': cifra, 'pochemu': pochemu,
                   'vernutsya_esli': uslovie, 'stroka': stroka, 'resheniya': [reshenie] if reshenie else []})
    return nomer


def problemy_otricatelnogo(papka: Path, cikl: dict) -> list:
    """Записи, которые инструмент писал в отрицательный опыт, а в EXPERIENCE.md их нет или они другие."""
    punkty = punkty_razdela(papka / 'EXPERIENCE.md', NE_SRABOTALI)
    nomera = {nomer_punkta(p) for p in punkty}
    problemy = []
    for z in cikl.get('otricatelnyy', []):
        if z.get('snyata_chelovekom') or z['stroka'] in punkty:
            continue
        problemy.append((z['nomer'], 'изменена' if z['nomer'] in nomera else 'стёрта'))
    return problemy


def plan_bez_otvetov(papka: Path, den: date) -> list:
    """Номера вопросов, на которые в PLAN.md дня нет ответа: стоит подсказка шаблона или пусто."""
    put = papka_dnya(papka, den) / 'PLAN.md'
    if not put.exists():
        return list(range(1, VOPROSOV_V_PLANE + 1))
    stroki = chitat(put).split('\n')
    bez_otveta = []
    for n in range(1, VOPROSOV_V_PLANE + 1):
        nachalo, konec = granicy_razdela(stroki, f'{n}. ')
        telo = '\n'.join(stroki[nachalo + 1:konec]) if nachalo is not None else ''
        if PODSKAZKA_PLANA in telo or not telo.strip():
            bez_otveta.append(n)
    return bez_otveta


def proverit_plan(papka: Path, den: date, chto: str) -> None:
    if not (papka_dnya(papka, den) / 'zadachi.json').exists():
        raise Oshibka(f'День {dmg(den)} не заведён. {chto} записывается в круге: сначала den и ответы на '
                      f'{VOPROSOV_V_PLANE} вопросов.')
    bez_otveta = plan_bez_otvetov(papka, den)
    if bez_otveta:
        raise Oshibka(f'{chto} не записывается: в PLAN.md дня {dm(den)} нет ответа на вопросы '
                      f'{", ".join(map(str, bez_otveta))}. Ответь на все {VOPROSOV_V_PLANE} вопросов из THINKING.md письменно: '
                      'замени подсказки шаблона своим текстом с цифрами.')


def proverit_ne_v_obhod(papka: Path, cikl: dict) -> None:
    izmeneno = izmeneno_v_obhod(papka, cikl)
    if izmeneno:
        raise Oshibka(f'Изменено в обход инструмента: {", ".join(izmeneno)}. Пока это не разобрано, решения и задачи '
                      'не записываются. Верни файлы как были или дождись, пока человек подтвердит правку: podtverdit.')


def krug_idet(papka: Path, den: date) -> bool:
    """День заведён, итог ещё не записан: агент сейчас в круге."""
    put = papka_dnya(papka, den) / 'zadachi.json'
    return put.exists() and not json.loads(chitat(put)).get('itog_zapisan')


def chisla_v_stroke(stroka: str) -> list:
    bez_probelov = re.sub(r'(?<=\d)[  ](?=\d{3}(?!\d))', '', stroka)   # «1 000» читается как 1000
    return [float(x.replace(',', '.')) for x in re.findall(r'\d+(?:[.,]\d+)?', bez_probelov)]


def deystvie_v_stroke(stroka: str, kod: str) -> bool:
    """В строке должен стоять код действия или его название, как в PERMISSIONS.md: «выкладку наружу», «траты».

    Название сверяется по первым 2 значимым словам подряд, падеж не важен.
    """
    nizhe = stroka.lower().replace('ё', 'е')
    glavnye = znachimye(DEYSTVIYA[kod][0])[:2]
    slova = znachimye(nizhe)
    return kod in nizhe or any(slova[i:i + len(glavnye)] == glavnye for i in range(len(slova)))


def istochnik_komandy(papka: Path, cikl: dict, a, den: date, komanda: str, nuzhno=()) -> str:
    """Откуда взялась команда «для человека»: из разговора или из его строки в OT-CHELOVEKA.md.

    Пока идёт круг, разговора с человеком нет. Поэтому в круге команда исполняется только по его строке из файла.
    Строка годится 1 раз, и новое значение должно стоять в ней самой: nuzhno - пары (что искали, нашли ли).
    """
    stroka = odna_stroka(getattr(a, 'stroka', '') or '')
    if stroka:
        put = papka / 'OT-CHELOVEKA.md'
        v_fayle = odna_stroka(chitat(put) if put.exists() else '').count(stroka) if len(stroka) >= 5 else 0
        if not v_fayle:
            raise Oshibka('Такой строки в OT-CHELOVEKA.md нет. В --stroka нужна точная строка, которую написал человек.')
        if v_fayle <= odna_stroka(shablon('OT-CHELOVEKA.md')).count(stroka):
            # человек может повторить пример из подсказки слово в слово: тогда строка встретится в файле лишний раз
            raise Oshibka('Это строка из подсказки шаблона, а не запись человека.')
        prezhde = next((z for z in cikl.get('ispolzovannye_stroki', []) if z['stroka'] == stroka), None)
        if prezhde:
            raise Oshibka(f'Эта строка человека уже использована: команда {prezhde["komanda"]} от '
                          f'{dm(date.fromisoformat(prezhde["data"]))}. 1 строка человека - 1 изменение.')
        ne_nashlos = [chto for chto, nashlos in nuzhno if not nashlos(stroka)]
        if ne_nashlos:
            raise Oshibka(f'В строке человека «{stroka}» нет того, что записывает команда: {"; ".join(ne_nashlos)}. '
                          'Новое значение должно стоять в самой строке человека. Если он этого не писал, '
                          'команда не исполняется: напиши предложение командой predlozhenie.')
        cikl.setdefault('ispolzovannye_stroki', []).append(
            {'stroka': stroka, 'komanda': komanda, 'data': den.isoformat()})
        return f'OT-CHELOVEKA.md, строка «{stroka}»'
    if krug_idet(papka, den):
        raise Oshibka(f'Идёт круг дня {dm(den)}, итог ещё не записан. В круге команда {komanda} исполняется только '
                      'по строке человека из OT-CHELOVEKA.md: добавь --stroka "<точная строка из файла>". '
                      'Такой строки нет - напиши предложение командой predlozhenie, решит человек.')
    return 'разговор'


def otklonit_reshenie(papka: Path, cikl: dict, segodnya: date, chto: str, nomer: int, prichina: str) -> None:
    """Остановку по отрицательному опыту должен видеть человек: строка в журнал и в итог дня."""
    cikl.setdefault('ne_prinyato', []).append(
        {'data': segodnya.isoformat(), 'chto': chto, 'nomer': nomer, 'prichina': prichina})
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - не принято: {chto} - совпало с отрицательным опытом №{nomer}')
    pisat_json(papka / 'cikl.json', cikl)


def cmd_reshenie(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    chto, gipoteza = odna_stroka(a.chto), odna_stroka(a.gipoteza)
    if a.sverit is None:
        raise Oshibka('Решение без даты сверки не записывается. Добавь --sverit ГГГГ-ММ-ДД: '
                      'день, когда цифры покажут, сработало или нет.')
    if not chto or not gipoteza:
        raise Oshibka('Нужны и решение (--chto), и гипотеза (--gipoteza): что выбрал и какой цифры ждёшь.')
    if not re.search(r'\d', gipoteza):
        raise Oshibka('В гипотезе нет ни одной цифры. Гипотеза - это ожидание в цифрах: '
                      'какой цифры ждёшь и к какому дню. «Должно сработать» гипотезой не считается.')
    if a.sverit <= segodnya:
        raise Oshibka(f'Дата сверки {dmg(a.sverit)} не позже дня решения. Сверка - это будущий день.')
    if not a.deystvie:
        raise Oshibka('Решение без вида действия не записывается. Добавь --deystvie <код>: к какому виду '
                      f'действия из PERMISSIONS.md оно относится. Коды: {", ".join(DEYSTVIYA)}. Значения: prava pokazat.')
    if a.deystvie not in DEYSTVIYA:
        raise Oshibka(f'Нет вида действия «{a.deystvie}». Есть: {", ".join(DEYSTVIYA)}.')
    zvenya = cikl.get('zvenya', [])
    if a.zveno is not None and not 1 <= a.zveno <= len(zvenya):
        raise Oshibka(f'Звена №{a.zveno} в цепочке нет. В THINKING.md звеньев - {len(zvenya)}.')
    proverit_plan(papka, segodnya, 'Решение')
    proverit_ne_v_obhod(papka, cikl)

    problemy = problemy_otricatelnogo(papka, cikl)
    if problemy:
        raise Oshibka('Отрицательный опыт в EXPERIENCE.md изменён: ' + ', '.join(f'№{n} {chto}' for n, chto in problemy)
                      + '. Пока это не разобрано, решения не записываются: сверять не с чем. Верни записи как были '
                      'или дождись, пока человек подтвердит правку: podtverdit.')
    zapisi = zapisi_otricatelnogo(papka, cikl)
    opyt_net, usloviye = odna_stroka(a.opyt_net), odna_stroka(a.uslovie_vypolneno)
    if not opyt_net and a.sovpalo is None:
        raise Oshibka('Решение без сверки с отрицательным опытом не записывается. Прочитай список и добавь одно из 2:\n'
                      '  --opyt-net "с какими записями сверил и почему не совпадает"\n'
                      '  --sovpalo N --uslovie-vypolneno "почему условие возврата из записи №N выполнено"\n'
                      + spisok_otricatelnogo(zapisi))
    if opyt_net and a.sovpalo is not None:
        raise Oshibka('Нужно одно из 2: либо --opyt-net (совпадений нет), либо --sovpalo N с --uslovie-vypolneno.')
    if a.sovpalo is not None:
        if a.sovpalo not in [z['nomer'] for z in zapisi]:
            raise Oshibka(f'Записи №{a.sovpalo} в отрицательном опыте нет.\n' + spisok_otricatelnogo(zapisi))
        if len(usloviye) < 10 or re.search(r'не\s+выполнен', usloviye.lower()):
            otklonit_reshenie(papka, cikl, segodnya, chto, a.sovpalo, 'условие возврата не выполнено')
            raise Oshibka(f'Не принято: решение совпало с записью №{a.sovpalo} отрицательного опыта, а условие возврата '
                          'не выполнено. К тому, что уже не сработало, не возвращаемся. Остановка записана в журнал.')
        opyt = f'совпало с №{a.sovpalo}, условие возврата выполнено: {usloviye}'
    else:
        if len(opyt_net) < 10:
            raise Oshibka('В --opyt-net напиши по существу: с какими записями сверил и почему решение с ними '
                          'не совпадает.\n' + spisok_otricatelnogo(zapisi))
        for zapis in zapisi:
            if sovpadaet_s_opytom(chto, zapis['chto']):
                otklonit_reshenie(papka, cikl, segodnya, chto, zapis['nomer'], 'те же слова, что в записи')
                raise Oshibka(f'Не принято: решение повторяет запись №{zapis["nomer"]} отрицательного опыта:\n  '
                              + obrezat(re.sub(r'^[-*+]\s+', '', zapis['stroka']), 170)
                              + f'\nОстановка записана в журнал. Если условие возврата из этой записи выполнено, запиши '
                              f'решение так: --sovpalo {zapis["nomer"]} --uslovie-vypolneno "почему выполнено".')
        opyt = f'совпадений нет: {opyt_net}'

    nazvanie = DEYSTVIYA[a.deystvie][0]
    rezhim = cikl.get('prava', {}).get(a.deystvie, DEYSTVIYA[a.deystvie][1])
    if rezhim == 'nikogda':
        raise Oshibka(f'«{nazvanie}» по PERMISSIONS.md - никогда. Решение не записано. Если считаешь это нужным, '
                      'напиши человеку: predlozhenie --chto-zametil "…" --chto-predlagayu "…".')
    resheniya = cikl.setdefault('resheniya', [])
    summa, pro_limit = None, ''
    if a.deystvie == 'traty':
        if a.summa is None or a.summa <= 0:
            raise Oshibka('Для трат нужна сумма: --summa N. По ней инструмент сверяет дневной лимит из PERMISSIONS.md.')
        summa = akkuratno(a.summa)
        limit = cikl.get('limit_trat', 0)
        potracheno = sum(r.get('summa') or 0 for r in resheniya
                         if r['data'] == segodnya.isoformat() and r.get('deystvie') == 'traty'
                         and not zhdet_da(r) and not r.get('otkaz'))
        if potracheno + summa > limit and rezhim != 'posle_da':
            rezhim = 'posle_da'
            pro_limit = (f' Сумма {fmt(summa)} вместе с уже потраченным сегодня ({fmt(potracheno)}) '
                         f'выше дневного лимита {fmt(limit)}.')
    drugie_zvenya = sorted({r['zveno'] for r in resheniya
                            if r['data'] == segodnya.isoformat() and r.get('zveno') and not r.get('otkaz')
                            and r['zveno'] != a.zveno}) if a.zveno else []
    nomer = len(resheniya) + 1
    resheniya.append({'nomer': nomer, 'data': segodnya.isoformat(), 'chto': chto, 'gipoteza': gipoteza,
                      'sverit': a.sverit.isoformat(), 'itog': None, 'sverki': [],
                      'deystvie': a.deystvie, 'rezhim': rezhim, 'summa': summa, 'zveno': a.zveno, 'opyt': opyt,
                      'da': None, 'otkaz': None})
    metka = f'{nazvanie.lower()}: {ZNACHENIYA_PRAV[rezhim]}' + (f', сумма {fmt(summa)}' if summa else '')
    if a.zveno:
        metka += f' · звено №{a.zveno}'
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- №{nomer} · {dm(segodnya)} - {chto} - {gipoteza} - сверить {dm(a.sverit)} - ⏳ '
                     f'· {metka} · опыт: {opyt}')
    obnovit_gipotezy(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Решение №{nomer} записано. Сверить {dm(a.sverit)}. Единицы работы по нему - задачи: '
          f'zadacha vzyat --reshenie {nomer}.')
    if rezhim == 'posle_da':
        print(f'«{nazvanie}» - только после «да».{pro_limit} Решение ждёт ответа человека: задачи по нему '
              'брать нельзя. Оно попадёт в итог дня в блок «Ждёт вашего «да»».')
    elif a.deystvie != 'snyat':
        print(f'Гипотеза записана в EXPERIENCE.md, раздел «{V_TESTE}».')
    if drugie_zvenya:
        print(f'Внимание: сегодня уже есть решение по звену №{", №".join(map(str, drugie_zvenya))}. '
              'За круг меняется 1 вещь на 1 звене: иначе на сверке не понять, что сработало.')
    return 0


def cmd_sverka(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    reshenie = next((r for r in cikl.get('resheniya', []) if r['nomer'] == a.nomer), None)
    if reshenie is None:
        raise Oshibka(f'Решения №{a.nomer} в журнале нет.')
    if reshenie.get('itog') in ('da', 'net'):
        raise Oshibka(f'Решение №{a.nomer} уже сверено: {ZNAKI[reshenie["itog"]]}. Итог сверки не переписывается.')
    if reshenie.get('otkaz'):
        raise Oshibka(f'По решению №{a.nomer} человек ответил «нет»: сверять нечего.')
    if zhdet_da(reshenie):
        raise Oshibka(f'Решение №{a.nomer} ждёт «да» человека: работа по нему не начата, сверять нечего.')
    sposob, bez_opyta = odna_stroka(a.chto_ne_rabotaet), odna_stroka(a.bez_opyta)
    pochemu, uslovie = odna_stroka(a.pochemu), odna_stroka(a.vernutsya_esli)
    zapisi = zapisi_otricatelnogo(papka, cikl)
    if a.itog == 'net':
        if sum([bool(sposob), a.k_zapisi is not None, bool(bez_opyta)]) != 1:
            raise Oshibka('Итог «не сработало» записывается одним из 3 способов:\n'
                          '  --chto-ne-rabotaet "<способ, без дат и номеров>" --pochemu "…" --vernutsya-esli "…" - '
                          'новая запись в отрицательный опыт;\n'
                          '  --k-zapisi N - та же причина, что в записи №N: новая запись не создаётся;\n'
                          '  --bez-opyta "<почему>" - результат в пределах ожидаемого, в опыт не идёт.\n'
                          'В опыт идёт способ работы, а не отдельная единица.')
        if sposob:
            if not pochemu or not uslovie:
                raise Oshibka('К --chto-ne-rabotaet нужны причина и условие возврата: --pochemu "…" --vernutsya-esli "…".')
            if re.search(r'№\s*\d|\d{1,2}\.\d{2}(?:\.\d{2,4})?(?!\d)', sposob):
                raise Oshibka('В --chto-ne-rabotaet нужен способ работы без дат и номеров заявок: запись должна '
                              'узнаваться и через месяц. Например: «скидка в первом письме».')
        if a.k_zapisi is not None and a.k_zapisi not in [z['nomer'] for z in zapisi]:
            raise Oshibka(f'Записи №{a.k_zapisi} в отрицательном опыте нет.\n' + spisok_otricatelnogo(zapisi))
        if bez_opyta and len(bez_opyta) < 10:
            raise Oshibka('В --bez-opyta напиши по существу, почему результат не идёт в опыт.')
    srok = date.fromisoformat(reshenie['sverit'])
    if segodnya < srok and not a.dosrochno:
        raise Oshibka(f'Сверка решения №{a.nomer} назначена на {dm(srok)}, а сегодня {dm(segodnya)}. '
                      'До срока цифры ещё не показательны. Если итог уже однозначен, добавь --dosrochno.')
    cifry = odna_stroka(a.cifry)
    if not cifry:
        raise Oshibka('Сверка без цифр не записывается: добавь --cifry "что ждал и что вышло".')
    stroka = f'- №{a.nomer} {ZNAKI[a.itog]} {dm(segodnya)} - {reshenie["chto"]} - {cifry}'
    zapis = {'data': segodnya.isoformat(), 'itog': a.itog, 'cifry': cifry}
    if a.itog == 'zhdem':
        perenosov = sum(1 for s in reshenie['sverki'] if s['itog'] == 'zhdem')
        if perenosov >= PREDEL_PERENOSOV:
            raise Oshibka(f'Решение №{a.nomer} уже переносили {perenosov} раза. '
                          'Дальше ждать нельзя: запиши da или net по тем цифрам, что есть.')
        novaya = a.sverit or (segodnya + timedelta(days=PERENOS_SVERKI_DNEY))
        if novaya <= segodnya:
            raise Oshibka('Новая дата сверки должна быть в будущем.')
        reshenie['sverit'] = novaya.isoformat()
        zapis['sverit'] = novaya.isoformat()
        stroka += f' - сверить снова {dm(novaya)}'
    else:
        reshenie['itog'] = a.itog
    pro_opyt = ''
    if a.itog == 'net':
        if sposob:
            nomer_opyta = dopisat_ne_rabotaet(papka, cikl, segodnya, sposob, cifry, pochemu, uslovie, a.nomer)
            zapis['v_opyt'] = f'в отрицательный опыт: новая запись №{nomer_opyta}'
            pro_opyt = (f'В отрицательный опыт добавлена запись №{nomer_opyta}: EXPERIENCE.md, раздел '
                        f'«{NE_SRABOTALI}».')
        elif a.k_zapisi is not None:
            prezhnyaya = next(z for z in zapisi if z['nomer'] == a.k_zapisi)
            novaya_stroka = prezhnyaya['stroka'] + f'; та же причина: решение №{a.nomer}'
            zamenit_punkt(papka / 'EXPERIENCE.md', NE_SRABOTALI, a.k_zapisi, novaya_stroka)
            for z in cikl.get('otricatelnyy', []):
                if z['nomer'] == a.k_zapisi:
                    z['stroka'] = novaya_stroka
                    z.setdefault('resheniya', []).append(a.nomer)
            zapis['v_opyt'] = f'та же причина, что в записи №{a.k_zapisi} отрицательного опыта'
            pro_opyt = f'Новая запись не создана: к записи №{a.k_zapisi} отрицательного опыта дописана ссылка на решение.'
        else:
            zapis['v_opyt'] = f'в опыт не идёт: {bez_opyta}'
            pro_opyt = 'В опыт запись не идёт.'
        stroka += f' · {zapis["v_opyt"]}'
    reshenie['sverki'].append(zapis)
    dopisat_v_razdel(papka / ZHURNAL, 'Итоги сверки', stroka)
    obnovit_gipotezy(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Сверка решения №{a.nomer} записана: {ZNAKI[a.itog]}.'
          + (f' Новая дата сверки {dm(date.fromisoformat(reshenie["sverit"]))}.' if a.itog == 'zhdem' else ''))
    if pro_opyt:
        print(pro_opyt)
    if a.itog == 'da':
        print(f'Если способ подтвердился уже на 2 единицах работы, запиши его в «{ZNANIYA}»: '
              f'opyt rabotaet --chto "…" --cifra "…" --usloviya "…" --reshenie {a.nomer}')
    return 0


# ---------- проверка и правки человека ----------

def gotovo_za_den(papka: Path, den: date) -> int:
    put = papka_dnya(papka, den) / 'zadachi.json'
    if not put.exists():
        return 0
    return schet(json.loads(chitat(put))['zadachi'])['gotovo']


def itog_zapisan(papka: Path, den: date) -> bool:
    put = papka_dnya(papka, den) / 'zadachi.json'
    return put.exists() and bool(json.loads(chitat(put)).get('itog_zapisan'))


def sobrat_flagi(papka: Path, cikl: dict, segodnya: date) -> list:
    flagi = []
    dni = po_dnyam(prochitat_ryad(papka))
    vchera = segodnya - timedelta(days=1)
    pozavchera = segodnya - timedelta(days=2)

    if vchera.isoformat() not in dni:
        flagi.append(f'Нет замера за вчера ({dm(vchera)}). Без цифры круг не начинают: '
                     'сначала zamer, а если источник молчит - zamer --net-dannyh.')
    if all(d.isoformat() in dni and dni[d.isoformat()].get('znachenie') is None for d in (vchera, pozavchera)):
        flagi.append(f'Замер «нет данных» 2 дня подряд ({dm(pozavchera)} и {dm(vchera)}). '
                     'Источник цифры сломан: цикл идёт вслепую, чинить источник - первое дело дня.')

    prosrocheno = [r for r in cikl.get('resheniya', [])
                   if zhdet_sverki(r) and r['sverit'] < segodnya.isoformat()]
    if prosrocheno:
        spisok = ', '.join(f'№{r["nomer"]} (сверить {dm(date.fromisoformat(r["sverit"]))})' for r in prosrocheno)
        flagi.append(f'Решения с просроченной сверкой: {spisok}. Сверь каждое командой sverka.')

    punkty = punkty_razdela(papka / 'EXPERIENCE.md', ZNANIYA)
    if len(punkty) > PREDEL_ZNANIY:
        flagi.append(f'«{ZNANIYA}» в EXPERIENCE.md - {len(punkty)} пунктов, а предел {PREDEL_ZNANIY}. '
                     'Оставь самое сильное по цифрам, остальное убери.')

    oborvannye = []
    for mesto in sorted((papka / 'den').glob('*/zadachi.json')):
        dannye = json.loads(chitat(mesto))
        if mesto.parent.name < segodnya.isoformat() and not dannye.get('itog_zapisan'):
            oborvannye.append((date.fromisoformat(mesto.parent.name), schet(dannye['zadachi'])['otkryto']))
    if oborvannye:
        spisok = '; '.join(f'{dm(d)} - {ne_zakryto(n)}' for d, n in oborvannye)
        flagi.append(f'Круг оборвался: день заведён, итог не записан ({spisok}). Открой ZADACHI.md этого дня, '
                     'доведи задачи или сними их с причиной и запиши итог: itog --data <день>.')

    sdvig = 0 if itog_zapisan(papka, segodnya) else 1
    okno = [segodnya - timedelta(days=sdvig + i) for i in range(DNEY_BEZ_GOTOVOGO)]
    sozdan = date.fromisoformat(cikl.get('sozdan', segodnya.isoformat()))
    if min(okno) >= sozdan and all(gotovo_za_den(papka, d) == 0 for d in okno):
        period = f'{dm(min(okno))}-{dm(max(okno))}'
        shel = sorted(d for d in okno if (papka_dnya(papka, d) / 'zadachi.json').exists())
        ne_shel = sorted(d for d in okno if d not in shel)
        if not shel:
            flagi.append(f'Круг не запускался {DNEY_BEZ_GOTOVOGO} дня подряд ({period}). Проверь расписание: '
                         'включён ли компьютер в час запуска, на месте ли строка расписания, что в журнале запуска.')
        elif not ne_shel:
            flagi.append(f'{DNEY_BEZ_GOTOVOGO} дня подряд круг шёл, а готово 0 единиц работы ({period}). '
                         'Запуск без ошибок - не результат: ищи причину в выборе, исполнителях или приёмке.')
        else:
            flagi.append(f'{DNEY_BEZ_GOTOVOGO} дня подряд готово 0 единиц работы ({period}): круг шёл '
                         f'{", ".join(dm(d) for d in shel)}, не запускался {", ".join(dm(d) for d in ne_shel)}. '
                         'Проверь и расписание, и то, почему в дни запуска ничего не дошло до «готово».')

    izmeneno = izmeneno_v_obhod(papka, cikl)
    if izmeneno:
        flagi.append(f'Изменено в обход инструмента: {", ".join(izmeneno)}. Цикл сам себя менять не должен. '
                     'Пока это не разобрано, решения и задачи не записываются. Человек смотрит правку и либо '
                     'возвращает как было, либо подтверждает командой podtverdit.')

    problemy = problemy_otricatelnogo(papka, cikl)
    if problemy:
        spisok = ', '.join(f'№{nomer} {chto}' for nomer, chto in problemy)
        flagi.append(f'Отрицательный опыт в EXPERIENCE.md изменён: {spisok}. Этот раздел только растёт: агент записи '
                     'не стирает и не правит. Если правил человек, он подтверждает это командой podtverdit.')

    for den in (segodnya, vchera):
        put = papka_dnya(papka, den) / 'zadachi.json'
        if not put.exists():
            continue
        dannye = json.loads(chitat(put))
        izmenen = dannye.get('ot_cheloveka_izmenen') or (
            not dannye.get('itog_zapisan') and 'ot_cheloveka' in dannye
            and dannye['ot_cheloveka'] != otpechatok(papka / 'OT-CHELOVEKA.md'))
        if izmenen:
            flagi.append(f'Файл человека OT-CHELOVEKA.md изменён во время круга {dm(den)}. Если в это время писал '
                         'не человек, смотри в ITOG.md блок «Изменения цикла и ответы человека за день».')
        if den == segodnya and dannye['zadachi'] and plan_bez_otvetov(papka, den):
            flagi.append(f'План дня {dm(den)} не заполнен: задачи взяты, а на вопросы '
                         f'{", ".join(map(str, plan_bez_otvetov(papka, den)))} в PLAN.md ответа нет.')
    return flagi


def cmd_proverka(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    flagi = sobrat_flagi(papka, cikl, segodnya)
    if not flagi:
        print(f'Проверка на {dmg(segodnya)}: красных флагов нет.')
        napechatat_posle_itoga(papka, cikl, segodnya)
        return 0
    print(f'Проверка на {dmg(segodnya)}: красных флагов - {len(flagi)}')
    for n, flag in enumerate(flagi, 1):
        print(f'{n}. {flag}')
    napechatat_posle_itoga(papka, cikl, segodnya)
    return 1


def cel_iz_md(papka: Path):
    m = re.search(r'(?m)^- Цель сейчас: \*\*(.+?)\*\*', chitat(papka / 'GOALS.md')) if (papka / 'GOALS.md').exists() else None
    try:
        return akkuratno(chislo_arg(m.group(1))) if m else None
    except argparse.ArgumentTypeError:
        return None


def shag_iz_md(papka: Path):
    m = re.search(r'(?m)^- План целей: .*шаг \*\*(.+?)\*\*', chitat(papka / 'GOALS.md')) \
        if (papka / 'GOALS.md').exists() else None
    try:
        return akkuratno(chislo_arg(m.group(1))) if m else None
    except argparse.ArgumentTypeError:
        return None


def zamenit_stroku_cel_md(papka: Path, nachalo: str, novaya_stroka: str, razdel: str) -> None:
    put = papka / 'GOALS.md'
    tekst, zamen = re.subn(r'(?m)^%s.*$' % re.escape(nachalo), lambda m: novaya_stroka, chitat(put), count=1)
    pisat(put, tekst)
    if not zamen:
        dopisat_v_razdel(put, razdel, novaya_stroka)


def cmd_cel(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "почему цель меняется".')
    novaya = akkuratno(a.novaya)
    if novaya <= 0:
        raise Oshibka('Цель должна быть числом больше 0.')
    if cikl.get('maksimum') is not None and novaya > cikl['maksimum']:
        raise Oshibka(f'Цель {fmt(novaya)} выше верхней границы шкалы {fmt(cikl["maksimum"])}.')
    bylo = cikl['cel']
    if novaya == bylo and cel_iz_md(papka) == bylo and cikl.get('cel_cheloveka') == bylo:
        print(f'Цель уже {fmt(bylo)}: менять нечего.')
        return 0
    istochnik = istochnik_komandy(papka, cikl, a, segodnya, 'cel', [
        (f'число новой цели {fmt(novaya)}', lambda stroka: float(novaya) in chisla_v_stroke(stroka))])
    cikl['cel'] = novaya
    cikl['cel_cheloveka'] = novaya
    cikl.setdefault('istoriya_celey', []).append(
        {'data': segodnya.isoformat(), 'cel': novaya, 'bylo': bylo, 'prichina': f'человек: {prichina}',
         'istochnik': istochnik})
    obnovit_cel_v_md(papka, cikl)
    dopisat_v_razdel(papka / 'GOALS.md', 'История целей',
                     f'- {dmg(segodnya)} - {fmt(novaya)} - было {fmt(bylo)}, человек: {prichina}')
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - цель: {fmt(bylo)} → {fmt(novaya)}. Записано командой cel, '
                     f'причина: {prichina}, источник: {istochnik}')
    obnovit_otpechatki(papka, cikl, fayly=('GOALS.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Цель записана: {fmt(bylo)} → {fmt(novaya)}. Обновлены cikl.json, GOALS.md и журнал в ZHURNAL.md.')
    return 0


def cmd_plan(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "почему шаг плана целей меняется".')
    shag = akkuratno(a.shag)
    if shag <= 0:
        raise Oshibka('Шаг плана целей - число больше 0.')
    bylo = cikl['shag']
    if shag == bylo and shag_iz_md(papka) == bylo:
        print(f'Шаг плана целей уже {fmt(bylo)}: менять нечего.')
        return 0
    istochnik = istochnik_komandy(papka, cikl, a, segodnya, 'plan', [
        (f'число нового шага {fmt(shag)}', lambda stroka: float(shag) in chisla_v_stroke(stroka))])
    cikl['shag'] = shag
    cikl.setdefault('istoriya_plana', []).append(
        {'data': segodnya.isoformat(), 'shag': shag, 'bylo': bylo, 'prichina': prichina, 'istochnik': istochnik})
    obnovit_cel_v_md(papka, cikl)
    dopisat_v_razdel(papka / 'GOALS.md', 'История целей',
                     f'- {dmg(segodnya)} - план целей: шаг {fmt(bylo)} → {fmt(shag)}, человек: {prichina}')
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - план целей: шаг {fmt(bylo)} → {fmt(shag)}. Записано командой plan, '
                     f'причина: {prichina}, источник: {istochnik}')
    obnovit_otpechatki(papka, cikl, fayly=('GOALS.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Шаг плана целей записан: {fmt(bylo)} → {fmt(shag)}. Обновлены cikl.json, GOALS.md и журнал в ZHURNAL.md. '
          f'План целей: {plan_celey(cikl["cel"], shag, cikl.get("maksimum"))}')
    return 0


def zamenit_punkt(put: Path, zagolovok: str, nomer: int, novaya_stroka: str) -> bool:
    stroki = chitat(put).split('\n')
    nachalo, konec = granicy_razdela(stroki, zagolovok)
    if nachalo is None:
        return False
    for i in range(nachalo + 1, konec):
        if nomer_punkta(stroki[i]) == nomer:
            stroki[i] = novaya_stroka
            pisat(put, '\n'.join(stroki))
            return True
    return False


def zapisat_polozhitelnyy(papka: Path, nomer: int, den: date, chto: str, cifra: str) -> None:
    cikl = prochitat_cikl(papka)
    cikl.setdefault('polozhitelnyy', []).append({'nomer': nomer, 'data': den.isoformat(), 'chto': chto, 'cifra': cifra})
    pisat_json(papka / 'cikl.json', cikl)


def cmd_opyt(a) -> int:
    papka = papka_cikla(a)
    put = papka / 'EXPERIENCE.md'
    segodnya = a.data or date.today()
    if a.chto_delat == 'pokazat':
        for zagolovok in (ZNANIYA, V_TESTE, NE_SRABOTALI):
            punkty = punkty_razdela(put, zagolovok)
            print(f'{zagolovok}: {len(punkty)}')
            for punkt in punkty:
                print('  ' + re.sub(r'^[-*+]\s+', '', punkt))
        return 0
    chto, cifra = odna_stroka(a.chto), odna_stroka(a.cifra)
    if not chto:
        raise Oshibka('Параметр --chto пустой: что именно делали?')
    if not re.search(r'\d', cifra):
        raise Oshibka('В --cifra нет ни одной цифры. Опыт записывается по фактам: что вышло в числах.')
    hvost = f' (решение №{a.reshenie})' if a.reshenie else ''
    if a.chto_delat == 'rabotaet':
        usloviya = odna_stroka(a.usloviya)
        if not usloviya:
            raise Oshibka('Нужны условия: --usloviya "при каких условиях это сработало".')
        punkty = punkty_razdela(put, ZNANIYA)
        stroka = f'{chto} - {cifra} - замер {dmg(segodnya)} - условия: {usloviya}{hvost}'
        if a.vmesto is not None:
            if not zamenit_punkt(put, ZNANIYA, a.vmesto, f'- №{a.vmesto} · {stroka}'):
                raise Oshibka(f'Пункта №{a.vmesto} в «{ZNANIYA}» нет. Список: opyt pokazat.')
            zapisat_polozhitelnyy(papka, a.vmesto, segodnya, chto, cifra)
            print(f'«{ZNANIYA}»: пункт №{a.vmesto} вытеснен новым. Пунктов - {len(punkty)}.')
            return 0
        if len(punkty) >= PREDEL_ZNANIY:
            raise Oshibka(f'В «{ZNANIYA}» уже {len(punkty)} пунктов, предел {PREDEL_ZNANIY}. '
                          'Новый сильный вытесняет самый слабый: добавь --vmesto N. Список: opyt pokazat.')
        nomer = sleduyushchiy_nomer(punkty)
        dopisat_v_razdel(put, ZNANIYA, f'- №{nomer} · {stroka}')
        zapisat_polozhitelnyy(papka, nomer, segodnya, chto, cifra)
        print(f'«{ZNANIYA}»: записан пункт №{nomer}. Пунктов - {len(punkty) + 1} из {PREDEL_ZNANIY}.')
        return 0
    pochemu, uslovie = odna_stroka(a.pochemu), odna_stroka(a.vernutsya_esli)
    if not pochemu or not uslovie:
        raise Oshibka('Нужны и причина, и условие возврата: --pochemu "почему не сработало" '
                      '--vernutsya-esli "при каком условии можно попробовать снова".')
    cikl = prochitat_cikl(papka)
    nomer = dopisat_ne_rabotaet(papka, cikl, segodnya, chto, cifra, pochemu, uslovie, a.reshenie)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'«{NE_SRABOTALI}»: записан пункт №{nomer}. Этот раздел только растёт.')
    return 0


def cmd_prava(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    prava = cikl.setdefault('prava', {kod: opisanie[1] for kod, opisanie in DEYSTVIYA.items()})
    if a.chto_delat == 'pokazat':
        print('Полномочия цикла (PERMISSIONS.md):')
        for kod, (nazvanie, po_umolchaniyu, menyaetsya) in DEYSTVIYA.items():
            znachenie = prava.get(kod, po_umolchaniyu)
            slovami = ZNACHENIYA_PRAV[znachenie]
            if kod == 'traty' and znachenie == 'sam':
                slovami += f' до лимита {fmt(cikl.get("limit_trat", 0))}, сверх - после "да"'
            print(f'  {kod} - {nazvanie}: {slovami} ({znachenie})'
                  + ('' if menyaetsya else ', не меняется'))
        print(f'Лимит трат в день: {fmt(cikl.get("limit_trat", 0))}. Сверх лимита - только после «да».')
        return 0
    segodnya = a.data or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "почему полномочия меняются".')
    if not a.deystvie and a.limit_trat is None:
        raise Oshibka('Что меняем? --deystvie <код> --znachenie <значение> или --limit-trat N.')
    izmeneniya = []
    if a.deystvie:
        if not a.znachenie:
            raise Oshibka('Нужно новое значение: --znachenie sam | posle_da | nikogda.')
        proverit_pravo(a.deystvie, a.znachenie)
        bylo = prava.get(a.deystvie, DEYSTVIYA[a.deystvie][1])
        if bylo != a.znachenie:
            prava[a.deystvie] = a.znachenie
            izmeneniya.append(f'«{DEYSTVIYA[a.deystvie][0]}»: {ZNACHENIYA_PRAV[bylo]} → {ZNACHENIYA_PRAV[a.znachenie]}')
    if a.limit_trat is not None:
        if a.limit_trat < 0:
            raise Oshibka('Лимит трат в день не может быть меньше 0.')
        bylo = cikl.get('limit_trat', 0)
        if bylo != akkuratno(a.limit_trat):
            cikl['limit_trat'] = akkuratno(a.limit_trat)
            izmeneniya.append(f'лимит трат в день: {fmt(bylo)} → {fmt(a.limit_trat)}')
    if not izmeneniya:
        print('Полномочия уже такие: менять нечего.')
        return 0
    nuzhno = []
    if a.deystvie:
        nuzhno.append((f'действие «{DEYSTVIYA[a.deystvie][0]}» или его код {a.deystvie}',
                       lambda stroka: deystvie_v_stroke(stroka, a.deystvie)))
    if a.limit_trat is not None:
        nuzhno.append((f'число нового лимита трат {fmt(a.limit_trat)}',
                       lambda stroka: float(a.limit_trat) in chisla_v_stroke(stroka)))
    istochnik = istochnik_komandy(papka, cikl, a, segodnya, 'prava izmenit', nuzhno)
    tekst = '; '.join(izmeneniya)
    cikl.setdefault('istoriya_prav', []).append(
        {'data': segodnya.isoformat(), 'chto': f'{tekst} - человек: {prichina}', 'istochnik': istochnik})
    pisat(papka / 'PERMISSIONS.md', tekst_prava_md(cikl))
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - полномочия: {tekst}. Записано командой prava izmenit, '
                     f'причина: {prichina}, источник: {istochnik}')
    obnovit_otpechatki(papka, cikl, fayly=('PERMISSIONS.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Полномочия изменены: {tekst}. Обновлены cikl.json, PERMISSIONS.md и журнал в ZHURNAL.md.')
    return 0


def otvet_v_fayle(papka: Path, slovo: str, nomer: int) -> bool:
    """«да №3», «да, №3», «да по решению №3», «да, решение 3» - и то же для «нет»."""
    put = papka / 'OT-CHELOVEKA.md'
    tekst = chitat(put) if put.exists() else ''
    return bool(re.search(r'(?i)(?<![а-яё])%s[\s,:]*(?:по\s+)?(?:решени[а-яё]*\s*№?\s*|№\s*)%d(?!\d)' % (slovo, nomer),
                          tekst))


def cmd_da(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    reshenie = next((r for r in cikl.get('resheniya', []) if r['nomer'] == a.nomer), None)
    if reshenie is None:
        raise Oshibka(f'Решения №{a.nomer} в журнале нет.')
    if reshenie.get('rezhim') != 'posle_da':
        raise Oshibka(f'Решение №{a.nomer} не ждёт «да»: по PERMISSIONS.md оно в полномочиях агента.')
    if reshenie.get('da') or reshenie.get('otkaz'):
        raise Oshibka(f'По решению №{a.nomer} человек уже ответил. Ответ не переписывается.')
    slovo = 'нет' if a.otkaz else 'да'
    istochnik = odna_stroka(a.istochnik)
    iz_fayla = 'OT-CHELOVEKA' in istochnik.upper()
    v_kruge = krug_idet(papka, segodnya)
    v_fayle = otvet_v_fayle(papka, slovo, a.nomer)
    if (iz_fayla or v_kruge) and not v_fayle:
        raise Oshibka(f'В OT-CHELOVEKA.md нет строки «{slovo} №{a.nomer}». Ответ человека записывается только '
                      'по его словам' + (': идёт круг, разговора с человеком сейчас нет.' if v_kruge else '.'))
    if v_fayle:
        istochnik = 'OT-CHELOVEKA.md'
    istochnik = istochnik or 'разговор'
    zapis = {'data': segodnya.isoformat(), 'istochnik': istochnik}
    reshenie['otkaz' if a.otkaz else 'da'] = zapis
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - «{slovo}» человека на решение №{a.nomer}. Записано командой da, '
                     f'источник: {istochnik}')
    obnovit_gipotezy(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    if a.otkaz:
        print(f'Записано «нет» человека на решение №{a.nomer}. Решение закрыто, задачи по нему не берутся.')
    else:
        print(f'Записано «да» человека на решение №{a.nomer}. Теперь по нему можно брать задачи.')
    return 0


def cmd_predlozhenie(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    zametil, predlagayu = odna_stroka(a.chto_zametil), odna_stroka(a.chto_predlagayu)
    if len(zametil) < 5 or len(predlagayu) < 5:
        raise Oshibka('Нужны обе части: --chto-zametil "…" и --chto-predlagayu "…".')
    cikl.setdefault('predlozheniya', []).append(
        {'data': segodnya.isoformat(), 'zametil': zametil, 'predlagayu': predlagayu})
    put = papka / 'PREDLOZHENIYA.md'
    if put.exists():
        pisat(put, re.sub(r'(?m)^_Пока пусто\._\n\n?', '', chitat(put)))
    dopisat_v_razdel(papka / 'PREDLOZHENIYA.md', 'Предложения',
                     f'- {dmg(segodnya)} - заметил: {zametil} - предлагаю: {predlagayu}')
    pisat_json(papka / 'cikl.json', cikl)
    print('Предложение записано в PREDLOZHENIYA.md и попадёт в итог дня. Решает человек.')
    return 0


def cmd_podtverdit(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "что изменил и зачем".')
    izmeneno = izmeneno_v_obhod(papka, cikl)
    problemy = problemy_otricatelnogo(papka, cikl)
    if not izmeneno and not problemy:
        print('Подтверждать нечего: AGENT.md, GOALS.md, THINKING.md, PERMISSIONS.md, cikl.json и гипотезы, '
              'которые не сработали, совпадают с последней записью инструмента.')
        return 0
    istochnik = istochnik_komandy(papka, cikl, a, segodnya, 'podtverdit')
    cel = cikl['cel']
    cel_md = cel_iz_md(papka)
    if cel_md != cel:
        raise Oshibka(f'Цель в GOALS.md ({fmt(cel_md)}) и в cikl.json ({fmt(cel)}) расходится. Руками цель не правят. '
                      'Запиши нужную цель командой: cel --novaya N --prichina "…" - она поправит оба файла.')
    shag = cikl.get('shag')
    if shag_iz_md(papka) != shag or not isinstance(shag, (int, float)) or shag <= 0:
        raise Oshibka('Шаг плана целей в GOALS.md и в cikl.json расходится. Руками его не правят. '
                      'Запиши нужный шаг командой: plan --shag N --prichina "…".')
    if cel <= 0 or (cikl.get('maksimum') is not None and cel > cikl['maksimum']):
        raise Oshibka('Цель в cikl.json должна быть больше 0 и не выше верхней границы шкалы.')
    try:
        prava_sovpadayut = chitat(papka / 'PERMISSIONS.md') == tekst_prava_md(cikl)
        for kod, znachenie in cikl.get('prava', {}).items():
            proverit_pravo(kod, znachenie)
    except (OSError, Oshibka):
        prava_sovpadayut = False
    if not prava_sovpadayut:
        raise Oshibka('Полномочия в PERMISSIONS.md и в cikl.json расходятся или изменены руками. Руками их не правят. '
                      'Запиши нужное командой: prava izmenit --deystvie <код> --znachenie <значение> --prichina "…" - '
                      'она соберёт PERMISSIONS.md заново.')
    istoriya = cikl.setdefault('istoriya_celey', [])
    if not istoriya or istoriya[-1]['cel'] != cel:
        istoriya.append({'data': segodnya.isoformat(), 'cel': cel,
                         'bylo': istoriya[-1]['cel'] if istoriya else None,
                         'prichina': f'правка человека: {prichina}'})
        dopisat_v_razdel(papka / 'GOALS.md', 'История целей',
                         f'- {dmg(segodnya)} - {fmt(cel)} - правка человека: {prichina}')
    cikl['cel_cheloveka'] = cel
    if problemy:
        punkty = {nomer_punkta(p): p for p in punkty_razdela(papka / 'EXPERIENCE.md', NE_SRABOTALI)}
        for zapis in cikl.get('otricatelnyy', []):
            sostoyanie = dict(problemy).get(zapis['nomer'])
            if sostoyanie == 'изменена':
                zapis['stroka'] = punkty[zapis['nomer']]
            elif sostoyanie == 'стёрта':
                zapis['snyata_chelovekom'] = segodnya.isoformat()
        izmeneno = izmeneno + ['EXPERIENCE.md, гипотезы, которые не сработали: '
                               + ', '.join(f'№{n} {chto}' for n, chto in problemy)]
    cikl.setdefault('pravki', []).append(
        {'data': segodnya.isoformat(), 'izmeneno': izmeneno, 'prichina': prichina, 'istochnik': istochnik})
    dopisat_v_razdel(papka / ZHURNAL, 'Журнал решений',
                     f'- {dm(segodnya)} - подтверждена правка ({", ".join(izmeneno)}). Записано командой podtverdit, '
                     f'причина: {prichina}, источник: {istochnik}')
    obnovit_otpechatki(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Правка человека подтверждена: {", ".join(izmeneno)}. Запись добавлена в журнал ZHURNAL.md.')
    return 0


# ---------- разбор командной строки ----------

def sobrat_razbor() -> Razbor:
    r = Razbor(prog='cikl.py', description=OPISANIE, epilog=PRO_PAPKU)
    komandy = r.add_subparsers(dest='komanda', required=True, metavar='<команда>')

    def obshee(p, pro_datu='день круга, по умолчанию сегодня'):
        p.add_argument('--papka', help='папка цикла; по умолчанию CIKL_PAPKA или текущая папка')
        p.add_argument('--data', type=data_arg, metavar='ГГГГ-ММ-ДД', help=pro_datu)
        return p

    p = komandy.add_parser('init', help='создать папку цикла из шаблонов',
                           description='Создаёт папку цикла. Существующую непустую папку не перезаписывает.')
    p.add_argument('--papka', help='новая папка цикла (обязательно)')
    p.add_argument('--napravlenie', required=True, help='что ведём и для кого')
    p.add_argument('--rol', required=True, help='кем нанят цикл, например «директор по продажам»')
    p.add_argument('--metrika', required=True, help='что меряем, например «посетители из поиска в день»')
    p.add_argument('--cel', required=True, type=chislo_arg, help='цель числом')
    p.add_argument('--edinica', required=True, help='единица работы так, чтобы читалось «до 5 …»: статей, писем')
    p.add_argument('--potolok', required=True, type=int, help='самое большее единиц работы в день')
    p.add_argument('--istochnik', required=True, help='где лежит цифра и какой командой её прочитать')
    p.add_argument('--shag', required=True, type=chislo_arg,
                   help='шаг плана целей: взял цель - следующая на столько выше (конверсия 10%%, цель 11%% - шаг 1)')
    p.add_argument('--auditoriya', default='', help='для кого работаем, если не сказано в направлении')
    p.add_argument('--ispolniteli', default='отдельный исполнитель на каждую единицу работы',
                   help='кто исполнители и что они умеют')
    p.add_argument('--vremya', default='каждый день в 07:00', help='когда запускается круг')
    p.add_argument('--svedeniya', default='нет: исполнители не пишут цен, обещаний и случаев из практики',
                   help='где лежат сведения о деле: цены, условия, контакт для заявки, прошлые удачные работы')
    p.add_argument('--chuzhoy-opyt', dest='chuzhoy_opyt',
                   default='нет: на вопрос 1 цикл отвечает опытом человека из EXPERIENCE.md и чужих примеров не выдумывает',
                   help='где смотреть тех, кто уже достигал такого результата: конкуренты, их воронки, поиск, примеры')
    p.add_argument('--kuda-itog', dest='kuda_itog', default='в файл ITOG.md в папке дня',
                   help='куда слать итог дня человеку')
    p.add_argument('--zveno', action='append', metavar='"название | цифра | где взять"',
                   help='звено цепочки результата; параметр повторяется на каждое звено')
    p.add_argument('--porog', default='не заданы: до ответа человека новое идёт только малой пробой, без расширения',
                   help='пороги «доказал или не доказал»: сколько и за какой срок')
    p.add_argument('--srok-bez-cifry', dest='srok_bez_cifry', type=int, default=SROK_BEZ_CIFRY,
                   help=f'через сколько дней работа без цифры снимается, по умолчанию {SROK_BEZ_CIFRY}')
    p.add_argument('--prava', action='append', metavar='код=значение',
                   help='полномочие, отличное от значения по умолчанию; параметр повторяется')
    p.add_argument('--limit-trat', dest='limit_trat', type=chislo_arg, default=0,
                   help='лимит трат в день, по умолчанию 0: любая трата только после «да»')
    p.add_argument('--maksimum', type=chislo_arg,
                   help='верхняя граница шкалы, если она есть (для доли в процентах - 100)')
    p.add_argument('--data', type=data_arg, metavar='ГГГГ-ММ-ДД', help='день создания, по умолчанию сегодня')
    p.set_defaults(delo=cmd_init)

    p = obshee(komandy.add_parser('zamer', help='записать цифру за день в ряд'),
               'за какой день цифра, по умолчанию вчера')
    p.add_argument('--znachenie', type=chislo_arg, help='цифра из источника')
    p.add_argument('--zveno', type=int, help='номер звена цепочки: цифра пишется в ряд этого звена')
    p.add_argument('--net-dannyh', dest='net_dannyh', action='store_true',
                   help='источник не ответил: записать «нет данных», а не 0')
    p.add_argument('--istochnik', default='', help='откуда цифра; по умолчанию источник из cikl.json')
    p.add_argument('--ispravit', action='store_true',
                   help='дописать исправление за уже записанный день, старая строка остаётся')
    p.set_defaults(delo=cmd_zamer)

    p = obshee(komandy.add_parser('tablo', help='цифры против цели и план целей'))
    p.add_argument('--primenit', action='store_true', help='записать следующую цель по плану целей, если эта взята')
    p.set_defaults(delo=cmd_tablo)

    p = obshee(komandy.add_parser('den', help='завести день: в день - 1 круг'))
    p.add_argument('--siloy', action='store_true', help='завести день не на сегодня (для проверок)')
    p.set_defaults(delo=cmd_den)

    p = obshee(komandy.add_parser('reshenie', help='записать решение с гипотезой и датой сверки'))
    p.add_argument('--chto', required=True, help='что решил')
    p.add_argument('--gipoteza', required=True, help='какой цифры ждёшь и почему')
    p.add_argument('--sverit', type=data_arg, metavar='ГГГГ-ММ-ДД', help='когда сверить с цифрами (обязательно)')
    p.add_argument('--deystvie', help='вид действия из PERMISSIONS.md (обязательно): ' + ', '.join(DEYSTVIYA))
    p.add_argument('--zveno', type=int, help='номер звена цепочки из THINKING.md, на котором меняется способ работы')
    p.add_argument('--opyt-net', dest='opyt_net', default='',
                   help='совпадений с отрицательным опытом нет: с какими записями сверил и почему не совпадает')
    p.add_argument('--sovpalo', type=int, help='номер записи отрицательного опыта, с которой решение совпало')
    p.add_argument('--uslovie-vypolneno', dest='uslovie_vypolneno', default='',
                   help='к --sovpalo: почему условие возврата из этой записи выполнено')
    p.add_argument('--summa', type=chislo_arg, help='для действия traty: сумма траты')
    p.set_defaults(delo=cmd_reshenie)

    p = obshee(komandy.add_parser('sverka', help='записать итог сверки решения'))
    p.add_argument('--nomer', required=True, type=int, help='номер решения из журнала')
    p.add_argument('--itog', required=True, choices=list(ZNAKI), help='da - сработало, net - нет, zhdem - рано судить')
    p.add_argument('--cifry', required=True, help='что ждал и что вышло, цифрами')
    p.add_argument('--sverit', type=data_arg, metavar='ГГГГ-ММ-ДД',
                   help=f'для zhdem: новая дата сверки, по умолчанию через {PERENOS_SVERKI_DNEY} дня')
    p.add_argument('--dosrochno', action='store_true', help='сверить раньше назначенного срока')
    p.add_argument('--chto-ne-rabotaet', dest='chto_ne_rabotaet', default='',
                   help='для net: способ работы, который не сработал, без дат и номеров; новая запись в опыт')
    p.add_argument('--pochemu', default='', help='к --chto-ne-rabotaet: почему не сработало')
    p.add_argument('--vernutsya-esli', dest='vernutsya_esli', default='',
                   help='к --chto-ne-rabotaet: при каком условии можно вернуться')
    p.add_argument('--k-zapisi', dest='k_zapisi', type=int,
                   help='для net: та же причина, что в записи №N отрицательного опыта; новая запись не создаётся')
    p.add_argument('--bez-opyta', dest='bez_opyta', default='',
                   help='для net: результат в пределах ожидаемого, в опыт не идёт; напиши почему')
    p.set_defaults(delo=cmd_sverka)

    z = komandy.add_parser('zadacha', help='задачи исполнителей: vzyat и status')
    deystviya = z.add_subparsers(dest='deystvie', required=True, metavar='<действие>')
    p = obshee(deystviya.add_parser('vzyat', help='взять единицу работы, печатает номер задачи'))
    p.add_argument('--chto', required=True, help='что берём')
    p.add_argument('--pochemu', required=True, help='почему это ведёт к цели')
    p.add_argument('--reshenie', required=True, type=int, help='номер решения из журнала, по которому берётся задача')
    p.add_argument('--ispolnitel', default='', help='кто делает')
    p.set_defaults(delo=cmd_zadacha)
    p = obshee(deystviya.add_parser('status', help='сменить статус задачи'))
    p.add_argument('--nomer', required=True, type=int, help='номер задачи')
    p.add_argument('--status', required=True, choices=list(STATUSY_KOMANDY), help='новый статус')
    p.add_argument('--zametka', default='', help='1-2 фразы: что сделано или причина; для возврата и снятия обязательна')
    p.add_argument('--gde', default='', help='где лежит результат; сохраняется и не затирается заметками')
    p.set_defaults(delo=cmd_zadacha)

    p = obshee(komandy.add_parser('otkryto', help='сколько задач дня не закрыто'))
    p.set_defaults(delo=cmd_otkryto)

    o = komandy.add_parser('opyt', help='опыт: rabotaet, ne-rabotaet, pokazat')
    vidy = o.add_subparsers(dest='chto_delat', required=True, metavar='<действие>')
    p = obshee(vidy.add_parser('rabotaet', help=f'записать в «{ZNANIYA}»: до {PREDEL_ZNANIY} пунктов'),
               'дата замера, по умолчанию сегодня')
    p.add_argument('--chto', required=True, help='что делали')
    p.add_argument('--cifra', required=True, help='какая цифра вышла')
    p.add_argument('--usloviya', required=True, help='при каких условиях сработало')
    p.add_argument('--reshenie', type=int, help='номер решения, из сверки которого запись')
    p.add_argument('--vmesto', type=int, help=f'номер пункта, который новый вытесняет, когда пунктов уже {PREDEL_ZNANIY}')
    p.set_defaults(delo=cmd_opyt)
    p = obshee(vidy.add_parser('ne-rabotaet', help=f'записать в «{NE_SRABOTALI}»: отрицательный опыт'),
               'дата записи, по умолчанию сегодня')
    p.add_argument('--chto', required=True, help='что делали')
    p.add_argument('--cifra', required=True, help='какая цифра вышла')
    p.add_argument('--pochemu', required=True, help='почему не сработало')
    p.add_argument('--vernutsya-esli', dest='vernutsya_esli', required=True, help='при каком условии можно вернуться')
    p.add_argument('--reshenie', type=int, help='номер решения, из сверки которого запись')
    p.set_defaults(delo=cmd_opyt)
    p = obshee(vidy.add_parser('pokazat', help='показать весь опыт'))
    p.set_defaults(delo=cmd_opyt)

    pr = komandy.add_parser('prava', help='полномочия: pokazat, izmenit')
    vidy = pr.add_subparsers(dest='chto_delat', required=True, metavar='<действие>')
    p = obshee(vidy.add_parser('pokazat', help='показать полномочия и лимит трат'))
    p.set_defaults(delo=cmd_prava)
    p = obshee(vidy.add_parser(
        'izmenit', help='человек меняет полномочие; только в разговоре с ним',
        description='Меняет полномочие по слову человека: пишет cikl.json, собирает PERMISSIONS.md заново и дописывает '
                    'строку в журнал. Только в разговоре с человеком. В круге по расписанию не запускать.'),
        'день правки, по умолчанию сегодня')
    p.add_argument('--deystvie', help='код вида действия: ' + ', '.join(DEYSTVIYA))
    p.add_argument('--znachenie', help='новое значение: ' + ', '.join(ZNACHENIYA_PRAV))
    p.add_argument('--limit-trat', dest='limit_trat', type=chislo_arg, help='новый лимит трат в день')
    p.add_argument('--prichina', required=True, help='почему полномочия меняются, словами человека')
    p.add_argument('--stroka', default='', help='точная строка человека из OT-CHELOVEKA.md; в круге без неё команда не исполняется')
    p.set_defaults(delo=cmd_prava)

    p = obshee(komandy.add_parser(
        'da', help='ответ человека на решение, которое ждёт «да»',
        description='Записывает ответ человека на решение, которое ждёт «да». Пока идёт круг (день заведён, итог '
                    'не записан), ответ записывается, только если в OT-CHELOVEKA.md есть строка человека «да №N» '
                    'или «нет №N»: инструмент ищет её сам. Вне круга это ответ человека в разговоре. '
                    'Источник ответа попадает в журнал и в итог дня.'), 'день ответа, по умолчанию сегодня')
    p.add_argument('--nomer', required=True, type=int, help='номер решения')
    p.add_argument('--istochnik', default='', help=argparse.SUPPRESS)
    p.add_argument('--otkaz', action='store_true', help='человек ответил «нет»: решение закрывается')
    p.set_defaults(delo=cmd_da)

    p = obshee(komandy.add_parser('predlozhenie', help='предложение человеку: как изменить цикл, или просьба о новом инструменте'))
    p.add_argument('--chto-zametil', dest='chto_zametil', required=True, help='что заметил')
    p.add_argument('--chto-predlagayu', dest='chto_predlagayu', required=True, help='что предлагаешь')
    p.set_defaults(delo=cmd_predlozhenie)

    p = obshee(komandy.add_parser('itog', help='записать итог дня'))
    p.add_argument('--vyvod', default='', help='короткий вывод цикла: что понял и что проверить человеку')
    p.set_defaults(delo=cmd_itog)

    p = obshee(komandy.add_parser('proverka', help='красные флаги цикла'))
    p.set_defaults(delo=cmd_proverka)

    p = obshee(komandy.add_parser(
        'cel', help='человек меняет цель, вверх или вниз; только в разговоре с ним',
        description='Меняет цель по слову человека, в любую сторону: пишет cikl.json, GOALS.md с историей и строку '
                    'в журнал. Только в разговоре с человеком. В круге по расписанию не запускать.'),
        'день правки, по умолчанию сегодня')
    p.add_argument('--novaya', required=True, type=chislo_arg, help='новая цель числом')
    p.add_argument('--prichina', required=True, help='почему цель меняется, словами человека')
    p.add_argument('--stroka', default='', help='точная строка человека из OT-CHELOVEKA.md; в круге без неё команда не исполняется')
    p.set_defaults(delo=cmd_cel)

    p = obshee(komandy.add_parser(
        'plan', help='человек меняет шаг плана целей; только в разговоре с ним',
        description='Меняет шаг плана целей по слову человека: пишет cikl.json, GOALS.md и строку в журнал. '
                    'Только в разговоре с человеком. В круге по расписанию не запускать.'),
        'день правки, по умолчанию сегодня')
    p.add_argument('--shag', required=True, type=chislo_arg, help='новый шаг: на сколько выше следующая цель')
    p.add_argument('--prichina', required=True, help='почему шаг меняется, словами человека')
    p.add_argument('--stroka', default='', help='точная строка человека из OT-CHELOVEKA.md; в круге без неё команда не исполняется')
    p.set_defaults(delo=cmd_plan)

    p = obshee(komandy.add_parser('podtverdit', help='человек подтверждает свою правку AGENT.md, GOALS.md или THINKING.md'),
               'день правки, по умолчанию сегодня')
    p.add_argument('--prichina', required=True, help='что поменял человек и зачем, его словами')
    p.add_argument('--stroka', default='', help='точная строка человека из OT-CHELOVEKA.md; в круге без неё команда не исполняется')
    p.set_defaults(delo=cmd_podtverdit)
    return r


def vynut_papku(argv: list):
    """--papka можно писать где угодно: до команды, после неё, после vzyat или status."""
    ostalnoe, papka, i = [], None, 0
    while i < len(argv):
        slovo = argv[i]
        if slovo == '--papka':
            if i + 1 >= len(argv):
                raise Oshibka('После --papka нужен путь к папке цикла.')
            papka, i = argv[i + 1], i + 2
        elif slovo.startswith('--papka='):
            papka, i = slovo.split('=', 1)[1], i + 1
        else:
            ostalnoe.append(slovo)
            i += 1
    return ostalnoe, papka


def main(argv=None) -> int:
    try:
        argv, papka = vynut_papku(list(sys.argv[1:] if argv is None else argv))
        a = sobrat_razbor().parse_args(argv)
        a.papka = papka
        if a.delo is cmd_init:
            return a.delo(a)
        with zamok(papka_cikla(a)):
            return a.delo(a)
    except Oshibka as oshibka:
        soobshit(f'Отказ: {oshibka}')
        return 1


if __name__ == '__main__':
    sys.exit(main())
