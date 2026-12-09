#!/usr/bin/env bash
# Build dist/ip_geo_locator.pyz on Linux: check Python, run tests, pack, copy files.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

step() { echo; echo "==> $*"; }
fail() { echo "ПОМИЛКА: $*" >&2; exit 1; }

step "1/5 Перевірка Python 3.8+"
command -v python3 >/dev/null 2>&1 || fail "python3 не знайдено. Встановіть Python 3.8 або новіший."
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
  || fail "Потрібен Python 3.8+, знайдено $(python3 --version 2>&1)"
echo "$(python3 --version)"

step "2/5 Тести"
python3 -m unittest discover -s tests || fail "тести не пройшли"

step "3/5 Збірка dist/ip_geo_locator.pyz"
rm -rf dist
python3 scripts/build_pyz.py dist/ip_geo_locator.pyz || fail "не вдалося зібрати .pyz"

step "4/5 Копіювання config.ini, keys.example.ini, data/, examples/"
cp config.ini keys.example.ini dist/
cp -r data examples dist/

step "5/5 Робимо .pyz виконуваним"
chmod +x dist/ip_geo_locator.pyz

echo
echo "Готово. Запуск:"
echo "  cd dist && ./ip_geo_locator.pyz examples/ips.txt"
