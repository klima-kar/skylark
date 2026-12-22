<img src="assets/logo.svg" width="96" align="left" alt="">

# Skylark

Mówisz, a komputer pisze i robi. Przytrzymaj skrót, mów, puść: tekst wpisuje się w miejscu
kursora, w każdej aplikacji, także w terminalu. Drugi skrót to polecenie dla asystenta, który otwiera strony, steruje
oknami, klika i odpowiada na głos.

Whisper działa lokalnie, na karcie graficznej albo procesorze. Asystent działa przez [T3 Code](https://t3.codes),
w ramach subskrypcji, którą już masz (Claude, Codex i inni dostawcy), bez kluczy API.

**Instalacja: daj swojemu agentowi [INSTALL.md](INSTALL.md).** Wymaga Fedory z KDE Plasma 6 na Waylandzie.
Skylark to nazwa programu; polecenie, usługa i foldery nazywają się `dyktafon`. [In English](README.md).

## Języki

- **Program** mówi po polsku i po angielsku. Bierze język systemu: polski na polskim systemie, na każdym innym angielski.
  Inny wybór: ustawienia → Start → Język (`ui_language`).
- **Ty** możesz mówić w każdym języku, który zna Whisper. Domyślnie w języku programu; inny ustawisz na stronie
  Dyktowanie (`language`; przy `"auto"` Whisper zgaduje). Podpowiedzi stylu dopasowują się same.
- **Głos asystenta** idzie za językiem, w którym mówisz: po polsku Justyna, po angielsku Lessac, są też głosy niemiecki,
  ukraiński, czeski, hiszpański i francuski. Głos wybrany przez Ciebie zostaje, dopóki nie zmienisz języka, w którym mówisz.
- **Proste polecenia** (niżej) działają po polsku i po angielsku. W innych językach robi to samo asystent, kilka sekund wolniej.
- **Nowe tłumaczenie** to jeden plik: skopiuj `dyktafon/locale/pl.json` jako `<kod>.json`, przetłumacz prawe strony i wpisz
  w `"language"` własną nazwę języka. Pojawi się w ustawieniach samo.

## Jak to działa

```
skrót ─ KDE (KGlobalAccel) ─ demon (tray)
                              ├─ pw-record: mikrofon
                              ├─ worker Whisper: GPU (kontener lub CUDA) albo CPU (venv)
                              └─ uinput: wirtualna klawiatura w Twoim układzie
```

- **Domyślnie nic nie jest załadowane.** Pierwsze naciśnięcie ładuje model. Ładowanie trwa
  ~3 s na GPU i ~6 s na CPU i idzie równolegle z mówieniem.
- **GPU, gdy jest wolne:** wolny VRAM wystarcza na model plus `gpu_reserve_gb`, żaden inny
  proces nie liczy na ROCm (AMD: `/sys/class/kfd/kfd/proc`) i plik blokady `gpu_lock` (jeśli go
  ustawisz) jest wolny. W przeciwnym razie CPU.
- **Ustępuje GPU:** gdy na GPU zacznie liczyć coś innego albo zabraknie VRAM (gra), model schodzi z GPU w ciągu ~2 s. Następne dyktowanie
  idzie na CPU, a kiedy GPU znów jest wolne, model wraca na nie sam (CPU obsługuje, dopóki GPU
  się ładuje).
- **Najlepszy model, jaki się mieści:** GPU bierze `gpu_model` (large-v3), a gdy nie ma na niego
  VRAM, `gpu_fallback_model` (turbo). CPU zawsze używa turbo.
- **Fraza po frazie:** podczas mówienia pauza ≥ `phrase_pause_ms` (0,32 s) kończy frazę, która od
  razu idzie do Whispera i się wpisuje. Fraza musi mieć co najmniej ~1 s mowy. Każda fraza
  dostaje poprzednie jako kontekst (pisownia, wielkie litery). Działa tylko na GPU
  (`stream = "gpu"`); na CPU jedno przejście trwa ~4 s, więc tam tekst przychodzi po puszczeniu.
- **Nagrania nie zostają.** Do strojenia modeli na własnym głosie `keep_clips = 40` zostawia ostatnie 40 w
  `~/.local/state/dyktafon/clips/`; historia w `history.jsonl` wskazuje plik każdego.
- **Zwalnia się po `idle_unload_minutes`** (domyślnie 30) bez dyktowania; 0 = nigdy.
- **Przeciw zmyślaniu:** VAD pomija nagrania bez mowy, a lista znanych fraz odrzuca
  „Dziękuję za oglądanie” i podobne.

Czasy zmierzone na jednym komputerze (large-v3-turbo):

| | ładowanie | zdanie |
|---|---|---|
| GPU (Radeon RX 9070, fp16) | ~3 s, 2,8 GB VRAM | ~0,3–0,4 s |
| CPU (Ryzen 7 5800X3D, int8) | ~6 s | ~4–5 s |

large-v3 na GPU (domyślny): ~5 s ładowania, ~0,6–1,1 s na zdanie, 5,4 GB VRAM. Po polsku jest
wyraźnie dokładniejszy od turbo.

## Asystent głosowy w T3 Code

- **Nowe polecenie** (`shortcut_new`): nowy wątek asystenta (ikona turkusowa, trzy nuty).
- **Ciąg dalszy** (`shortcut_continue`): ostatni wątek (ikona niebieska, dwie
  nuty), np. „zrób X”, a chwilę później „teraz drugi krok”. Id ostatniego wątku:
  `~/.local/state/dyktafon/assistant.json`.

Tekst się wtedy nie wpisuje, tylko idzie do projektu T3 **Asystent głosowy** (folder `asystent/` w tym repo,
ustawienie `assistant_project`):

- **Dostawca i model:** każdy, który masz włączony w T3 Code; wybierasz w oknie ustawień (Asystent) albo przez
  `assistant_provider`, `assistant_model` i `assistant_options`. Domyślnie Claude Sonnet 5.6 z małym wysiłkiem.
  Claude ma haki, więc „stop” i poprawki działają w pół kroku, a groźne polecenia powłoki czekają na zgodę.
  U innych „stop” dociera przy następnym narzędziu pulpitu, a powłoki pilnują tylko ich własne uprawnienia.

- **Sygnały:** ikona nagrywa na turkusowo zamiast na czerwono, a dźwięk startu ma trzy nuty.
- **Potwierdzenie:** po puszczeniu przycisku powiadomienie daje `assistant_confirm_seconds`
  (domyślnie 0 = bez czekania) na „Anuluj” albo „Wyślij teraz”, potem wątek startuje
  (`t3 thread start`).
- **Co robi asystent** (`asystent/CLAUDE.md`):
  - zakłada wątek w odpowiednim projekcie i środowisku (`t3_thread_launch`)
    albo przekazuje informację wątkowi, który już nad tym pracuje (`t3_thread_send`),
  - potem settle'uje swój wątek (`t3_thread_organize`), żeby nie zaśmiecał paska bocznego,
  - na pytania odpowiada sam i wtedy wątek zostaje.
- **Osobne podpowiedzi dla Whispera.** Polecenia są krótkie i bez kontekstu, więc mają własne
  `assistant_prompt` i `assistant_vocabulary` (np. „przescrolluj”, „CLI”). Nazwy z `[places]` dochodzą same.
- **Inne maszyny** muszą być połączone w T3 (`t3 environment link`).
- **Bez mówienia:** `dyktafon ask "tekst"` (nowy wątek) i `dyktafon ask -c "tekst"` (ciąg
  dalszy) wysyłają tekst tą samą drogą, np. pod skrót klawiszowy.

### Polecenia bez modelu

Proste polecenia dyktafon rozumie i wykonuje sam, w ułamku sekundy po puszczeniu skrótu. Liczy się tylko całe, proste zdanie. Dłuższe albo niepewne (nie ma takiego okna, pasuje kilka
aplikacji) idzie do asystenta.

| | przykłady |
|---|---|
| przewijanie | „przewiń w dół”, „trochę wyżej”, „na sam dół”, „jeszcze” |
| okna | „zmaksymalizuj”, „pełny ekran”, „na lewą połowę”, „daj Firefoksa na prawy ekran i zmaksymalizuj”, „zamknij kalkulator” |
| aplikacje i strony | „otwórz Steam”, „pokaż Signala”, „wejdź na YouTube”, „wygoogluj…”, „szukaj na YouTube…” |
| karty | „nowa karta”, „zamknij kartę”, „przywróć kartę”, „następna karta”, „odśwież”, „wstecz” |
| przyciski | „kliknij Zaloguj”, „kliknij pole Szukaj”, „pokaż numery”, a potem „siedem” |
| dźwięk | „ciszej”, „głośność na 30 procent”, „wycisz”, „pauza”, „następny utwór” |
| głos asystenta | „mów wolniej”, „mów głośniej”, „powtórz” |
| czas | „która godzina”, „minutnik na 5 minut”, „przypomnij mi za godzinę o praniu” |
| pamięć | „zapamiętaj, że serwer to Atlas”, „zapamiętaj układ okien jako praca”, potem „uruchom praca” |
| przerwanie | „stop”, „wystarczy”, „anuluj” |

- **Klikanie po nazwie** czyta przyciski, linki i pola z drzewa dostępności (AT-SPI), więc trafia dokładnie i nie
  potrzebuje zrzutu ekranu. Dyktafon włącza dostępność w sesji; **Firefoksa i Chrome trzeba potem raz uruchomić
  ponownie**. Gry i część aplikacji przycisków nie opisują: wtedy asystent klika po współrzędnych.
- `quick_commands = false` wysyła wszystko do asystenta, `accessibility = false` wyłącza czytanie przycisków.

### Przerywanie i poprawianie

- **„Stop”** albo **dwa razy Esc**: milknie, przestaje klikać i pisać, a tura asystenta kończy się na następnym
  kroku. To samo robią `dyktafon stop` i „Przerwij asystenta” w trayu.
- **Shift + przycisk w trakcie pracy** poprawia trwające polecenie („nie ten, drugi”): asystent dostaje Twoje słowa
  przed następnym krokiem.
- **Ruszysz myszą**, a przerywa klikanie i oddaje Ci ster.

### Co widać, a co słychać

Pasek u góry ekranu pokazuje, co usłyszał, co właśnie robi i czym się skończyło (`hud = false` go wyłącza).

**Na głos mówi tylko wtedy, gdy sam uzna to za potrzebne** (narzędzie `speak`): odpowiada na pytanie, coś się nie
udało, potrzebuje decyzji albo wyniku nie widać. „Zrób pełny ekran” wykonuje w ciszy. Bez wyraźnej prośby
(„przeczytaj”, „wytłumacz”) wypowiedź ma najwyżej 200 znaków; dłuższej dyktafon nie przyjmie. Na zadane pytanie
odpowiedź usłyszysz zawsze: gdy asystent tylko ją napisze, dyktafon przeczyta pierwszy akapit.

- Czyta Piper na CPU, domyślnie głosem Twojego języka, w ok. 30 ms. Linki, ścieżki, identyfikatory i markdown są pomijane.
- Naciśnięcie przycisku albo skrótu przerywa czytanie.
- Głos, tempo i głośność zmienisz w oknie ustawień (Głos); nowy głos pobierze się tam sam.
  Głośność jest w skali odczuwalnej: 60% to umiarkowanie.

### Pamięć, zestawy i powiadomienia

- **Pamięć:** „zapamiętaj, że…” dopisuje zdanie do `asystent/MEMORY.local.md` (poza gitem). Czyta je każdy nowy wątek.
- **Zestawy:** „zapamiętaj to jako poranny zestaw” zachowuje kroki albo układ okien, a „poranny zestaw” go odtwarza.
  Leżą w `~/.config/dyktafon/routines.json`.
- **Przypomnienia** przeżywają restart. Mówi je na głos i pokazuje na pasku oraz w powiadomieniu.
- **Wątki:** po wysłaniu pracy do projektu dyktafon pilnuje tego wątku i mówi, kiedy skończył, padł albo czeka na
  Twoją odpowiedź. Gdy dyktujesz albo ekran jest zablokowany, czeka z tym. Działa dla wątków na tym komputerze.

### Oczy, rysowanie i ręce asystenta

Asystent działa na szybkim modelu. Wszystko, co wymaga zastanowienia, oddaje mocniejszemu
subagentowi, tak samo sprawę, która dwa razy mu nie wyszła albo o którą prosisz drugi raz.

- **Zna Twoje strony.** „Wejdź na…” szuka po nazwie w tabeli `[places]`, a potem w zakładkach
  i historii (`find_page`), i wybiera stronę, na której bywasz. Adresów nie zgaduje. Czyta bazy
  Firefoksa, Chrome, Chromium, Brave, Vivaldi i Edge (pakiet, Flatpak albo Snap), zawsze z kopii.
  Do modelu trafia tylko kilka najlepszych trafień; adresy z tokenami są pomijane.
  `browser_history = false` wyłącza to całkiem.
- **Otwiera w Twojej przeglądarce**: domyślnej albo wybranej w `browser`. „Otwórz to w Chromie” też działa.
- **Steruje oknami i aplikacjami.** „Daj Steam na lewy ekran”, „zmaksymalizuj”, „pokaż Signala”,
  „otwórz kalkulator” (`window`, `window_list`, `open_app`). Zna stan okna po akcji, więc nie
  mówi „zrobione” na ślepo.
- **Widzi ekran.** Gdy wydajesz polecenie, dyktafon robi zrzut monitora pod
  kursorem w trakcie mówienia i dołącza go do polecenia. Asystent otwiera zrzut tylko wtedy, gdy
  polecenie dotyczy tego, co widać. `desk_screens` ogranicza, które monitory dla niego istnieją
  (domyślnie wszystkie). Dwa monitory nazywają się left i right, trzy left, middle i right.
- **Pisze i rysuje po ekranie.** Dymki z tekstem, kółka, ramki, strzałki, podświetlenia i dowolny
  rysunek w SVG („narysuj kotka”). Rysunki są przezroczyste dla kliknięć i same znikają.
- **Klika i pisze.** Przyciski po nazwie (`click_on`), resztę po współrzędnych. Mysz i klawiatura przez uinput, ze znacznikiem w miejscu kliknięcia.
  Kliknięcie czeka, aż puścisz mysz; przewijaniu mały ruch nie przeszkadza.
- **Pyta o zgodę, i pilnuje tego kod, nie model.** Dyktafon sam zatrzymuje kliknięcie w przycisk, który wysyła,
  kupuje, publikuje albo usuwa („Wyślij”, „Zapłać”, „Usuń”…, także po angielsku), Enter w komunikatorze i w terminalu przy groźnym
  poleceniu, oraz polecenia powłoki typu `rm`, `sudo`, `git push`. Nie pyta, gdy sam nazwiesz przycisk („kliknij Wyślij”).
  Odpowiadasz w powiadomieniu albo głosem: skrótem dyktowania („tak”, „nie”) albo skrótem asystenta, wtedy każda inna
  wypowiedź znaczy „nie, zrób tak:…”. To reguły po nazwach (`gate.py`): przycisku bez nazwy nie rozpoznają, więc
  asystent ma też pytać sam.
- **Na zablokowanym ekranie** nie klika, nie pisze i nie robi zrzutów.
- Tray: **„Asystent widzi ekran”** wyłącza zrzuty ekranu (`screen_share`). Zrzuty leżą w
  `$XDG_RUNTIME_DIR/dyktafon/screen-*.jpg`, zostaje ostatnich 12, a znikają po wylogowaniu.
  Zrzut, który asystent obejrzy, trafia do modelu jak każda wiadomość.

Jak to jest zbudowane:
- `dyktafon/desk.py` (w demonie): zrzuty przez D-Bus `org.kde.KWin.ScreenShot2` (~38 ms na
  monitor), uinput, przeliczanie współrzędnych, potwierdzenia;
- `dyktafon/kwin.py`: krótkie skrypty wykonywane w KWin (kursor, okna), wynik wraca przez D-Bus;
  `windows.py`: lista okien, akcje, uruchamianie aplikacji z plików `.desktop`;
- `dyktafon/browser.py`: przeglądarki, zakładki i historia; `match.py`: dopasowanie nazw odporne na
  polskie końcówki i błędy rozpoznania;
- `dyktafon/quick.py` (rozumie proste zdania) i `local.py` (wykonuje je); `a11y.py`: przyciski okna z AT-SPI, w osobnym
  procesie; `hands.py`: klikanie, pisanie i numery; `gate.py`: co wymaga zgody;
- `dyktafon/turns.py` + `hook.py`: hooki Claude Code (`asystent/.claude/settings.json`) meldują demonowi każdy krok
  asystenta i odnoszą mu „stop”, poprawkę albo odmowę, bo polecenie `t3` nie umie przerwać tury;
- `dyktafon/later.py`: przypomnienia, pilnowane wątki i zestawy; `hud.py`: pasek stanu;
- `dyktafon/overlay.py`: osobny proces Qt z oknami layer-shell na monitorach;
- `dyktafon/mcp_server.py`: serwer MCP, który przekazuje narzędzia do gniazda demona. W Claude Code
  jest zarejestrowany w zakresie „local” dla tego repo (`install.sh`), bo T3 nie wczytuje
  `.mcp.json` projektu. Inni dostawcy dostają go z T3 Code ([INSTALL.md](INSTALL.md), krok 3).

## Ikona w trayu

Mikrofon w skrzydłach:

| ikona | stan |
|---|---|
| bez kropki | uśpiony, model niezaładowany |
| pulsująca pomarańczowa kropka | ładuje model |
| zielona / niebieska kropka | gotowy na GPU / CPU |
| koralowa, skrzydła machają z głosem | nagrywa dyktowanie |
| turkusowa / niebieska, skrzydła machają | nagrywa polecenie dla asystenta: nowe / ciąg dalszy |
| fioletowa z kręcącym się łukiem | rozpoznaje / wpisuje |
| szara, przekreślona | wstrzymany |
| czerwona kropka z wykrzyknikiem | błąd (szczegóły w powiadomieniu i w logu) |

Klik lewym: zacznij lub skończ dyktować. Klik środkowym: wstrzymaj. Menu: ostatnie dyktowania (klik kopiuje),
wpisz ponownie, przerwij asystenta, powtórz odpowiedź, zwolnij pamięć, trzy przełączniki (mówi, widzi ekran,
wstrzymaj) i ustawienia.

## Okno ustawień

„Ustawienia…” w trayu, „Skylark” w menu aplikacji albo `dyktafon settings`. Strony: Start (język okien), Dyktowanie (skróty,
mikrofon, język, w którym mówisz, słownik), Rozpoznawanie mowy (modele, karta graficzna), Asystent (dostawca, model, opcje), Głos, Ekran i
prywatność, Strony i pamięć oraz Diagnostyka. Zmiana działa od razu i trafia do `config.toml`, z zachowaniem Twoich komentarzy.

## Polecenia

```
dyktafon status                  # co robi; --json dla szczegółów
dyktafon transcribe plik.wav     # rozpoznaj plik bez wpisywania (--assistant: jak polecenie)
dyktafon settings                # okno ustawień
dyktafon doctor                  # czego brakuje i jak to naprawić (--json, kod 1 = coś nie działa)
dyktafon get KLUCZ | set KLUCZ WARTOŚĆ   # jedno ustawienie, od razu
dyktafon fetch voice|whisper [NAZWA]     # pobierz głos albo model (bez nazwy: lista)
dyktafon mouse                   # dodatek: przycisk myszy Logitech przez Solaar
dyktafon toggle | cancel         # start/stop, anuluj
dyktafon stop                    # przerwij asystenta: mowę, klikanie i jego turę
dyktafon load gpu|cpu / unload   # załaduj / zwolnij model
dyktafon pause | reload | quit
systemctl --user restart dyktafon
journalctl --user -u dyktafon -f # log (także ~/.local/state/dyktafon/dyktafon.log)
```

## Ustawienia

Najprościej w oknie ustawień. Wszystkie są w `config.toml` w tym repo (z komentarzami; powstaje z
`config.example.toml`), który system widzi jako `~/.config/dyktafon/config.toml`. Po ręcznej edycji: `dyktafon reload`.
Wartości domyślne są w `dyktafon/config.py`. W `vocabulary` wpisz nazwy i terminy, które Whisper ma pisać po Twojemu:
w naszych próbach dało to więcej niż `hotwords`.

Własne nazwy stron, ważniejsze niż zakładki:

```toml
[places]
"Home Assistant" = "http://homeassistant.local:8123/"
```

**Twoje pliki nie trafiają do gita:** `config.toml`, `asystent/MEMORY.local.md` i `asystent/CLAUDE.local.md`. W tym ostatnim
opisz asystentowi siebie: język, monitory, projekty i maszyny w T3, nazwy, które Whisper przekręca.
Wspólne instrukcje są w `asystent/CLAUDE.md` i nie zawierają nic osobistego.

## Instalacja

Pełny opis, krok po kroku, dla agenta: [INSTALL.md](INSTALL.md). W skrócie:

```
./install.sh --system    # pakiety i dostęp do /dev/uinput (hasło administratora)
./install.sh             # reszta: dowiązania, środowiska, modele, głos, projekt w T3, usługa
./install.sh --gpu       # to samo i Whisper na karcie graficznej
./install.sh --links     # tylko dowiązania (np. po przeniesieniu repo)
./install.sh --uninstall # usuń usługę i dowiązania
```

Skrypt można uruchamiać wiele razy. Plik, który już leży w miejscu dowiązania, odkłada jako `*.bak`.

**Karta graficzna:** na AMD `--gpu` buduje obraz podmana z ROCm (`docker/whisper`, ok. 22 GB), na NVIDII dokłada
biblioteki CUDA do środowiska Whispera. Drogi przez NVIDIĘ nikt jeszcze nie sprawdził na prawdziwej karcie.

## Dodatki

Nic z tego nie instaluje się ani nie ustawia bez Twojej prośby.

- **Przycisk myszy.** W każdej myszy: Ustawienia systemowe → Mysz, tam przycisk boczny może naciskać jeden ze skrótów.
- **Mysz Logitech z [Solaarem](https://github.com/pwr-Solaar/Solaar).** Jeśli masz Solaara, na stronie Dyktowanie w ustawieniach
  oddasz Skylarkowi jeden przycisk (albo `dyktafon mouse`, które wypisuje przyciski, i `dyktafon mouse connect MYSZ PRZYCISK`).
  Wtedy jeden przycisk starcza do wszystkiego: sam dyktuje, z **Ctrl** zaczyna polecenie, z **Shift** je ciągnie
  (`assistant_new_key`, `assistant_continue_key`). Twoje reguły Solaara zostają, poprzedni plik leży obok jako
  `rules.yaml.bak`, a „Odłącz” oddaje przycisk. Działa, gdy Solaar jest uruchomiony. Ctrl i Shift czytam z klawiatury
  (`/dev/input`) tylko w chwili naciśnięcia i puszczenia.
- **Asystent mówi po każdym poleceniu** (`speak_replies = "always"`), a nie tylko wtedy, gdy coś by Ci umknęło.
- **Inna wyszukiwarka** do „wyszukaj w internecie…” (`search_engine`): DuckDuckGo, Bing, Startpage, Ecosia, Kagi albo adres.
- **yt-dlp**, jeśli jest w systemie, przyspiesza „najnowszy film z kanału…”.

## Pliki

Wszystko, co się pisze ręcznie, jest w tym repo. Na zewnątrz są tylko dowiązania do repo
oraz rzeczy pobrane albo generowane.

**W repo**

| co | gdzie |
|---|---|
| kod demona i CLI | `dyktafon/`: `daemon.py` (tray, sesje, asystent), `backend.py` + `gpu.py` (GPU/CPU), `worker.py` (Whisper w kontenerze albo venvie), `shortcuts.py` (skróty globalne), `audio.py` (nagrywanie, frazy, dźwięki), `typer.py` (uinput), `mouse.py` + `keys.py` (dodatek: przycisk Logitecha, Ctrl/Shift), `icons.py`, `tts.py` + `tts_worker.py` (Piper), `config.py`, `t3.py` (dostawcy i modele), `fetch.py` (pobieranie), `doctor.py` (sprawdzenie), `i18n.py` + `locale/` (tłumaczenia), `layout.py` (układ klawiatury), `brand.py` (nazwa) |
| okno ustawień | `dyktafon/settings/` (`window.py` + `qml/`) |
| logo | `assets/` (rysuje je `icons.py`: `python3 -m dyktafon.icons assets`) |
| obraz GPU dla AMD | `docker/whisper/Dockerfile` |
| instalacja | `INSTALL.md` (dla agenta), `install.sh` |
| instrukcje asystenta w T3 | `asystent/CLAUDE.md` (+ `AGENTS.md` → to samo) |
| Twoje pliki (poza gitem) | `config.toml`, `asystent/CLAUDE.local.md`; wzory: `config.example.toml`, `asystent/CLAUDE.local.example.md` |
| integracja z systemem | `install/`: `dyktafon` (polecenie), `dyktafon.service`, `dyktafon.desktop`, `60-dyktafon.rules`, `requirements-*.txt` |
| testy | `tests/` (`python3 -m unittest discover -s tests`) |
| narzędzia asystenta | `dyktafon/desk.py`, `hands.py`, `a11y.py`, `gate.py`, `quick.py`, `local.py`, `turns.py`, `hook.py`, `later.py`, `hud.py`, `kwin.py`, `windows.py`, `browser.py`, `match.py`, `overlay.py`, `mcp_server.py`; uprawnienia w `asystent/.claude/settings.json` |

**Dowiązania do repo** (zakłada je `install.sh`)

| w systemie | → w repo |
|---|---|
| `~/.local/bin/dyktafon` | `install/dyktafon` |
| `~/.config/systemd/user/dyktafon.service` | `install/dyktafon.service` (włączona, startuje z sesją graficzną) |
| `~/.local/share/applications/dyktafon.desktop` | `install/dyktafon.desktop` |
| `~/.local/share/icons/hicolor/scalable/apps/dyktafon.svg` | `assets/logo.svg` |
| `~/.config/dyktafon/config.toml` | `config.toml` |

**Poza repo** (pobierane albo generowane, nie do gita)

| co | gdzie |
|---|---|
| Whisper na CPU | `~/.local/share/dyktafon/venv` (Python 3.12 + faster-whisper) |
| Piper i głosy | `~/.local/share/dyktafon/tts/`: `piper-venv/`, `piper-voices/*.onnx`, `samples/` (próbki do porównań) |
| Whisper na GPU | obraz z ustawienia `image`; modele w `models_dir` (domyślnie `~/.cache/dyktafon/models`) |
| historia, nagrania, logi, dźwięki | `~/.local/state/dyktafon/`: `history.jsonl`, `clips/`, `worker-*.log`, `sounds/`, `assistant.json` (ostatni wątek asystenta), `later.json` (przypomnienia i pilnowane wątki) |
| gniazdo sterujące | `$XDG_RUNTIME_DIR/dyktafon/dyktafon.sock` |
| log demona | `journalctl --user -u dyktafon` |
| dodatek: przycisk Logitecha | `~/.config/solaar/rules.yaml` (dwie reguły dopisane do Twoich) |
| projekt i wątki w T3 | `~/.t3/userdata/` (projekt „Asystent głosowy”) |
| rejestracja serwera MCP | `~/.claude.json` → `projects["<repo>"].mcpServers.dyktafon` (`install.sh`) |
| zrzuty ekranu dla asystenta | `$XDG_RUNTIME_DIR/dyktafon/screen-*.jpg` (ostatnie 12) |

## Wymagania i ograniczenia

- Wpisuje klawiszami bieżącego układu klawiatury. Znaki, których układ nie ma, zamienia na najbliższe
  (`„”` → `"`, `…` → `...`, bez polskiego układu `ł` → `l`). Nowe linie
  zamienia na spacje, żeby w czacie nie wysyłać wiadomości Enterem.
- Sterowanie oknami, zrzuty i pozycja kursora działają tylko w KDE (KWin).
