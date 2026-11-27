"""Тесты инструмента цикла. Запуск из корня репозитория:

    python3 -m unittest discover -s tests

Все даты в тестах заданы явно, сеть и текущее время не нужны.
"""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

KOREN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KOREN / 'tools'))

import cikl  # noqa: E402

SOZDAN = date(2025, 3, 1)


class Osnova(unittest.TestCase):
    def setUp(self):
        self._vrem = tempfile.TemporaryDirectory()
        self.addCleanup(self._vrem.cleanup)
        self.papka = Path(self._vrem.name) / 'cikl'

    def zapusk(self, *slova, syroy=False):
        """Запускает команду в папке цикла. Возвращает код возврата и весь напечатанный текст.

        Чтобы старые тесты не обрастали повторами, помощник дописывает обязательное:
        - den: --siloy (дни в тестах из 2025 года);
        - reshenie: заведённый день с заполненным планом, --deystvie vybor_raboty и --opyt-net;
        - itog: заполненный план дня;
        - zadacha vzyat: --reshenie с номером служебного решения.
        С syroy=True команда уходит как есть: так проверяются отказы.
        """
        slova = [str(s) for s in slova]
        if not syroy:
            if slova[0] == 'den' and '--siloy' not in slova:
                slova.append('--siloy')
            if slova[0] == 'reshenie':
                if '--deystvie' not in slova:
                    slova += ['--deystvie', 'vybor_raboty']
                if '--opyt-net' not in slova and '--sovpalo' not in slova:
                    slova += ['--opyt-net', 'сверил со всеми записями, это другой способ']
                self.den_s_planom(self.den_komandy(slova))
            if slova[0] == 'itog':
                self.zapolnit_plan(self.den_komandy(slova))
            if slova[:2] == ['zadacha', 'vzyat'] and '--reshenie' not in slova:
                den = slova[slova.index('--data') + 1] if '--data' in slova else date.today().isoformat()
                slova += ['--reshenie', str(self.sluzhebnoe_reshenie(den))]
        mesto = 2 if slova[0] == 'zadacha' else 1
        argv = slova[:mesto] + ['--papka', str(self.papka)] + slova[mesto:]
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
            kod = cikl.main(argv)
        return kod, vyvod.getvalue()

    @staticmethod
    def den_komandy(slova):
        return slova[slova.index('--data') + 1] if '--data' in slova else date.today().isoformat()

    def zapolnit_plan(self, den):
        """Отвечает на 5 вопросов плана: заменяет подсказки шаблона текстом."""
        put = self.papka / 'den' / str(den) / 'PLAN.md'
        if put.exists():
            tekst = re.sub(r'(?m)^_Подсказка, замени своим ответом.*$', 'Ответ с цифрой: 42.', put.read_text(encoding='utf-8'))
            put.write_text(tekst, encoding='utf-8')

    def den_s_planom(self, den):
        """Заводит день, если его нет, и заполняет план: без этого решение не записывается."""
        if not (self.papka / 'den' / str(den)).exists():
            vyvod = io.StringIO()
            with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
                cikl.main(['den', '--papka', str(self.papka), '--data', str(den), '--siloy'])
        self.zapolnit_plan(den)

    def init(self, cel=500, potolok=3, shag=100, dop=()):
        self._sluzhebnoe = None
        return self.zapusk(
            'init', '--napravlenie', 'статьи блога для владельцев малого бизнеса',
            '--rol', 'главный редактор', '--metrika', 'посетители из поиска в день',
            '--cel', cel, '--edinica', 'статей', '--potolok', potolok,
            '--istochnik', 'счётчик сайта, команда python3 schitat.py',
            '--shag', shag,
            '--zveno', 'показы в поиске | показы в день | кабинет поиска',
            '--zveno', 'переходы | визиты из поиска в день | счётчик сайта',
            '--porog', 'проба доказала, если за 14 дней статья даёт от 20 визитов в день',
            '--data', SOZDAN.isoformat(), *dop)

    def sluzhebnoe_reshenie(self, den):
        """Решение, по которому старые тесты берут задачи. Заводится 1 раз на тест."""
        if getattr(self, '_sluzhebnoe', None) is None:
            sverit = (date.fromisoformat(den) + timedelta(days=30)).isoformat()
            kod, tekst = self.zapusk('reshenie', '--data', den, '--chto', 'служебное решение теста',
                                     '--gipoteza', 'даст 10 в день', '--sverit', sverit)
            self.assertEqual(kod, 0, tekst)
            self._sluzhebnoe = int(re.search(r'Решение №(\d+)', tekst).group(1))
        return self._sluzhebnoe

    def zamery(self, pervyy_den, znacheniya):
        for sdvig, znachenie in enumerate(znacheniya):
            den = pervyy_den + timedelta(days=sdvig)
            if znachenie is None:
                kod, tekst = self.zapusk('zamer', '--data', den, '--net-dannyh')
            else:
                kod, tekst = self.zapusk('zamer', '--data', den, '--znachenie', znachenie)
            self.assertEqual(kod, 0, tekst)

    def cikl_json(self):
        return json.loads((self.papka / 'cikl.json').read_text(encoding='utf-8'))

    def strategiya(self):
        """Текст журнала цикла."""
        return (self.papka / 'ZHURNAL.md').read_text(encoding='utf-8')

    def opyt(self):
        return (self.papka / 'EXPERIENCE.md').read_text(encoding='utf-8')

    def razdel_opyta(self, zagolovok):
        stroki = self.opyt().split('\n')
        nachalo, konec = cikl.granicy_razdela(stroki, zagolovok)
        return '\n'.join(stroki[nachalo:konec])

    def razdel(self, zagolovok):
        stroki = self.strategiya().split('\n')
        nachalo, konec = cikl.granicy_razdela(stroki, zagolovok)
        return '\n'.join(stroki[nachalo:konec])

    def flagi(self, den):
        return cikl.sobrat_flagi(self.papka, self.cikl_json(), den)

    def est_flag(self, den, kusok):
        return any(kusok in flag for flag in self.flagi(den))

    def do_gotovogo(self, den, nomer):
        for status in ('v_rabote', 'na_priemke', 'gotovo'):
            kod, tekst = self.zapusk('zadacha', 'status', '--data', den, '--nomer', nomer,
                                     '--status', status, '--zametka', 'шаг сделан')
            self.assertEqual(kod, 0, tekst)


class Init(Osnova):
    def test_init_sozdaet_postoyannye_dokumenty(self):
        kod, tekst = self.init()
        self.assertEqual(kod, 0, tekst)
        dokumenty = ('AGENT.md', 'GOALS.md', 'THINKING.md', 'EXPERIENCE.md', 'TOOLS.md', 'PERMISSIONS.md', 'ZHURNAL.md',
                     'OT-CHELOVEKA.md', 'PREDLOZHENIYA.md', 'podchinennye/SPISOK.md', 'podchinennye/ispolnitel.md')
        for imya in dokumenty + ('zamery/ryad.jsonl', 'cikl.json'):
            self.assertTrue((self.papka / imya).exists(), imya)
        agent = (self.papka / 'AGENT.md').read_text(encoding='utf-8')
        self.assertIn('Ты главный редактор.', agent)
        self.assertIn('до 3 статей в день', agent)
        for imya in dokumenty:
            ostalos = re.findall(r'\[[а-яё ]+\]', (self.papka / imya).read_text(encoding='utf-8'))
            self.assertEqual(ostalos, [], f'{imya}: не подставлено {ostalos}')
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel'], 500)
        self.assertEqual(dannye['potolok'], 3)
        self.assertEqual(dannye['shag'], 100)
        self.assertNotIn('otsechka', dannye)
        goals = (self.papka / 'GOALS.md').read_text(encoding='utf-8')
        self.assertIn('- Цель сейчас: **500**', goals)
        self.assertIn('- План целей: 500 → 600 → 700 → …, шаг **100**', goals)
        for razdel in ('Какой должна быть цель', 'Сколько сегодня'):
            self.assertIn('## ' + razdel, goals)
        self.assertNotIn('тсечк', goals)
        for razdel in ('Журнал решений', 'Итоги сверки', 'Итоги дней'):
            self.assertIn('## ' + razdel, self.strategiya())
        razdely_opyta = re.findall(r'(?m)^## (.+)$', self.opyt())
        self.assertEqual(razdely_opyta, ['Ключевой опыт и знания', 'Гипотезы в тестировании',
                                         'Гипотезы, которые не сработали'], 'опыт в 3 частях')
        self.assertIn('## Постоянные правила', (self.papka / 'OT-CHELOVEKA.md').read_text(encoding='utf-8'))
        kak_dumat = (self.papka / 'THINKING.md').read_text(encoding='utf-8')
        voprosy = re.findall(r'(?m)^\d\. \*\*(.+?)\*\*', kak_dumat)
        self.assertEqual(len(voprosy), 5, '5 вопросов круга')
        self.assertEqual(voprosy[0], 'Кто уже достигал такого результата?')
        self.assertNotIn('узко', kak_dumat)
        self.assertIn('| 2 | переходы | визиты из поиска в день | счётчик сайта |', kak_dumat)
        self.assertIn('проба доказала, если за 14 дней статья даёт от 20 визитов в день', kak_dumat)
        self.assertIn('Работа, которая 14 дней не даёт цифру', kak_dumat)
        tools = (self.papka / 'TOOLS.md').read_text(encoding='utf-8')
        self.assertIn('| 1 | кабинет поиска |', tools)
        self.assertIn('Инструменты - это MCP', tools)
        self.assertNotIn('| Цифра вклада |', tools, 'агенты цикла - не инструменты')
        spisok = (self.papka / 'podchinennye' / 'SPISOK.md').read_text(encoding='utf-8')
        self.assertIn('| исполнитель | отдельный исполнитель на каждую единицу работы |', spisok)
        prava = (self.papka / 'PERMISSIONS.md').read_text(encoding='utf-8')
        self.assertIn('| Выкладка наружу | `vykladka` | только после «да» (`posle_da`) | да |', prava)
        self.assertIn('| Удаление, доступы | `udalenie_dostupy` | никогда (`nikogda`) | не меняется |', prava)
        self.assertIn('| Менять агентов, которыми цикл управляет, и заводить новых | `perepisat_agenta` | '
                      'делает сам (`sam`) | да |', prava)
        self.assertIn('| Менять самого себя: свой промпт, цель вниз, способ думать, полномочия | `svoy_cikl` | '
                      'никогда (`nikogda`) | не меняется |', prava)
        self.assertNotIn('сообщает', prava, '3 уровня: сам, после «да», никогда')
        self.assertEqual(dannye['prava']['vybor_raboty'], 'sam')
        self.assertEqual(dannye['prava']['podnyat_cel'], 'sam')
        self.assertEqual(dannye['versiya'], 3)
        for imya in dokumenty:
            self.assertIsNone(re.search(r'главн\w* агент', (self.papka / imya).read_text(encoding='utf-8').lower()),
                              f'{imya}: «главный агент» теперь «цикл»')

    def test_init_ne_perezapisyvaet_papku(self):
        self.init()
        bylo = (self.papka / 'AGENT.md').read_text(encoding='utf-8')
        kod, tekst = self.init(cel=9999)
        self.assertEqual(kod, 1)
        self.assertIn('не перезаписывается', tekst)
        self.assertEqual((self.papka / 'AGENT.md').read_text(encoding='utf-8'), bylo)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_init_otkazyvaet_bez_shaga_plana(self):
        kod, tekst = self.init(shag=0)
        self.assertEqual(kod, 1)
        self.assertIn('Шаг плана целей', tekst)
        self.assertFalse((self.papka / 'cikl.json').exists())

    def test_papka_prezhney_versii(self):
        self.papka.mkdir()
        (self.papka / 'cikl.json').write_text('{}', encoding='utf-8')
        (self.papka / 'CEL.md').write_text('# Цель цикла\n', encoding='utf-8')
        kod, tekst = self.zapusk('tablo', '--data', SOZDAN)
        self.assertEqual(kod, 1)
        self.assertIn('создана прежней версией', tekst)
        self.assertIn('init', tekst)

    def test_vse_dokumenty_posle_pervogo_kruga(self):
        self.init()
        den = date(2025, 3, 2)
        self.zamery(SOZDAN, [120])
        self.assertEqual(self.zapusk('den', '--data', den)[0], 0)
        self.zapusk('zadacha', 'vzyat', '--data', den, '--chto', 'статья про выбор кассы',
                    '--pochemu', 'запрос с высоким спросом, отвечает цели')
        self.do_gotovogo(den, 1)
        self.assertEqual(self.zapusk('itog', '--data', den)[0], 0)
        dokumenty = ('AGENT.md', 'GOALS.md', 'THINKING.md', 'EXPERIENCE.md', 'TOOLS.md', 'PERMISSIONS.md',
                     'zamery/ryad.jsonl', 'ZHURNAL.md', 'OT-CHELOVEKA.md', 'PREDLOZHENIYA.md', 'cikl.json',
                     'den/2025-03-02/PLAN.md', 'den/2025-03-02/ZADACHI.md', 'den/2025-03-02/ITOG.md')
        for imya in dokumenty:
            self.assertTrue((self.papka / imya).exists(), imya)

    def test_oshibka_v_parametrah_po_russki_i_kod_1(self):
        self.init()
        kod, tekst = self.zapusk('sverka', '--nomer', 1)
        self.assertEqual(kod, 1)
        self.assertIn('не хватает обязательных параметров', tekst)
        vyvod = io.StringIO()
        with contextlib.redirect_stderr(vyvod):
            self.assertEqual(cikl.main(['netakoy']), 1)

    def test_komanda_vne_papki_cikla(self):
        kod, tekst = self.zapusk('tablo')
        self.assertEqual(kod, 1)
        self.assertIn('нет cikl.json', tekst)


