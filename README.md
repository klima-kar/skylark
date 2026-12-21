# Dyktafon

Przytrzymaj przycisk DPI na MX Vertical, mów, puść: tekst wpisuje się w miejscu kursora.
Działa w każdej aplikacji, także w terminalu (Claude Code). Whisper (faster-whisper) uruchamia
się lokalnie, na GPU albo CPU.

## Jak to działa

```
przycisk DPI ─ Solaar (reguła) ─ dyktafon press/release ─ demon (tray)
                                                           ├─ pw-record: mikrofon (domyślne źródło)
                                                           ├─ worker Whisper: GPU (kontener) lub CPU (venv)
                                                           └─ uinput: wirtualna klawiatura, układ pl
```

- **Domyślnie nic nie jest załadowane.** Pierwsze naciśnięcie ładuje model. Ładowanie trwa
  ~3 s na GPU i ~6 s na CPU i idzie równolegle z mówieniem.
- **GPU, gdy jest wolne:** wolny VRAM wystarcza na model plus `gpu_reserve_gb`, żaden inny
  proces nie liczy na ROCm (`/sys/class/kfd/kfd/proc`) i `~/.cache/gpu-tools/gpu.lock` jest
  wolny. W przeciwnym razie CPU.
- **Ustępuje GPU:** gdy na GPU zacznie liczyć coś innego (transkrybent na sesji, zadanie
  gpu-tools) albo zabraknie VRAM (gra), model schodzi z GPU w ciągu ~2 s. Następne dyktowanie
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
- **Przeciw zmyślaniu:** VAD pomija nagrania bez mowy, a lista fraz z voice-notes odrzuca
  „Dziękuję za oglądanie” i podobne.

Czasy na tym komputerze (large-v3-turbo):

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
(`~/Code/asystent`, czyli dowiązanie do `asystent/` w tym repo; T3 zna projekt po tej ścieżce. Model `assistant_model`, domyślnie Haiku):

- **Sygnały:** ikona nagrywa na turkusowo zamiast na czerwono, a dźwięk startu ma trzy nuty.
- **Potwierdzenie:** po puszczeniu przycisku powiadomienie daje `assistant_confirm_seconds`
  (domyślnie 0 = bez czekania) na „Anuluj” albo „Wyślij teraz”, potem wątek startuje
  (`t3 thread start … ~/Code/asystent -`).
- **Co robi asystent** (`asystent/CLAUDE.md`):
  - zakłada wątek w odpowiednim projekcie i środowisku (`t3_thread_launch`)
    albo przekazuje informację wątkowi, który już nad tym pracuje (`t3_thread_send`),
  - potem settle'uje swój wątek (`t3_thread_organize`), żeby nie zaśmiecał paska bocznego,
  - na pytania odpowiada sam i wtedy wątek zostaje.
- **Inne maszyny** (atlas, laptop) muszą być połączone w T3 (`t3 environment link`).
- **Bez mówienia:** `dyktafon ask "tekst"` (nowy wątek) i `dyktafon ask -c "tekst"` (ciąg
  dalszy) wysyłają tekst tą samą drogą, np. pod skrót klawiszowy.
- **Wykrycie Ctrl:** stan klawiszy czytam z klawiatury (`/dev/input`, grupa plugdev) tylko
  w chwili naciśnięcia i puszczenia przycisku. Solaar na Waylandzie modyfikatorów nie widzi.

### Odpowiedzi głosem

Po wysłaniu do asystenta dyktafon czeka w tle na koniec jego tury i czyta odpowiedź na głos
(Piper na CPU, głos **justyna**, synteza zajmuje ok. 30 ms, tempo 2×). Czytany jest pierwszy akapit odpowiedzi
albo wszystko nad linią `---`, gdy asystent pisze dłuższy tekst do odsłuchu (prośba „rozwiń”
albo „przeczytaj mi artykuł”). Linki, ścieżki, identyfikatory i markdown są pomijane. Jak pisać
odpowiedzi pod ucho, mówi `asystent/CLAUDE.md`.

- Naciśnięcie przycisku przerywa czytanie.
- Odpowiedź nie jest czytana, gdy właśnie dyktujesz.
- W trayu jest menu „🔊 Odpowiedzi głosem”: włącznik, tempo od 1× do 2,5×, głośność od 10% do 100% w skali odczuwalnej, gdzie 60% to umiarkowanie, a 100% to i tak tylko ok. 0,28 pełnej skali (po zmianie słychać próbkę), „Przestań mówić” i „Powtórz ostatnią”.
- Ustawienia: `tts_enabled`, `tts_speed`, `tts_volume`, `tts_voice` (plik `.onnx` w `~/.local/share/dyktafon/tts/piper-voices`).
- Głosy i venv Pipera leżą w `~/.local/share/dyktafon/tts/`. Próbowany był też Chatterbox na GPU
  (obraz `localhost/dyktafon-tts`, `docker/tts/Dockerfile`), ale na RX 9070 generuje wolniej niż czas rzeczywisty.

