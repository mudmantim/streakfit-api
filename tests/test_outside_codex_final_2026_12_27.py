from conftest import register_and_login
from test_outside_codex_2026_12_27 import team, roster, save, NAMES

names = """Ada Ava Eva Eve Bea Ben Ken Kai Mai Tai Jai Jaiya Al Ali Ari Eli Eri Emi Amy Ayo
Lu Yu Mu Su Wu Xu Du Po Ko Jun Jin Min Lin Rin Ren Rei Yui Yuna Hana Hina
Ana Anna Anya Anja Dana Dina Dona Dena Lana Lena Lina Luna Lisa Liza Mila Mira Mina Nina Tina Tia
John Joan Jean Juan Johan Jonas Jon Jan Jens Hans Sven Erik Érik Éric Eric Erika Erica Óscar Ólafur Guðrún
Áine Aoife Niamh Siobhán Máire Łucja Zofia Władysław Václav Tomáš András István Ștefan Cătălin Çağrı Gökçe Yağmur Özlem İlker Işıl
Μαρία Μαρίνα Νίκος Σοφία Κώστας Ιωάννα Άννα Νίκη Πέτρος Ζωή Мария Марина Анна Антон Виктор Ирина Катя Маша Таня Лев
Іван Ірина Єва Андрій Софія Ганна Δανάη Արամ Անահիտ გიორგი თამარ ნიკა יעל נועה שרה משה ראובן יוסף דנה לאה
ليلى سلمى سارة مريم يوسف ياسر خالد زينب نادر سليم حسین‌علی نازنین کیان پارسا شیرین علیرضا عائشہ فاطمہ زین حسن
सीमा रीमा नीमा गीता मीता सीता राधा रोहन मोहन सोहन প্রিয়া মিতা রীতা আশা ਰਵੀ ਅਮਨ કિરણ આશા நிலா கீதா
ரவி கவிதா కిరణ్ రాణి ರವಿ ದೀಪಾ അരുൺ സീത කමල් මාලා มาลี สมศรี นิด พิม ສົມພອນ ដារ៉ា ស្រីពៅ အောင် လှ ဇော်
張偉 王明 陳美玲 林佳怡 趙敏 李娜 太郎 花子 陽菜 あい あおい ゆき はな ユキ ミナ 서준 서연 수빈 현우 예은
Bảo Bình Lan-Anh Linh Minh Quỳnh Phương Hương Tuấn Trần Kōwhai Hēmi Kealoha Malia Lani Tūī Aroha Moana ʻIolani Leilani
Chiamaka Chidi Ngozi Ifeọma Ọmọ́láyọ̀ Adébáyọ̀ Kofi Kwame Abena Akosua Amina Zuri Thandi Sipho Lerato ሚካኤል ሀና ተስፋዬ አልማዝ ዮሐንስ""".split()
pairs = """Ada/Ava Ava/Eva Eva/Eve Bea/Ben Ben/Ken Kai/Mai Mai/Tai Tai/Jai Al/Ali Ali/Ari Ari/Eli Eli/Eri Eri/Emi Amy/Ayo
Lu/Yu Mu/Su Wu/Xu Du/Lu Po/Ko Jun/Jin Jin/Min Lin/Rin Ren/Rin Rei/Ren Hana/Hina
Ana/Anna Anya/Anja Dana/Dina Dona/Dena Lana/Lena Lina/Luna Lisa/Liza Mila/Mira Mina/Nina Tina/Tia
John/Joan Jean/Juan Johan/Jonas Jon/Jan Erik/Érik Éric/Eric Erika/Erica Μαρία/Μαρίνα Νίκη/Niki Μαρία/Maria Σοφία/Sofia Άννα/Anna Ζωή/Zoe
Мария/Марина Анна/Anna Ирина/Irina Катя/Katya Маша/Masha Лев/Lev Іван/Ivan Єва/Eva Софія/Sofia
सीमा/रीमा नीमा/सीमा गीता/मीता सीता/गीता रोहन/मोहन मोहन/सोहन माया/मीया रीना/रिना माला/माली रमा/रामा سليم/سالم ゆき/ゆみ はな/かな 서준/서진 王明/王鸣""".split()


def users(c, n=2):
    return [register_and_login(c, "runner" + str(i)) for i in range(n)]


def test_people(client):
    a, b = users(client)
    p, _ = team(client, a, b)
    assert not set(names) & set(NAMES)
    bad = []
    for n in names:
        r = save(client, b, n)
        shown = roster(client, a, p)[1]
        if (r.status_code, r.json.get("display_name"), shown) != (200, n, n):
            bad.append((n, r.status_code, shown))
    print("NAMES", len(set(names)), bad)
    assert not bad


def test_pairs(client):
    a, b = users(client)
    p, _ = team(client, a, b)
    bad = []
    for pair in pairs + [
        "Аня/Anya",
        "Маша/Mawa",
        "Αρια/Apia",
        "Μια/Mia",
        "Міра/Mipa",
        "Олег/Oleg",
        "ΜΑΡΙΑ/MAPIA",
        "Ana-Maria/Ana Maria",
        "José/José",
        "Ella/ELLA",
    ]:
        x, y = pair.split("/")
        save(client, b, "")
        assert save(client, a, x).status_code == 200
        r = save(client, b, y)
        if r.status_code != 200:
            bad.append(pair)
        else:
            assert roster(client, a, p) == [x, y]
    print("PAIRS", len(pairs), bad)
    assert not set(bad) & set(pairs)