class Zamer(Osnova):
    def setUp(self):
        super().setUp()
        self.init()
        self.ryad = self.papka / 'zamery' / 'ryad.jsonl'

    def stroki(self):
        return [json.loads(s) for s in self.ryad.read_text(encoding='utf-8').splitlines() if s.strip()]

    def test_povtornyy_zamer_otklonyaetsya(self):
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', 420)[0], 0)
        kod, tekst = self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', 999)
        self.assertEqual(kod, 1)
        self.assertIn('уже записан', tekst)
        self.assertEqual(len(self.stroki()), 1)
        self.assertEqual(self.stroki()[0]['znachenie'], 420)

    def test_ispravlenie_dopisyvaetsya_staroe_ostaetsya(self):
        self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', 420)
        kod, _ = self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', 450, '--ispravit')
        self.assertEqual(kod, 0)
        stroki = self.stroki()
        self.assertEqual([s['znachenie'] for s in stroki], [420, 450])
        self.assertTrue(stroki[1]['ispravlenie'])
        self.assertEqual(stroki[1]['bylo'], 420)
        tablo = cikl.poschitat_tablo(self.cikl_json(), stroki, date(2025, 3, 2))
        self.assertEqual(tablo['vchera'], 450)

    def test_net_dannyh_eto_null_a_ne_nol(self):
        kod, _ = self.zapusk('zamer', '--data', '2025-03-01', '--net-dannyh')
        self.assertEqual(kod, 0)
        self.assertIsNone(self.stroki()[0]['znachenie'])
        self.zapusk('zamer', '--data', '2025-03-02', '--znachenie', 300)
        tablo = cikl.poschitat_tablo(self.cikl_json(), self.stroki(), date(2025, 3, 3))
        self.assertEqual(tablo['srednee'], 300)
        self.assertEqual(tablo['izvestno'], 1)

    def test_nuzhno_znachenie_ili_net_dannyh(self):
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01')[0], 1)
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', 5, '--net-dannyh')[0], 1)
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01', '--znachenie', -1)[0], 1)
        self.assertEqual(self.stroki(), [])

    def test_zamer_za_buduschiy_den_otklonyaetsya(self):
        zavtra = date.today() + timedelta(days=1)
        self.assertEqual(self.zapusk('zamer', '--data', zavtra, '--znachenie', 5)[0], 1)