### Oczy, rysowanie i ręce asystenta (na wzór Skydive)

Asystent działa na **Haiku**, bo liczy się szybkość. Wszystko, co wymaga zastanowienia, oddaje
subagentowi na Sonnecie, a trudne sprawy na Opusie. Wcześniej mówi Ci głosem coś w rodzaju
„Pracuję nad tym, wrócę za chwilę”.

- **Widzi ekran.** Gdy trzymasz przycisk z Ctrl albo Shift, dyktafon robi zrzut monitora pod
  kursorem w trakcie mówienia, więc to nic nie kosztuje, i dołącza go do polecenia. Asystent
  otwiera zrzut tylko wtedy, gdy polecenie dotyczy tego, co widać, i może zrobić świeży.
  Widzi tylko lewy i prawy monitor (`desk_screens`), telewizor pomija.
- **Pisze i rysuje po ekranie.** Pokazuje dymki z tekstem oraz kółka, ramki, strzałki i
  podświetlenia w miejscach, o które pytasz. Rysunki są przezroczyste dla kliknięć i same znikają.
- **Klika i pisze.** Mysz (urządzenie uinput z pozycjonowaniem bezwzględnym) i klawiatura
  (tekst i skróty). Przed kliknięciem pokazuje fioletowy znacznik w miejscu kliknięcia. Gdy
  ruszysz myszą, przerywa.
- **Pyta o zgodę** przed wysłaniem wiadomości, zakupem, usunięciem czegoś i podobnymi
  rzeczami: pytanie pojawia się na ekranie, słychać je i przychodzi powiadomienie z przyciskami.
  Odpowiadasz kliknięciem albo mówiąc przyciskiem „tak” lub „nie”.
- **Przeglądarka** to Twój Firefox (`open_url` otwiera adres bezpośrednio w nowej karcie w ~15 ms;
  do reszty UI służą zrzuty, `act` / `pointer` i skróty klawiszowe).
- Tray: **„👁 Asystent widzi ekran”** wyłącza zrzuty ekranu (`screen_share`). Zrzuty leżą w
  `$XDG_RUNTIME_DIR/dyktafon/screen-*.jpg`, zostaje ostatnich 12, a znikają po wylogowaniu.
  Zrzut, który asystent obejrzy, trafia do modelu jak każda wiadomość.

Jak to jest zbudowane:
- `dyktafon/desk.py` (w demonie): zrzuty przez D-Bus `org.kde.KWin.ScreenShot2` (1 monitor ~38 ms,
  oba ~75 ms; zapasowo Spectacle), kursor (skrypt KWin przez D-Bus `pl.karpiq.Dyktafon`, ~2 ms),
  `open_url` (Firefox), urządzenia uinput, przeliczanie współrzędnych, potwierdzenia;
- `dyktafon/overlay.py`: osobny proces Qt z oknami layer-shell na monitorach (rozgrzewany na starcie);
- `dyktafon/mcp_server.py`: serwer MCP z narzędziami `screen_look`, `screen_show`, `screen_clear`,
  `open_url`, `act` (pakiet kroków + opcjonalny zrzut `look_after`), `speak`, `pointer`,
  `type_text`, `press_keys`, `confirm`. Każde przekazuje zapytanie do gniazda demona. W Claude Code
  jest zarejestrowany w zakresie „local” dla tego repo (`install.sh`), bo T3 nie wczytuje `.mcp.json` projektu.
