"""Birinchi ishga tushirishda yaratiladigan namunaviy fanlar va testlar."""
import json
from datetime import datetime, timezone

DEMO = [
    {
        'subject': ('Dasturlash', '💻'),
        'tests': [{
            'title': 'Python asoslari',
            'description': 'O‘zgaruvchilar, ma’lumot turlari, operatorlar va oddiy funksiyalar bo‘yicha boshlang‘ich test.',
            'duration': 10, 'pass': 60,
            'questions': [
                ('Matnni ekranga chiqarish uchun Python’da qaysi funksiya ishlatiladi?', ['print()', 'input()', 'echo()', 'write()'], 0, 'print() qiymatni ekranga chiqaradi, input() esa foydalanuvchidan ma’lumot oladi.'),
                ('Qaysi biri Python’ning ma’lumot turi emas?', ['int', 'str', 'loop', 'float'], 2, 'loop — bu tur emas, takrorlash tushunchasi. int, str va float esa ma’lumot turlari.'),
                ('len("salom") ifodasi nimaga teng?', ['4', '5', '6', 'Xato beradi'], 1, '"salom" so‘zida 5 ta belgi bor: s-a-l-o-m.'),
                ('Python’da izoh (komment) qaysi belgi bilan boshlanadi?', ['//', '#', '/*', '--'], 1, 'Bir qatorli izoh # belgisi bilan yoziladi.'),
                ('type(3.14) qanday natija qaytaradi?', ["<class 'int'>", "<class 'str'>", "<class 'float'>", "<class 'bool'>"], 2, '3.14 — kasr son, ya’ni float turi.'),
                ('Ro‘yxat (list) qaysi qavslar bilan yoziladi?', ['( )', '{ }', '< >', '[ ]'], 3, 'Ro‘yxat kvadrat qavsda yoziladi: [1, 2, 3]. Doira qavs — tuple, figurali qavs — dict yoki set.'),
                ('10 // 3 ifodasining natijasi nechaga teng?', ['3', '3.33', '4', '1'], 0, '// butun bo‘lish amali: 10 ni 3 ga bo‘lganda butun qismi 3 chiqadi.'),
                ('10 % 3 ifodasining natijasi nechaga teng?', ['3', '0', '1', '10'], 2, '% qoldiqni topadi: 10 = 3×3 + 1, qoldiq 1.'),
                ('Shartni tekshirish uchun qaysi kalit so‘z ishlatiladi?', ['for', 'if', 'def', 'import'], 1, 'if sharti to‘g‘ri bo‘lsa, uning ichidagi kod bajariladi.'),
                ('range(3) qaysi sonlarni hosil qiladi?', ['1, 2, 3', '0, 1, 2, 3', '1, 2', '0, 1, 2'], 3, 'range(3) noldan boshlab 3 ta son beradi: 0, 1, 2. Oxirgi son kirmaydi.'),
            ],
        }],
    },
    {
        'subject': ('Ingliz tili', '🇬🇧'),
        'tests': [{
            'title': 'English grammar: Elementary',
            'description': 'To be fe’li, Present Simple, Past Simple va artikllar bo‘yicha test.',
            'duration': 10, 'pass': 60,
            'questions': [
                ('I ___ a student.', ['is', 'are', 'am', 'be'], 2, 'I olmoshi bilan "am" ishlatiladi: I am.'),
                ('He ___ football every day.', ['play', 'plays', 'playing', 'played'], 1, 'Present Simple’da he/she/it bilan fe’lga -s qo‘shiladi.'),
                ('They ___ from London.', ['is', 'am', 'are', 'was'], 2, 'They bilan "are" ishlatiladi.'),
                ('She ___ a doctor.', ['am', 'are', 'is', 'be'], 2, 'She bilan "is" ishlatiladi.'),
                ('We ___ not like coffee.', ['does', 'do', 'is', 'has'], 1, 'We bilan inkor gapda "do not" (don’t) ishlatiladi.'),
                ('Yesterday I ___ to the park.', ['go', 'goes', 'went', 'going'], 2, 'go fe’lining o‘tgan zamon shakli — went.'),
                ('There ___ two books on the table.', ['is', 'are', 'am', 'be'], 1, 'Ko‘plik (two books) bilan "there are" ishlatiladi.'),
                ('"Book" so‘zining ma’nosi nima?', ['Qalam', 'Daftar', 'Kitob', 'Sumka'], 2, 'Book — kitob.'),
                ('I have ___ apple.', ['a', 'an', 'the', 'two'], 1, 'Unli tovush bilan boshlangan so‘z oldidan "an" ishlatiladi: an apple.'),
                ('She is ___ than her sister.', ['tall', 'taller', 'tallest', 'more tall'], 1, 'Qisqa sifatlarda qiyosiy daraja -er bilan yasaladi: tall → taller.'),
            ],
        }],
    },
    {
        'subject': ('Matematika', '📐'),
        'tests': [{
            'title': 'Matematika: asosiy amallar',
            'description': 'Arifmetika, foiz, tenglama va geometriyaning oddiy formulalari.',
            'duration': 15, 'pass': 60,
            'questions': [
                ('15 × 4 + 8 nechaga teng?', ['60', '68', '72', '78'], 1, '15 × 4 = 60, 60 + 8 = 68.'),
                ('144 ÷ 12 nechaga teng?', ['10', '11', '12', '14'], 2, '12 × 12 = 144.'),
                ('2x = 18 bo‘lsa, x nechaga teng?', ['6', '8', '9', '36'], 2, 'Ikkala tomonni 2 ga bo‘lamiz: x = 18 ÷ 2 = 9.'),
                ('Tomoni 7 ga teng kvadratning yuzi nechaga teng?', ['14', '28', '42', '49'], 3, 'Kvadrat yuzi a² = 7 × 7 = 49.'),
                ('Uchburchak ichki burchaklari yig‘indisi nechaga teng?', ['90°', '180°', '270°', '360°'], 1, 'Har qanday uchburchakda burchaklar yig‘indisi 180°.'),
                ('Quyidagilardan qaysi biri tub son?', ['9', '15', '17', '21'], 2, '17 faqat 1 ga va o‘ziga bo‘linadi. Qolganlari 3 ga bo‘linadi.'),
                ('100 ning 15 foizi nechaga teng?', ['10', '15', '25', '150'], 1, '100 × 15 ÷ 100 = 15.'),
                ('81 ning kvadrat ildizi nechaga teng?', ['7', '8', '9', '10'], 2, '9 × 9 = 81.'),
                ('Doira yuzini topish formulasi qaysi?', ['2πr', 'πr²', 'πd²', '4πr'], 1, 'Doira yuzi S = πr². 2πr — aylana uzunligi.'),
                ('2⁵ nechaga teng?', ['10', '16', '25', '32'], 3, '2×2×2×2×2 = 32.'),
            ],
        }],
    },
    {
        'subject': ('Ona tili', '🇺🇿'),
        'tests': [{
            'title': 'O‘zbek tili: imlo va grammatika',
            'description': 'Alifbo, tovushlar, so‘z turkumlari va kelishiklar bo‘yicha test.',
            'duration': 10, 'pass': 60,
            'questions': [
                ('O‘zbek lotin alifbosida nechta harf bor?', ['26', '29', '30', '32'], 1, 'Hozirgi o‘zbek lotin alifbosi 29 ta harfdan iborat.'),
                ('O‘zbek tilida nechta unli tovush bor?', ['5', '6', '7', '8'], 1, 'Unlilar: a, o, u, e, i, o‘ — jami 6 ta.'),
                ('Qaysi so‘z to‘g‘ri yozilgan?', ['Xushmuomala', 'Hushmuomala', 'Xushmomila', 'Hushmomila'], 0, '"Xushmuomala" to‘g‘ri imlo: xush + muomala.'),
                ('"Kitob" so‘zi qaysi so‘z turkumiga kiradi?', ['Ot', 'Sifat', 'Fe’l', 'Son'], 0, 'Kitob — narsa nomini bildiradi va "nima?" so‘rog‘iga javob beradi, shuning uchun ot.'),
                ('"Yugurmoq" so‘zi qaysi so‘roqqa javob bo‘ladi?', ['Kim?', 'Qanday?', 'Nima qilmoq?', 'Nechta?'], 2, 'Fe’llar "nima qilmoq?" so‘rog‘iga javob beradi.'),
                ('Qaratqich kelishigi qo‘shimchasi qaysi?', ['-ni', '-ning', '-ga', '-dan'], 1, 'Qaratqich kelishigi -ning: kitobning muqovasi.'),
                ('Tushum kelishigi qo‘shimchasi qaysi?', ['-ning', '-ni', '-da', '-ga'], 1, 'Tushum kelishigi -ni: kitobni o‘qidim.'),
                ('Quyidagilardan qaysi juftlik antonim (zid ma’noli)?', ['Tez — Chaqqon', 'Chiroyli — Go‘zal', 'Tez — Sekin', 'Katta — Ulkan'], 2, 'Tez va sekin bir-biriga qarama-qarshi ma’noli so‘zlar.'),
                ('Quyidagilardan qaysi juftlik sinonim (ma’nodosh)?', ['Issiq — Sovuq', 'Chiroyli — Go‘zal', 'Oq — Qora', 'Baland — Past'], 1, 'Chiroyli va go‘zal ma’nodosh so‘zlar.'),
                ('"Men kitob o‘qidim" gapida ega qaysi?', ['Men', 'Kitob', 'O‘qidim', 'Gapda ega yo‘q'], 0, 'Ega — "kim?" so‘rog‘iga javob beradi: kim o‘qidi? — Men.'),
            ],
        }],
    },
]


def seed_demo(db):
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(timespec='seconds')
    for item in DEMO:
        name, icon = item['subject']
        sid = db.insert('INSERT INTO subjects (name, icon) VALUES (?, ?)', (name, icon))
        for t in item['tests']:
            tid = db.insert(
                'INSERT INTO tests (subject_id, title, description, duration_min, pass_percent, is_published, created_at) '
                'VALUES (?, ?, ?, ?, ?, 1, ?)',
                (sid, t['title'], t['description'], t['duration'], t['pass'], now))
            for pos, (text, opts, correct, expl) in enumerate(t['questions'], 1):
                db.run(
                    'INSERT INTO questions (test_id, text, options, correct, explanation, position) '
                    'VALUES (?, ?, ?, ?, ?, ?)',
                    (tid, text, json.dumps(opts, ensure_ascii=False), correct, expl, pos))