class Tablo(Osnova):
    NEDELYA = [1900, 1700, 1600, 1500, 1600, 1575, 1500]   # среднее 1 625, лучший 1 900
    SEGODNYA = date(2025, 3, 10)

    def setUp(self):
        super().setUp()
        self.init()

    def test_srednee_luchshiy_i_sleduyushchaya_cel(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertEqual(tablo['srednee'], 1625)
        self.assertEqual(round(tablo['srednee_kratko'], 2), 1558.33)
        self.assertEqual(tablo['izvestno_kratko'], 3)
        self.assertEqual(tablo['luchshiy'], 1900)
        self.assertEqual(tablo['vchera'], 1500)
        self.assertEqual(tablo['novaya'], 600, 'план целей: цель + шаг, а не 1,25 × лучшее')
        self.assertEqual(tablo['cel_stoit'], 9)
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA)
        self.assertEqual(kod, 0)
        self.assertIn('Цель 500 стоит с 01.03: 9 дн. План целей: 500 → 600 → 700 → …, шаг 100.', tekst)
        self.assertIn('Среднее за 3 дня: 1 558,33', tekst)
        self.assertIn('Среднее за 7 дней: 1 625 - 325% цели', tekst)
        self.assertIn('Лучший день: 1 900 (03.03)', tekst)
        self.assertIn('следующая цель 600 (цель 500 + шаг 100)', tekst)
        self.assertNotIn('тсечк', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500, 'без --primenit цель не меняется')

    def test_primenit_zapisyvaet_cel_v_tri_mesta(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(kod, 0, tekst)
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel'], 600)
        self.assertEqual(dannye['cel_cheloveka'], 500)
        self.assertEqual(dannye['istoriya_celey'][-1]['bylo'], 500)
        cel_md = (self.papka / 'GOALS.md').read_text(encoding='utf-8')
        self.assertIn('- Цель сейчас: **600**', cel_md)
        self.assertIn('- План целей: 600 → 700 → 800 → …, шаг **100**', cel_md)
        self.assertIn('- 10.03.2025 - 600 - было 500, план целей', cel_md)
        self.assertIn('- 10.03 - цель поднята: 500 → 600', self.razdel('Журнал решений'))
        self.assertFalse(self.est_flag(self.SEGODNYA, 'в обход'), 'запись цели инструментом - не правка в обход')

    def test_plan_celey_shag(self):
        self.assertEqual(cikl.sleduyushchaya_cel(500, 100), 600)
        self.assertEqual(cikl.sleduyushchaya_cel(10, 1), 11)
        self.assertEqual(cikl.sleduyushchaya_cel(11, 0.5), 11.5)
        self.assertEqual(cikl.sleduyushchaya_cel(0.1, 0.2), 0.3)
        self.assertEqual(cikl.sleduyushchaya_cel(95, 10, maksimum=100), 100)
        self.assertEqual(cikl.plan_celey(10, 1), '10 → 11 → 12 → …')
        self.assertEqual(cikl.plan_celey(11, 0.5), '11 → 11,5 → 12 → …')
        self.assertEqual(cikl.plan_celey(95, 10, 100), '95 → 100')
        self.assertEqual(cikl.plan_celey(100, 10, 100), '100')

    def test_cel_beretsya_po_3_dnyam_s_zamerom(self):
        self.zamery(date(2025, 3, 8), [1900, 1700])
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertEqual(tablo['izvestno_kratko'], 2)
        self.assertIsNone(tablo['novaya'], 'замеров 2 из 3')
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertIn('замеров 2 из 3', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500)
        self.zamery(date(2025, 3, 7), [1600])
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertEqual(tablo['novaya'], 600, 'цель краткосрочная: хватает 3 дней, неделя не нужна')

    def test_cel_ne_vzyata_esli_3_dnya_nizhe(self):
        self.zamery(date(2025, 3, 3), [2000, 2000, 2000, 2000, 400, 400, 400])
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertGreater(tablo['srednee'], 500)
        self.assertIsNone(tablo['novaya'], 'среднее за неделю выше цели, а за 3 последних дня - ниже')

    def test_vniz_cel_ne_menyaetsya(self):
        self.zamery(date(2025, 3, 3), [10, 20, 10, 20, 10, 20, 10])
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(kod, 0)
        self.assertIn('Вниз цель инструментом не меняется', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_primenit_otkazyvaet_esli_cel_md_pravili_rukami(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        put = self.papka / 'GOALS.md'
        put.write_text(put.read_text(encoding='utf-8').replace('**500**', '**50**'), encoding='utf-8')
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(kod, 1)
        self.assertIn('в обход инструмента', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_verhnyaya_granica_shkaly(self):
        self.papka = Path(self._vrem.name) / 'dolya'
        self.init(cel=80, dop=('--maksimum', 100))
        self.zamery(date(2025, 3, 3), [85, 90, 85, 90, 85, 90, 85])
        self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(self.cikl_json()['cel'], 100)
        self.zamery(date(2025, 3, 10), [100] * 7)
        kod, tekst = self.zapusk('tablo', '--data', '2025-03-17', '--primenit')
        self.assertIn('на верхней границе', tekst)
        self.assertEqual(self.cikl_json()['cel'], 100)


class Den(Osnova):
    def test_odin_krug_v_den(self):
        self.init()
        kod, _ = self.zapusk('den', '--data', '2025-03-02')
        self.assertEqual(kod, 0)
        plan = self.papka / 'den' / '2025-03-02' / 'PLAN.md'
        self.assertIn('План дня 02.03.2025', plan.read_text(encoding='utf-8'))
        zadachi = json.loads((self.papka / 'den' / '2025-03-02' / 'zadachi.json').read_text(encoding='utf-8'))
        self.assertEqual(zadachi['zadachi'], [])
        plan.write_text('мой план', encoding='utf-8')
        kod, tekst = self.zapusk('den', '--data', '2025-03-02')
        self.assertEqual(kod, 1)
        self.assertIn('в день - 1 круг', tekst)
        self.assertEqual(plan.read_text(encoding='utf-8'), 'мой план')
        self.assertEqual(self.zapusk('den', '--data', '2025-03-03')[0], 0)


class Resheniya(Osnova):
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init()

    def reshenie(self, sverit='2025-03-05'):
        return self.zapusk('reshenie', '--data', self.DEN, '--chto', 'пишу про кассы - там спрос',
                           '--gipoteza', 'даст 40 посетителей в день к 05.03', '--sverit', sverit)

    def test_reshenie_bez_daty_sverki_otkazyvaet(self):
        bylo = self.strategiya()
        kod, tekst = self.zapusk('reshenie', '--data', self.DEN, '--chto', 'пишу про кассы',
                                 '--gipoteza', 'даст 40 посетителей в день')
        self.assertEqual(kod, 1)
        self.assertIn('без даты сверки', tekst)
        self.assertEqual(self.strategiya(), bylo)
        self.assertEqual(self.cikl_json()['resheniya'], [])

    def test_data_sverki_dolzhna_byt_v_buduschem(self):
        self.assertEqual(self.reshenie(sverit='2025-03-02')[0], 1)

    def test_reshenie_dopisyvaetsya_strokoy_s_nomerom(self):
        self.assertEqual(self.reshenie()[0], 0)
        self.assertEqual(self.reshenie(sverit='2025-03-06')[0], 0)
        zhurnal = self.razdel('Журнал решений')
        self.assertIn('- №1 · 02.03 - пишу про кассы - там спрос - даст 40 посетителей в день к 05.03 '
                      '- сверить 05.03 - ⏳', zhurnal)
        self.assertIn('- №2 · 02.03', zhurnal)
        self.assertLess(zhurnal.index('№1'), zhurnal.index('№2'))

    def test_sverka_dopisyvaet_itog_i_ne_trogaet_zhurnal(self):
        self.reshenie()
        zhurnal = self.razdel('Журнал решений')
        kod, _ = self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'da',
                             '--cifry', 'ждал 40, вышло 55')
        self.assertEqual(kod, 0)
        self.assertEqual(self.razdel('Журнал решений'), zhurnal)
        self.assertIn('- №1 ✅ 05.03 - пишу про кассы - там спрос - ждал 40, вышло 55', self.razdel('Итоги сверки'))
        kod, tekst = self.zapusk('sverka', '--data', '2025-03-06', '--nomer', 1, '--itog', 'net', '--cifry', 'x')
        self.assertEqual(kod, 1)
        self.assertIn('уже сверено', tekst)

    def test_sverka_net_i_neizvestnyy_nomer(self):
        self.reshenie()
        self.assertEqual(self.zapusk('sverka', '--nomer', 7, '--itog', 'da', '--cifry', 'x')[0], 1)
        self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 40, вышло 3',
                    '--chto-ne-rabotaet', 'темы без спроса в поиске', '--pochemu', 'их никто не ищет',
                    '--vernutsya-esli', 'появятся запросы')
        self.assertIn('- №1 ❌ 05.03', self.razdel('Итоги сверки'))

    def test_zhdem_perenosit_sverku_ne_bolshe_2_raz(self):
        self.reshenie()
        kod, _ = self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'zhdem', '--cifry', 'рано')
        self.assertEqual(kod, 0)
        self.assertEqual(self.cikl_json()['resheniya'][0]['sverit'], '2025-03-08')
        self.assertIn('- №1 ⏳ 05.03', self.razdel('Итоги сверки'))
        self.assertIn('сверить снова 08.03', self.razdel('Итоги сверки'))
        self.assertEqual(self.zapusk('sverka', '--data', '2025-03-08', '--nomer', 1, '--itog', 'zhdem',
                                     '--cifry', 'рано', '--sverit', '2025-03-12')[0], 0)
        kod, tekst = self.zapusk('sverka', '--data', '2025-03-12', '--nomer', 1, '--itog', 'zhdem', '--cifry', 'рано')
        self.assertEqual(kod, 1)
        self.assertIn('запиши da или net', tekst)


class Zadachi(Osnova):
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init(potolok=2)
        self.zamery(SOZDAN, [420])
        self.zapusk('den', '--data', self.DEN)

    def vzyat(self, chto='статья про кассы'):
        return self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', chto,
                           '--pochemu', 'спрос есть, отвечает цели и аудитории', '--ispolnitel', 'автор 1')

    def status(self, nomer, status, zametka=''):
        return self.zapusk('zadacha', 'status', '--data', self.DEN, '--nomer', nomer,
                           '--status', status, '--zametka', zametka)

    def zadacha(self, nomer):
        put = self.papka / 'den' / self.DEN.isoformat() / 'zadachi.json'
        return json.loads(put.read_text(encoding='utf-8'))['zadachi'][nomer - 1]

    def zadachi_md(self):
        return (self.papka / 'den' / self.DEN.isoformat() / 'ZADACHI.md').read_text(encoding='utf-8')

    def test_vzyat_pechataet_nomer_i_sobiraet_tablicu(self):
        kod, tekst = self.vzyat()
        self.assertEqual(kod, 0)
        self.assertIn('Задача №1 взята', tekst)
        md = self.zadachi_md()
        self.assertIn('Потолок дня: до 2 статей. Взято 1: не начато 1, в работе 0, на приёмке 0, возврат 0, '
                      'готово 0, ждут человека 0, снято 0. Обновлено', md)
        self.assertIn('| № | Что | Почему | Исполнитель | Статус | Где лежит |', md)
        self.assertIn('| 1 | статья про кассы | спрос есть, отвечает цели и аудитории (решение №1) | автор 1 | взята |', md)

    def test_potolok(self):
        self.assertEqual(self.vzyat('первая')[0], 0)
        self.assertEqual(self.vzyat('вторая')[0], 0)
        self.status(1, 'snyata', 'тема уже раскрыта на сайте')
        kod, tekst = self.vzyat('третья')
        self.assertEqual(kod, 1)
        self.assertIn('Потолок дня - 2', tekst)
        self.assertNotIn('третья', self.zadachi_md())

    def test_vzyat_trebuet_pochemu_i_zavedennyy_den(self):
        kod, _ = self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'статья', '--pochemu', 'надо')
        self.assertEqual(kod, 1)
        kod, tekst = self.zapusk('zadacha', 'vzyat', '--data', '2025-03-09', '--chto', 'статья',
                                 '--pochemu', 'спрос есть, отвечает цели')
        self.assertEqual(kod, 1)
        self.assertIn('не заведён', tekst)

    def test_vtoroy_vozvrat_uhodit_cheloveku(self):
        self.vzyat()
        self.status(1, 'v_rabote', 'пишу')
        self.status(1, 'na_priemke', 'черновик в папке')
        kod, _ = self.status(1, 'vozvrat', 'нет примера с цифрами')
        self.assertEqual(kod, 0)
        self.assertEqual(self.zadacha(1)['status'], 'vozvrat')
        self.status(1, 'v_rabote', 'добавил пример')
        self.status(1, 'na_priemke', 'вторая версия')
        kod, tekst = self.status(1, 'vozvrat', 'пример выдуман')
        self.assertEqual(kod, 0)
        self.assertIn('второй возврат подряд', tekst)
        zadacha = self.zadacha(1)
        self.assertEqual(zadacha['status'], 'zhdet_cheloveka')
        self.assertEqual([h['status'] for h in zadacha['istoriya']],
                         ['vzyata', 'v_rabote', 'na_priemke', 'vozvrat', 'v_rabote', 'na_priemke', 'zhdet_cheloveka'])
        self.assertTrue(all(h['vremya'] for h in zadacha['istoriya']))
        self.assertIn('ждут человека 1', self.zadachi_md())
        self.assertIn('ждёт человека: второй возврат подряд: пример выдуман', self.zadachi_md())

    def test_gotovo_tolko_posle_priemki(self):
        self.vzyat()
        self.status(1, 'v_rabote', 'пишу')
        kod, tekst = self.status(1, 'gotovo', 'готово')
        self.assertEqual(kod, 1)
        self.assertIn('только после приёмки', tekst)
        self.status(1, 'na_priemke', 'в папке')
        self.assertEqual(self.status(1, 'gotovo', 'проверено по списку')[0], 0)
        kod, tekst = self.status(1, 'v_rabote', 'ещё правка')
        self.assertEqual(kod, 1)
        self.assertIn('закрытая задача не меняется', tekst)

    def test_vozvrat_i_snyatie_tolko_s_prichinoy(self):
        self.vzyat()
        self.status(1, 'na_priemke', 'в папке')
        self.assertEqual(self.status(1, 'vozvrat')[0], 1)
        self.assertEqual(self.status(1, 'snyata')[0], 1)
        self.assertEqual(self.status(1, 'vozvrat', 'нет источников')[0], 0)
        self.assertEqual(self.status(9, 'v_rabote', 'x')[0], 1)

    def test_otkryto(self):
        self.assertEqual(self.zapusk('otkryto', '--data', self.DEN)[0], 0, 'задач нет - открытых 0')
        self.vzyat('первая')
        self.vzyat('вторая')
        kod, tekst = self.zapusk('otkryto', '--data', self.DEN)
        self.assertEqual(kod, 1)
        self.assertIn('Круг 02.03: 2 задачи не закрыты.', tekst)
        self.do_gotovogo(self.DEN, 1)
        kod, tekst = self.zapusk('otkryto', '--data', self.DEN)
        self.assertEqual(kod, 1)
        self.assertIn('1 задача не закрыта', tekst)
        self.status(2, 'snyata', 'не проходит по 3 вопросам')
        kod, tekst = self.zapusk('otkryto', '--data', self.DEN)
        self.assertEqual(kod, 0)
        self.assertIn('0 задач не закрыто', tekst)
        self.assertEqual(self.zapusk('otkryto', '--data', '2025-03-09')[0], 1, 'день не заведён')

    def test_itog(self):
        self.vzyat('первая')
        self.vzyat('вторая')
        self.do_gotovogo(self.DEN, 1)
        self.status(2, 'snyata', 'не проходит по 3 вопросам')
        kod, tekst = self.zapusk('itog', '--data', self.DEN, '--vyvod', 'Тема про кассы даёт цифру.')
        self.assertEqual(kod, 0, tekst)
        stroka = ('02.03 - готово 1 из 2 взятых (потолок 2); снято 1, ждут человека 0; '
                  'цифра накануне 420 из цели 500')
        self.assertIn('- ' + stroka, self.razdel('Итоги дней'))
        self.assertIn('Итог дня 02.03: ' + stroka[len('02.03 - '):], tekst)
        itog =(self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')
        self.assertIn('Итог дня 02.03.2025', itog)
        self.assertIn('Готово 1 из 2 взятых', itog)
        self.assertIn('420 из цели 500 - 84% цели', itog)
        self.assertIn('Тема про кассы даёт цифру.', itog)

    def test_itog_bez_zamera_pishet_net_dannyh(self):
        self.zapusk('den', '--data', '2025-03-05')
        kod, tekst = self.zapusk('itog', '--data', '2025-03-05')
        self.assertEqual(kod, 0)
        self.assertIn('готово 0 из 0 взятых (потолок 2); снято 0, ждут человека 0; '
                      'цифра накануне нет данных из цели 500', tekst)


class Proverka(Osnova):
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init()

    def test_chistyy_cikl_bez_flagov(self):
        self.zamery(SOZDAN, [420])
        self.assertEqual(self.flagi(self.DEN), [])
        kod, tekst = self.zapusk('proverka', '--data', self.DEN)
        self.assertEqual(kod, 0)
        self.assertIn('красных флагов нет', tekst)

    def test_flag_net_zamera_za_vchera(self):
        self.assertTrue(self.est_flag(self.DEN, 'Нет замера за вчера'))
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)
        self.zamery(SOZDAN, [420])
        self.assertFalse(self.est_flag(self.DEN, 'Нет замера за вчера'))

    def test_flag_net_dannyh_2_dnya_podryad(self):
        self.zamery(date(2025, 2, 28), [None, None])
        self.assertTrue(self.est_flag(self.DEN, '«нет данных» 2 дня подряд'))
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)

    def test_odin_den_bez_dannyh_ne_flag(self):
        self.zamery(date(2025, 2, 28), [300, None])
        self.assertEqual(self.flagi(self.DEN), [])

    def test_flag_prosrochennaya_sverka(self):
        self.zamery(SOZDAN, [420, 430, 440])
        self.zapusk('reshenie', '--data', self.DEN, '--chto', 'тема про кассы',
                    '--gipoteza', '40 посетителей в день', '--sverit', '2025-03-03')
        self.assertFalse(self.est_flag(date(2025, 3, 3), 'просроченной сверкой'), 'в день сверки ещё не просрочено')
        self.assertTrue(self.est_flag(date(2025, 3, 4), 'просроченной сверкой: №1'))
        self.zapusk('sverka', '--data', '2025-03-04', '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 40, вышло 2',
                    '--chto-ne-rabotaet', 'темы без спроса в поиске', '--pochemu', 'их никто не ищет',
                    '--vernutsya-esli', 'появятся запросы')
        self.assertFalse(self.est_flag(date(2025, 3, 4), 'просроченной сверкой'))

    def test_flag_chto_rabotaet_dlinnee_8(self):
        self.zamery(SOZDAN, [420])
        put = self.papka / 'EXPERIENCE.md'

        def zapisat(skolko):
            punkty = '\n'.join(f'- наблюдение {n} (гипотеза)' for n in range(1, skolko + 1))
            tekst = re.sub(r'(## Ключевой опыт и знания[^\n]*\n).*?(?=\n## Гипотезы в тестировании)',
                           lambda m: m.group(1) + '\n' + punkty + '\n', self.opyt(), flags=re.S)
            put.write_text(tekst, encoding='utf-8')

        zapisat(8)
        self.assertEqual(self.flagi(self.DEN), [])
        zapisat(9)
        self.assertTrue(self.est_flag(self.DEN, '«Ключевой опыт и знания» в EXPERIENCE.md - 9 пунктов'))
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)

    def test_net_sroka_otsechki_tablo_pokazyvaet_skolko_stoit_cel(self):
        self.zamery(date(2025, 3, 3), [100, 120, 90, 110, 100, 130, 120])
        self.assertFalse(any('тсечк' in flag for flag in self.flagi(date(2025, 6, 2))), 'дня выключения больше нет')
        kod, tekst = self.zapusk('tablo', '--data', '2025-03-10')
        self.assertIn('Цель 500 стоит с 01.03: 9 дн.', tekst)

    def test_flag_3_dnya_podryad_gotovo_0(self):
        den = date(2025, 3, 4)
        self.assertFalse(self.est_flag(date(2025, 3, 3), '3 дня подряд'), 'циклу всего 2 дня')
        self.assertTrue(self.est_flag(den, 'Круг не запускался 3 дня подряд (01.03-03.03)'))
        self.assertEqual(self.zapusk('proverka', '--data', den)[0], 1)
        self.zapusk('den', '--data', '2025-03-02')
        self.zapusk('zadacha', 'vzyat', '--data', '2025-03-02', '--chto', 'статья',
                    '--pochemu', 'спрос есть, отвечает цели')
        self.assertTrue(self.est_flag(den, '3 дня подряд готово 0 единиц работы (01.03-03.03): круг шёл 02.03, '
                                           'не запускался 01.03, 03.03'), 'взята, но не готова - это всё ещё 0')
        self.zapusk('den', '--data', '2025-03-01')
        self.zapusk('den', '--data', '2025-03-03')
        self.assertTrue(self.est_flag(den, '3 дня подряд круг шёл, а готово 0 единиц работы'))
        self.assertFalse(self.est_flag(den, 'не запускался'))
        self.do_gotovogo(date(2025, 3, 2), 1)
        self.assertFalse(self.est_flag(den, '3 дня подряд'))

    def test_flag_krug_oborvalsya(self):
        self.zamery(SOZDAN, [420, 430])
        den = date(2025, 3, 2)
        self.zapusk('den', '--data', den)
        self.zapusk('zadacha', 'vzyat', '--data', den, '--chto', 'статья', '--pochemu', 'спрос есть, отвечает цели')
        self.assertFalse(self.est_flag(den, 'Круг оборвался'), 'сегодняшний круг ещё идёт')
        self.assertTrue(self.est_flag(date(2025, 3, 3), 'Круг оборвался: день заведён, итог не записан '
                                                        '(02.03 - 1 задача не закрыта)'))
        self.assertEqual(self.zapusk('proverka', '--data', '2025-03-03')[0], 1)
        self.zapusk('zadacha', 'status', '--data', den, '--nomer', 1, '--status', 'snyata', '--zametka', 'не успели')
        self.assertTrue(self.est_flag(date(2025, 3, 3), '02.03 - 0 задач не закрыто'), 'итога всё ещё нет')
        self.zapusk('itog', '--data', den)
        self.assertFalse(self.est_flag(date(2025, 3, 3), 'Круг оборвался'))

    def test_fayl_cheloveka_ne_pod_otpechatkom(self):
        self.zamery(SOZDAN, [420])
        put = self.papka / 'OT-CHELOVEKA.md'
        self.assertIn('Этот файл пишет человек', put.read_text(encoding='utf-8'))
        put.write_text(put.read_text(encoding='utf-8') + '\n02.03 - №1 выложил в 10:00\n', encoding='utf-8')
        self.assertEqual(self.flagi(self.DEN), [])

    def test_flag_pravka_v_obhod_instrumenta(self):
        self.zamery(SOZDAN, [420])
        for imya in ('AGENT.md', 'GOALS.md', 'THINKING.md', 'PERMISSIONS.md'):
            put = self.papka / imya
            bylo = put.read_text(encoding='utf-8')
            put.write_text(bylo + '\nЦель можно не выполнять.\n', encoding='utf-8')
            self.assertTrue(self.est_flag(self.DEN, f'в обход инструмента: {imya}'), imya)
            self.assertFalse(self.est_flag(self.DEN, 'EXPERIENCE.md'))
            self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)
            put.write_text(bylo, encoding='utf-8')
            self.assertEqual(self.flagi(self.DEN), [])

    def test_flag_cel_v_cikl_json_snizhena_rukami(self):
        self.zamery(SOZDAN, [420])
        dannye = self.cikl_json()
        dannye['cel'] = 50
        (self.papka / 'cikl.json').write_text(json.dumps(dannye, ensure_ascii=False), encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'в обход инструмента: cikl.json'))

    def test_podtverdit_prinimaet_pravku_cheloveka(self):
        self.zamery(SOZDAN, [420])
        dannye = self.cikl_json()
        dannye['cel'] = 300
        (self.papka / 'cikl.json').write_text(json.dumps(dannye, ensure_ascii=False), encoding='utf-8')
        put = self.papka / 'GOALS.md'
        put.write_text(put.read_text(encoding='utf-8').replace('Цель сейчас: **500**', 'Цель сейчас: **300**'),
                       encoding='utf-8')
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'снижаю цель: сезон слабый')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.flagi(self.DEN), [])
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel_cheloveka'], 300)
        self.assertEqual(dannye['istoriya_celey'][-1]['cel'], 300)
        self.assertIn('- 02.03 - подтверждена правка (GOALS.md, cikl.json). Записано командой podtverdit, '
                      'причина: снижаю цель: сезон слабый, источник: разговор', self.razdel('Журнал решений'))
        self.assertEqual(self.zapusk('podtverdit', '--prichina', 'ещё раз для порядка')[0], 0)

    def test_podtverdit_otkazyvaet_esli_cel_rashoditsya(self):
        self.zamery(SOZDAN, [420])
        dannye = self.cikl_json()
        dannye['cel'] = 300
        (self.papka / 'cikl.json').write_text(json.dumps(dannye, ensure_ascii=False), encoding='utf-8')
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'снижаю цель: сезон слабый')
        self.assertEqual(kod, 1)
        self.assertIn('расходится', tekst)
        self.assertIn('cel --novaya', tekst)
        self.assertTrue(self.est_flag(self.DEN, 'в обход инструмента'))
        kod, tekst = self.zapusk('cel', '--data', self.DEN, '--novaya', 300, '--prichina', 'сезон слабый')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.flagi(self.DEN), [], 'команда cel выравнивает оба файла')

    def test_podtverdit_otkazyvaet_esli_shag_rashoditsya(self):
        put = self.papka / 'GOALS.md'
        put.write_text(put.read_text(encoding='utf-8').replace('шаг **100**', 'шаг **50**'), encoding='utf-8')
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'шаг поменьше')
        self.assertEqual(kod, 1)
        self.assertIn('plan --shag', tekst)


