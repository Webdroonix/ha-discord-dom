"""Stałe integracji Discord – bot domowy."""
DOMAIN = "discord_dom"
CONF_TOKEN = "token"
CONF_KANAL = "kanal_id"
CONF_UZYTKOWNICY = "uzytkownicy"
CONF_GODZINA = "godzina_powiadomien"
CONF_SWIETA = "swieta_na_kanale"
CONF_AGENT = "agent_id"
DOMYSLNA_GODZINA = "08:00"
# Widok kanałów, wysyłanie, linki, historia, komendy, reakcje, pliki, przypinanie
# + zarządzanie kanałami, serwerem i rolami (budowa świątecznego serwera, rangi na 7 dni)
UPRAWNIENIA = 1024 + 2048 + 16384 + 65536 + 2147483648 + 64 + 32768 + 8192 + 16 + 32 + 268435456 + 8589934592 + 17592186044416 + 16777216 + 128  # … + przenoszenie członków (kanały na żądanie) + dziennik zdarzeń (kto wyrzucił bota)
STRONA = "https://webdroonix.github.io/ha-niezbednik/"
