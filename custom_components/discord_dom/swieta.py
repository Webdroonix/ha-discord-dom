"""Polskie święta, kalendarz adwentowy i żarty – bez internetu."""
from __future__ import annotations

from datetime import date, timedelta
import random

from .const import STRONA


def wielkanoc(r: int) -> date:
    a, b, c = r % 19, r // 100, r % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mies = (h + l - 7 * m + 114) // 31
    dzien = (h + l - 7 * m + 114) % 31 + 1
    return date(r, mies, dzien)


def swieta(r: int) -> list[tuple[date, str, str, str]]:
    """(data, nazwa, emoji, życzenia)"""
    e = wielkanoc(r)
    return [
        (date(r, 1, 1), "Nowy Rok", "🎆", "Szczęśliwego Nowego Roku! Niech wszystkie automatyzacje działają za pierwszym razem."),
        (date(r, 1, 6), "Trzech Króli", "👑", "Dziś Trzech Króli – dzień wolny. Smacznego ciasta z migdałem!"),
        (date(r, 2, 14), "Walentynki", "💘", "Szczęśliwych Walentynek! Może scena „romantyczny wieczór”?"),
        (e - timedelta(days=52), "Tłusty Czwartek", "🍩", "Tłusty Czwartek! Ile pączków już dziś?"),
        (date(r, 3, 8), "Dzień Kobiet", "🌷", "Wszystkiego najlepszego wszystkim Paniom!"),
        (e, "Wielkanoc", "🐣", "Wesołych Świąt Wielkanocnych! Smacznego jajka."),
        (e + timedelta(days=1), "Lany Poniedziałek", "💦", "Śmigus-dyngus! Uważajcie na czujniki zalania."),
        (date(r, 5, 1), "Święto Pracy", "🇵🇱", "Majówka rusza! Miłego wypoczynku."),
        (date(r, 5, 3), "Święto Konstytucji 3 Maja", "🇵🇱", "Dziś Święto Konstytucji 3 Maja."),
        (e + timedelta(days=49), "Zielone Świątki", "🌿", "Dziś Zielone Świątki."),
        (date(r, 5, 26), "Dzień Matki", "💐", "Wszystkiego najlepszego wszystkim Mamom!"),
        (date(r, 6, 1), "Dzień Dziecka", "🎈", "Wszystkiego najlepszego z okazji Dnia Dziecka!"),
        (e + timedelta(days=60), "Boże Ciało", "⛪", "Dziś Boże Ciało – dzień wolny."),
        (date(r, 6, 23), "Dzień Ojca", "👔", "Wszystkiego najlepszego wszystkim Tatom!"),
        (date(r, 8, 15), "Wniebowzięcie NMP", "🌾", "Dziś święto Wniebowzięcia – dzień wolny."),
        (date(r, 11, 1), "Wszystkich Świętych", "🕯️", "Dziś Wszystkich Świętych. Dzień zadumy."),
        (date(r, 11, 11), "Święto Niepodległości", "🇵🇱", "Dziś Narodowe Święto Niepodległości! 🇵🇱"),
        (date(r, 11, 29), "Andrzejki", "🕯️", "Andrzejki! Czas na lanie wosku."),
        (date(r, 12, 6), "Mikołajki", "🎅", "Mikołajki! Sprawdźcie, co jest pod poduszką 🎁"),
        (date(r, 12, 24), "Wigilia", "⭐", "Dziś Wigilia! Wypatrujcie pierwszej gwiazdki. Spokojnych, rodzinnych świąt."),
        (date(r, 12, 25), "Boże Narodzenie", "🎄", "Wesołych Świąt Bożego Narodzenia! 🎄"),
        (date(r, 12, 26), "Drugi dzień świąt", "🎁", "Drugi dzień świąt – odpoczywajcie!"),
        (date(r, 12, 31), "Sylwester", "🥂", "Dziś Sylwester! Do zobaczenia w nowym roku 🥂"),
    ]


def swieto_dzis(d: date):
    return next((s for s in swieta(d.year) if s[0] == d), None)


def nastepne(d: date, n: int = 5):
    lst = [s for s in swieta(d.year) + swieta(d.year + 1) if s[0] > d]
    return lst[:n]


def dni(n: int) -> str:
    return "1 dzień" if n == 1 else f"{n} dni"


def do_wigilii(d: date) -> int:
    w = date(d.year, 12, 24)
    if d > w:
        w = date(d.year + 1, 12, 24)
    return (w - d).days


def sezon(d: date) -> bool:
    return (d.month == 12) or (d.month == 1 and d.day <= 6)


