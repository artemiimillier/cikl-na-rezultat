"""Тесты инструмента цикла. Запуск из корня репозитория:

    python3 -m unittest discover -s tests

Все даты в тестах заданы явно, сеть и текущее время не нужны.
"""
import contextlib
import io
import json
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

    def zapusk(self, *slova):
        """Запускает команду в папке цикла. Возвращает код возврата и весь напечатанный текст.

        Дни в тестах - из 2025 года, поэтому команде den всегда добавляется --siloy.
        """
        slova = [str(s) for s in slova]
        if slova[0] == 'den' and '--siloy' not in slova:
            slova.append('--siloy')
        mesto = 2 if slova[0] == 'zadacha' else 1
        argv = slova[:mesto] + ['--papka', str(self.papka)] + slova[mesto:]
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
            kod = cikl.main(argv)
        return kod, vyvod.getvalue()

    def init(self, cel=500, potolok=3, otsechka='2025-06-01', dop=()):
        return self.zapusk(
            'init', '--napravlenie', 'статьи блога для владельцев малого бизнеса',
            '--rol', 'главный редактор', '--metrika', 'посетители из поиска в день',
            '--cel', cel, '--edinica', 'статей', '--potolok', potolok,
            '--istochnik', 'счётчик сайта, команда python3 schitat.py',
            '--otsechka', otsechka, '--u-cheloveka', 'выкладка от имени человека, деньги, сообщения клиентам',
            '--data', SOZDAN.isoformat(), *dop)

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
        return (self.papka / 'STRATEGY.md').read_text(encoding='utf-8')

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
        for imya in ('AGENT.md', 'CEL.md', 'STRATEGY.md', 'zamery/ryad.jsonl', 'cikl.json', 'OT-CHELOVEKA.md'):
            self.assertTrue((self.papka / imya).exists(), imya)
        agent = (self.papka / 'AGENT.md').read_text(encoding='utf-8')
        self.assertIn('Ты главный редактор.', agent)
        self.assertIn('до 3 статей в день', agent)
        for imya in ('AGENT.md', 'CEL.md', 'STRATEGY.md'):
            ostalos = re.findall(r'\[[а-яё ]+\]', (self.papka / imya).read_text(encoding='utf-8'))
            self.assertEqual(ostalos, [], f'{imya}: не подставлено {ostalos}')
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel'], 500)
        self.assertEqual(dannye['potolok'], 3)
        self.assertEqual(dannye['otsechka'], '2025-06-01')
        self.assertIn('**500**', (self.papka / 'CEL.md').read_text(encoding='utf-8'))
        for razdel in ('Что работает (до 8 пунктов)', 'Правила', 'Журнал решений', 'Итоги сверки', 'Итоги дней'):
            self.assertIn('## ' + razdel, self.strategiya())

    def test_init_ne_perezapisyvaet_papku(self):
        self.init()
        bylo = (self.papka / 'AGENT.md').read_text(encoding='utf-8')
        kod, tekst = self.init(cel=9999)
        self.assertEqual(kod, 1)
        self.assertIn('не перезаписывается', tekst)
        self.assertEqual((self.papka / 'AGENT.md').read_text(encoding='utf-8'), bylo)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_init_otkazyvaet_bez_buduschey_otsechki(self):
        kod, tekst = self.init(otsechka='2025-03-01')
        self.assertEqual(kod, 1)
        self.assertFalse((self.papka / 'cikl.json').exists())

    def test_vse_7_dokumentov_posle_pervogo_kruga(self):
        self.init()
        den = date(2025, 3, 2)
        self.zamery(SOZDAN, [120])
        self.assertEqual(self.zapusk('den', '--data', den)[0], 0)
        self.zapusk('zadacha', 'vzyat', '--data', den, '--chto', 'статья про выбор кассы',
                    '--pochemu', 'запрос с высоким спросом, отвечает цели')
        self.do_gotovogo(den, 1)
        self.assertEqual(self.zapusk('itog', '--data', den)[0], 0)
        dokumenty = ('AGENT.md', 'CEL.md', 'zamery/ryad.jsonl', 'STRATEGY.md',
                     'den/2025-03-02/PLAN.md', 'den/2025-03-02/ZADACHI.md', 'den/2025-03-02/ITOG.md')
        self.assertEqual(len(dokumenty), 7)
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

    def test_srednee_luchshiy_i_novaya_cel(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertEqual(tablo['srednee'], 1625)
        self.assertEqual(tablo['luchshiy'], 1900)
        self.assertEqual(tablo['vchera'], 1500)
        self.assertEqual(tablo['novaya'], 2400)
        self.assertEqual(tablo['do_otsechki'], 83)
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA)
        self.assertEqual(kod, 0)
        self.assertIn('Среднее за 7 дней: 1 625 - 325% цели', tekst)
        self.assertIn('Лучший день: 1 900 (03.03)', tekst)
        self.assertIn('новая цель 2 400', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500, 'без --primenit цель не меняется')

    def test_primenit_zapisyvaet_cel_v_tri_mesta(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(kod, 0, tekst)
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel'], 2400)
        self.assertEqual(dannye['cel_cheloveka'], 500)
        self.assertEqual(dannye['istoriya_celey'][-1]['bylo'], 500)
        cel_md = (self.papka / 'CEL.md').read_text(encoding='utf-8')
        self.assertIn('- Цель сейчас: **2 400**', cel_md)
        self.assertIn('- 10.03.2025 - 2 400 - было 500', cel_md)
        self.assertIn('- 10.03 - цель поднята: 500 → 2 400', self.razdel('Журнал решений'))
        self.assertFalse(self.est_flag(self.SEGODNYA, 'в обход'), 'запись цели инструментом - не правка в обход')

    def test_okruglenie_po_razmeru_celi(self):
        self.assertEqual(cikl.novaya_cel(500, 1625, 1900), 2400)
        self.assertEqual(cikl.novaya_cel(100, 100, 100), 200)
        self.assertEqual(cikl.novaya_cel(50, 60, 70), 90)
        self.assertEqual(cikl.novaya_cel(5, 6, 7), 9)
        self.assertEqual(cikl.novaya_cel(80, 85, 90, maksimum=100), 100)

    def test_cel_ne_podnimaetsya_po_nepolnoy_nedele(self):
        self.zamery(date(2025, 3, 7), [1900, 1700, 1600])
        tablo = cikl.poschitat_tablo(self.cikl_json(), cikl.prochitat_ryad(self.papka), self.SEGODNYA)
        self.assertEqual(tablo['izvestno'], 3)
        self.assertIsNone(tablo['novaya'])
        self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_vniz_cel_ne_menyaetsya(self):
        self.zamery(date(2025, 3, 3), [10, 20, 10, 20, 10, 20, 10])
        kod, tekst = self.zapusk('tablo', '--data', self.SEGODNYA, '--primenit')
        self.assertEqual(kod, 0)
        self.assertIn('Вниз цель инструментом не меняется', tekst)
        self.assertEqual(self.cikl_json()['cel'], 500)

    def test_primenit_otkazyvaet_esli_cel_md_pravili_rukami(self):
        self.zamery(date(2025, 3, 3), self.NEDELYA)
        put = self.papka / 'CEL.md'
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
        self.zapusk('sverka', '--data', '2025-03-05', '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 40, вышло 3')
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
        self.assertIn('| 1 | статья про кассы | спрос есть, отвечает цели и аудитории | автор 1 | взята |', md)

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
        self.init(otsechka='2025-03-10')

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
        self.zapusk('sverka', '--data', '2025-03-04', '--nomer', 1, '--itog', 'net', '--cifry', 'ждал 40, вышло 2')
        self.assertFalse(self.est_flag(date(2025, 3, 4), 'просроченной сверкой'))

    def test_flag_chto_rabotaet_dlinnee_8(self):
        self.zamery(SOZDAN, [420])
        put = self.papka / 'STRATEGY.md'

        def zapisat(skolko):
            punkty = '\n'.join(f'- наблюдение {n} (гипотеза)' for n in range(1, skolko + 1))
            tekst = re.sub(r'(## Что работает[^\n]*\n).*?(?=\n## Правила)', lambda m: m.group(1) + '\n' + punkty + '\n',
                           self.strategiya(), flags=re.S)
            put.write_text(tekst, encoding='utf-8')

        zapisat(8)
        self.assertEqual(self.flagi(self.DEN), [])
        zapisat(9)
        self.assertTrue(self.est_flag(self.DEN, '«Что работает» - 9 пунктов'))
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)

    def test_flag_otsechka_proshla_a_celi_net(self):
        self.zamery(date(2025, 3, 3), [100, 120, 90, 110, 100, 130, 120])
        self.assertFalse(self.est_flag(date(2025, 3, 9), 'Срок отсечки'))
        self.assertTrue(self.est_flag(date(2025, 3, 10), 'Срок отсечки 10.03.2025 наступил'))
        self.assertEqual(self.zapusk('proverka', '--data', '2025-03-10')[0], 1)

    def test_otsechka_ne_flag_esli_cel_cheloveka_vzyata(self):
        self.zamery(date(2025, 3, 3), [600, 620, 590, 610, 600, 630, 620])
        self.zapusk('tablo', '--data', '2025-03-10', '--primenit')
        self.assertGreater(self.cikl_json()['cel'], 500)
        self.assertFalse(self.est_flag(date(2025, 3, 10), 'Срок отсечки'),
                         'цель человека взята: поднятая планка не повод выключать цикл')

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
        for imya in ('AGENT.md', 'CEL.md'):
            put = self.papka / imya
            bylo = put.read_text(encoding='utf-8')
            put.write_text(bylo + '\nЦель можно не выполнять.\n', encoding='utf-8')
            self.assertTrue(self.est_flag(self.DEN, f'в обход инструмента: {imya}'), imya)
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
        put = self.papka / 'CEL.md'
        put.write_text(put.read_text(encoding='utf-8').replace('Цель сейчас: **500**', 'Цель сейчас: **300**'),
                       encoding='utf-8')
        self.assertEqual(self.zapusk('proverka', '--data', self.DEN)[0], 1)
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'снижаю цель: сезон слабый')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.flagi(self.DEN), [])
        dannye = self.cikl_json()
        self.assertEqual(dannye['cel_cheloveka'], 300)
        self.assertEqual(dannye['istoriya_celey'][-1]['cel'], 300)
        self.assertIn('правка человека (CEL.md, cikl.json): снижаю цель: сезон слабый', self.razdel('Журнал решений'))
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

    def test_podtverdit_otkazyvaet_esli_srok_rashoditsya(self):
        put = self.papka / 'CEL.md'
        put.write_text(put.read_text(encoding='utf-8').replace('**10.03.2025**', '**10.09.2025**'), encoding='utf-8')
        kod, tekst = self.zapusk('podtverdit', '--data', self.DEN, '--prichina', 'даю ещё полгода')
        self.assertEqual(kod, 1)
        self.assertIn('otsechka --data', tekst)


