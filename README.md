<img src="images/icon.png" width="96" align="right" alt="ikona">

# 🏠 Discord – bot domowy (Home Assistant)

[![HACS](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz) [![Release](https://img.shields.io/github/v/release/Webdroonix/ha-discord-dom)](https://github.com/Webdroonix/ha-discord-dom/releases) [![Validate](https://github.com/Webdroonix/ha-discord-dom/actions/workflows/validate.yml/badge.svg)](https://github.com/Webdroonix/ha-discord-dom/actions/workflows/validate.yml) ![License](https://img.shields.io/github/license/Webdroonix/ha-discord-dom)
[![Discord](https://img.shields.io/badge/Discord-zobacz_bota_w_akcji-5865F2?logo=discord&logoColor=white)](https://discord.gg/45AjPntgNy) [![Autor](https://img.shields.io/badge/autor-webdroonix.netlify.app-00C7B7?logo=netlify&logoColor=white)](https://webdroonix.netlify.app/)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Webdroonix&repository=ha-discord-dom&category=integration)

Twój dom na Discordzie: **pogadaj z asystentem Home Assistanta (AI)**, włącz światło komendą `/wlacz`,
dostawaj powiadomienia z automatyzacji, a w grudniu – **codzienne okienko kalendarza adwentowego**,
odliczanie do Wigilii i Sylwestra oraz życzenia w polskie święta.

Bot działa **wewnątrz Home Assistanta** – bez dodatkowego serwera, bez Dockera. Tylko token bota.

## Komendy

| Komenda | Kto | Co robi |
|---|---|---|
| `/pomoc` | wszyscy | lista komend |
| `/kartka` | wszyscy | świąteczna kartka dla wybranej osoby (życzenia, wygląd ⭐/🎄/🎅) + link do animowanej kartki na stronie; opcja `prywatnie` wysyła ją w wiadomości prywatnej |
| `/dm` | wszyscy | prywatna wiadomość przez bota do wybranej osoby z serwera (podpisana nadawcą) |
| `/dm_wszyscy` | domownicy/admin | prywatna wiadomość do wszystkich na serwerze albo tylko do osób z wybraną rangą |
| `/przebranie` | domownicy/admin | świąteczne nazwy wszystkich istniejących kategorii, kanałów i rang (np. `📢 ogłoszenia` → `🔔┃ogłoszenia`); stare nazwy są zapamiętane i wracają po „Przywróć” albo `/usun_swieta`. Robi to też `/zbuduj_swieta` (opcja `przebierz`) |
| `/muzyka graj` | wszyscy | bot wchodzi na Twój kanał głosowy i gra link YouTube (utwór/playlista), Spotify (utwór/album/playlista – szuka ich na YouTube) albo piosenkę po nazwie; `/muzyka swieta` – świąteczne radio; `kolejka`, `pomin`, `pauza`, `powtarzaj`, `wymieszaj`, `stop` + przyciski pod „Teraz gra” |
| `/weryfikacja` | domownicy/admin | nowe osoby widzą tylko `#weryfikacja`, dopóki nie klikną przycisku i nie wybiorą właściwej ikonki; obecni dostają rangę od razu, kanały prywatne zostają prywatne, „wyłącz” przywraca uprawnienia co do bitu (też w panelu) |
| `/regulamin` | wszyscy | regulamin serwera; w `#weryfikacja` nowa osoba musi go zaakceptować przyciskiem (treść edytowalna w panelu → 🛠️ Serwer) |
| `/warn`, `/warny` | domownicy/admin | ostrzeżenia z powodem (prywatna wiadomość do osoby); 3 w ciągu 30 dni → wyciszenie na 1 h; też w panelu |
| `/streamy dodaj` · `lista` · `usun` | domownicy/admin | ogłoszenia na wybranym kanale, gdy ktoś zacznie stream na **YouTube / Twitch / Kick** albo wrzuci nowy film na YouTube (co 3 min, bez kluczy API, opcjonalny ping roli/@everyone); też w panelu → 📺 Streamy |
| `/streamy kanaly` | domownicy/admin | kategoria 📺 PROMO z osobnymi kanałami ▶️youtube, 🟣twitch, 🟢kick – ogłoszenia trafiają na kanał swojej platformy |
| `/promuj dodaj` · `lista` · `usun` | domownicy/admin | promowanie kanału osoby z serwera (max 10 na osobę, kilka linków naraz; multistream = jedno ogłoszenie z przyciskami do każdej platformy) – ogłoszenia jej streamów i filmów z oznaczeniem tej osoby |
| panel → 📘 Facebook | właściciel | posty na fanpage przez webhook **Make.com** (Facebook Pages → Create a Post): ręcznie, z propozycją od Claude, albo automatycznie (adwent, streamy, ogłoszenia ze strony) |
| (automatycznie) | – | dziennik linków (kto, gdzie, jaki link, do kogo), usuwanie zaproszeń do innych serwerów (3× w dobę → wyciszenie 1 h), 7 stycznia sam przywraca przedświąteczne nazwy, ikonę i awatar. Wymaga **Message Content Intent** |
| `/odliczanie` | wszyscy | ⏳ licznik do Wigilii (24.12, 17:00) na żywo, pasek adwentu i kolejne wydarzenia serwera z linkami „Interesuje mnie” |
| `/swieta` | wszyscy | odliczanie do Wigilii, dzisiejsze święto, 6 najbliższych polskich świąt |
| `/adwent` | wszyscy | dzisiejsze okienko kalendarza adwentowego (1–24 grudnia) |
| `/sylwester` | wszyscy | ile zostało do Nowego Roku |
| `/zart` | wszyscy | suchar – w grudniu świąteczny |
| `/rangi` | wszyscy | kto ma świąteczną rangę i do kiedy |
| `/zbuduj_swieta`, `/losuj`, `/wydarzenie`, `/usun_swieta` | domownicy / admin | świąteczny serwer, wydarzenia i losowanie rang |
| `/rangi_zabierz` | domownicy / admin | zabiera wszystkim świąteczne rangi; opcja `wstrzymaj` zatrzymuje cotygodniowe losowanie (`/losuj` je wznawia) |
| `/licznik` | domownicy / admin | kanał-licznik na górze serwera: **⏳ Wigilia za 24 dni** → **jutro!** → **za 5 h** – nazwa zmienia się sama (tworzy go też `/zbuduj_swieta`) |
| `/zapytaj` | domownicy | pytanie do asystenta HA (ten sam co w Assist – np. Claude, Gemini, OpenAI) |
| `/dom` | domownicy | kto jest w domu, ile świateł się świeci, pogoda (widzisz tylko Ty) |
| `/stan` | domownicy | stan encji (z podpowiedziami) |
| `/wlacz`, `/wylacz` | domownicy | światła, gniazdka, sceny, skrypty, odkurzacz… |
| `@bot …` / wiadomość prywatna | domownicy | zwykła rozmowa z asystentem, pamięta kontekst |
| `/poziom`, `/top` | wszyscy | 📈 poziomy i XP: 15–25 XP za wiadomość (raz na minutę), 8 XP za minutę rozmowy na głosowym, rangi za poziom, ogłoszenie awansu; ustawienia i ranking w panelu → 📈 Poziomy |
| `/urodziny ustaw` · `usun` · `lista` | wszyscy | 🎂 bot składa życzenia o wybranej godzinie i daje rangę solenizanta na cały dzień (rok opcjonalny) |
| `/przypomnij`, `/przypomnienia` | wszyscy | ⏰ przypomnienie na PV albo na kanale: `10m`, `2h`, `18:30`, `jutro 9:00`, `24.12 17:00` |
| `/kanal nazwa` · `limit` · `zamknij` · `otworz` · `oddaj` | właściciel kanału | 🔊 kanały głosowe na żądanie: wejście na „➕ Stwórz kanał” tworzy Twój kanał, pusty znika sam |
| panel → ⏰ Harmonogram | domownicy/admin | zaplanowane wiadomości (jednorazowo, codziennie, co tydzień, co miesiąc; ramka z tytułem, obrazek, ping) |
| panel → 🔊 Kanały głosowe | domownicy/admin | kanał-wejście „➕ Stwórz kanał” i kanał-licznik „👥 Osoby: N” jednym kliknięciem |

**Bezpieczeństwo:** bot steruje tylko encjami **udostępnionymi asystentowi** (Ustawienia → Asystenci głosowi → Udostępnij).
Domownikiem jest automatycznie twórca aplikacji Discord + osoby, których ID wpiszesz. Reszta serwera ma tylko święta i żarty.

## Świąteczny serwer jednym kliknięciem 🎄
`/zbuduj_swieta` urządza cały serwer:
- kategoria **🎄 ŚWIĘTA** z kanałami 📅┃kalendarz-adwentowy (pisze tylko bot), 🎁┃prezenty-i-życzenia, 😂┃świąteczne-suchary, ⛄┃zimowe-zdjęcia, 🥂┃sylwester i głosowymi 🎶 Kolędowanie, 🍽️ Wigilia przy stole,
- rangi **🎅 Mikołaj tygodnia, 🛡️ Moderator świąteczny, ⭐ Gwiazdka, 🧝 Elf, ☃️ Bałwanek, 🦌 Renifer** (kolorowe, wyświetlane osobno),
- 🎄 w nazwie serwera, przypięte powitanie i dzisiejsze okienko kalendarza.
- **wydarzenia Discord**: 🎅 Mikołajki, 🎶 Wieczór kolęd (na kanale głosowym), ⭐ Wigilia, 🎄 Boże Narodzenie, 🎁 Drugi dzień świąt, 🥂 Sylwester, 👑 Trzech Króli – członkowie klikają „Interesuje mnie” i Discord sam im przypomina.

`/wydarzenie` – własne wydarzenie (np. „🎮 Turniej świąteczny 27.12 19:00” na kanale głosowym).

**Losowanie rang na 7 dni** – co tydzień bot losuje, kto dostaje które świąteczne rangi, ogłasza to na kanale kalendarza i po 7 dniach sam je zdejmuje.
`/losuj` – losowanie od razu (albo tylko jednej rangi), `/rangi` – kto ma rangę i do kiedy.
Bot **nigdy nie rozdaje rang z prawdziwą władzą** (administrator, ban, kick, zarządzanie serwerem/rolami/kanałami) – „Moderator świąteczny” jest tytułem dla zabawy.
Po świętach `/usun_swieta` sprząta kanały, rangi i przywraca nazwę serwera.

> Żeby losować spośród wszystkich osób i witać nowych, włącz w Developer Portal → Bot → **Server Members Intent**. Bez tego bot losuje spośród osób, które pisały w ostatnim miesiącu.

## Zabawy 🎮

| Komenda | Co robi |
|---|---|
| `/quiz` | Świąteczne pytanie z 4 przyciskami – pierwsza dobra odpowiedź **+3 pkt**, kolejne **+1**. W grudniu quiz dnia sam pojawia się na kanale ❄️┃zabawy |
| `/sniezka @osoba` | Rzut śnieżką – trafienie **+1 pkt** (co 20 s) |
| `/bombka` · `/choinka` | Wspólna choinka serwera – jedna bombka z życzeniem dziennie (**+1 pkt**) |
| `/mikolajki start` | Zapisy na losowanie prezentów (Secret Santa) z przyciskiem 🎁 Dołączam, budżet i termin |
| `/mikolajki losuj` | Losowanie par – każdy dostaje prywatną wiadomość, nikt nie losuje siebie |
| `/mikolajki moj` · `/mikolajki zyczenia` | Komu kupujesz prezent · Twoja lista życzeń dla Mikołaja |
| `/ranking` · `/ranking_reset` | Tabela punktów · zerowanie (domownicy/admin) |

## Awatar 🖼️
Bot sam ustawia sobie awatar: **świąteczny** od 1 grudnia do 6 stycznia, a **domowy** przez resztę roku. Jeśli ustawisz własny awatar w Discord Developer Portal, bot go nie ruszy.

<img src="custom_components/discord_dom/awatary/dom.png" width="96"> <img src="custom_components/discord_dom/awatary/swieta.png" width="96">

## Święta 🎄
- **1–24 grudnia** o wybranej godzinie bot publikuje okienko adwentowe z trikiem do Home Assistanta,
- w **polskie święta** (Mikołajki, Wigilia, Boże Narodzenie, Sylwester, Nowy Rok, Trzech Króli, Wielkanoc, Tłusty Czwartek, 11 listopada…) – życzenia,
- **status bota** pokazuje „🎄 Do Wigilii: 24 dni”, w święta „Wesołych Świąt!”, w Sylwestra „🥂 Sylwester!”.

Daty ruchome (Wielkanoc, Boże Ciało…) liczone są offline.

## Powiadomienia z Home Assistanta
```yaml
action: discord_dom.wyslij
data:
  tytul: "👕 Pralnia"
  wiadomosc: "Pranie skończone – czas wywiesić!"
  # kanal_id: "123…"      # inny kanał niż domyślny
  # uzytkownik_id: "123…" # prywatnie do osoby
```
Każda wiadomość do bota wywołuje też zdarzenie `discord_dom_wiadomosc` (użytkownik, kanał, treść, czy domownik) – możesz na nie reagować automatyzacją.

## Grażyna 2.0 ✨ (v0.63)

- **Ekonomia i sklep** – monety za aktywność, `/daily` z serią, `/saldo`, `/przelew`, `/bogacze`, `/sklep` i `/kup` (np. kolorowe rangi), `/sklep_admin`.
- **Gry** – `/wisielec`, `/kolko` (kółko i krzyżyk, też z botem), `/slowko` (codzienne słowo z 5 liter), `/gry ranking`.
- **Pamięć i osobowość** – Grażyna zapamiętuje fakty o osobach (`/pamiec`), reaguje na swoje imię bez @, a `/zagaduj` sama ożywia ciche kanały.
- **Rozmowa głosowa** – odpowiada na wiadomości głosowe (rozpoznawanie mowy z Home Assistanta) głosem albo na kanale głosowym.
- **Odliczanie do Nowego Roku** – 25–31.12 i 1.01 grafika z fajerwerkami (`sylwester/ROK/DD.jpg`, szablon `sylwester/szablon.html#DZIEN-ROK`).
- **Kalendarz adwentowy jako grafika** – okienko dnia z obrazkiem szafki z 24 okienkami (`adwent/01–24.jpg`, szablon `adwent/szablon.html`).
- **Panel** – zakładki Kalendarz (wydarzenia Discorda, urodziny, polskie święta) i Modele AI, 5 motywów; może działać w osobnym kontenerze (nginx) zamiast w Home Assistancie.

## Instalacja
1. HACS → ⋮ → *Własne repozytoria* → `https://github.com/Webdroonix/ha-discord-dom` (Integracja) → zainstaluj → restart HA.
2. [discord.com/developers/applications](https://discord.com/developers/applications) → **New Application** → zakładka **Bot** → **Reset Token** → skopiuj.
3. Ustawienia → Urządzenia i usługi → **Dodaj integrację** → *Discord – bot domowy* → wklej token.
4. Dostaniesz powiadomienie z linkiem **„Dodaj go do swojego serwera”** – kliknij i wybierz serwer.
5. Opcjonalnie: ID kanału na powiadomienia (Discord → Ustawienia → Zaawansowane → Tryb dewelopera → prawy klik na kanał → Kopiuj ID).

Komendy pojawiają się po kilku minutach od pierwszego uruchomienia.

---

## English

A Discord bot that runs **inside Home Assistant** (no extra server): chat with your Assist agent (AI), control exposed
entities with `/wlacz` / `/wylacz` (on/off) and `/stan` (state), get `/dom` (home summary), send messages from automations
with `discord_dom.wyslij`, plus Polish holiday fun: a daily advent calendar post (1–24 Dec), Christmas Eve and New Year
countdowns, holiday wishes and jokes. Only entities exposed to Assist can be controlled; only the Discord app owner and
listed user IDs count as household members. Commands are in Polish.

### Games (v0.4)
`/quiz` (Christmas trivia with buttons, daily quiz in December), `/sniezka` (snowball fight), `/bombka` + `/choinka` (shared server Christmas tree), `/mikolajki` (Secret Santa: sign-up button, draw via DM, wish lists), `/ranking` (points leaderboard).

## Autor / Credits
Zrobione przez **[Webdroonix](https://webdroonix.netlify.app/)** · [Discord](https://discord.gg/45AjPntgNy) · [Niezbędnik HA](https://webdroonix.github.io/ha-niezbednik/)

## Licencja / License
MIT

## 🎄 Panel admina (v0.10)

Strona `docs/index.html` (GitHub Pages) i ta sama strona w HA: `http://<ha>:8123/discord_dom_panel/index.html`.
Ludzie (DM, rangi, wyciszenie, wyrzucenie, ban), bany (odbanowanie), wiadomości na kanał i do wszystkich, muzyka, czat z asystentem (Claude), świąteczne przebranie, konta z dostępem, dziennik akcji.

Bezpieczeństwo: hasła tylko jako PBKDF2 w `.storage/discord_dom.panel` (nigdy w repo), tokeny sesji 7 dni, blokada IP po 5 złych próbach na 15 min, CORS tylko dla `https://webdroonix.github.io`. Pierwsze konto tworzy właściciel HA; kolejne dodaje się w zakładce „Dostęp”. Spoza domu panel potrzebuje adresu https do HA (np. Tailscale Funnel) – wtedy ustaw `http: use_x_forwarded_for` i `trusted_proxies`, żeby blokada działała per osoba.
