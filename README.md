# ARK-OS («Цифровой Ковчег»)

Офлайн-дистрибутив для восстановления инфраструктуры из того, что уцелело: один образ на любом x86_64 железе (от NUC до сервера с GPU), роль узла выбирается после загрузки, узлы собираются в k3s-кластер с общим доменом, SSO и панелью.

Статус: **скелет ARK-Core (слой 0)**. Ни разу не собирался и не загружался на железе, всё ниже нужно проверить первой сборкой.

## Слои

| Слой | Что | Где |
| --- | --- | --- |
| 0. ARK-Core | загрузочная флешка 32 ГБ: Debian 13, k3s, детект, мастер | этот репозиторий |
| 1. Паки ролей | OCI-образы и манифесты ролей | позже |
| 2. Контент-паки | знания, модели ИИ, карты, медиа, dev-зеркала, toolbox, docs, telecom | позже |
| 3. Данные узла | зашифрованный том на узле | позже |

Подробно: [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/OPEN-QUESTIONS.md](docs/OPEN-QUESTIONS.md).

## Сборка

Нужен Debian 13 (хост или привилегированный контейнер) и root.

```sh
sudo apt install live-build debootstrap squashfs-tools xorriso grub-pc-bin grub-efi-amd64-bin \
    gdisk dosfstools e2fsprogs mtools curl fdisk
sudo ./core/build.sh          # out/ark-core.iso, out/ark-core.img, out/SHA256SUMS
SKIP_DISK=1 ./core/build.sh   # только ISO, без loop-устройств
tests/qemu-smoke.sh out/ark-core.iso bios   # или uefi
```

### Сборка в CI (рекомендуется, в том числе если у тебя Windows)

`.github/workflows/build.yml`: тесты и shellcheck, затем сборка ISO в привилегированном контейнере Debian 13, сборка диска 32 ГБ на runner, сжатие (`.img.xz`), контрольные суммы, QEMU smoke (BIOS и UEFI, пока `continue-on-error`). Артефакт `ark-core` (ISO, `ark-core.img.xz`, `SHA256SUMS`) скачивается со страницы запуска во вкладке Actions. По тегу `v*` создаётся релиз. Для GitLab есть эквивалент в `.gitlab-ci.yml` (нужны runner с privileged и KVM).

### Запись на флешку и проверка из Windows

- Флешка: balenaEtcher или Rufus (режим DD) принимают `ark-core.img.xz` напрямую, распаковывать не нужно. Образ 32 ГБ, флешка должна быть не меньше.
- Проверка без железа: `ark-core.iso` в VirtualBox (включить EFI для UEFI-режима) или QEMU для Windows. Мастер открывается по адресу, который выведен на экране узла.

`tools/fetch-vendor.sh` скачивает k3s и airgap-образы, проверяет контрольные суммы и фиксирует версию в `tools/vendor.lock`.

## Структура

```
core/            конфиг live-build, хуки, файлы, попадающие в образ
  config/includes.chroot/usr/local/lib/ark/ark-detect   детект железа -> hw.json, labels.json
  config/includes.chroot/usr/local/bin/ark-wizard       мастер первой загрузки и страница статуса (web + tty1)
  config/includes.chroot/usr/local/bin/ark-{data,net,k3s,apply}   том данных, сеть, кластер, связка
  config/includes.chroot/etc/ark/roles.json             каталог ролей и аппаратные лимиты
grub/grub.cfg    меню загрузки (слоты A/B, toram, safe, clone)
tools/           fetch-vendor.sh, mkdisk.sh (сборка образа 32 ГБ)
tests/           unit-тесты логики ролей, QEMU smoke
```

## Что работает в скелете, чего нет

Есть:
- детект железа и labels узла, каталог из 18 ролей с аппаратными лимитами;
- мастер (токен с tty1, защита от перебора): кластер новый/присоединиться, диск данных (существующий или форматирование с подтверждением по имени диска и шифрованием LUKS2), роли; после настройки он же служит страницей статуса;
- `ark-data`: том данных Btrfs (zstd), опционально LUKS2, запасной вариант ARK-CFG на флешке, отказ форматировать загрузочный носитель и смонтированные диски;
- `ark-net`: клиент, если DHCP-сервер уже есть; на изолированном сегменте сам становится DHCP+DNS (192.168.10.0/24, зона `.lan`);
- `ark-k3s`: создание кластера (embedded etcd) или присоединение по коду `ARK1...`, labels ролей на узле, airgap-образы;
- `ark-apply`: связывает мастер с остальным (диск, сохранение настроек, запуск сети и k3s), на следующих загрузках узел поднимается сам;
- сборка ISO и диска A/B, меню GRUB, QEMU smoke, CI, 32 теста.

Проверено: юнит-тесты, живой прогон мастера по HTTP, shellcheck, форматирование и монтирование тома данных на loop-устройстве (без шифрования), `dnsmasq --test` для сгенерированного конфига.

Не проверено: LUKS-открытие (в песочнице нет device-mapper), запуск k3s, весь поток на настоящем железе и в QEMU, сама сборка live-build.

Нет (следующие этапы): механизм паков, развёртывание ролей (Helm/манифесты), автооткат слотов A/B, клонирование флешки, SSO, админ-панель и ingress.