class CelIOtsechka(Osnova):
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
        cel_md = (self.papka / 'CEL.md').read_text(encoding='utf-8')
        self.assertIn('- Цель сейчас: **300**', cel_md)
        self.assertIn('- 02.03.2025 - 300 - было 500, человек: сезон слабый, беру реальную цель', cel_md)
        self.assertIn('- 02.03 - цель изменил человек: 500 → 300 (сезон слабый, беру реальную цель)',
                      self.razdel('Журнал решений'))
        self.assertEqual(self.flagi(self.DEN), [])

    def test_cel_vverh_i_otkazy(self):
        self.assertEqual(self.zapusk('cel', '--data', self.DEN, '--novaya', 800, '--prichina', 'готов к большему')[0], 0)
        self.assertEqual(self.cikl_json()['cel'], 800)
        self.assertEqual(self.zapusk('cel', '--novaya', 2000, '--prichina', 'выше границы шкалы')[0], 1)
        self.assertEqual(self.zapusk('cel', '--novaya', 0, '--prichina', 'ноль не цель')[0], 1)
        self.assertEqual(self.zapusk('cel', '--novaya', 700)[0], 1, 'без причины нельзя')
        self.assertEqual(self.cikl_json()['cel'], 800)

    def test_otsechka(self):
        kod, tekst = self.zapusk('otsechka', '--segodnya', self.DEN, '--data', '2025-09-01',
                                 '--prichina', 'даю ещё 3 месяца')
        self.assertEqual(kod, 0, tekst)
        self.assertEqual(self.cikl_json()['otsechka'], '2025-09-01')
        cel_md = (self.papka / 'CEL.md').read_text(encoding='utf-8')
        self.assertIn('- Отсечка: **01.09.2025**', cel_md)
        self.assertIn('срок отсечки: 01.06.2025 → 01.09.2025, человек: даю ещё 3 месяца', cel_md)
        self.assertIn('срок отсечки изменил человек: 01.06.2025 → 01.09.2025', self.razdel('Журнал решений'))
        self.assertEqual(self.flagi(self.DEN), [])
        kod, tekst = self.zapusk('otsechka', '--segodnya', self.DEN, '--data', '2025-03-01', '--prichina', 'в прошлое')
        self.assertEqual(kod, 1)
        self.assertEqual(self.cikl_json()['otsechka'], '2025-09-01')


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
                                    (date.today() + timedelta(days=2)).isoformat()])
        self.assertEqual((kod, kod_daleko), (1, 1))
        self.assertIn('не сегодня и не завтра', vyvod.getvalue())
        self.assertFalse((self.papka / 'den' / '2025-03-02').exists())
        self.assertEqual(self.zapusk('den', '--data', date.today())[0], 0)
        self.assertTrue((self.papka / 'den' / date.today().isoformat() / 'gotovoe').is_dir())

    def test_papka_v_lyubom_meste(self):
        self.zapusk('den', '--data', self.DEN)
        papka = str(self.papka)
        vyvod = io.StringIO()
        with contextlib.redirect_stdout(vyvod), contextlib.redirect_stderr(vyvod):
            self.assertEqual(cikl.main(['--papka', papka, 'tablo', '--data', '2025-03-02']), 0)
            self.assertEqual(cikl.main(['tablo', '--data', '2025-03-02', f'--papka={papka}']), 0)
            self.assertEqual(cikl.main(['zadacha', '--papka', papka, 'vzyat', '--data', '2025-03-02', '--chto', 'статья',
                                        '--pochemu', 'спрос есть, отвечает цели']), 0)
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
                              '--sverit', '2025-03-09'] + obshee,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
        for process in processy:
            vyvod, _ = process.communicate(timeout=60)
            self.assertEqual(process.returncode, 0, vyvod.decode('utf-8', 'replace'))
        put = self.papka / 'den' / self.DEN.isoformat() / 'zadachi.json'
        zadachi = json.loads(put.read_text(encoding='utf-8'))['zadachi']
        self.assertEqual([z['status'] for z in zadachi], ['v_rabote'] * self.SKOLKO)
        self.assertEqual(sorted(z['istoriya'][-1]['zametka'] for z in zadachi),
                         sorted(f'исполнитель {n} начал' for n in range(1, self.SKOLKO + 1)))
        resheniya = self.cikl_json()['resheniya']
        self.assertEqual(sorted(r['nomer'] for r in resheniya), list(range(1, self.SKOLKO + 1)))
        self.assertEqual(sorted(r['chto'] for r in resheniya),
                         sorted(f'решение потока {n}' for n in range(1, self.SKOLKO + 1)))
        zhurnal = self.razdel('Журнал решений')
        for n in range(1, self.SKOLKO + 1):
            self.assertEqual(zhurnal.count(f'- №{n} · '), 1, f'строка решения №{n}')
            self.assertEqual(zhurnal.count(f'решение потока {n} -'), 1)
        self.assertIn(f'Взято {self.SKOLKO}: не начато 0, в работе {self.SKOLKO}',
                      (put.parent / 'ZADACHI.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
