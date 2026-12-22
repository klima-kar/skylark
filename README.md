# Dyktafon

Przytrzymaj przycisk myszy (albo skrót klawiszowy), mów, puść: tekst wpisuje się w miejscu
kursora. Działa w każdej aplikacji, także w terminalu. Whisper (faster-whisper) uruchamia się
lokalnie, na GPU albo CPU. Z Ctrl lub Shift to samo jest poleceniem dla asystenta głosowego, który
otwiera strony, steruje oknami i odpowiada na głos.

Wymaga Fedory (lub podobnego Linuksa) z KDE Plasma 6 na Waylandzie. Asystent wymaga też T3 Code i
Claude Code. Zacznij od [Instalacji](#instalacja).

## Jak to działa

```
przycisk ─ Solaar (reguła) ─ dyktafon press/release ─ demon (tray)
                                                       ├─ pw-record: mikrofon (domyślne źródło)
                                                       ├─ worker Whisper: GPU (kontener) lub CPU (venv)
                                                       └─ uinput: wirtualna klawiatura, układ pl
```

- **Domyślnie nic nie jest załadowane.** Pierwsze naciśnięcie ładuje model. Ładowanie trwa
  ~3 s na GPU i ~6 s na CPU i idzie równolegle z mówieniem.
- **GPU, gdy jest wolne:** wolny VRAM wystarcza na model plus `gpu_reserve_gb`, żaden inny
  proces nie liczy na ROCm (`/sys/class/kfd/kfd/proc`) i plik blokady `gpu_lock` (jeśli go
  ustawisz) jest wolny. W przeciwnym razie CPU.
- **Ustępuje GPU:** gdy na GPU zacznie liczyć coś innego albo zabraknie VRAM (gra), model schodzi z GPU w ciągu ~2 s. Następne dyktowanie
  idzie na CPU, a kiedy GPU znów jest wolne, model wraca na nie sam (CPU obsługuje, dopóki GPU
  się ładuje).
- **Najlepszy model, jaki się mieści:** GPU bierze `gpu_model` (large-v3), a gdy nie ma na niego
  VRAM, `gpu_fallback_model` (turbo). CPU zawsze używa turbo.
- **Fraza po frazie:** podczas mówienia pauza ≥ `phrase_pause_ms` (0,4 s) kończy frazę, która od
  razu idzie do Whispera i się wpisuje. Fraza musi mieć co najmniej ~1 s mowy. Każda fraza
  dostaje poprzednie jako kontekst (pisownia, wielkie litery). Działa tylko na GPU
  (`stream = "gpu"`); na CPU jedno przejście trwa ~4 s, więc tam tekst przychodzi po puszczeniu.
- **Nagrania:** ostatnie 40 nagrań zostaje w `~/.local/state/dyktafon/clips/` do strojenia modeli
  (`keep_clips = 0` wyłącza zapis). Historia w `history.jsonl` wskazuje plik każdego nagrania.
- **Zwalnia się po `idle_unload_minutes`** (domyślnie 30) bez dyktowania.
- **Przeciw zmyślaniu:** VAD pomija nagrania bez mowy, a lista znanych fraz odrzuca
  „Dziękuję za oglądanie” i podobne.

Przykładowe czasy (large-v3-turbo):

| | ładowanie | zdanie |
|---|---|---|
| GPU (RX 9070, fp16) | ~3 s, 2,8 GB VRAM | ~0,3–0,4 s |
| CPU (5800X3D, int8) | ~6 s | ~4–5 s |

large-v3 na GPU (domyślny): ~5 s ładowania, ~0,6–1,1 s na zdanie, 5,4 GB VRAM. Po polsku jest
wyraźnie dokładniejszy od turbo.

## Ctrl / Shift + przycisk: asystent głosowy w T3 Code

- **Ctrl** + przycisk: **nowy** wątek asystenta (ikona turkusowa, trzy nuty).
- **Shift** + przycisk: **ciąg dalszy** w ostatnim wątku asystenta (ikona niebieska, dwie
  nuty), np. „zrób X”, a chwilę później „teraz drugi krok”. Id ostatniego wątku:
  `~/.local/state/dyktafon/assistant.json`. Klawisze: `assistant_new_key`, `assistant_continue_key`.

Kiedy trzymasz Ctrl przy naciśnięciu przycisku (albo wciśniesz go, zanim cokolwiek się wpisze),
tekst się nie wpisuje, tylko idzie jako nowy wątek do projektu T3 **Asystent głosowy**
(folder `asystent/` w tym repo, ustawienie `assistant_project`; model: `assistant_model`):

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
- **Wykrycie Ctrl:** stan klawiszy czytam z klawiatury (`/dev/input`, grupa plugdev) tylko
  w chwili naciśnięcia i puszczenia przycisku. Solaar na Waylandzie modyfikatorów nie widzi.

### Polecenia bez modelu

Proste polecenia dyktafon rozumie i wykonuje sam, w ułamku sekundy po puszczeniu przycisku (Ctrl albo Shift,
wszystko jedno). Liczy się tylko całe, proste zdanie. Dłuższe albo niepewne (nie ma takiego okna, pasuje kilka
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

- Czyta Piper na CPU, głos **justyna**, synteza zajmuje ok. 30 ms, tempo 2×. Linki, ścieżki, identyfikatory i
  markdown są pomijane.
- Naciśnięcie przycisku przerywa czytanie.
- W trayu jest menu „🔊 Głos asystenta”: włącznik, tempo od 1× do 2,5×, głośność od 10% do 100% w skali odczuwalnej, gdzie 60% to umiarkowanie, a 100% to i tak tylko ok. 0,28 pełnej skali (po zmianie słychać próbkę), „Przestań mówić” i „Powtórz ostatnią”.
- Ustawienia: `tts_enabled`, `tts_speed`, `tts_volume`, `tts_voice` (plik `.onnx` w `~/.local/share/dyktafon/tts/piper-voices`).
- Głosy i venv Pipera leżą w `~/.local/share/dyktafon/tts/`. Próbowany był też Chatterbox na GPU
  (obraz `localhost/dyktafon-tts`, `docker/tts/Dockerfile`), ale na RX 9070 generuje wolniej niż czas rzeczywisty.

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
- **Widzi ekran.** Gdy trzymasz przycisk z Ctrl albo Shift, dyktafon robi zrzut monitora pod
  kursorem w trakcie mówienia i dołącza go do polecenia. Asystent otwiera zrzut tylko wtedy, gdy
  polecenie dotyczy tego, co widać. `desk_screens` ogranicza, które monitory dla niego istnieją
  (domyślnie wszystkie). Dwa monitory nazywają się left i right, trzy left, middle i right.
- **Pisze i rysuje po ekranie.** Dymki z tekstem, kółka, ramki, strzałki, podświetlenia i dowolny
  rysunek w SVG („narysuj kotka”). Rysunki są przezroczyste dla kliknięć i same znikają.
- **Klika i pisze.** Przyciski po nazwie (`click_on`), resztę po współrzędnych. Mysz i klawiatura przez uinput, ze znacznikiem w miejscu kliknięcia.
  Kliknięcie czeka, aż puścisz mysz; przewijaniu mały ruch nie przeszkadza.
- **Pyta o zgodę, i pilnuje tego kod, nie model.** Dyktafon sam zatrzymuje kliknięcie w przycisk, który wysyła,
  kupuje, publikuje albo usuwa („Wyślij”, „Zapłać”, „Usuń”…), Enter w komunikatorze i w terminalu przy groźnym
  poleceniu, oraz polecenia powłoki typu `rm`, `sudo`, `git push`. Nie pyta, gdy sam nazwiesz przycisk („kliknij Wyślij”).
  Odpowiadasz w powiadomieniu albo głosem: samym przyciskiem („tak”, „nie”) lub z Ctrl/Shift, wtedy każda inna
  wypowiedź znaczy „nie, zrób tak:…”. To reguły po nazwach (`gate.py`): przycisku bez nazwy nie rozpoznają, więc
  asystent ma też pytać sam.
- **Na zablokowanym ekranie** nie klika, nie pisze i nie robi zrzutów.
- Tray: **„👁 Asystent widzi ekran”** wyłącza zrzuty ekranu (`screen_share`). Zrzuty leżą w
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
  `.mcp.json` projektu.

## Ikona w trayu

| ikona | stan |
|---|---|
| mikrofon bez kropki | uśpiony, model niezaładowany |
| pulsująca pomarańczowa kropka | ładuje model |
| zielona / niebieska kropka | gotowy na GPU / CPU |
| czerwony mikrofon z falami | nagrywa (fale idą za głośnością) |
| turkusowy mikrofon z falami | nagrywa polecenie dla asystenta, nowy wątek (Ctrl) |
| niebieski mikrofon z falami | nagrywa ciąg dalszy dla asystenta (Shift) |
| fioletowy z kręcącym się łukiem | rozpoznaje / wpisuje |
| przekreślony | wstrzymany |
| czerwony wykrzyknik | błąd (szczegóły w powiadomieniu i w logu) |

Klik lewym przyciskiem na ikonie: start/stop dyktowania. Klik środkowym: wstrzymaj.
Menu: ostatnie dyktowania (klik kopiuje do schowka), ponowne wpisanie ostatniego, model
(załaduj teraz, zwolnij, tryb auto/GPU/CPU), dźwięki, ustawienia, log.

## Polecenia

```
dyktafon status                  # co robi; --json dla szczegółów
dyktafon transcribe plik.wav     # rozpoznaj plik bez wpisywania (--assistant: jak polecenie)
dyktafon toggle | cancel         # start/stop, anuluj (np. pod skrót klawiszowy KDE)
dyktafon stop                    # przerwij asystenta: mowę, klikanie i jego turę
dyktafon load gpu|cpu / unload   # załaduj / zwolnij model
dyktafon pause | reload | quit
systemctl --user restart dyktafon
journalctl --user -u dyktafon -f # log (także ~/.local/state/dyktafon/dyktafon.log)
```

## Ustawienia

`config.toml` w tym repo (z komentarzami; powstaje z `config.example.toml`). System widzi go jako `~/.config/dyktafon/config.toml`.
Zmiany z menu w trayu trafiają prosto do tego pliku. Po ręcznej edycji: menu → „Przeładuj ustawienia”.
Najważniejsze: `language`, `mode`, `gpu_model`, `idle_unload_minutes`, `vocabulary` (nazwy i terminy, które Whisper ma pisać
po Twojemu: trafiają do podpowiedzi; na Twoich nagraniach dały więcej niż `hotwords`), `prompt`, `trailing_space`, `sounds`,
`assistant_*` i `tts_*`. Wartości domyślne są w `dyktafon/config.py`.

Własne nazwy stron, ważniejsze niż zakładki:

```toml
[places]
"Home Assistant" = "http://homeassistant.local:8123/"
```

**Twoje pliki nie trafiają do gita:** `config.toml`, `asystent/MEMORY.local.md` i `asystent/CLAUDE.local.md`. W tym ostatnim
opisz asystentowi siebie: język, monitory, projekty i maszyny w T3, nazwy, które Whisper przekręca.
Wspólne instrukcje są w `asystent/CLAUDE.md` i nie zawierają nic osobistego.

## Instalacja

```
./install.sh           # wszystko: Twoje pliki, dowiązania, venvy, modele, głosy, projekt w T3, usługa
./install.sh --links   # tylko dowiązania (np. po przeniesieniu repo)
```

**Przycisk myszy** (Logitech, przez Solaar): podaj nazwę myszy z `solaar show`, opcjonalnie DPI:

```
DYKTAFON_MOUSE="MX Vertical" DYKTAFON_MOUSE_DPI=800 ./install.sh
```

Inny przycisk niż „DPI Switch”: `DYKTAFON_MOUSE_KEY` i ta sama nazwa w `install/solaar-rules.yaml`.
**Bez Solaara** ustaw skrót KDE na `dyktafon toggle` (naciśnij, mów, naciśnij).

**Whisper na GPU** wymaga obrazu podmana z faster-whisper (CTranslate2 z ROCm) i `python3`; jego
nazwę podaje `image`. Repo go nie buduje. Bez obrazu wszystko działa na CPU.

Skrypt można uruchamiać wiele razy. Plik, który już leży w miejscu dowiązania, odkłada jako `*.bak`.

## Pliki

Wszystko, co się pisze ręcznie, jest w tym repo. Na zewnątrz są tylko dowiązania do repo
oraz rzeczy pobrane albo generowane.

**W repo**

| co | gdzie |
|---|---|
| kod demona i CLI | `dyktafon/`: `daemon.py` (tray, sesje, asystent), `backend.py` + `gpu.py` (GPU/CPU), `worker.py` (Whisper w kontenerze albo venvie), `audio.py` (nagrywanie, frazy, dźwięki), `typer.py` (uinput), `keys.py` (Ctrl/Shift), `icons.py`, `tts.py` + `tts_worker.py` (Piper), `config.py` |
| instrukcje asystenta w T3 | `asystent/CLAUDE.md` (+ `AGENTS.md` → to samo) |
| Twoje pliki (poza gitem) | `config.toml`, `asystent/CLAUDE.local.md`; wzory: `config.example.toml`, `asystent/CLAUDE.local.example.md` |
| integracja z systemem | `install/`: `dyktafon` (polecenie), `dyktafon.service`, `dyktafon.desktop`, `solaar-rules.yaml`, `requirements-*.txt` |
| testy | `tests/` (`python3 -m unittest discover -s tests`) |
| narzędzia asystenta | `dyktafon/desk.py`, `hands.py`, `a11y.py`, `gate.py`, `quick.py`, `local.py`, `turns.py`, `hook.py`, `later.py`, `hud.py`, `kwin.py`, `windows.py`, `browser.py`, `match.py`, `overlay.py`, `mcp_server.py`; uprawnienia w `asystent/.claude/settings.json` |
| eksperyment: Chatterbox na GPU | `docker/tts/Dockerfile` (obraz `localhost/dyktafon-tts`; nieużywany, za wolny na RX 9070) |

**Dowiązania do repo** (zakłada je `install.sh`)

| w systemie | → w repo |
|---|---|
| `~/.local/bin/dyktafon` | `install/dyktafon` |
| `~/.config/systemd/user/dyktafon.service` | `install/dyktafon.service` (włączona, startuje z sesją graficzną) |
| `~/.local/share/applications/dyktafon.desktop` | `install/dyktafon.desktop` |
| `~/.config/solaar/rules.yaml` | `install/solaar-rules.yaml` (tylko z `DYKTAFON_MOUSE`) |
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
| ustawienia myszy | `~/.config/solaar/config.yaml` (Solaar: DPI, przycisk „Przekierowany”; ustawia `install.sh`) |
| projekt i wątki w T3 | `~/.t3/userdata/` (projekt „Asystent głosowy”) |
| rejestracja serwera MCP | `~/.claude.json` → `projects["<repo>"].mcpServers.dyktafon` (`install.sh`) |
| zrzuty ekranu dla asystenta | `$XDG_RUNTIME_DIR/dyktafon/screen-*.jpg` (ostatnie 12) |

## Wymagania i ograniczenia

- Wpisuje przez `/dev/uinput` z układem **pl** (polskie litery = AltGr + litera). Inny aktywny
  układ klawiatury pomiesza znaki.
- Znaki spoza klawiatury zamienia na najbliższe (`„”` → `"`, `…` → `...`). Nowe linie
  zamienia na spacje, żeby w czacie nie wysyłać wiadomości Enterem.
- Przycisk myszy działa tylko wtedy, gdy Solaar jest uruchomiony (startuje sam z sesją).
- Sterowanie oknami, zrzuty i pozycja kursora działają tylko w KDE (KWin).