ADWENT = [
    "Na start: włącz **automatyczne kopie zapasowe** (Ustawienia → System → Kopie zapasowe), zanim zaczniesz świąteczne kombinowanie.",
    "**Nie budź w święto** – integracja *Polskie święta* daje `binary_sensor.polskie_swieta_dzis_wolne`, dodaj go jako warunek budzika.",
    "**Choinka na gniazdku smart** – wyzwalacz `sun` (zachód słońca) → `switch.turn_on`, wyłączenie o 23:00.",
    "**Pierniki pod kontrolą** – *Animated Appliance Card* pokazuje piekarnik na żywo: grzałki, termoobieg, pozostały czas.",
    "**Mróz i otwarte okno** – temperatura < 0 °C i okno otwarte > 10 min → powiadomienie na telefon (albo tutaj, na Discord!).",
    "**Mikołajki!** 🎅 Zofia – polski asystent głosowy na Windowsa: „Zofia, włącz światełka”.",
    "**Tryb gościa** – `input_boolean.goscie` wycisza powiadomienia o ruchu i zostawia światło w przedpokoju.",
    "**Ile do przerwy świątecznej?** School Card pokazuje plan lekcji i zastępstwa.",
    "**Scena „Wigilia”** – wszystkie lampy 2700 K i 40 %, choinka włączona, telewizor wyłączony. Jeden przycisk.",
    "**Kolędy z głośnika BT** – Parowanie Bluetooth sparuje głośnik z HA jednym kliknięciem.",
    "**Muzyka w całym domu** – Music Assistant + grupa głośników = ta sama kolęda w każdym pokoju.",
    "**Ile kosztuje choinka?** Gniazdko z pomiarem energii + `utility_meter` z cyklem miesięcznym.",
    "**Aktualizacje przed świętami** – zrób je teraz, żeby nic nie padło 24 grudnia.",
    "**Wyjazd do rodziny** – symulacja obecności: losowe światła co 20–50 min po zmroku, wszystko gaśnie o 23:40.",
    "**Gotowe przepisy** – rozdział Automatyzacje w Niezbędniku HA: " + STRONA + "#przepisy",
    "**Odliczanie do Wigilii jako sensor:** `{{ (as_datetime(now().year ~ '-12-24').date() - now().date()).days }}`",
    "**Kurier z prezentami** – dzwonek → powiadomienie ze zdjęciem z kamery (np. na ten kanał przez `discord_dom.wyslij`).",
    "**Sprzątanie przed gośćmi** – mapa 3D w Animated Appliance Card: przytrzymaj pokój, a robot pojedzie tylko tam.",
    "**Ogrzewanie na wyjazd** – gdy nikogo nie ma 20 h, piec przechodzi w tryb eko.",
    "**Zimowy motyw** – Profil → Motyw: ciemny wieczorem, jasny rano.",
    "**Najkrótszy dzień roku** – automatyzacje oparte na `sun.sun` same dopasują się do zmroku o 15:40.",
    "**„Zofia, ile dni do świąt?”** – asystent zapyta Home Assistanta i odpowie głosem.",
    "**Kontrola kopii** – powiadomienie, gdy ostatnia udana kopia jest starsza niż 36 h.",
    "**Wesołych Świąt!** ⭐ Dzięki, że jesteście. Jeśli coś się przydało – gwiazdka na GitHubie (github.com/Webdroonix) to najlepszy prezent.",
]

ZARTY_SWIETA = [
    "– Dlaczego choinka nie umie robić na drutach? – Bo ciągle gubi igły.",
    "Co mówi bałwan do bałwana? „Czujesz marchewkę?”",
    "Mikołaj pyta renifera: – Czemu się spóźniłeś? – Bo GPS kazał skręcić w komin.",
    "Jak nazywa się Mikołaj na urlopie? Ho-ho-holidays.",
    "– Kochanie, co chcesz na święta? – Żeby choinka sama się rozebrała w styczniu.",
    "Karp w wannie pyta karpia: – Też masz wrażenie, że coś się szykuje?",
    "Dlaczego Mikołaj ma ogród? Bo lubi ho-ho-hodować.",
    "– Czemu pierniki są takie spokojne? – Bo mają twarde nerwy.",
    "Ile reniferów trzeba, żeby wymienić żarówkę na choince? Żadnego – od tego jest Home Assistant.",
    "Co robi bałwan w lecie? Jest kałużą.",
]
ZARTY = [
    "Mój dom jest tak mądry, że gasi światło, zanim wyjdę z pokoju. Pracujemy nad tym.",
    "– Ile automatyzacji to za dużo? – Nie wiem, mój dom jeszcze nie odpowiedział.",
    "Programista wchodzi do sklepu: – Poproszę chleb, a jak będą jajka, to weź dziesięć. Wrócił z dziesięcioma chlebami.",
    "Dlaczego Wi-Fi poszło do psychologa? Bo miało problemy z połączeniem.",
    "– Kochanie, wyłączysz światło? – Mogę, ale najpierw muszę znaleźć, która to encja.",
    "Mój odkurzacz automatyczny zna dom lepiej niż ja. Wczoraj znalazł skarpetkę z 2019.",
    "Co mówi żarówka do żarówki? „Nie świruj, wszystko jest pod kontrolą”.",
    "Restart naprawia 90% problemów. Pozostałe 10% naprawia drugi restart.",
    "– Czemu pralka jest smutna? – Bo wszyscy ją wykręcają.",
    "Mój dom ma więcej czujników niż ja przyjaciół. I częściej się odzywa.",
]


def zart(d: date) -> str:
    if sezon(d) and random.random() < 0.7:
        return random.choice(ZARTY_SWIETA)
    return random.choice(ZARTY)
