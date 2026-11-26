#!/usr/bin/env python3
"""Цикл на результат: инструмент главного агента.

1 файл, Python 3.9+, только стандартная библиотека, в сеть не ходит.
Считает и записывает то, что агент не должен править руками: ряд замеров,
табло и цель, журнал решений и сверок, задачи исполнителей, итог дня.

Папка цикла (создаёт команда init):
  AGENT.md             промпт главного агента: роль, цель, порядок дня
  CEL.md               цель числом, чем меряется, срок отсечки
  cikl.json            то же в машинном виде, читает инструмент
  zamery/ryad.jsonl    сырые цифры по дням, пишет только инструмент
  STRATEGY.md          что работает, правила, журнал решений, итоги сверки, итоги дней
  den/ГГГГ-ММ-ДД/      PLAN.md, ZADACHI.md (собирается из zadachi.json), ITOG.md, gotovoe/
  OT-CHELOVEKA.md      файл для человека: ответы агенту и отметки, агент читает и не правит

Команды:
  init        создать папку цикла из шаблонов
  zamer       записать цифру за день в ряд
  tablo       вчера, среднее за 7 дней, лучший день, процент цели, дни до отсечки
  den         завести день (1 круг в день)
  reshenie    записать решение с гипотезой и датой сверки
  sverka      записать итог сверки решения
  zadacha     vzyat - взять единицу работы, status - сменить статус
  otkryto     сколько задач дня не закрыто (код 0, только если их 0)
  itog        записать итог дня
  proverka    красные флаги (код 1, если есть хотя бы 1)
  cel         человек меняет цель, вверх или вниз
  otsechka    человек меняет срок отсечки
  podtverdit  человек подтверждает свою правку AGENT.md

Команды cel, otsechka и podtverdit - только в разговоре с человеком, в круге по расписанию их не запускают.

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

MNOZHITEL = 1.25          # правило «достиг - превзойди»
DNEY_V_OKNE = 7           # среднее считается за 7 дней до сегодняшнего
PREDEL_CHTO_RABOTAET = 8  # «Что работает» - не длиннее 8 пунктов
PERENOS_SVERKI_DNEY = 3   # «ждём» без новой даты переносит сверку на 3 дня
PREDEL_PERENOSOV = 2      # «ждём» по 1 решению - не больше 2 раз
DNEY_BEZ_GOTOVOGO = 3     # столько дней подряд без готового - красный флаг
MOLCHIT_MINUT = 60        # задача без смены статуса дольше часа - проверить исполнителя

PREDEL_ZAMETKI = 200      # в таблицах заметка обрезается, полная остаётся в zadachi.json
IMYA_ZAMKA = '.zamok'     # файл-замок в папке цикла: пишет в неё 1 процесс за раз

# поля cikl.json, которые агент менять не должен: за ними следит отпечаток
PASPORT = ('napravlenie', 'metrika', 'cel', 'cel_cheloveka', 'maksimum',
           'edinica', 'potolok', 'istochnik', 'otsechka')


OPISANIE = ('Цикл на результат: инструмент главного агента.\n'
            'Считает и записывает то, что агент не должен править руками: ряд замеров, табло и цель,\n'
            'журнал решений и сверок, задачи исполнителей, итог дня. В сеть не ходит.')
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
        f = open(papka / IMYA_ZAMKA, 'a')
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
    os.replace(vremennyy, put)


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


def obnovit_otpechatki(papka: Path, cikl: dict, fayly=('AGENT.md', 'CEL.md')) -> None:
    heshi = cikl.setdefault('heshi', {})
    for imya in fayly:
        heshi[imya] = otpechatok(papka / imya)
    heshi['pasport'] = otpechatok_pasporta(cikl)


def izmeneno_v_obhod(papka: Path, cikl: dict) -> list:
    """Что изменено без инструмента: имена файлов и «cikl.json»."""
    heshi = cikl.get('heshi', {})
    izmeneno = [imya for imya in ('AGENT.md', 'CEL.md') if heshi.get(imya) != otpechatok(papka / imya)]
    if heshi.get('pasport') != otpechatok_pasporta(cikl):
        izmeneno.append('cikl.json')
    return izmeneno


# ---------- разделы STRATEGY.md и CEL.md ----------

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
    if a.otsechka <= segodnya:
        raise Oshibka(f'Срок отсечки {dmg(a.otsechka)} уже наступил. Отсечка - день в будущем, '
                      'когда человек выключит цикл, если результата нет.')
    if a.maksimum is not None and a.maksimum < a.cel:
        raise Oshibka('Верхняя граница шкалы не может быть меньше цели.')
    teksty = {k: odna_stroka(getattr(a, k)) for k in
              ('napravlenie', 'rol', 'metrika', 'edinica', 'istochnik', 'u_cheloveka',
               'auditoriya', 'ispolniteli', 'vremya', 'kuda_itog', 'svedeniya')}
    for k in ('napravlenie', 'rol', 'metrika', 'edinica', 'istochnik', 'u_cheloveka'):
        if not teksty[k]:
            raise Oshibka(f'Параметр --{k.replace("_", "-")} пустой: без него цикл не создаётся.')
    cel = akkuratno(a.cel)
    maksimum = akkuratno(a.maksimum)
    instrument = 'python3 ' + shlex.quote(str(Path(__file__).resolve()))
    znacheniya = {
        'направление': teksty['napravlenie'],
        'аудитория': teksty['auditoriya'] or 'те, кто назван в направлении',
        'роль': teksty['rol'],
        'что меряем': teksty['metrika'],
        'цель': fmt(cel),
        'единица': teksty['edinica'],
        'потолок': str(a.potolok),
        'источник': teksty['istochnik'],
        'отсечка': dmg(a.otsechka),
        'у человека': teksty['u_cheloveka'],
        'исполнители': teksty['ispolniteli'],
        'время запуска': teksty['vremya'],
        'куда слать итог': teksty['kuda_itog'],
        'сведения о деле': teksty['svedeniya'],
        'верхняя граница': fmt(maksimum) if maksimum is not None else 'нет',
        'папка цикла': str(papka),
        'инструмент': instrument,
        'навык': str(NAVYK),
        'дата': dmg(segodnya),
    }
    gotovye = {imya: zapolnit(shablon(imya), znacheniya)
               for imya in ('AGENT.md', 'CEL.md', 'STRATEGY.md', 'OT-CHELOVEKA.md')}
    shablon('PLAN.md')  # проверяем заранее: он понадобится команде den

    (papka / 'zamery').mkdir(parents=True, exist_ok=True)
    (papka / 'den').mkdir(exist_ok=True)
    for imya, tekst in gotovye.items():
        pisat(papka / imya, tekst)
    pisat(papka / 'zamery' / 'ryad.jsonl', '')
    cikl = {
        'versiya': 1,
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
        'otsechka': a.otsechka.isoformat(),
        'u_cheloveka': teksty['u_cheloveka'],
        'ispolniteli': teksty['ispolniteli'],
        'vremya': teksty['vremya'],
        'kuda_itog': teksty['kuda_itog'],
        'svedeniya': teksty['svedeniya'],
        'istoriya_celey': [{'data': segodnya.isoformat(), 'cel': cel, 'prichina': 'начальная цель, поставил человек'}],
        'resheniya': [],
        'pravki': [],
        'heshi': {},
    }
    obnovit_otpechatki(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Цикл создан: {papka}')
    print('  AGENT.md, CEL.md, STRATEGY.md, zamery/ryad.jsonl, cikl.json')
    print('  OT-CHELOVEKA.md - файл для человека: ответы агенту, отметки о выкладке, решения по задачам')
    print(f'Цель: {fmt(cel)} - {teksty["metrika"]}. Отсечка: {dmg(a.otsechka)}, '
          f'до неё {(a.otsechka - segodnya).days} дн.')
    print('Дальше: первый замер (zamer), потом первый день (den).')
    return 0


# ---------- замеры и табло ----------

def prochitat_ryad(papka: Path) -> list:
    put = papka / 'zamery' / 'ryad.jsonl'
    stroki = []
    if put.exists():
        for nomer, s in enumerate(chitat(put).splitlines(), 1):
            if not s.strip():
                continue
            try:
                stroki.append(json.loads(s))
            except json.JSONDecodeError:
                raise Oshibka(f'zamery/ryad.jsonl, строка {nomer}: не читается. '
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
    stroki = prochitat_ryad(papka)
    prezhnyaya = po_dnyam(stroki).get(den.isoformat())
    if prezhnyaya is not None and not a.ispravit:
        raise Oshibka(f'Замер за {dm(den)} уже записан: {fmt(prezhnyaya.get("znachenie"))}. '
                      'Вторая запись за тот же день отклонена. Если цифра в источнике изменилась, '
                      'добавь --ispravit: новая строка допишется с пометкой, старая останется в ряду.')
    stroka = {
        'data': den.isoformat(),
        'znachenie': znachenie,
        'istochnik': odna_stroka(a.istochnik) or cikl.get('istochnik', ''),
        'zapisano': seychas().isoformat(timespec='seconds'),
    }
    if prezhnyaya is not None:
        stroka['ispravlenie'] = True
        stroka['bylo'] = prezhnyaya.get('znachenie')
    put = papka / 'zamery' / 'ryad.jsonl'
    put.parent.mkdir(parents=True, exist_ok=True)
    with put.open('a', encoding='utf-8') as f:
        f.write(json.dumps(stroka, ensure_ascii=False) + '\n')
    if prezhnyaya is not None:
        print(f'Замер за {dm(den)} исправлен: было {fmt(prezhnyaya.get("znachenie"))}, стало {fmt(znachenie)}. '
              'Прежняя строка осталась в ряду.')
    else:
        print(f'Замер за {dm(den)} записан: {fmt(znachenie)}.')
    return 0


def shag_okrugleniya(cel) -> int:
    return 1 if cel < 10 else 10 if cel < 100 else 100


def novaya_cel(cel, srednee, luchshiy, maksimum=None):
    """Правило «достиг - превзойди»: 1,25 × большее из (среднее за 7 дней, лучший день), вверх до шага."""
    osnova = max(srednee, luchshiy)
    shag = shag_okrugleniya(cel)
    novaya = math.ceil(round(osnova * MNOZHITEL / shag, 9)) * shag
    if maksimum is not None:
        novaya = min(novaya, maksimum)
    return akkuratno(novaya)


def poschitat_tablo(cikl: dict, stroki: list, segodnya: date) -> dict:
    dni = po_dnyam(stroki)

    def znachenie(den: date):
        s = dni.get(den.isoformat())
        return None if s is None else s.get('znachenie')

    vchera = segodnya - timedelta(days=1)
    okno = [znachenie(segodnya - timedelta(days=i)) for i in range(1, DNEY_V_OKNE + 1)]
    izvestnye = [v for v in okno if v is not None]
    srednee = sum(izvestnye) / len(izvestnye) if izvestnye else None
    proshlye = [(s['znachenie'], s['data']) for s in dni.values()
                if s.get('znachenie') is not None and s['data'] < segodnya.isoformat()]
    luchshiy = max(proshlye) if proshlye else None
    cel = cikl['cel']
    maksimum = cikl.get('maksimum')
    dostignuta = len(izvestnye) == DNEY_V_OKNE and srednee >= cel
    predlozhenie = None
    na_granice = False
    if dostignuta:
        predlozhenie = novaya_cel(cel, srednee, luchshiy[0], maksimum)
        if predlozhenie <= cel:
            predlozhenie, na_granice = None, True
    return {
        'segodnya': segodnya, 'vchera_data': vchera, 'vchera': znachenie(vchera),
        'srednee': srednee, 'izvestno': len(izvestnye),
        'luchshiy': luchshiy[0] if luchshiy else None,
        'luchshiy_data': date.fromisoformat(luchshiy[1]) if luchshiy else None,
        'cel': cel, 'cel_cheloveka': cikl.get('cel_cheloveka', cel),
        'dostignuta': dostignuta, 'novaya': predlozhenie, 'na_granice': na_granice,
        'do_otsechki': (date.fromisoformat(cikl['otsechka']) - segodnya).days,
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
        stroka_celi += f' (человек ставил {fmt(t["cel_cheloveka"])}, цель поднята по правилу «достиг - превзойди»)'
    print(stroka_celi)
    print(f'Вчера ({dm(t["vchera_data"])}): {s_procentom(t["vchera"])}')
    srednee = None if t['srednee'] is None else round(t['srednee'], 2)
    print(f'Среднее за {DNEY_V_OKNE} дней: {s_procentom(srednee)} (известно {t["izvestno"]} из {DNEY_V_OKNE})')
    if t['luchshiy'] is None:
        print('Лучший день: нет данных')
    else:
        print(f'Лучший день: {fmt(t["luchshiy"])} ({dm(t["luchshiy_data"])})')
    otsechka = date.fromisoformat(cikl['otsechka'])
    if t['do_otsechki'] > 0:
        print(f'До отсечки: {t["do_otsechki"]} дн. (отсечка {dmg(otsechka)})')
    else:
        print(f'Срок отсечки наступил {dmg(otsechka)}: продолжать цикл или выключить, решает человек.')

    k_sverke = [r for r in cikl.get('resheniya', [])
                if r.get('itog') is None and r['sverit'] <= segodnya.isoformat()]
    if k_sverke:
        print('Сегодня сверить: ' + ', '.join(
            f'№{r["nomer"]} (срок {dm(date.fromisoformat(r["sverit"]))})' for r in k_sverke))

    if t['novaya'] is not None:
        osnova = max(t['srednee'], t['luchshiy'])
        print(f'Цель достигнута: среднее за {DNEY_V_OKNE} дней {fmt(srednee)} не ниже цели {fmt(cel)}.')
        print(f'Правило «достиг - превзойди»: новая цель {fmt(t["novaya"])} '
              f'(1,25 × {fmt(round(osnova, 2))}, вверх до {shag_okrugleniya(cel)}'
              + (f', не выше границы {fmt(cikl["maksimum"])}' if cikl.get('maksimum') is not None else '') + ').')
    elif t['na_granice']:
        print(f'Цель достигнута, но она уже на верхней границе шкалы ({fmt(cikl.get("maksimum"))}). '
              'Выше поднять нельзя: держать уровень или сменить показатель, решает человек.')
    elif t['izvestno'] < DNEY_V_OKNE and t['srednee'] is not None and t['srednee'] >= cel:
        print(f'Среднее не ниже цели, но замеров {t["izvestno"]} из {DNEY_V_OKNE}: '
              'цель поднимается только по полной неделе.')

    if not a.primenit:
        if t['novaya'] is not None:
            print('Записать новую цель: та же команда с --primenit.')
        return 0
    if t['novaya'] is None:
        print('Новая цель не записана: правило «достиг - превзойди» сейчас не выполняется. '
              'Вниз цель инструментом не меняется.')
        return 0
    izmeneno = [x for x in izmeneno_v_obhod(papka, cikl) if x != 'AGENT.md']
    if izmeneno:
        raise Oshibka(f'{", ".join(izmeneno)}: изменено в обход инструмента, цель не трогаю. '
                      'Сначала человек смотрит правку и подтверждает её командой podtverdit.')
    novaya = t['novaya']
    prichina = (f'достиг - превзойди: среднее за {DNEY_V_OKNE} дней {fmt(srednee)}, '
                f'лучший день {fmt(t["luchshiy"])}')
    cikl['cel'] = novaya
    cikl.setdefault('istoriya_celey', []).append(
        {'data': segodnya.isoformat(), 'cel': novaya, 'bylo': cel, 'prichina': prichina})
    put_celi = papka / 'CEL.md'
    tekst, zamen = re.subn(r'(?m)^- Цель сейчас: .*$', f'- Цель сейчас: **{fmt(novaya)}**', chitat(put_celi), count=1)
    pisat(put_celi, tekst)
    if not zamen:
        dopisat_v_razdel(put_celi, 'Цель числом', f'- Цель сейчас: **{fmt(novaya)}**')
    dopisat_v_razdel(put_celi, 'История целей',
                     f'- {dmg(segodnya)} - {fmt(novaya)} - было {fmt(cel)}, {prichina}')
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Журнал решений',
                     f'- {dm(segodnya)} - цель поднята: {fmt(cel)} → {fmt(novaya)} ({prichina})')
    obnovit_otpechatki(papka, cikl, fayly=('CEL.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Новая цель записана: {fmt(cel)} → {fmt(novaya)}. Обновлены cikl.json, CEL.md и журнал в STRATEGY.md.')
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
        stroki.append(f'| {z["nomer"]} | {v_tablicu(z["chto"])} | {v_tablicu(z["pochemu"])} | '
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
    if not a.siloy and not segodnya <= den <= segodnya + timedelta(days=1):
        raise Oshibka(f'День {dmg(den)} - не сегодня и не завтра. Круг заводится на текущий день. '
                      'Для проверок на других датах есть --siloy.')
    mesto = papka_dnya(papka, den)
    tekst_plana = zapolnit(shablon('PLAN.md'), {
        'дата': dmg(den), 'что меряем': cikl['metrika'], 'цель': fmt(cikl['cel']),
        'потолок': str(cikl['potolok']), 'единица': cikl['edinica'],
    })
    try:
        mesto.mkdir(parents=True)
    except FileExistsError:
        soobshit(f'День {dmg(den)} уже заведён: в день - 1 круг. '
                 'Сегодня круг уже идёт или прошёл, новый не начинай.')
        return 1
    pisat(mesto / 'PLAN.md', tekst_plana)
    (mesto / 'gotovoe').mkdir(exist_ok=True)
    dannye = {'data': den.isoformat(), 'potolok': cikl['potolok'], 'edinica': cikl['edinica'],
              'zaveden': seychas().isoformat(timespec='seconds'), 'itog_zapisan': False, 'zadachi': []}
    pisat_json(mesto / 'zadachi.json', dannye)
    sobrat_zadachi_md(papka, den, dannye)
    print(f'День {dmg(den)} заведён: {mesto}')
    print(f'  PLAN.md - заполняет главный агент. ZADACHI.md - собирает инструмент. gotovoe/ - сюда исполнители кладут готовое. '
          f'Потолок: до {cikl["potolok"]} {cikl["edinica"]}, потолок - не норма.')
    if date.fromisoformat(cikl['otsechka']) <= den:
        print(f'Внимание: срок отсечки {dmg(date.fromisoformat(cikl["otsechka"]))} наступил. '
              'Напиши об этом человеку в итоге дня: продолжать или выключить, решает он.')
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
        if len(zadachi) >= dannye['potolok']:
            raise Oshibka(f'Потолок дня - {dannye["potolok"]} {dannye["edinica"]}, взято уже {len(zadachi)}. '
                          'Сверх потолка задача не заводится. Снятая задача место не освобождает.')
        nomer = len(zadachi) + 1
        zadachi.append({
            'nomer': nomer, 'chto': chto, 'pochemu': pochemu,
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


def cmd_itog(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    den = a.data or date.today()
    put, dannye = zagruzit_den(papka, den)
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
    stroki = [
        f'# Итог дня {dmg(den)}',
        '',
        f'- Готово {s["gotovo"]} из {s["vzyato"]} взятых, потолок {dannye["potolok"]} {dannye["edinica"]}.',
        f'- Снято {s["snyato"]}, ждут человека {s["zhdut"]}, не закрыто {s["otkryto"]}.',
        f'- Цифра накануне ({dm(t["vchera_data"])}): {nakanune} из цели {fmt(cel)}'
        + (f' - {procent(t["vchera"], cel)}.' if t['vchera'] is not None else '.'),
        f'- Среднее за {DNEY_V_OKNE} дней: {fmt(srednee)} (известно {t["izvestno"]} из {DNEY_V_OKNE}).',
        f'- До отсечки: {t["do_otsechki"]} дн.' if t['do_otsechki'] > 0
        else '- Срок отсечки наступил: продолжать или выключить, решает человек.',
        '',
        '## Единицы работы',
        '',
    ]
    if zadachi:
        stroki += ['| № | Что | Исполнитель | Статус | Заметка | Где лежит |', '|---|---|---|---|---|---|']
        stroki += [f'| {z["nomer"]} | {v_tablicu(z["chto"])} | {v_tablicu(z["ispolnitel"])} | '
                   f'{STATUSY[z["status"]]} | {v_tablicu(obrezat(poslednyaya_zametka(z)))} | '
                   f'{v_tablicu(z.get("gde", ""))} |' for z in zadachi]
    else:
        stroki.append('Сегодня единицы работы не взяты. Причина должна быть в PLAN.md.')
    zhdut = [z for z in zadachi if z['status'] == 'zhdet_cheloveka']
    if zhdut:
        stroki += ['', '## Ждут человека', '']
        stroki += [f'- №{z["nomer"]} {z["chto"]} - {poslednyaya_zametka(z)}' for z in zhdut]
    resheniya = [r for r in cikl.get('resheniya', []) if r['data'] == den.isoformat()]
    if resheniya:
        stroki += ['', '## Решения дня', '']
        stroki += [f'- №{r["nomer"]} {r["chto"]} - гипотеза: {r["gipoteza"]} - '
                   f'сверить {dm(date.fromisoformat(r["sverit"]))}' for r in resheniya]
    vyvod = (a.vyvod or '').strip()
    if vyvod:
        stroki += ['', '## Вывод главного агента', '', vyvod]
    stroki += ['', '_Файл пишет инструмент командой `itog`. «Готово» здесь - только то, что прошло приёмку._', '']
    pisat(papka_dnya(papka, den) / 'ITOG.md', '\n'.join(stroki))
    povtor = bool(dannye.get('itog_zapisan'))
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Итоги дней',
                     f'- {dm(den)} - {korotko}' + (' (итог пересчитан)' if povtor else ''))
    dannye['itog_zapisan'] = True
    pisat_json(put, dannye)
    print(f'Итог дня {dm(den)}: {korotko}.')
    if s['otkryto']:
        print(f'Внимание: {ne_zakryto(s["otkryto"])}. Доведи или закрой с причиной и запусти itog ещё раз.')
    return 0


# ---------- решения и сверка ----------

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
    resheniya = cikl.setdefault('resheniya', [])
    nomer = len(resheniya) + 1
    resheniya.append({'nomer': nomer, 'data': segodnya.isoformat(), 'chto': chto, 'gipoteza': gipoteza,
                      'sverit': a.sverit.isoformat(), 'itog': None, 'sverki': []})
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Журнал решений',
                     f'- №{nomer} · {dm(segodnya)} - {chto} - {gipoteza} - сверить {dm(a.sverit)} - ⏳')
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Решение №{nomer} записано. Сверить {dm(a.sverit)}.')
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
    reshenie['sverki'].append(zapis)
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Итоги сверки', stroka)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Сверка решения №{a.nomer} записана: {ZNAKI[a.itog]}.'
          + (f' Новая дата сверки {dm(date.fromisoformat(reshenie["sverit"]))}.' if a.itog == 'zhdem' else ''))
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
                   if r.get('itog') is None and r['sverit'] < segodnya.isoformat()]
    if prosrocheno:
        spisok = ', '.join(f'№{r["nomer"]} (сверить {dm(date.fromisoformat(r["sverit"]))})' for r in prosrocheno)
        flagi.append(f'Решения с просроченной сверкой: {spisok}. Сверь каждое командой sverka.')

    punkty = punkty_razdela(papka / 'STRATEGY.md', 'Что работает')
    if len(punkty) > PREDEL_CHTO_RABOTAET:
        flagi.append(f'«Что работает» - {len(punkty)} пунктов, а предел {PREDEL_CHTO_RABOTAET}. '
                     'Оставь самое сильное по цифрам, остальное убери.')

    otsechka = date.fromisoformat(cikl['otsechka'])
    if segodnya >= otsechka:
        t = poschitat_tablo(cikl, list(dni.values()), segodnya)
        cel_cheloveka = cikl.get('cel_cheloveka', cikl['cel'])
        if t['srednee'] is None or t['srednee'] < cel_cheloveka:
            srednee = None if t['srednee'] is None else round(t['srednee'], 2)
            flagi.append(f'Срок отсечки {dmg(otsechka)} наступил, а среднее за {DNEY_V_OKNE} дней '
                         f'{fmt(srednee)} ниже цели {fmt(cel_cheloveka)}. Выключить цикл или дать новый срок, '
                         'решает человек.')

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
                     'Человек смотрит правку и либо возвращает как было, либо подтверждает командой podtverdit.')
    return flagi


def cmd_proverka(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    flagi = sobrat_flagi(papka, cikl, segodnya)
    if not flagi:
        print(f'Проверка на {dmg(segodnya)}: красных флагов нет.')
        return 0
    print(f'Проверка на {dmg(segodnya)}: красных флагов - {len(flagi)}')
    for n, flag in enumerate(flagi, 1):
        print(f'{n}. {flag}')
    return 1


def cel_iz_md(papka: Path):
    m = re.search(r'(?m)^- Цель сейчас: \*\*(.+?)\*\*', chitat(papka / 'CEL.md')) if (papka / 'CEL.md').exists() else None
    try:
        return akkuratno(chislo_arg(m.group(1))) if m else None
    except argparse.ArgumentTypeError:
        return None


def otsechka_iz_md(papka: Path):
    m = re.search(r'(?m)^- Отсечка: \*\*(\d\d)\.(\d\d)\.(\d{4})\*\*', chitat(papka / 'CEL.md')) \
        if (papka / 'CEL.md').exists() else None
    return date(int(m.group(3)), int(m.group(2)), int(m.group(1))) if m else None


def zamenit_stroku_cel_md(papka: Path, nachalo: str, novaya_stroka: str, razdel: str) -> None:
    put = papka / 'CEL.md'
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
    cikl['cel'] = novaya
    cikl['cel_cheloveka'] = novaya
    cikl.setdefault('istoriya_celey', []).append(
        {'data': segodnya.isoformat(), 'cel': novaya, 'bylo': bylo, 'prichina': f'человек: {prichina}'})
    zamenit_stroku_cel_md(papka, '- Цель сейчас: ', f'- Цель сейчас: **{fmt(novaya)}**', 'Цель числом')
    dopisat_v_razdel(papka / 'CEL.md', 'История целей',
                     f'- {dmg(segodnya)} - {fmt(novaya)} - было {fmt(bylo)}, человек: {prichina}')
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Журнал решений',
                     f'- {dm(segodnya)} - цель изменил человек: {fmt(bylo)} → {fmt(novaya)} ({prichina})')
    obnovit_otpechatki(papka, cikl, fayly=('CEL.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Цель записана: {fmt(bylo)} → {fmt(novaya)}. Обновлены cikl.json, CEL.md и журнал в STRATEGY.md.')
    return 0


def cmd_otsechka(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.segodnya or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "почему срок меняется".')
    if a.data <= segodnya:
        raise Oshibka(f'Срок отсечки {dmg(a.data)} уже наступил. Отсечка - день в будущем.')
    bylo = date.fromisoformat(cikl['otsechka'])
    if a.data == bylo and otsechka_iz_md(papka) == bylo:
        print(f'Срок отсечки уже {dmg(bylo)}: менять нечего.')
        return 0
    cikl['otsechka'] = a.data.isoformat()
    cikl.setdefault('istoriya_otsechek', []).append(
        {'data': segodnya.isoformat(), 'otsechka': a.data.isoformat(), 'bylo': bylo.isoformat(), 'prichina': prichina})
    zamenit_stroku_cel_md(papka, '- Отсечка: ', f'- Отсечка: **{dmg(a.data)}**', 'Срок отсечки')
    dopisat_v_razdel(papka / 'CEL.md', 'История целей',
                     f'- {dmg(segodnya)} - срок отсечки: {dmg(bylo)} → {dmg(a.data)}, человек: {prichina}')
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Журнал решений',
                     f'- {dm(segodnya)} - срок отсечки изменил человек: {dmg(bylo)} → {dmg(a.data)} ({prichina})')
    obnovit_otpechatki(papka, cikl, fayly=('CEL.md',))
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Срок отсечки записан: {dmg(bylo)} → {dmg(a.data)}. Обновлены cikl.json, CEL.md и журнал в STRATEGY.md.')
    return 0


def cmd_podtverdit(a) -> int:
    papka = papka_cikla(a)
    cikl = prochitat_cikl(papka)
    segodnya = a.data or date.today()
    prichina = odna_stroka(a.prichina)
    if len(prichina) < 5:
        raise Oshibka('Нужна причина словами человека: --prichina "что изменил и зачем".')
    izmeneno = izmeneno_v_obhod(papka, cikl)
    if not izmeneno:
        print('Подтверждать нечего: AGENT.md, CEL.md и cikl.json совпадают с последней записью инструмента.')
        return 0
    cel = cikl['cel']
    cel_md = cel_iz_md(papka)
    if cel_md != cel:
        raise Oshibka(f'Цель в CEL.md ({fmt(cel_md)}) и в cikl.json ({fmt(cel)}) расходится. Руками цель не правят. '
                      'Запиши нужную цель командой: cel --novaya N --prichina "…" - она поправит оба файла.')
    otsechka_md = otsechka_iz_md(papka)
    if otsechka_md is None or otsechka_md.isoformat() != cikl['otsechka']:
        raise Oshibka('Срок отсечки в CEL.md и в cikl.json расходится. Руками срок не правят. '
                      'Запиши нужный срок командой: otsechka --data ГГГГ-ММ-ДД --prichina "…".')
    if cel <= 0 or (cikl.get('maksimum') is not None and cel > cikl['maksimum']):
        raise Oshibka('Цель в cikl.json должна быть больше 0 и не выше верхней границы шкалы.')
    istoriya = cikl.setdefault('istoriya_celey', [])
    if not istoriya or istoriya[-1]['cel'] != cel:
        istoriya.append({'data': segodnya.isoformat(), 'cel': cel,
                         'bylo': istoriya[-1]['cel'] if istoriya else None,
                         'prichina': f'правка человека: {prichina}'})
        dopisat_v_razdel(papka / 'CEL.md', 'История целей',
                         f'- {dmg(segodnya)} - {fmt(cel)} - правка человека: {prichina}')
    cikl['cel_cheloveka'] = cel
    cikl.setdefault('pravki', []).append(
        {'data': segodnya.isoformat(), 'izmeneno': izmeneno, 'prichina': prichina})
    dopisat_v_razdel(papka / 'STRATEGY.md', 'Журнал решений',
                     f'- {dm(segodnya)} - правка человека ({", ".join(izmeneno)}): {prichina}')
    obnovit_otpechatki(papka, cikl)
    pisat_json(papka / 'cikl.json', cikl)
    print(f'Правка человека подтверждена: {", ".join(izmeneno)}. Запись добавлена в журнал STRATEGY.md.')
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
    p.add_argument('--rol', required=True, help='кем нанят главный агент, например «главный редактор»')
    p.add_argument('--metrika', required=True, help='что меряем, например «посетители из поиска в день»')
    p.add_argument('--cel', required=True, type=chislo_arg, help='цель числом')
    p.add_argument('--edinica', required=True, help='единица работы так, чтобы читалось «до 5 …»: статей, писем')
    p.add_argument('--potolok', required=True, type=int, help='самое большее единиц работы в день')
    p.add_argument('--istochnik', required=True, help='где лежит цифра и какой командой её прочитать')
    p.add_argument('--otsechka', required=True, type=data_arg, metavar='ГГГГ-ММ-ДД',
                   help='день, когда человек выключит цикл, если результата нет')
    p.add_argument('--u-cheloveka', required=True, dest='u_cheloveka', help='что остаётся у человека')
    p.add_argument('--auditoriya', default='', help='для кого работаем, если не сказано в направлении')
    p.add_argument('--ispolniteli', default='отдельный исполнитель на каждую единицу работы',
                   help='кто исполнители и что они умеют')
    p.add_argument('--vremya', default='каждый день в 07:00', help='когда запускается круг')
    p.add_argument('--svedeniya', default='нет: исполнители не пишут цен, обещаний и случаев из практики',
                   help='где лежат сведения о деле: цены, условия, контакт для заявки, прошлые удачные работы')
    p.add_argument('--kuda-itog', dest='kuda_itog', default='в файл ITOG.md в папке дня',
                   help='куда слать итог дня человеку')
    p.add_argument('--maksimum', type=chislo_arg,
                   help='верхняя граница шкалы, если она есть (для доли в процентах - 100)')
    p.add_argument('--data', type=data_arg, metavar='ГГГГ-ММ-ДД', help='день создания, по умолчанию сегодня')
    p.set_defaults(delo=cmd_init)

    p = obshee(komandy.add_parser('zamer', help='записать цифру за день в ряд'),
               'за какой день цифра, по умолчанию вчера')
    p.add_argument('--znachenie', type=chislo_arg, help='цифра из источника')
    p.add_argument('--net-dannyh', dest='net_dannyh', action='store_true',
                   help='источник не ответил: записать «нет данных», а не 0')
    p.add_argument('--istochnik', default='', help='откуда цифра; по умолчанию источник из cikl.json')
    p.add_argument('--ispravit', action='store_true',
                   help='дописать исправление за уже записанный день, старая строка остаётся')
    p.set_defaults(delo=cmd_zamer)

    p = obshee(komandy.add_parser('tablo', help='цифры против цели и правило «достиг - превзойди»'))
    p.add_argument('--primenit', action='store_true', help='записать новую цель, если правило выполняется')
    p.set_defaults(delo=cmd_tablo)

    p = obshee(komandy.add_parser('den', help='завести день: в день - 1 круг'))
    p.add_argument('--siloy', action='store_true', help='завести день не на сегодня и не на завтра (для проверок)')
    p.set_defaults(delo=cmd_den)

    p = obshee(komandy.add_parser('reshenie', help='записать решение с гипотезой и датой сверки'))
    p.add_argument('--chto', required=True, help='что решил')
    p.add_argument('--gipoteza', required=True, help='какой цифры ждёшь и почему')
    p.add_argument('--sverit', type=data_arg, metavar='ГГГГ-ММ-ДД', help='когда сверить с цифрами (обязательно)')
    p.set_defaults(delo=cmd_reshenie)

    p = obshee(komandy.add_parser('sverka', help='записать итог сверки решения'))
    p.add_argument('--nomer', required=True, type=int, help='номер решения из журнала')
    p.add_argument('--itog', required=True, choices=list(ZNAKI), help='da - сработало, net - нет, zhdem - рано судить')
    p.add_argument('--cifry', required=True, help='что ждал и что вышло, цифрами')
    p.add_argument('--sverit', type=data_arg, metavar='ГГГГ-ММ-ДД',
                   help=f'для zhdem: новая дата сверки, по умолчанию через {PERENOS_SVERKI_DNEY} дня')
    p.add_argument('--dosrochno', action='store_true', help='сверить раньше назначенного срока')
    p.set_defaults(delo=cmd_sverka)

    z = komandy.add_parser('zadacha', help='задачи исполнителей: vzyat и status')
    deystviya = z.add_subparsers(dest='deystvie', required=True, metavar='<действие>')
    p = obshee(deystviya.add_parser('vzyat', help='взять единицу работы, печатает номер задачи'))
    p.add_argument('--chto', required=True, help='что берём')
    p.add_argument('--pochemu', required=True, help='почему это ведёт к цели')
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

    p = obshee(komandy.add_parser('itog', help='записать итог дня'))
    p.add_argument('--vyvod', default='', help='короткий вывод главного агента: что понял и что проверить человеку')
    p.set_defaults(delo=cmd_itog)

    p = obshee(komandy.add_parser('proverka', help='красные флаги цикла'))
    p.set_defaults(delo=cmd_proverka)

    p = obshee(komandy.add_parser(
        'cel', help='человек меняет цель, вверх или вниз; только в разговоре с ним',
        description='Меняет цель по слову человека, в любую сторону: пишет cikl.json, CEL.md с историей и строку '
                    'в журнал. Только в разговоре с человеком. В круге по расписанию не запускать.'),
        'день правки, по умолчанию сегодня')
    p.add_argument('--novaya', required=True, type=chislo_arg, help='новая цель числом')
    p.add_argument('--prichina', required=True, help='почему цель меняется, словами человека')
    p.set_defaults(delo=cmd_cel)

    p = komandy.add_parser(
        'otsechka', help='человек меняет срок отсечки; только в разговоре с ним',
        description='Меняет срок отсечки по слову человека: пишет cikl.json, CEL.md и строку в журнал. '
                    'Только в разговоре с человеком. В круге по расписанию не запускать.')
    p.add_argument('--papka', help='папка цикла; по умолчанию CIKL_PAPKA или текущая папка')
    p.add_argument('--data', required=True, type=data_arg, metavar='ГГГГ-ММ-ДД', help='новый срок отсечки')
    p.add_argument('--prichina', required=True, help='почему срок меняется, словами человека')
    p.add_argument('--segodnya', type=data_arg, metavar='ГГГГ-ММ-ДД', help='день правки, по умолчанию сегодня')
    p.set_defaults(delo=cmd_otsechka)

    p = obshee(komandy.add_parser('podtverdit', help='человек подтверждает свою правку AGENT.md'),
               'день правки, по умолчанию сегодня')
    p.add_argument('--prichina', required=True, help='что изменил человек и зачем, его словами')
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
