# Правила работы с этим телефоном

Устройство одно: ASUS Zenfone 2 Laser ZE500KL (`ASUS_Z00ED`, плата `ASUS_Z00E_2`). Это не Z00L и не Z00T. Чужие платы, GPIO и регуляторы оттуда не копировать.

Сейчас на нём Linux: **Nura edge** (Alpine/postmarketOS), hostname `z00e`, ядро `6.12.1-msm8916 #9`, UI — **Cage-киоск через tinydm** (KugisKiosk, Wayland `wayland-0`, без XWayland). Phosh установлен и может быть откатом. Экран 720×1280. Пользователь сессии `user` (uid `10000`).

## Как попасть на устройство

- **Сначала SSH по сети, не USB**: телефон в локальной сети по Wi-Fi, `ssh user@192.168.1.203`, пароль `1234` (sudo тем же). Этот путь работает из любой машины в той же сети и не требует кабеля и режима USB. Не пытаться лезть по USB, пока сетевой SSH не оказался недоступен. Если адрес перестал отвечать (DHCP-аренда, телефон перезагрузился), проверить подключение к Wi-Fi на телефоне и переходить к fallback ниже; адрес мог смениться.
- USB — только fallback (нет сети / телефон не в Wi-Fi / нужно до загрузчика). Порядок внутри fallback: ADB, когда телефон ещё на Android — `adb -s 138f09fb`; другие устройства по ADB не трогать.
- Linux по USB-сети (fallback, если SSH до `192.168.1.203` не отвечает): телефон `172.16.42.1`, хост `172.16.42.2`. Имя интерфейса `enx…` меняется каждый раз. Логин `user`, пароль `1234`, sudo тем же паролем. `dmesg` только через sudo.
- Пинг на `172.16.42.1` без привязки к USB-интерфейсу уходит в VPN `happ-xray`. Проверять `ip route get 172.16.42.1` и пинговать с `-I enx…` / `-b 172.16.42.2` у SSH.
- USB-гаджет Linux раньше был `18d1:d001`. На текущей Nura в режиме tethering/NCM встречается `1d6b:0103` (Linux Foundation NCM) и интерфейс `enx…`. Fastboot — `18d1:d00d`. Ни `18d1:d001`, ни `1d6b:0103` не считать fastboot.
- В UI USB есть режимы вроде Developer / tethering; для сети нужен **data-кабель**. Зарядный-only в `lsusb` телефона не показывает. После смены режима полезно переткнуть кабель.
- NetworkManager на хосте часто вешает на `enx…` только link-local `169.254…/16` (`ipv4.method=link-local`). Тогда вручную: `ip addr add 172.16.42.2/24 dev enx…`. На телефоне адрес `usb0` = `172.16.42.1/16`.
- У телефона есть интернет через Wi-Fi (`wlan0`, default через роутер) — `apk`/`npm` работают напрямую. Если Wi-Fi нет и телефон только по USB: на хосте IP forward + MASQUERADE с `172.16.42.0/24` в uplink, на телефоне `ip route replace default via 172.16.42.2` и DNS через `resolvectl dns usb0 1.1.1.1`.
- GUI с SSH: `XDG_RUNTIME_DIR=/run/user/10000`, `WAYLAND_DISPLAY=wayland-0`, `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/10000/bus`. Под Cage нет XWayland, `DISPLAY` не использовать. Скриншот: `grim`.

## Два разных fastboot

| Кто | Серийник | `getvar product` |
| --- | --- | --- |
| Стоковый aboot | `G2AZCY07A029` | `MSM8916` |
| lk2nd | `138f09fb` | `lk2nd-msm8916` |

Перед любой записью прочитать серийник и product. `fastboot getvar` по неверному серийнику зависает: такие процессы убивать до настоящей прошивки.

`reboot bootloader` из Linux попадает в стоковый aboot, не в lk2nd. При холодном включении с зажатой кнопкой: **Vol Up → fastboot**, **Vol Down → TWRP** (recovery `mmcblk0p35`). Без кнопок — обычная загрузка Linux через lk2nd/extlinux. У lk2nd нет таймаута extlinux: неизвестные строки пропускаются, сразу грузится метка `default`.

## Что нельзя прошивать

- Из стокового aboot нельзя делать `fastboot flash boot` образом Linux. Это затирает lk2nd, потому что он лежит в первых 512 КиБ раздела boot, а Linux — сразу за ним.
- `fastboot boot` из стокового aboot допустим только для образа, в чьём DTB есть `qcom,msm-id` и `qcom,board-id` этого аппарата. Готовый такой образ, если он собран локально: `images/boot-z00e-bms-ids.img` (в git не хранится, сумма в `docs/SHA256SUMS`). Он грузит рабочее ядро в память и раздел не пишет.
- Recovery не прошивать. TWRP нужен для отката на Android.
- `images/boot-lineage.img` — локальная копия старого Android-ядра, в git её нет. Она снимает lk2nd. Не писать её, пока об этом прямо не попросили.
- Раздел system не трогать.
- Не включать зарядку `qcom,pm8916-lbc`: стоковая схема её запрещает, драйвер при пробе пишет CHG_EN. SMB358 тоже не включать без отдельной задачи: драйвер переписывает регистры зарядки.

## Как обновляется уже стоящая система

Грузится extlinux с раздела boot: `/boot/vmlinuz`, `/boot/msm8916-asus-z00e.dtb`, `/boot/initramfs`. Образ Android внутри раздела boot при этом не используется. Новое ядро класть отдельным файлом и менять метку `default` только после того, как оно само подняло USB.

