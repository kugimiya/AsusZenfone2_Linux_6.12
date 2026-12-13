# Linux на ASUS Zenfone 2 Laser ZE500KL

Снимок работы по установке postmarketOS на конкретный телефон ASUS Zenfone 2 Laser, модель ZE500KL, плата `ASUS_Z00E_2`, код устройства `asus-z00e`. Это mainline-ядро, не Halium. Камера, GPS и сотовый модем в эту работу не входили; звук (динамики через QDSP6/MSS) — работает, подробности в `AGENTS.md`.

Телефон сейчас загружается в эту систему сам. Картинка и тач доведены до пробы драйверов, процент батареи показывается. Wi-Fi и Bluetooth работают на прошивке WCNSS из Android `system` (рабочая конфигурация и подробности — `docs/WIFI.md` и раздел «Wi-Fi» в `AGENTS.md`). UI — Cage-киоск с приложением KugisKiosk через tinydm; Phosh установлен как откат.

Доступ к телефону: **сначала по сети, `ssh user@192.168.1.203`, пароль `1234`** (телефон в локальной сети по Wi-Fi). USB — только fallback, когда сети нет. Порядок подключения целиком — в `AGENTS.md`.

## Что лежит в репозитории

| Путь | Что это |
| --- | --- |
| `vendor/pmaports` | Дерево pmaports с пакетами `device-asus-z00e`, `firmware-asus-z00e` и патчами ядра |
| `vendor/lk2nd` | Загрузчик lk2nd с board-id этого экземпляра |
| `vendor/pmbootstrap`, `vendor/lmdpdg` | Инструменты, которыми собирались образ и панель |
| `panel/` | Сгенерированные драйверы панелей, рабочая — AUO RM68200 |
| `firmware/` | NV и cfg Wi-Fi, снятые с телефона, плюс `wcnss-android-system/` — копия рабочей прошивки WCNSS |
| `stock/dtb-0.dts` | Декомпиляция стокового DTB |
| `images/` | Каталог для готовых образов. Сами `.img` в git не входят, назначение и суммы известных копий — `docs/FLASH.md`, `docs/SHA256SUMS` |
| `kernel/` | Конфиги r8 и r9. Тарбол исходников и apk-пакеты — локальные файлы сборки, в git их нет |
| `scripts/` | Сборка ядра и lk2nd, установка киоска, сервисы Wi-Fi/modem/audio (`build-kernel.sh`, `build-lk2nd.sh`, `z00e-kiosk-setup.sh`, `z00e-wcnss-fw.sh`, `z00e-modem-fw-link.sh`, `z00e-start-mss.sh`) |
| `apps/KugisKiosk/` | Киоск-приложение (Cage): метрики Strata + HTTP-проверки, два режима — native (Cairo) и web (EVA-UI). Конфиг — `~/.kugikiosk.yaml`. Подробности — его README |
| `experiments/` | Пробы SCM/WCNSS: исходники модулей и файлы `wcnss*.mdt` |
| `notes/compaction/` | Сжатая история сессии |
| `docs/` | Железо, прошивка, Wi-Fi, пины апстрима |
| `config/pmbootstrap.cfg` | Конфиг сборки, `aports` указывает на `vendor/pmaports` в этом каталоге |
| `AGENTS.md` | Правила для следующей сессии: что можно прошивать и чего не трогать |

Живая копия исходников по-прежнему в `/home/kugichka/src/z00ed-pmos`. Этот каталог хранит правки и скрипты сборки. Готовые образы, apk и тарбол ядра остаются на диске и в git не попадают.

## Состояние телефона

- Ядро, которое загружается: `Linux z00e 6.12.1-msm8916 #9`, сборка 22 октября 2026, clang 23.1.3. Пакет `linux-postmarketos-qcom-msm8916-6.12.1-r8` собирается скриптом `scripts/build-kernel.sh`; apk в репозиторий не кладётся.
- На диске телефона рядом лежит непроверенное ядро r9 как `/boot/vmlinuz.scm`. В загрузку по умолчанию оно не стоит.
- Экран: панель AUO RM68200, модуль `panel-asus-z00e-auo-rm68200`.
- Тач: FocalTech FT5x46, устройство ввода создаётся.
- Батарея: `pm8916-bms-vm` и таблица NVT 2400 мА·ч. Зарядный SMB358 на I2C намеренно не включён, линейная зарядка PMIC тоже выключена.
- Wi-Fi: чип WCN3620, `wlan0` работает. Рабочий набор — прошивка WCNSS из Android `system` (не modem/`msm-firmware-loader`, тот даёт `-22` на `PAS_INIT_IMAGE`). Bluetooth `hci0` тоже поднят. Телефон в домашней сети (`192.168.1.203` по DHCP) и имеет интернет через Wi-Fi. Подробности — `docs/WIFI.md`.
- Звук: карта ALSA `msm8916`, динамики через QDSP6 (MSS `4080000.remoteproc`); сервисы `z00e-modem-fw-link` и `z00e-start-mss`, рабочий DTB `images/msm8916-asus-z00e-audio.dtb`.
- UI: Cage-киоск (tinydm, autologin uid `10000`) запускает KugisKiosk (`~/apps/KugisKiosk/run.sh` через `/etc/cage-ui/10-kugikiosk.sh`). greetd выключен, Phosh стоит как откат.
- Recovery (раздел `mmcblk0p35`) не прошивался, TWRP на месте. Раздел system Android не трогался.

## Сборка

lk2nd:

```sh
make -C vendor/lk2nd -j4 TOOLCHAIN_PREFIX=arm-none-eabi- lk2nd-msm8916
```

Скрипт кладёт новый образ в `vendor/lk2nd/build-lk2nd-msm8916/lk2nd.img`. Копия, которая уже стоит в телефоне, локально называется `images/lk2nd.img` и в git не хранится.

Ядро собирается через pmbootstrap из Alpine, не системным clang хоста. Иначе модули initramfs не совпадут с ядром. Конфиг: `config/pmbootstrap.cfg` (там `aports` указывает на `vendor/pmaports`; в нём же остался устаревший `ui = phosh` — это конфиг исходной установки образа, киоск ставится поверх скриптом). На телефоне стоит система канала **Nura edge**. Киоск: `scripts/z00e-kiosk-setup.sh`, приложение — `apps/KugisKiosk/`.