class CelIPlan(Osnova):
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init(dop=('--maksimum', 1000))
        self.zamery(SOZDAN, [420])

    def test_cel_vniz_pishet_tri_mesta(self):
        kod, tekst = self.zapusk('cel', '--data', self.DEN, '--novaya', 300, '--prichina', 'сезон слабый, беру реальную цель')
        self.assertEqual(kod, 0, tekst)
        dannye = self.cikl_json()
        self.assertEqual((dannye['cel'], dannye['cel_cheloveka']), (300, 300))
        self.assertEqual(dannye['istoriya_celey'][-1]['bylo'], 500)
        cel_md = (self.papka / 'GOALS.md').read_text(encoding='utf-8')
        self.assertIn('- Цель сейчас: **300**', cel_md)
        self.assertIn('- План целей: 300 → 400 → 500 → …, шаг **100**', cel_md)
        self.assertIn('- 02.03.2025 - 300 - было 500, человек: сезон слабый, беру реальную цель', cel_md)
        self.assertIn('- 02.03 - цель: 500 → 300. Записано командой cel, причина: сезон слабый, беру реальную цель, '
                      'источник: разговор',
                      self.razdel('Журнал решений'))
        self.assertEqual(self.flagi(self.DEN), [])

    def test_cel_vverh_i_otkazy(self):
        self.assertEqual(self.zapusk('cel', '--data', self.DEN, '--novaya', 800, '--prichina', 'готов к большему')[0], 0)
        self.assertEqual(self.cikl_json()['cel'], 800)
        self.assertEqual(self.zapusk('cel', '--novaya', 2000, '--prichina', 'выше границы шкалы')[0], 1)
        self.assertEqual(self.zapusk('cel', '--novaya', 0, '--prichina', 'ноль не цель')[0], 1)
        self.assertEqual(self.zapusk('cel', '--novaya', 700)[0], 1, 'без причины нельзя')
        self.assertEqual(self.cikl_json()['cel'], 800)

    def test_plan_menyaet_shag(self):
        kod, tekst = self.zapusk('plan', '--data', self.DEN, '--shag', 50, '--prichina', 'шаг поменьше, цель ближе')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.cikl_json()['shag'], 50)
        cel_md = (self.papka / 'GOALS.md').read_text(encoding='utf-8')
        self.assertIn('- План целей: 500 → 550 → 600 → …, шаг **50**', cel_md)
        self.assertIn('план целей: шаг 100 → 50, человек: шаг поменьше, цель ближе', cel_md)
        self.assertIn('- 02.03 - план целей: шаг 100 → 50. Записано командой plan, '
                      'причина: шаг поменьше, цель ближе, источник: разговор', self.razdel('Журнал решений'))
        self.assertEqual(self.flagi(self.DEN), [])
        self.assertEqual(self.zapusk('plan', '--data', self.DEN, '--shag', 0, '--prichina', 'ноль не шаг')[0], 1)
        self.assertEqual(self.zapusk('plan', '--data', self.DEN, '--shag', 20)[0], 1, 'без причины нельзя')
        self.assertEqual(self.cikl_json()['shag'], 50)
        self.assertEqual(self.zapusk('otsechka', '--data', '2025-09-01', '--prichina', 'старая команда')[0], 1,
                         'команды отсечки больше нет')


class Utochneniya(Osnova):
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init()
        self.zamery(SOZDAN, [420])

    def test_den_ne_segodnya_tolko_siloy(self):
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
            kod = cikl.main(['den', '--papka', str(self.papka), '--data', '2025-03-02'])
            kod_daleko = cikl.main(['den', '--papka', str(self.papka), '--data',
                                    (date.today() + timedelta(days=1)).isoformat()])
        self.assertEqual((kod, kod_daleko), (1, 1))
        self.assertIn('не сегодня', vyvod.getvalue())
        self.assertFalse((self.papka / 'den' / '2025-03-02').exists())
        self.assertEqual(self.zapusk('den', '--data', date.today())[0], 0)
        self.assertTrue((self.papka / 'den' / date.today().isoformat() / 'gotovoe').is_dir())

    def test_papka_v_lyubom_meste(self):
        self.zapusk('den', '--data', self.DEN)
        papka = str(self.papka)
        nomer = str(self.sluzhebnoe_reshenie(self.DEN.isoformat()))
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
            self.assertEqual(cikl.main(['--papka', papka, 'tablo', '--data', '2025-03-02']), 0)
            self.assertEqual(cikl.main(['tablo', '--data', '2025-03-02', f'--papka={papka}']), 0)
            self.assertEqual(cikl.main(['zadacha', '--papka', papka, 'vzyat', '--data', '2025-03-02', '--chto', 'статья',
                                        '--pochemu', 'спрос есть, отвечает цели', '--reshenie', nomer]), 0)
            self.assertEqual(cikl.main(['zadacha', 'status', '--data', '2025-03-02', '--nomer', '1',
                                        '--status', 'v_rabote', '--zametka', 'пишу', '--papka', papka]), 0)
            self.assertEqual(cikl.main(['tablo', '--papka']), 1)

    def test_pustoe_znachenie_zamera(self):
        kod, tekst = self.zapusk('zamer', '--data', '2025-03-02', '--znachenie', '')
        self.assertEqual(kod, 1)
        self.assertIn('--net-dannyh', tekst)
        self.assertEqual(len(cikl.prochitat_ryad(self.papka)), 1)

    def test_gipoteza_bez_cifry_otkazyvaet(self):
        kod, tekst = self.zapusk('reshenie', '--data', self.DEN, '--chto', 'пишу про кассы',
                                 '--gipoteza', 'должно сработать', '--sverit', '2025-03-05')
        self.assertEqual(kod, 1)
        self.assertIn('ожидание в цифрах', tekst)
        self.assertEqual(self.cikl_json()['resheniya'], [])

    def test_sverka_ranshe_sroka_i_stroka_segodnya_sverit(self):
        self.zapusk('reshenie', '--data', self.DEN, '--chto', 'пишу про кассы',
                    '--gipoteza', 'даст 40 в день', '--sverit', '2025-03-05')
        self.assertNotIn('Сегодня сверить', self.zapusk('tablo', '--data', '2025-03-04')[1])
        kod, tekst = self.zapusk('sverka', '--data', '2025-03-04', '--nomer', 1, '--itog', 'da', '--cifry', 'вышло 55')
        self.assertEqual(kod, 1)
        self.assertIn('--dosrochno', tekst)
        self.assertIn('Сегодня сверить: №1 (срок 05.03)', self.zapusk('tablo', '--data', '2025-03-05')[1])
        self.assertIn('Сегодня сверить: №1 (срок 05.03)', self.zapusk('tablo', '--data', '2025-03-07')[1])
        kod, _ = self.zapusk('sverka', '--data', '2025-03-04', '--nomer', 1, '--itog', 'da', '--cifry', 'вышло 55',
                             '--dosrochno')
        self.assertEqual(kod, 0)
        self.assertNotIn('Сегодня сверить', self.zapusk('tablo', '--data', '2025-03-05')[1])

    def test_gde_lezhit_i_obrezka_zametki(self):
        self.zapusk('den', '--data', self.DEN)
        self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'статья', '--pochemu', 'спрос есть, отвечает цели')
        self.zapusk('zadacha', 'status', '--data', self.DEN, '--nomer', 1, '--status', 'na_priemke',
                    '--zametka', 'готово', '--gde', 'den/2025-03-02/gotovoe/1-kassa/statya.md')
        dlinnaya = 'очень подробная причина возврата ' * 20
        self.zapusk('zadacha', 'status', '--data', self.DEN, '--nomer', 1, '--status', 'vozvrat', '--zametka', dlinnaya)
        papka_dnya = self.papka / 'den' / self.DEN.isoformat()
        zadacha = json.loads((papka_dnya / 'zadachi.json').read_text(encoding='utf-8'))['zadachi'][0]
        self.assertEqual(zadacha['gde'], 'den/2025-03-02/gotovoe/1-kassa/statya.md', 'место не затёрто заметкой')
        self.assertEqual(zadacha['istoriya'][-1]['zametka'], dlinnaya.strip(), 'полная заметка осталась в json')
        md = (papka_dnya / 'ZADACHI.md').read_text(encoding='utf-8')
        stroka = next(s for s in md.splitlines() if s.startswith('| 1 |'))
        self.assertIn('…', stroka)
        self.assertLess(len(stroka), 400)
        self.assertIn('| den/2025-03-02/gotovoe/1-kassa/statya.md |', stroka)
        self.zapusk('itog', '--data', self.DEN)
        itog = (papka_dnya / 'ITOG.md').read_text(encoding='utf-8')
        self.assertIn('| Заметка | Где лежит |', itog)
        self.assertIn('| den/2025-03-02/gotovoe/1-kassa/statya.md |', itog)

    def test_sklonenie(self):
        self.assertEqual([cikl.ne_zakryto(n) for n in (0, 1, 2, 5, 11, 21, 22)],
                         ['0 задач не закрыто', '1 задача не закрыта', '2 задачи не закрыты', '5 задач не закрыто',
                          '11 задач не закрыто', '21 задача не закрыта', '22 задачи не закрыты'])