Модули initramfs и `/lib/modules/6.12.1-msm8916` собраны вместе с ядром `#9` (clang 23.1.3). `CONFIG_MODVERSIONS` выключен, `CONFIG_MODULE_ALLOW_BTF_MISMATCH` тоже. Чужое ядро с тем же `uname -r`, но другой сборкой BTF, эти модули не примет, и initramfs не поднимет USB-гаджет. Ядро r9 так и осталось непроверенным: USB не появился, pstore пуст, ramoops в дереве нет.

## Wi-Fi

Рабочий набор — **Android `system` `/etc/firmware/wcnss.*`**, не modem/`msm-firmware-loader`. Modem-сборка даёт `PAS_INIT_IMAGE` `-22`. На устройстве: файлы в `/usr/lib/firmware/wcnss.*` + `z00e-wcnss-fw.service` (очищает `firmware_class.path`). Копия в репо: `firmware/wcnss-android-system/`.

`wcnss_mem` в DTB: `0x8bd00000` (после `mpss`), не `0x8b6…` — иначе пересечение с модемом для аудио. Не повторять `lowbounce` / `mem_setup` по RAM Linux. Подробности — `docs/WIFI.md`.

## Аудио / динамики

Нужен **QDSP6 через MSS** (`msm8916-modem-qdsp6.dtsi` в DTS). Без запущенного `4080000.remoteproc` карты ALSA нет. На устройстве: `z00e-modem-fw-link.service` (линки `mba.mbn`/`modem.*` из раздела modem в `/lib/firmware`) и `z00e-start-mss.service`. Скрипты в репо: `scripts/z00e-modem-fw-link.sh`, `scripts/z00e-start-mss.sh`. Рабочий DTB: `images/msm8916-asus-z00e-audio.dtb` (на телефоне `/boot/msm8916-asus-z00e.dtb`). Pulse: профиль `HiFi (Mic1, Speaker)`.

## Киоск (Cage) вместо Phosh

Стоит и активен (проверено на устройстве): **`postmarketos-ui-cage` + `tinydm`** (autologin uid `10000`, greetd выключен), без пароля и без OSK. Сессия: `/usr/share/wayland-sessions/cage-ui.desktop` → `/usr/share/cage-ui/cage-ui-session.sh`. Команда киоска: `/etc/cage-ui/10-kugikiosk.sh` → `CAGE_UI_COMMAND=/home/user/apps/KugisKiosk/run.sh`. Установка: `scripts/z00e-kiosk-setup.sh`.

Откат на Phosh: `tinydm-set-session -s /usr/share/wayland-sessions/phosh.desktop`, `systemctl unmask/enable greetd`, `disable tinydm`, reboot.

Wi‑Fi после смены UI: соединения NetworkManager должны быть **system** (`connection.permissions` пустой), иначе без графической сессии `wlan0` не поднимется.

## Графика и приложения

- GPU — Adreno 306 (**Freedreno GLES/EGL**, renderer `FD307`). **Vulkan на железе нет** (Turnip только a6xx+).
- Киоск-апп: `apps/KugisKiosk/` → `~/apps/KugisKiosk/`. Конфиг `~/.kugikiosk.yaml`, контент из `~/.kugikiosk.sh` (строка в `[...]` = border).
- Strata-метрики: строка `STRATA:<dotted.path>` в выхлопе `~/.kugikiosk.sh` заменяется на `<path>: <value>` из JSON-фида `metrics_url` (дефолт `http://192.168.1.241:8080/metrics`, ключи `metrics_url` / `metrics_interval_seconds` / `metrics_timeout_seconds`). Фид опрашивается фоновым потоком, последний успешный ответ кэшируется в памяти. Несколько метрик в одной строке — через пробел, префикс `STRATA:` можно повторять: `STRATA:live.state STRATA:live.phase` (разделитель на экране — два пробела). Строка с текстом вокруг `STRATA:` — формат-шаблон: токен заменяется только значением, остальной текст как есть: `echo "State: STRATA:live.state; Phase: STRATA:live.phase"` → `State: idle; Phase: prefill`. Путь обрывается на пробеле, `,`/`;` или следующем `STRATA:`; одиночная строка `STRATA:<path>` по-прежнему рендерит `<path>: <value>`.
- Графики: `STRATA_GRAPH:<dotted.path>[:min=<f>[:max=<f>[:unit=<s>[:height=<px>]]]]` рисует лайн-чарт массива (например `history.gpu_util`; null'ы разрывают линию). min/max — границы Y (нет = автомасштаб), unit — единица в подписи, height — высота в px (нет = auto). `STRATA_GRAPH_DUAL:1:<path>:opts:2:<path>:opts` — два графика в строке по половине ширины; путь после маркера слота собирается из не-key чанков (работает и `history:tok_s`).
- Колонки: строка `COLS:<n>` переводит последующие блок-заголовки `[...]` с их контентом в n колонок (панельки экономят вертикаль); `COLS:1`/`COLS:0` — обратно в обычную стопку. Пустые строки в колонках пропускаются; графики всегда на всю ширину и разрывают группировку. Зазор между колонками — конфиг `column_gap` (по умолчанию 12), отступ текста внутри рамки — `padding`.
- Старый `apps/hello-skia/` — демо; не используется Cage.

## Сборка

Ядро для прошивки собирать pmbootstrap/Alpine clang. Системный clang Debian (19) даёт несовместимые модули. Команда, которой собирался пакет: `pmbootstrap -j2 build linux-postmarketos-qcom-msm8916`.

Пакеты на телефоне — через `apk` (edge/Nura mirrors). Node: `apk add nodejs npm`. Нативная `skia-canvas` тянет prebuild `@skia-canvas/linux-arm64-musl`.