- Te same polecenia działają przez gniazdo, np. `{"cmd":"screen","monitor":"cursor"}`.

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
dyktafon transcribe plik.wav     # rozpoznaj plik bez wpisywania (test)
dyktafon toggle | cancel         # start/stop, anuluj (np. pod skrót klawiszowy KDE)
dyktafon load gpu|cpu / unload   # załaduj / zwolnij model
dyktafon pause | reload | quit
systemctl --user restart dyktafon
journalctl --user -u dyktafon -f # log (także ~/.local/state/dyktafon/dyktafon.log)
```

## Ustawienia

`config.toml` w tym repo (z komentarzami). System widzi go jako `~/.config/dyktafon/config.toml`.
Zmiany z menu w trayu trafiają prosto do tego pliku. Po ręcznej edycji: menu → „Przeładuj ustawienia”.
Najważniejsze: `language`, `mode`, `gpu_model`, `idle_unload_minutes`, `vocabulary` (nazwy i terminy, które Whisper ma pisać
po Twojemu: trafiają do podpowiedzi; na Twoich nagraniach dały więcej niż `hotwords`), `prompt`, `trailing_space`, `sounds`,
`assistant_*` i `tts_*`. Wartości domyślne są w `dyktafon/config.py`.

## Instalacja

```
./install.sh           # wszystko: dowiązania, venvy, głosy Pipera, Solaar, usługa
./install.sh --links   # tylko dowiązania (np. po przeniesieniu repo)
```

Skrypt można uruchamiać wiele razy. Plik, który już leży w miejscu dowiązania, odkłada jako `*.bak`.

## Pliki

Wszystko, co się pisze ręcznie, jest w tym repo. Na zewnątrz są tylko dowiązania do repo
oraz rzeczy pobrane albo generowane.

**W repo**

| co | gdzie |
|---|---|
| kod demona i CLI | `dyktafon/`: `daemon.py` (tray, sesje, asystent), `backend.py` + `gpu.py` (GPU/CPU), `worker.py` (Whisper w kontenerze albo venvie), `audio.py` (nagrywanie, frazy, dźwięki), `typer.py` (uinput), `keys.py` (Ctrl/Shift), `icons.py`, `tts.py` + `tts_worker.py` (Piper), `config.py` |
| instrukcje asystenta w T3 | `asystent/CLAUDE.md` (+ `AGENTS.md` → to samo) |
| Twoje ustawienia | `config.toml` |
| integracja z systemem | `install/`: `dyktafon` (polecenie), `dyktafon.service`, `dyktafon.desktop`, `solaar-rules.yaml`, `requirements-*.txt` |
| narzędzia asystenta | `dyktafon/desk.py`, `overlay.py`, `mcp_server.py`; uprawnienia w `asystent/.claude/settings.json` |
| eksperyment: Chatterbox na GPU | `docker/tts/Dockerfile` (obraz `localhost/dyktafon-tts`; nieużywany, za wolny na RX 9070) |

**Dowiązania do repo** (zakłada je `install.sh`)

| w systemie | → w repo |
|---|---|
| `~/.local/bin/dyktafon` | `install/dyktafon` |
| `~/.config/systemd/user/dyktafon.service` | `install/dyktafon.service` (włączona, startuje z sesją graficzną) |
| `~/.local/share/applications/dyktafon.desktop` | `install/dyktafon.desktop` |
| `~/.config/solaar/rules.yaml` | `install/solaar-rules.yaml` |
| `~/.config/dyktafon/config.toml` | `config.toml` |
| `~/Code/asystent` | `asystent/` (T3 zna projekt „Asystent głosowy” po tej ścieżce) |

**Poza repo** (pobierane albo generowane, nie do gita)

| co | gdzie |
|---|---|
| Whisper na CPU | `~/.local/share/dyktafon/venv` (Python 3.12 + faster-whisper) |
| Piper i głosy | `~/.local/share/dyktafon/tts/`: `piper-venv/`, `piper-voices/*.onnx`, `samples/` (próbki do porównań) |
| Whisper na GPU | obraz `localhost/gpu-tools-whisper` i modele w `~/.cache/gpu-tools/models` (oba z gpu-tools) |
| historia, nagrania, logi, dźwięki | `~/.local/state/dyktafon/`: `history.jsonl`, `clips/`, `worker-*.log`, `sounds/`, `assistant.json` (ostatni wątek asystenta) |
| gniazdo sterujące | `$XDG_RUNTIME_DIR/dyktafon/dyktafon.sock` |
| log demona | `journalctl --user -u dyktafon` |
| ustawienia myszy | `~/.config/solaar/config.yaml` (Solaar: DPI 800, przycisk DPI „Przekierowany”; ustawia `install.sh`) |
| projekt i wątki w T3 | `~/.t3/userdata/` (projekt „Asystent głosowy”) |
| rejestracja serwera MCP | `~/.claude.json` → `projects["/home/user/Code/dyktafon"].mcpServers.dyktafon` (`install.sh`) |
| zrzuty ekranu dla asystenta | `$XDG_RUNTIME_DIR/dyktafon/screen-*.jpg` (ostatnie 12) |

## Wymagania i ograniczenia

- Wpisuje przez `/dev/uinput` z układem **pl** (polskie litery = AltGr + litera). Inny aktywny
  układ klawiatury pomiesza znaki.
- Znaki spoza klawiatury zamienia na najbliższe (`„”` → `"`, `…` → `...`). Nowe linie
  zamienia na spacje, żeby w czacie nie wysyłać wiadomości Enterem.
- Przycisk działa tylko wtedy, gdy Solaar jest uruchomiony (startuje sam z sesją).
- Bez Solaara: ustaw skrót KDE na `dyktafon toggle` (naciśnij, mów, naciśnij).