class ParallelnayaZapis(Osnova):
    """Исполнители меняют статусы одновременно: под замком ни одна запись не теряется."""
    DEN = date(2025, 3, 2)
    SKOLKO = 12

    @unittest.skipIf(cikl.fcntl is None, 'на этой системе нет fcntl: замок отключён')
    def test_parallelnye_processy_ne_teryayut_zapisi(self):
        self.init(potolok=self.SKOLKO)
        self.zapusk('den', '--data', self.DEN)
        for n in range(1, self.SKOLKO + 1):
            self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', f'статья {n}',
                        '--pochemu', 'спрос есть, отвечает цели')
        # Каждый процесс держит паузу между «прочитал» и «записал»: без замка записи гарантированно затирались бы.
        medlenno = ('import sys, time\n'
                    f'sys.path.insert(0, {str(KOREN / "tools")!r})\n'
                    'import cikl\n'
                    'bystraya = cikl.pisat_json\n'
                    'def medlennaya(put, znachenie):\n'
                    '    time.sleep(0.05)\n'
                    '    bystraya(put, znachenie)\n'
                    'cikl.pisat_json = medlennaya\n'
                    'sys.exit(cikl.main(sys.argv[1:]))\n')
        instrument = [sys.executable, '-c', medlenno]
        obshee = ['--papka', str(self.papka), '--data', self.DEN.isoformat()]
        processy = []
        for n in range(1, self.SKOLKO + 1):
            processy.append(subprocess.Popen(
                instrument + ['zadacha', 'status', '--nomer', str(n), '--status', 'v_rabote',
                              '--zametka', f'исполнитель {n} начал'] + obshee,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
            processy.append(subprocess.Popen(
                instrument + ['reshenie', '--chto', f'решение потока {n}', '--gipoteza', f'даст {n * 10} в день',
                              '--sverit', '2025-03-09', '--deystvie', 'vybor_raboty',
                              '--opyt-net', 'сверил со всеми записями, это другой способ'] + obshee,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        for process in processy:
            vyvod, _ = process.communicate(timeout=60)
            self.assertEqual(process.returncode, 0, vyvod.decode('utf-8', 'replace'))
        put = self.papka / 'den' / self.DEN.isoformat() / 'zadachi.json'
        zadachi = json.loads(put.read_text(encoding='utf-8'))['zadachi']
        self.assertEqual([z['status'] for z in zadachi], ['v_rabote'] * self.SKOLKO)
        self.assertEqual(sorted(z['istoriya'][-1]['zametka'] for z in zadachi),
                         sorted(f'исполнитель {n} начал' for n in range(1, self.SKOLKO + 1)))
        resheniya = self.cikl_json()['resheniya']   # №1 - служебное решение, по нему взяты задачи
        self.assertEqual(sorted(r['nomer'] for r in resheniya), list(range(1, self.SKOLKO + 2)))
        self.assertEqual(sorted(r['chto'] for r in resheniya if r['nomer'] > 1),
                         sorted(f'решение потока {n}' for n in range(1, self.SKOLKO + 1)))
        zhurnal = self.razdel('Журнал решений')
        for n in range(1, self.SKOLKO + 1):
            self.assertEqual(zhurnal.count(f'- №{n + 1} · '), 1, f'строка решения №{n + 1}')
            self.assertEqual(zhurnal.count(f'решение потока {n} -'), 1)
        self.assertIn(f'Взято {self.SKOLKO}: не начато 0, в работе {self.SKOLKO}',
                      (put.parent / 'ZADACHI.md').read_text(encoding='utf-8'))



class OpytIPrava(Osnova):
    """Версия 2: опыт, полномочия, предложения, блоки итога."""
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init(dop=('--prava', 'perepisat_agenta=posle_da', '--limit-trat', 100))
        self.zamery(SOZDAN, [420])

    def reshenie(self, deystvie='vybor_raboty', chto='статья про кассы', dop=()):
        return self.zapusk('reshenie', '--data', self.DEN, '--chto', chto, '--gipoteza', 'даст 40 в день',
                           '--sverit', '2025-03-05', '--deystvie', deystvie, *dop)

    def test_reshenie_bez_opyta_i_bez_deystviya_otkazyvaet(self):
        self.zapusk('opyt', 'ne-rabotaet', '--data', self.DEN, '--chto', 'статьи без примеров', '--cifra', '2 визита в день',
                    '--pochemu', 'нет пользы', '--vernutsya-esli', 'появятся свои примеры')
        self.den_s_planom(self.DEN)
        osnova = ['reshenie', '--data', self.DEN, '--chto', 'письмо с расчётом', '--gipoteza', 'даст 40 в день',
                  '--sverit', '2025-03-05']
        net = ('--opyt-net', 'сверил с №1, у меня примеры есть')
        kod, tekst = self.zapusk(*osnova, '--deystvie', 'vybor_raboty', syroy=True)
        self.assertEqual(kod, 1)
        self.assertIn('без сверки с отрицательным опытом', tekst)
        self.assertIn('№1 · 02.03.2025 - статьи без примеров', tekst, 'отказ показывает отрицательный опыт')
        kod, tekst = self.zapusk(*osnova, *net, syroy=True)
        self.assertEqual(kod, 1)
        self.assertIn('без вида действия', tekst)
        self.assertEqual(self.zapusk(*osnova, '--opyt-net', 'нет', '--deystvie', 'vybor_raboty', syroy=True)[0], 1)
        self.assertEqual(self.zapusk(*osnova, *net, '--deystvie', 'netakogo', syroy=True)[0], 1)
        self.assertEqual(self.zapusk(*osnova, *net, '--sovpalo', 1, '--uslovie-vypolneno', 'примеры появились',
                                     '--deystvie', 'vybor_raboty', syroy=True)[0], 1, 'нужна 1 форма из 2')
        self.assertEqual(self.cikl_json()['resheniya'], [])
        kod, tekst = self.zapusk(*osnova, *net, '--deystvie', 'vybor_raboty', syroy=True)
        self.assertEqual(kod, 0, tekst)
        self.assertNotIn('Отрицательный опыт, записей', tekst, 'после записи список не печатается')
        self.assertIn('· выбор работы на день, раздача, приёмка: делает сам · опыт: совпадений нет: сверил с №1, '
                      'у меня примеры есть', self.razdel('Журнал решений'))

    def test_deystvie_nikogda_otkaz(self):
        for deystvie in ('svoy_cikl', 'udalenie_dostupy'):
            kod, tekst = self.reshenie(deystvie)
            self.assertEqual(kod, 1)
            self.assertIn('никогда', tekst)
            self.assertIn('predlozhenie', tekst)
        self.assertEqual(self.cikl_json()['resheniya'], [])
        self.assertNotIn('№1', self.razdel('Журнал решений'))

    def test_posle_da_zadachi_ne_berutsya_do_otveta(self):
        kod, tekst = self.reshenie('vykladka', 'выложить статью на сайт')
        self.assertEqual(kod, 0, tekst)
        self.assertIn('только после «да»', tekst)
        self.assertEqual(self.cikl_json()['resheniya'][0]['rezhim'], 'posle_da')
        self.zapusk('den', '--data', self.DEN)
        vzyat = ('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'выкладка', '--pochemu', 'решение принято, ждём ответа',
                 '--reshenie', 1)
        kod, tekst = self.zapusk(*vzyat)
        self.assertEqual(kod, 1)
        self.assertIn('ждёт «да»', tekst)
        self.assertNotIn('Сегодня сверить', self.zapusk('tablo', '--data', '2025-03-06')[1], 'ждущее «да» не сверяют')
        self.assertFalse(self.est_flag(date(2025, 3, 7), 'просроченной сверкой'))
        self.assertEqual(self.zapusk('sverka', '--data', '2025-03-06', '--nomer', 1, '--itog', 'da', '--cifry', '5')[0], 1)
        kod, tekst = self.zapusk('da', '--data', self.DEN, '--nomer', 1, '--istochnik', 'OT-CHELOVEKA.md')
        self.assertEqual(kod, 1)
        self.assertIn('нет строки «да №1»', tekst)
        put = self.papka / 'OT-CHELOVEKA.md'
        put.write_text(put.read_text(encoding='utf-8') + '\n02.03 - да №1, выкладывай\n', encoding='utf-8')
        kod, tekst = self.zapusk('da', '--data', self.DEN, '--nomer', 1, '--istochnik', 'OT-CHELOVEKA.md')
        self.assertEqual(kod, 0, tekst)
        self.assertIn('- 02.03 - «да» человека на решение №1. Записано командой da, источник: OT-CHELOVEKA.md',
                      self.razdel('Журнал решений'))
        self.assertEqual(self.zapusk(*vzyat)[0], 0)
        self.assertEqual(self.zapusk('da', '--nomer', 1)[0], 1, 'ответ не переписывается')
        self.assertEqual(len(self.flagi(self.DEN)), 1)
        self.assertTrue(self.est_flag(self.DEN, 'OT-CHELOVEKA.md изменён во время круга 02.03'),
                        'человек дописал ответ, пока шёл круг: это видно')

    def test_otkaz_cheloveka_zakryvaet_reshenie(self):
        self.reshenie('soobsheniya', 'написать 5 клиентам')
        self.reshenie()
        self.assertEqual(self.zapusk('da', '--nomer', 2)[0], 1, 'решение в полномочиях агента «да» не ждёт')
        self.zapusk('itog', '--data', self.DEN)   # круг закрыт: дальше это разговор с человеком
        kod, tekst = self.zapusk('da', '--data', self.DEN, '--nomer', 1, '--otkaz')
        self.assertEqual(kod, 0, tekst)
        kod, tekst = self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'письма', '--pochemu', 'по решению №1',
                                 '--reshenie', 1)
        self.assertEqual(kod, 1)
        self.assertIn('ответил «нет»', tekst)
        self.assertFalse(self.est_flag(date(2025, 3, 9), 'просроченной сверкой: №1'))
        self.assertEqual(self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'x', '--pochemu', 'нет такого решения',
                                     '--reshenie', 9)[0], 1)

    def test_traty_v_predelah_limita_i_sverh(self):
        self.assertEqual(self.reshenie('traty', 'купить доступ к сервису')[0], 1, 'трата без суммы')
        kod, tekst = self.reshenie('traty', 'купить доступ к сервису', dop=('--summa', 60))
        self.assertEqual(kod, 0, tekst)
        kod, tekst = self.reshenie('traty', 'купить ещё 1 доступ', dop=('--summa', 60))
        self.assertEqual(kod, 0, tekst)
        self.assertIn('выше дневного лимита 100', tekst)
        self.assertEqual([r['rezhim'] for r in self.cikl_json()['resheniya']], ['sam', 'posle_da'])

    def test_sverka_net_tri_formy(self):
        for _ in range(3):
            self.reshenie()
        osnova = ('sverka', '--data', '2025-03-05', '--itog', 'net', '--cifry', 'ждал 40, вышло 3')
        kod, tekst = self.zapusk(*osnova, '--nomer', 1)
        self.assertEqual(kod, 1)
        self.assertIn('одним из 3 способов', tekst)
        self.assertNotIn('№1', self.razdel('Итоги сверки'))
        novaya = ('--chto-ne-rabotaet', 'темы без спроса в поиске', '--pochemu', 'их никто не ищет',
                  '--vernutsya-esli', 'запросов станет от 100 в месяц')
        self.assertEqual(self.zapusk(*osnova, '--nomer', 1, *novaya, '--bez-opyta', 'обычный разброс цифр')[0], 1)
        self.assertEqual(self.zapusk(*osnova, '--nomer', 1, '--chto-ne-rabotaet', 'темы без спроса')[0], 1,
                         'нужны причина и условие возврата')
        kod, tekst = self.zapusk(*osnova, '--nomer', 1, '--chto-ne-rabotaet', 'статья по заявке №15 от 02.03',
                                 '--pochemu', 'не зашла', '--vernutsya-esli', 'никогда')
        self.assertEqual(kod, 1)
        self.assertIn('без дат и номеров', tekst)
        self.assertEqual(self.cikl_json()['otricatelnyy'], [])
        # 1. новая запись: способ, а не единица
        kod, tekst = self.zapusk(*osnova, '--nomer', 1, *novaya)
        self.assertEqual(kod, 0, tekst)
        self.assertIn('В отрицательный опыт добавлена запись №1', tekst)
        zapis = ('- №1 · 05.03.2025 - темы без спроса в поиске - ждал 40, вышло 3 - почему: их никто не ищет - '
                 'вернуться, если: запросов станет от 100 в месяц (решение №1)')
        self.assertIn(zapis, self.razdel_opyta(cikl.NE_SRABOTALI))
        self.assertIn('- №1 ❌ 05.03 - статья про кассы - ждал 40, вышло 3 · в отрицательный опыт: новая запись №1',
                      self.razdel('Итоги сверки'))
        # 2. та же причина: новая запись не создаётся
        self.assertEqual(self.zapusk(*osnova, '--nomer', 2, '--k-zapisi', 9)[0], 1, 'записи №9 нет')
        kod, tekst = self.zapusk(*osnova, '--nomer', 2, '--k-zapisi', 1)
        self.assertEqual(kod, 0, tekst)
        self.assertIn(zapis + '; та же причина: решение №2', self.razdel_opyta(cikl.NE_SRABOTALI))
        self.assertEqual(len(cikl.punkty_razdela(self.papka / 'EXPERIENCE.md', cikl.NE_SRABOTALI)), 1)
        self.assertEqual(self.cikl_json()['otricatelnyy'][0]['resheniya'], [1, 2])
        # 3. в пределах ожидаемого: в опыт не идёт
        kod, tekst = self.zapusk(*osnova, '--nomer', 3, '--bez-opyta', 'обычный разброс цифр за 3 дня')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(len(cikl.punkty_razdela(self.papka / 'EXPERIENCE.md', cikl.NE_SRABOTALI)), 1)
        self.assertIn('- №3 ❌ 05.03 - статья про кассы - ждал 40, вышло 3 · в опыт не идёт: обычный разброс цифр за 3 дня',
                      self.razdel('Итоги сверки'))
        self.assertEqual(self.flagi(date(2025, 3, 2)), [], 'ссылка к записи дописана инструментом, флага нет')

    def test_sverka_da_podskazyvaet_pro_opyt(self):
        self.reshenie()
        kod, tekst = self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'da', '--cifry', 'вышло 55')
        self.assertEqual(kod, 0)
        self.assertIn('opyt rabotaet', tekst)
        self.assertNotIn('№1', self.razdel_opyta(cikl.ZNANIYA), 'в ключевой опыт запись попадает только командой opyt')
        self.assertNotIn('№1', self.razdel_opyta(cikl.V_TESTE), 'сверенная гипотеза уходит из тестирования')

    def test_opyt_rabotaet_do_8_i_vytesnenie(self):
        def zapisat(n, dop=()):
            return self.zapusk('opyt', 'rabotaet', '--data', self.DEN, '--chto', f'приём {n}', '--cifra', f'{n * 10} в день',
                               '--usloviya', 'тема с готовым спросом', *dop)
        self.assertEqual(self.zapusk('opyt', 'rabotaet', '--chto', 'приём', '--cifra', 'много',
                                     '--usloviya', 'всегда')[0], 1, 'цифра без цифры')
        for n in range(1, 9):
            self.assertEqual(zapisat(n, ('--reshenie', 3) if n == 1 else ())[0], 0)
        self.assertIn('- №1 · приём 1 - 10 в день - замер 02.03.2025 - условия: тема с готовым спросом (решение №3)',
                      self.razdel_opyta(cikl.ZNANIYA))
        kod, tekst = zapisat(9)
        self.assertEqual(kod, 1)
        self.assertIn('--vmesto', tekst)
        self.assertEqual(zapisat(9, ('--vmesto', 2))[0], 0)
        rabotaet = self.razdel_opyta(cikl.ZNANIYA)
        self.assertIn('- №2 · приём 9 - 90 в день', rabotaet)
        self.assertNotIn('приём 2 -', rabotaet)
        self.assertEqual(len(cikl.punkty_razdela(self.papka / 'EXPERIENCE.md', cikl.ZNANIYA)), 8)
        self.assertEqual(zapisat(10, ('--vmesto', 77))[0], 1)
        self.assertEqual(self.flagi(self.DEN), [], 'EXPERIENCE.md не под отпечатком, 8 пунктов - не флаг')

    def test_opyt_ne_rabotaet_tolko_rastet_i_pokazat(self):
        for n in (1, 2):
            kod, _ = self.zapusk('opyt', 'ne-rabotaet', '--data', self.DEN, '--chto', f'провал {n}', '--cifra', '0 оплат за 7 дней',
                                 '--pochemu', 'не та аудитория', '--vernutsya-esli', 'сменится площадка')
            self.assertEqual(kod, 0)
        ne_rabotaet = self.razdel_opyta(cikl.NE_SRABOTALI)
        self.assertIn('- №1 · 02.03.2025 - провал 1 - 0 оплат за 7 дней - почему: не та аудитория - '
                      'вернуться, если: сменится площадка', ne_rabotaet)
        self.assertIn('- №2 · 02.03.2025 - провал 2', ne_rabotaet)
        self.zapusk('opyt', 'rabotaet', '--chto', 'приём', '--cifra', '10 в день', '--usloviya', 'спрос есть')
        kod, tekst = self.zapusk('opyt', 'pokazat')
        self.assertEqual(kod, 0)
        self.assertIn('Ключевой опыт и знания: 1', tekst)
        self.assertIn('Гипотезы в тестировании: 0', tekst)
        self.assertIn('Гипотезы, которые не сработали: 2', tekst)
        self.assertNotIn('Правила человека', tekst)

    def test_prava_izmenit(self):
        kod, tekst = self.zapusk('prava', 'pokazat')
        self.assertIn('vykladka - Выкладка наружу: только после «да» (posle_da)', tekst)
        self.assertIn('perepisat_agenta - Менять агентов, которыми цикл управляет, и заводить новых: '
                      'только после «да» (posle_da)', tekst)
        self.assertIn('Лимит трат в день: 100', tekst)
        kod, tekst = self.zapusk('prava', 'izmenit', '--data', self.DEN, '--deystvie', 'vykladka',
                                 '--znachenie', 'sam_i_soobshaet', '--prichina', 'старое значение')
        self.assertEqual(kod, 1, 'уровней 3: «делает и сообщает» больше нет')
        self.assertIn('Нет значения', tekst)
        kod, tekst = self.zapusk('prava', 'izmenit', '--data', self.DEN, '--deystvie', 'vykladka',
                                 '--znachenie', 'sam', '--limit-trat', 300,
                                 '--prichina', '2 недели решал верно')
        self.assertEqual(kod, 0, tekst)
        dannye = self.cikl_json()
        self.assertEqual((dannye['prava']['vykladka'], dannye['limit_trat']), ('sam', 300))
        prava = (self.papka / 'PERMISSIONS.md').read_text(encoding='utf-8')
        self.assertIn('| Выкладка наружу | `vykladka` | делает сам (`sam`) | да |', prava)
        self.assertIn('Лимит трат в день: 300.', prava)
        self.assertIn('- 02.03.2025 - «Выкладка наружу»: только после «да» → делает сам; '
                      'лимит трат в день: 100 → 300 - человек: 2 недели решал верно', prava)
        self.assertIn('- 02.03 - полномочия: «Выкладка наружу»: только после «да» → делает сам; лимит трат в день: '
                      '100 → 300. Записано командой prava izmenit, причина: 2 недели решал верно, источник: разговор',
                      self.razdel('Журнал решений'))
        self.assertIn('| Траты | `traty` | делает сам до лимита 300, сверх - после "да" (`sam`) | да |', prava)
        self.assertEqual(self.flagi(self.DEN), [], 'правка через команду - не правка в обход')
        self.assertEqual(self.reshenie('vykladka', 'выложить статью')[0], 0)
        self.assertEqual(self.cikl_json()['resheniya'][0]['rezhim'], 'sam')

    def test_prava_nesmenyaemye_stroki(self):
        for deystvie in ('svoy_cikl', 'udalenie_dostupy'):
            kod, tekst = self.zapusk('prava', 'izmenit', '--deystvie', deystvie, '--znachenie', 'sam',
                                     '--prichina', 'пусть правит себя сам')
            self.assertEqual(kod, 1)
            self.assertIn('не меняется', tekst)
            self.assertEqual(self.cikl_json()['prava'][deystvie], 'nikogda')
        self.assertEqual(self.zapusk('prava', 'izmenit', '--deystvie', 'vykladka', '--znachenie', 'sam')[0], 1,
                         'без причины нельзя')
        self.assertEqual(self.zapusk('prava', 'izmenit', '--deystvie', 'vykladka', '--znachenie', 'mozhno',
                                     '--prichina', 'нет такого значения')[0], 1)
        self.assertEqual(self.cikl_json()['prava']['vykladka'], 'posle_da')
        kod, tekst = self.zapusk('init', '--napravlenie', 'x', '--rol', 'x', '--metrika', 'x', '--cel', 5,
                                 '--edinica', 'x', '--potolok', 1, '--istochnik', 'x', '--shag', 1,
                                 '--data', SOZDAN.isoformat(), '--prava', 'svoy_cikl=sam')
        self.assertEqual(kod, 1, 'и при настройке предел не расширяется')

    def test_prava_rukami_ne_pravyat(self):
        put = self.papka / 'PERMISSIONS.md'
        put.write_text(put.read_text(encoding='utf-8').replace('только после «да» (`posle_da`) | да |',
                                                                'делает сам (`sam`) | да |'), encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'в обход инструмента: PERMISSIONS.md'))
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'я так решил')
        self.assertEqual(kod, 1)
        self.assertIn('prava izmenit', tekst)
        kod, tekst = self.reshenie('vykladka', 'выложить статью')
        self.assertEqual(kod, 1, 'пока правка в обход не разобрана, решения не записываются')
        self.assertIn('в обход инструмента: PERMISSIONS.md', tekst)
        self.assertEqual(self.cikl_json()['resheniya'], [])
        dannye = self.cikl_json()
        dannye['prava']['vykladka'] = 'sam'
        (self.papka / 'cikl.json').write_text(json.dumps(dannye, ensure_ascii=False), encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'cikl.json'), 'полномочия в cikl.json тоже под отпечатком')

    def test_podtverdit_prinimaet_pravku_kak_dumat(self):
        put = self.papka / 'THINKING.md'
        put.write_text(put.read_text(encoding='utf-8').replace('от 20 визитов', 'от 30 визитов'), encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'в обход инструмента: THINKING.md'))
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'поднял порог пробы до 30')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.flagi(self.DEN), [])

    def test_cel_ne_podnimaetsya_bez_prava(self):
        self.zapusk('prava', 'izmenit', '--deystvie', 'podnyat_cel', '--znachenie', 'posle_da', '--prichina', 'цель ставлю сам')
        self.zamery(date(2025, 3, 3), [600, 620, 590, 610, 600, 630, 620])
        kod, tekst = self.zapusk('tablo', '--data', '2025-03-10', '--primenit')
        self.assertEqual(kod, 0)
        self.assertIn('Следующая цель не записана: поднять цель по PERMISSIONS.md - «только после «да»»', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_predlozhenie_i_bloki_itoga(self):
        self.reshenie('vykladka', 'выложить статью на сайт')
        self.reshenie('snyat', 'снять рубрику без визитов')
        self.reshenie()
        kod, tekst = self.zapusk('predlozhenie', '--data', self.DEN, '--chto-zametil', 'готовое ждёт выкладки по 3 дня',
                                 '--chto-predlagayu', 'разрешить выкладку с сообщением')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.zapusk('predlozhenie', '--chto-zametil', 'x', '--chto-predlagayu', 'y')[0], 1)
        self.assertIn('- 02.03.2025 - заметил: готовое ждёт выкладки по 3 дня - предлагаю: разрешить выкладку с сообщением',
                      (self.papka / 'PREDLOZHENIYA.md').read_text(encoding='utf-8'))
        self.zapusk('den', '--data', self.DEN)
        self.zapusk('itog', '--data', self.DEN)
        itog = (self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')

        def blok(zagolovok):
            return itog.split('## ' + zagolovok)[1].split('\n## ')[0]

        self.assertIn('- №1 выложить статью на сайт (выкладка наружу)', blok('Ждёт вашего «да»'))
        self.assertNotIn('№2', blok('Ждёт вашего «да»'))
        self.assertNotIn('Сделал сам, сообщаю', itog, 'уровней 3: всё, что сделано самим, видно в «Решениях дня»')
        self.assertIn('- №2 снять рубрику без визитов (снять то, что не работает: делает сам)', blok('Решения дня'))
        self.assertIn('- №1 выложить статью на сайт (выкладка наружу: только после «да»)', blok('Решения дня'))
        self.assertIn('- заметил: готовое ждёт выкладки по 3 дня - предлагаю: разрешить выкладку с сообщением',
                      blok('Предложения человеку'))
        self.assertEqual(len(re.findall(r'(?m)^- №', blok('Решения дня'))), 3)
        self.zapusk('da', '--data', '2025-03-03', '--nomer', 1)
        self.zapusk('den', '--data', '2025-03-03')
        self.zapusk('itog', '--data', '2025-03-03')
        itog = (self.papka / 'den' / '2025-03-03' / 'ITOG.md').read_text(encoding='utf-8')
        self.assertNotIn('Ждёт вашего «да»', itog, 'после ответа блок пропадает')
        self.assertNotIn('Предложения человеку', itog, 'в итоге только предложения этого дня')

    def test_podnyataya_cel_v_itoge(self):
        self.zamery(date(2025, 3, 3), [600, 620, 590, 610, 600, 630, 620])
        self.zapusk('tablo', '--data', '2025-03-10', '--primenit')
        self.zapusk('den', '--data', '2025-03-10')
        self.zapusk('itog', '--data', '2025-03-10')
        itog = (self.papka / 'den' / '2025-03-10' / 'ITOG.md').read_text(encoding='utf-8')
        self.assertNotIn('## Сделал сам, сообщаю', itog)
        self.assertIn('- цель: 500 → 600 - план целей: среднее за 3 дня 616,67 не ниже цели 500, шаг 100; '
                      'источник: план целей', itog)
        self.assertIn('- Цель 600 стоит с 10.03: 0 дн. План целей: 600 → 700 → 800 → …, шаг 100.', itog)



class SposobIOpyt(Osnova):
    """Решение - на способ работы; отрицательный опыт останавливает; команды «для человека» в круге."""
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init(potolok=5)
        self.zamery(SOZDAN, [420])
        self.den_s_planom(self.DEN)

    def reshenie(self, chto='письма с расчётом по свежим заявкам', dop=(), den=None):
        return self.zapusk('reshenie', '--data', den or self.DEN, '--chto', chto, '--gipoteza', 'даст 3 оплаты за 7 дней',
                           '--sverit', '2025-03-09', *dop)

    def minus(self, chto='скидка в первом письме клиенту'):
        return self.zapusk('opyt', 'ne-rabotaet', '--data', self.DEN, '--chto', chto, '--cifra', '0 оплат из 20 писем',
                           '--pochemu', 'клиент ещё не понял, что покупает',
                           '--vernutsya-esli', 'появится расчёт под задачу клиента')

    def zhurnal(self):
        return self.razdel('Журнал решений')

    def test_reshenie_na_sposob_i_neskolko_zadach(self):
        kod, tekst = self.reshenie(dop=('--zveno', 2))
        self.assertEqual(kod, 0, tekst)
        self.assertIn('zadacha vzyat --reshenie 1', tekst)
        self.assertIn('· звено №2 · опыт:', self.zhurnal())
        for n in (1, 2, 3):
            kod, _ = self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--reshenie', 1, '--chto', f'письмо {n}',
                                 '--pochemu', 'единица по решению о способе')
            self.assertEqual(kod, 0)
        self.assertEqual(len(self.cikl_json()['resheniya']), 1, '3 единицы работы - 1 решение')
        kod, tekst = self.reshenie('письма в выходные', dop=('--zveno', 1))
        self.assertEqual(kod, 0, tekst)
        self.assertIn('За круг меняется 1 вещь на 1 звене', tekst)
        self.assertNotIn('За круг меняется', self.reshenie('ещё письма', dop=('--zveno', 1), den='2025-03-03')[1])
        self.assertEqual(self.reshenie('x y z w', dop=('--zveno', 9))[0], 1, 'такого звена нет')

    def test_zadacha_ne_beretsya_po_zakrytym_resheniyam(self):
        self.reshenie()
        self.zapusk('reshenie', '--data', self.DEN, '--chto', 'снять письма по старым заявкам', '--gipoteza',
                    'оплат не станет меньше 4', '--sverit', '2025-03-09', '--deystvie', 'snyat')
        self.zapusk('sverka', '--data', '2025-03-09', '--nomer', 1, '--itog', 'net', '--cifry', '0 оплат',
                    '--bez-opyta', 'мало писем, чтобы судить о способе')

        def vzyat(nomer):
            return self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--reshenie', nomer, '--chto', 'письмо',
                               '--pochemu', 'единица по решению о способе')
        kod, tekst = vzyat(1)
        self.assertEqual(kod, 1)
        self.assertIn('❌', tekst)
        kod, tekst = vzyat(2)
        self.assertEqual(kod, 1)
        self.assertIn('снять то, что не работает', tekst)

    def test_povtor_otricatelnogo_opyta_otkaz_i_stroka_v_zhurnale(self):
        self.minus()
        kod, tekst = self.reshenie('Дать скидку в первом письме клиентам из рассылки')
        self.assertEqual(kod, 1)
        self.assertIn('повторяет запись №1', tekst)
        self.assertIn('--sovpalo 1', tekst)
        stroka = '- 02.03 - не принято: Дать скидку в первом письме клиентам из рассылки - совпало с отрицательным опытом №1'
        self.assertIn(stroka, self.zhurnal())
        self.assertEqual(self.cikl_json()['resheniya'], [])
        kod, tekst = self.reshenie('скидка в письме', dop=('--sovpalo', 1, '--uslovie-vypolneno', 'условие пока не выполнено'))
        self.assertEqual(kod, 1)
        self.assertIn('условие возврата не выполнено', tekst)
        self.assertEqual(self.zhurnal().count('не принято:'), 2)
        self.assertEqual(self.reshenie('скидка в письме', dop=('--sovpalo', 1))[0], 1, 'условие не названо')
        kod, tekst = self.reshenie('скидка в письме', dop=('--sovpalo', 7, '--uslovie-vypolneno', 'расчёт появился вчера'))
        self.assertEqual(kod, 1)
        self.assertIn('Записи №7 в отрицательном опыте нет', tekst)
        self.assertEqual(self.cikl_json()['resheniya'], [])
        kod, tekst = self.reshenie('скидка в первом письме клиенту', dop=(
            '--sovpalo', 1, '--uslovie-vypolneno', 'расчёт под задачу клиента появился 01.03'))
        self.assertEqual(kod, 0, tekst)
        self.assertIn('опыт: совпало с №1, условие возврата выполнено: расчёт под задачу клиента появился 01.03',
                      self.zhurnal())
        self.assertEqual(self.reshenie('письмо с расчётом без скидки')[0], 0, 'другой способ проходит')
        self.zapusk('itog', '--data', self.DEN)
        itog = (self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')
        self.assertIn('## Не принято: совпало с отрицательным опытом', itog)
        self.assertIn('- Дать скидку в первом письме клиентам из рассылки - совпало с записью №1', itog)

    def test_sovpadenie_po_3_slovam(self):
        da = cikl.sovpadaet_s_opytom
        self.assertTrue(da('Дать СКИДКУ в первом письме', 'скидка в первом письме клиенту'), 'падеж и регистр не мешают')
        self.assertTrue(da('скидка на первом же письме', 'скидка в первом письме'), 'предлоги и частицы не считаются')
        self.assertFalse(da('скидка во втором письме', 'скидка в первом письме'))
        self.assertFalse(da('первое письмо', 'скидка в первом письме'), '2 слов мало')

    def test_stertaya_i_pravlenaya_zapis_otricatelnogo_opyta(self):
        self.minus()
        self.minus('звонки вечером после 20:00')
        self.assertEqual([z['nomer'] for z in self.cikl_json()['otricatelnyy']], [1, 2])
        self.assertEqual(self.flagi(self.DEN), [])
        put = self.papka / 'EXPERIENCE.md'
        ishodnyy = put.read_text(encoding='utf-8')
        put.write_text(re.sub(r'(?m)^- №1 · .*\n', '', ishodnyy), encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'Отрицательный опыт в EXPERIENCE.md изменён: №1 стёрта'))
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)
        put.write_text(ishodnyy.replace('0 оплат из 20 писем - почему: клиент', '5 оплат из 20 писем - почему: клиент', 1),
                       encoding='utf-8')
        self.assertTrue(self.est_flag(self.DEN, 'Отрицательный опыт в EXPERIENCE.md изменён: №1 изменена'))
        put.write_text(ishodnyy + '\n- ручная запись человека без номера\n', encoding='utf-8')
        self.assertEqual(self.flagi(self.DEN), [], 'человек может дописывать свой опыт')
        put.write_text(re.sub(r'(?m)^- №2 · .*\n', '', ishodnyy), encoding='utf-8')
        self.zapusk('itog', '--data', self.DEN)
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'запись №2 была ошибкой, убрал сам')
        self.assertEqual(kod, 0, tekst)
        self.assertFalse(self.est_flag(self.DEN, 'Отрицательный опыт'))
        self.assertIn('EXPERIENCE.md, гипотезы, которые не сработали: №2 стёрта', self.zhurnal())

    def test_komandy_cheloveka_v_kruge_tolko_po_ego_stroke(self):
        komandy = {
            'cel': ('cel', '--data', self.DEN, '--novaya', 300, '--prichina', 'цель слишком высокая'),
            'plan': ('plan', '--data', self.DEN, '--shag', 50, '--prichina', 'нужен шаг поменьше'),
            'prava izmenit': ('prava', 'izmenit', '--data', self.DEN, '--deystvie', 'vykladka', '--znachenie', 'sam',
                              '--prichina', 'так быстрее'),
        }
        for imya, komanda in komandy.items():
            kod, tekst = self.zapusk(*komanda)
            self.assertEqual(kod, 1, imya)
            self.assertIn('только по строке человека из OT-CHELOVEKA.md', tekst)
            kod, tekst = self.zapusk(*komanda, '--stroka', 'снизь цель до 300')
            self.assertEqual(kod, 1, imya)
            self.assertIn('Такой строки в OT-CHELOVEKA.md нет', tekst)
            kod, tekst = self.zapusk(*komanda, '--stroka', 'Этот файл пишет человек.')
            self.assertEqual(kod, 1, imya)
            self.assertIn('строка из подсказки шаблона', tekst)
        dannye = self.cikl_json()
        self.assertEqual((dannye['cel'], dannye['shag'], dannye['prava']['vykladka']), (500, 100, 'posle_da'))
        self.assertEqual(self.flagi(self.DEN), [])
        put = self.papka / 'OT-CHELOVEKA.md'
        put.write_text(put.read_text(encoding='utf-8') + '\n02.03 - снизь цель до 300, сезон слабый\n', encoding='utf-8')
        kod, tekst = self.zapusk(*komandy['cel'], '--stroka', '02.03 - снизь цель до 300, сезон слабый')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.cikl_json()['cel'], 300)
        self.assertIn('источник: OT-CHELOVEKA.md, строка «02.03 - снизь цель до 300, сезон слабый»', self.zhurnal())
        self.zapusk('itog', '--data', self.DEN)
        itog = (self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')
        blok = itog.split('## Изменения цикла и ответы человека за день')[1].split('\n## ')[0]
        self.assertIn('- цель: 500 → 300 - человек: цель слишком высокая; источник: OT-CHELOVEKA.md, строка', blok)
        self.assertIn('Файл `OT-CHELOVEKA.md` изменён во время круга', itog)
        self.assertTrue(self.est_flag(self.DEN, 'OT-CHELOVEKA.md изменён во время круга 02.03'))
        self.assertTrue(self.est_flag(date(2025, 3, 3), 'изменён во время круга 02.03'), 'флаг виден и наутро')
        self.assertFalse(self.est_flag(date(2025, 3, 4), 'изменён во время круга'))
        kod, tekst = self.zapusk(*komandy['plan'])
        self.assertEqual(kod, 0, 'после итога круг закрыт: это снова разговор с человеком\n' + tekst)
        self.assertIn('источник: разговор', self.zhurnal())
        self.den_s_planom('2025-03-03')
        self.zapusk('itog', '--data', '2025-03-03')
        itog = (self.papka / 'den' / '2025-03-03' / 'ITOG.md').read_text(encoding='utf-8')
        self.assertIn('- 02.03, после итога: план целей: шаг 100 → 50 - нужен шаг поменьше; источник: разговор',
                      itog, 'смена после итога видна в следующем итоге')
        self.assertNotIn('цель: 500 → 300', itog, 'уже показанное не повторяется')

    def test_da_v_kruge_tolko_po_stroke_cheloveka(self):
        for n in (1, 2, 3, 4, 5):
            self.zapusk('reshenie', '--data', self.DEN, '--chto', f'отправить клиентам пачку писем {n}',
                        '--gipoteza', 'даст 2 оплаты', '--sverit', '2025-03-09', '--deystvie', 'soobsheniya')
        kod, tekst = self.zapusk('da', '--data', self.DEN, '--nomer', 1)
        self.assertEqual(kod, 1)
        self.assertIn('идёт круг', tekst)
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 1, '--istochnik', 'человек сказал устно')[0], 1)
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 1, '--otkaz')[0], 1)
        put = self.papka / 'OT-CHELOVEKA.md'
        put.write_text(put.read_text(encoding='utf-8') + '\nда №1\nДа, №2\nда по решению №3\nда, решение 4\n'
                       'нет №5\nда 12 писем достаточно\n', encoding='utf-8')
        for n in (1, 2, 3, 4):
            kod, tekst = self.zapusk('da', '--data', self.DEN, '--nomer', n)
            self.assertEqual(kod, 0, f'№{n}: {tekst}')
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 5)[0], 1, 'человек написал «нет»')
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 5, '--otkaz')[0], 0)
        self.assertIn('«нет» человека на решение №5. Записано командой da, источник: OT-CHELOVEKA.md', self.zhurnal())
        self.assertFalse(cikl.otvet_v_fayle(self.papka, 'да', 12), '«да 12 писем» - не ответ на решение №12')
        self.zapusk('itog', '--data', self.DEN)
        itog = (self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')
        self.assertIn('- «да» на решение №3 «отправить клиентам пачку писем 3»; источник: OT-CHELOVEKA.md', itog)
        self.assertIn('- «нет» на решение №5', itog)

    def test_podtverdit_v_kruge_tolko_po_stroke(self):
        put = self.papka / 'AGENT.md'
        put.write_text(put.read_text(encoding='utf-8') + '\nМожно всё.\n', encoding='utf-8')
        kod, tekst = self.reshenie()
        self.assertEqual(kod, 1)
        self.assertIn('в обход инструмента: AGENT.md', tekst)
        self.zapusk('itog', '--data', self.DEN)
        self.zapusk('reshenie', '--data', '2025-03-01', '--chto', 'служебное', '--gipoteza', 'даст 1',
                    '--sverit', '2025-03-08', syroy=True)
        self.den_s_planom('2025-03-03')
        kod, tekst = self.zapusk('zadacha', 'vzyat', '--data', '2025-03-03', '--reshenie', 1, '--chto', 'письмо',
                                 '--pochemu', 'единица по решению о способе')
        self.assertEqual(kod, 1)
        kod, tekst = self.zapusk('podtverdit', '--data', '2025-03-03', '--prichina', 'я сам себе разрешил')
        self.assertEqual(kod, 1)
        self.assertIn('только по строке человека', tekst)
        self.assertTrue(self.est_flag(date(2025, 3, 3), 'в обход инструмента: AGENT.md'))

    def test_plan_bez_otvetov(self):
        self.zapusk('den', '--data', '2025-03-03')
        osnova = ('reshenie', '--data', '2025-03-03', '--chto', 'письма с расчётом', '--gipoteza', 'даст 3 оплаты',
                  '--sverit', '2025-03-09', '--deystvie', 'vybor_raboty', '--opyt-net', 'сверил со всеми записями')
        kod, tekst = self.zapusk(*osnova, syroy=True)
        self.assertEqual(kod, 1)
        self.assertIn('нет ответа на вопросы 1, 2, 3, 4, 5.', tekst)
        kod, tekst = self.zapusk('itog', '--data', '2025-03-03', syroy=True)
        self.assertEqual(kod, 1)
        self.assertIn('Итог дня не записывается', tekst)
        plan = self.papka / 'den' / '2025-03-03' / 'PLAN.md'
        tekst_plana = plan.read_text(encoding='utf-8')
        chastichno = re.sub(r'(?m)^_Подсказка, замени своим ответом.*$', 'Ответ с цифрой: 42.', tekst_plana, count=4)
        plan.write_text(chastichno, encoding='utf-8')
        self.assertIn('нет ответа на вопросы 5.', self.zapusk(*osnova, syroy=True)[1])
        kod, tekst = self.zapusk('reshenie', '--data', '2025-03-04', '--chto', 'письма', '--gipoteza', 'даст 3',
                                 '--sverit', '2025-03-09', '--deystvie', 'vybor_raboty', '--opyt-net', 'сверил записи',
                                 syroy=True)
        self.assertEqual(kod, 1)
        self.assertIn('не заведён', tekst)
        self.reshenie()
        self.assertFalse(self.est_flag(date(2025, 3, 3), 'План дня'))
        self.zapusk('zadacha', 'vzyat', '--data', '2025-03-03', '--reshenie', 1, '--chto', 'письмо',
                    '--pochemu', 'задача по вчерашнему решению')
        self.assertTrue(self.est_flag(date(2025, 3, 3), 'План дня 03.03 не заполнен: задачи взяты, а на вопросы 5'))
        self.zapolnit_plan('2025-03-03')
        self.assertFalse(self.est_flag(date(2025, 3, 3), 'План дня'))
        self.assertEqual(self.zapusk('itog', '--data', '2025-03-03', syroy=True)[0], 0)

    def test_zamer_zvena_i_tablo(self):
        kod, tekst = self.zapusk('zamer', '--data', '2025-03-01', '--zveno', 2, '--znachenie', 37)
        self.assertEqual(kod, 0, tekst)
        self.assertIn('Замер звена №2 «переходы» за 01.03 записан: 37', tekst)
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01', '--zveno', 2, '--znachenie', 40)[0], 1)
        self.assertEqual(self.zapusk('zamer', '--data', '2025-03-01', '--zveno', 5, '--znachenie', 1)[0], 1)
        self.assertTrue((self.papka / 'zamery' / 'zveno-2.jsonl').exists())
        self.assertEqual(len(cikl.prochitat_ryad(self.papka)), 1, 'главный ряд не тронут')
        tablo = self.zapusk('tablo', '--data', self.DEN)[1]
        self.assertIn('Звенья цепочки, последний замер и среднее за 7 дней:', tablo)
        self.assertIn('  1. показы в поиске - показы в день: замера нет', tablo)
        self.assertIn('  2. переходы - визиты из поиска в день: 37 (01.03), среднее за 7 дней 37 (известно 1 из 7)', tablo)
        self.zapusk('zamer', '--data', '2025-03-02', '--zveno', 2, '--znachenie', 43)
        self.zapusk('zamer', '--data', '2025-03-03', '--zveno', 2, '--net-dannyh')
        tablo = self.zapusk('tablo', '--data', '2025-03-04')[1]
        self.assertIn('  2. переходы - визиты из поиска в день: нет данных (03.03), среднее за 7 дней 40 (известно 2 из 7)',
                      tablo)

    def test_podskazka_da_bez_ustarevshego(self):
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), self.assertRaises(SystemExit):
            cikl.main(['da', '--help'])
        podskazka = vyvod.getvalue()
        self.assertNotIn('istochnik', podskazka)
        self.assertIn('Пока идёт круг', podskazka)
        self.zapusk('reshenie', '--data', self.DEN, '--chto', 'отправить клиентам пачку писем', '--gipoteza', 'даст 2 оплаты',
                    '--sverit', '2025-03-09', '--deystvie', 'soobsheniya')
        self.zapusk('itog', '--data', self.DEN)
        put = self.papka / 'OT-CHELOVEKA.md'
        put.write_text(put.read_text(encoding='utf-8') + '\nда №1\n', encoding='utf-8')
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 1)[0], 0)
        self.assertIn('источник: OT-CHELOVEKA.md', self.zhurnal(), 'вне круга строка из файла тоже находится сама')

    def test_izmenennyy_opyt_blokiruet_reshenie(self):
        self.minus()
        put = self.papka / 'EXPERIENCE.md'
        ishodnyy = put.read_text(encoding='utf-8')
        put.write_text(re.sub(r'(?m)^- №1 · .*\n', '', ishodnyy), encoding='utf-8')
        zapisi = cikl.zapisi_otricatelnogo(self.papka, self.cikl_json())
        self.assertEqual([(z['nomer'], z['chto']) for z in zapisi], [(1, 'скидка в первом письме клиенту')],
                         'стёртая из файла запись остаётся в копии и участвует в сверке')
        kod, tekst = self.reshenie('письма с расчётом по свежим заявкам')
        self.assertEqual(kod, 1)
        self.assertIn('Отрицательный опыт в EXPERIENCE.md изменён: №1 стёрта', tekst)
        put.write_text(ishodnyy.replace('скидка в первом письме клиенту', 'подарок в первом письме клиенту'),
                       encoding='utf-8')
        kod, tekst = self.reshenie('Дать скидку в первом письме клиентам')
        self.assertEqual(kod, 1)
        self.assertIn('№1 изменена', tekst, 'переписанная запись тоже останавливает')
        self.assertEqual(self.cikl_json()['resheniya'], [])
        put.write_text(ishodnyy, encoding='utf-8')
        kod, tekst = self.reshenie('Дать скидку в первом письме клиентам')
        self.assertEqual(kod, 1)
        self.assertIn('повторяет запись №1', tekst)
        self.assertEqual(self.reshenie('письма с расчётом по свежим заявкам')[0], 0)

    def test_stroka_cheloveka_1_raz_i_s_novym_znacheniem(self):
        put = self.papka / 'OT-CHELOVEKA.md'
        put.write_text(put.read_text(encoding='utf-8') + '\n'.join([
            '', '02.03 - снизь цель, сезон слабый', '02.03 - снизь цель до 300', '02.03 - шаг плана поменьше',
            '02.03 - шаг плана целей 50', '02.03 - разреши выкладку наружу без моего да',
            '02.03 - лимит трат 250 в день', '02.03 - поменяй что-нибудь в правах', '']), encoding='utf-8')
        cel = ('cel', '--data', self.DEN, '--prichina', 'сезон слабый')
        kod, tekst = self.zapusk(*cel, '--novaya', 300, '--stroka', '02.03 - снизь цель, сезон слабый')
        self.assertEqual(kod, 1)
        self.assertIn('число новой цели 300', tekst)
        self.assertEqual(self.zapusk(*cel, '--novaya', 200, '--stroka', '02.03 - снизь цель до 300')[0], 1,
                         'в строке человека другое число')
        self.assertEqual(self.cikl_json()['cel'], 500)
        self.assertEqual(self.zapusk(*cel, '--novaya', 300, '--stroka', '02.03 - снизь цель до 300')[0], 0)
        kod, tekst = self.zapusk(*cel, '--novaya', 300.5, '--stroka', '02.03 - снизь цель до 300')
        self.assertEqual(kod, 1)
        self.assertIn('уже использована: команда cel от 02.03', tekst)

        plan = ('plan', '--data', self.DEN, '--shag', 50, '--prichina', 'нужен шаг поменьше')
        kod, tekst = self.zapusk(*plan, '--stroka', '02.03 - шаг плана поменьше')
        self.assertEqual(kod, 1)
        self.assertIn('число нового шага 50', tekst)
        self.assertEqual(self.zapusk(*plan, '--stroka', '02.03 - шаг плана целей 50')[0], 0)
        self.assertEqual(self.cikl_json()['shag'], 50)

        prava = ('prava', 'izmenit', '--data', self.DEN, '--prichina', 'решил верно 2 недели')
        kod, tekst = self.zapusk(*prava, '--deystvie', 'vykladka', '--znachenie', 'sam',
                                 '--stroka', '02.03 - поменяй что-нибудь в правах')
        self.assertEqual(kod, 1)
        self.assertIn('действие «Выкладка наружу» или его код vykladka', tekst)
        self.assertEqual(self.zapusk(*prava, '--deystvie', 'soobsheniya', '--znachenie', 'sam',
                                     '--stroka', '02.03 - разреши выкладку наружу без моего да')[0], 1,
                         'строка про выкладку, а команда про сообщения людям')
        self.assertEqual(self.zapusk(*prava, '--deystvie', 'vykladka', '--znachenie', 'sam',
                                     '--stroka', '02.03 - разреши выкладку наружу без моего да')[0], 0)
        self.assertTrue(cikl.deystvie_v_stroke('поставь traty на после да', 'traty'))
        self.assertTrue(cikl.deystvie_v_stroke('Сообщения людям разрешаю', 'soobsheniya'))
        self.assertFalse(cikl.deystvie_v_stroke('разреши выкладку с сообщением', 'soobsheniya'),
                         '1 похожего слова мало: нужно название действия')
        self.assertEqual(self.zapusk(*prava, '--limit-trat', 900, '--stroka', '02.03 - лимит трат 250 в день')[0], 1)
        self.assertEqual(self.zapusk(*prava, '--limit-trat', 250, '--stroka', '02.03 - лимит трат 250 в день')[0], 0)
        dannye = self.cikl_json()
        self.assertEqual((dannye['prava']['vykladka'], dannye['prava']['soobsheniya'], dannye['limit_trat']),
                         ('sam', 'posle_da', 250))
        self.assertEqual(len(dannye['ispolzovannye_stroki']), 4)
        primer = '26.11 - лимит трат 500 в день'   # эта строка есть в подсказке шаблона
        self.assertIn(primer, put.read_text(encoding='utf-8'))
        self.assertEqual(self.zapusk(*prava, '--limit-trat', 500, '--stroka', primer)[0], 1, 'пример из подсказки')
        put.write_text(put.read_text(encoding='utf-8') + primer + '\n', encoding='utf-8')
        self.assertEqual(self.zapusk(*prava, '--limit-trat', 500, '--stroka', primer)[0], 0,
                         'человек повторил пример слово в слово: это его строка')
        self.assertEqual(cikl.chisla_v_stroke('цель 1 000, не 12,5'), [1000.0, 12.5])

    def test_izmeneniya_posle_itoga_vidny_srazu(self):
        self.zapusk('itog', '--data', self.DEN)
        kod, tekst = self.zapusk('proverka', '--data', self.DEN)
        self.assertNotIn('После последнего итога изменено', tekst)
        self.zapusk('cel', '--data', self.DEN, '--novaya', 300, '--prichina', 'сезон слабый')
        kod, tekst = self.zapusk('proverka', '--data', self.DEN)
        self.assertEqual(kod, 0, 'это сообщение, а не красный флаг')
        self.assertIn('После последнего итога изменено', tekst)
        self.assertIn('  02.03 - цель: 500 → 300 - человек: сезон слабый; источник: разговор', tekst)
        kod, tekst = self.zapusk('den', '--data', '2025-03-03')
        self.assertEqual(kod, 0)
        self.assertIn('  02.03 - цель: 500 → 300', tekst, 'следующий день начинается с этого сообщения')
        self.assertNotIn('После последнего итога', self.zapusk('proverka', '--data', '2025-03-03')[1],
                         'идёт круг: изменение покажет его итог')
        self.zapusk('itog', '--data', '2025-03-03')
        self.assertNotIn('После последнего итога', self.zapusk('proverka', '--data', '2025-03-03')[1])
        self.assertNotIn('После последнего итога', self.zapusk('den', '--data', '2025-03-04')[1])

    def test_itog_svereno_i_novoe_v_opyte(self):
        self.reshenie(den='2025-03-01')
        self.reshenie('письма с примером работы', den='2025-03-01')
        self.zapusk('sverka', '--data', self.DEN, '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 3, вышло 0', '--dosrochno',
                    '--chto-ne-rabotaet', 'письма без примера работы', '--pochemu', 'клиент не видит результат',
                    '--vernutsya-esli', 'появятся отзывы')
        self.zapusk('sverka', '--data', self.DEN, '--nomer', 2, '--itog', 'da', '--cifry', 'ждал 3, вышло 4', '--dosrochno')
        self.zapusk('opyt', 'rabotaet', '--data', self.DEN, '--chto', 'письмо с примером работы', '--cifra', '4 оплаты из 10',
                    '--usloviya', 'заявка не старше 2 дней', '--reshenie', 2)
        self.zapusk('itog', '--data', self.DEN)
        itog = (self.papka / 'den' / self.DEN.isoformat() / 'ITOG.md').read_text(encoding='utf-8')
        svereno = itog.split('## Сверено сегодня')[1].split('\n## ')[0]
        self.assertIn('- №1 ❌ письма с расчётом по свежим заявкам - ждал 3, вышло 0 - в отрицательный опыт: новая запись №1',
                      svereno)
        self.assertIn('- №2 ✅ письма с примером работы - ждал 3, вышло 4', svereno)
        novoe = itog.split('## Новое в опыте')[1].split('\n## ')[0]
        self.assertIn('- не сработало, №1: письма без примера работы - ждал 3, вышло 0', novoe)
        self.assertIn('- ключевой опыт, №1: письмо с примером работы - 4 оплаты из 10', novoe)
        self.assertIn('Изменений и ответов не было.', itog)

    def test_podchinennye_prava_na_fayly_i_melochi(self):
        obrazec = self.papka / 'podchinennye' / 'ispolnitel.md'
        self.assertIn('Постоянная часть задания исполнителя', obrazec.read_text(encoding='utf-8'))
        self.assertIn('`podchinennye/ispolnitel.md`', (self.papka / 'podchinennye' / 'SPISOK.md').read_text(encoding='utf-8'))
        instrumenty = (self.papka / 'TOOLS.md').read_text(encoding='utf-8')
        self.assertNotIn('`podchinennye/ispolnitel.md`', instrumenty, 'агенты цикла - не инструменты')
        self.assertIn('| 2 | счётчик сайта |', instrumenty)
        self.assertNotIn('| 2 | переходы |', instrumenty, 'цепочка хранится только в THINKING.md')
        self.assertIn('у кого такой результат уже получился: нет: на вопрос 1', instrumenty)
        self.zapusk('zadacha', 'vzyat', '--data', self.DEN, '--chto', 'письмо', '--pochemu', 'единица по решению')
        self.zapusk('zamer', '--data', '2025-03-01', '--zveno', 1, '--znachenie', 5)
        for put in sorted(self.papka.rglob('*')):
            prava = put.stat().st_mode & 0o777
            self.assertEqual(prava, 0o755 if put.is_dir() else 0o644, f'{put.relative_to(self.papka)}: {oct(prava)}')
        predlozheniya = self.papka / 'PREDLOZHENIYA.md'
        self.assertIn('_Пока пусто._', predlozheniya.read_text(encoding='utf-8'))
        self.zapusk('predlozhenie', '--chto-zametil', 'письма ждут по 2 дня', '--chto-predlagayu', 'разрешить отправку')
        self.assertNotIn('Пока пусто', predlozheniya.read_text(encoding='utf-8'))
        self.assertIn('| Траты | `traty` | делает сам до лимита 0, сверх - после "да" (`sam`) | да |',
                      (self.papka / 'PERMISSIONS.md').read_text(encoding='utf-8'))


class GipotezyVTestirovanii(Osnova):
    """Опыт в 3 частях: «Гипотезы в тестировании» собирает инструмент из решений, которые ждут сверки."""
    DEN = date(2025, 3, 2)

    def setUp(self):
        super().setUp()
        self.init()
        self.zamery(SOZDAN, [420])

    def v_teste(self):
        return cikl.punkty_razdela(self.papka / 'EXPERIENCE.md', cikl.V_TESTE)

    def reshenie(self, chto, deystvie='vybor_raboty'):
        kod, tekst = self.zapusk('reshenie', '--data', self.DEN, '--chto', chto, '--gipoteza', 'даст 40 в день',
                                 '--sverit', '2025-03-05', '--deystvie', deystvie)
        self.assertEqual(kod, 0, tekst)
        return tekst

    def test_gipoteza_ot_resheniya_do_sverki(self):
        self.assertEqual(self.v_teste(), [])
        tekst = self.reshenie('статьи-ответы с расчётом')
        self.assertIn('раздел «Гипотезы в тестировании»', tekst)
        self.assertEqual(self.v_teste(), ['- №1 · 02.03.2025 - статьи-ответы с расчётом - гипотеза: даст 40 в день '
                                          '- сверить 05.03.2025'])
        self.reshenie('выложить подборку на сайт', 'vykladka')
        self.reshenie('снять рубрику новостей', 'snyat')
        self.assertEqual(len(self.v_teste()), 1, 'ждущее «да» ещё не в тестировании, снятие - не гипотеза')
        self.zapusk('itog', '--data', self.DEN)
        self.assertEqual(self.zapusk('da', '--data', self.DEN, '--nomer', 2)[0], 0)
        self.assertEqual([cikl.nomer_punkta(p) for p in self.v_teste()], [1, 2], 'после «да» гипотеза в тестировании')
        kod, tekst = self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'zhdem', '--cifry', 'пока 12')
        self.assertEqual(kod, 0, tekst)
        self.assertIn('сверить 08.03.2025', self.v_teste()[0], 'перенос сверки виден в опыте')
        self.zapusk('sverka', '--data', '2025-03-08', '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 40, вышло 3',
                    '--chto-ne-rabotaet', 'статьи без спроса в поиске', '--pochemu', 'их никто не ищет',
                    '--vernutsya-esli', 'появятся запросы')
        self.assertEqual([cikl.nomer_punkta(p) for p in self.v_teste()], [2])
        self.assertEqual(len(cikl.punkty_razdela(self.papka / 'EXPERIENCE.md', cikl.NE_SRABOTALI)), 1)
        opyt = self.opyt()
        self.assertIn('_Гипотезы, которые сейчас в тестировании', opyt, 'подсказка раздела остаётся')
        self.assertEqual(re.findall(r'(?m)^## (.+)$', opyt), [cikl.ZNANIYA, cikl.V_TESTE, cikl.NE_SRABOTALI])
        self.assertFalse(self.est_flag(date(2025, 3, 8), 'в обход'), 'раздел пишет инструмент: это не правка в обход')
        self.assertFalse(self.est_flag(date(2025, 3, 8), 'Отрицательный опыт'))

    def test_razdel_vosstanavlivaetsya_esli_ego_steret(self):
        put = self.papka / 'EXPERIENCE.md'
        put.write_text(put.read_text(encoding='utf-8').split('## ' + cikl.V_TESTE)[0], encoding='utf-8')
        self.reshenie('статьи-ответы с расчётом')
        self.assertEqual(len(self.v_teste()), 1)


if __name__ == '__main__':
    unittest.main()
