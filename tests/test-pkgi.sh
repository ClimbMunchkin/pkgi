#!/usr/bin/env bash
# test-pkgi.sh — регрессионные тесты для pkgi
# Использование: ./test-pkgi.sh [путь-к-pkgi]
set -uo pipefail

# Автоопределение пути к pkgi, если аргумент не передан:
# тест лежит в tests/, pkgi — в корне репозитория.
SCRIPT="${1:-$(dirname "$0")/../pkgi}"
if [[ ! -x "$SCRIPT" ]]; then
    echo "❌ Не найден исполняемый файл: $SCRIPT" >&2
    exit 2
fi

# Доступность менеджеров (для CI, где snap/flatpak может отсутствовать)
HAS_SNAP=0
HAS_FLATPAK=0
command -v snap    >/dev/null 2>&1 && HAS_SNAP=1
command -v flatpak >/dev/null 2>&1 && HAS_FLATPAK=1

PASS=0
FAIL=0
SKIP=0

pass() { echo "  ✔ $1"; ((PASS++)); }
fail() { echo "  ✖ $1"; ((FAIL++)); }
skip() { echo "  ⊘ $1 (skip)"; ((SKIP++)); }

# check_rc "описание" "ожидаемый_код" команда...
check_rc() {
    local desc="$1"; local expected="$2"; shift 2
    local out; out=$("$@" 2>&1); local rc=$?
    if [[ $rc -eq $expected ]]; then
        pass "$desc (rc=$rc)"
    else
        fail "$desc (ожидался rc=$expected, получен $rc)"
        echo "     вывод: ${out:0:200}"
    fi
}

# check_out "описание" "regex" команда...
check_out() {
    local desc="$1"; local pattern="$2"; shift 2
    local out; out=$("$@" 2>&1)
    if grep -qE "$pattern" <<< "$out"; then
        pass "$desc"
    else
        fail "$desc (не найдено: $pattern)"
        echo "     вывод: ${out:0:200}"
    fi
}

# check_no_out "описание" "regex" команда...
check_no_out() {
    local desc="$1"; local pattern="$2"; shift 2
    local out; out=$("$@" 2>&1)
    if grep -qE "$pattern" <<< "$out"; then
        fail "$desc (неожиданно найдено: $pattern)"
        echo "     вывод: ${out:0:200}"
    else
        pass "$desc"
    fi
}

# check_streams "описание" команда...
# Проверяет, что спиннер/итоги идут в stderr, а данные — в stdout.
check_streams() {
    local desc="$1"; shift
    local out err
    out=$("$@" 2>/dev/null)
    err=$("$@" 2>&1 1>/dev/null)
    if grep -qE 'Поиск в|найдено:' <<< "$err" && ! grep -qE 'Поиск в|найдено:' <<< "$out"; then
        pass "$desc"
    else
        fail "$desc (спиннер/итоги должны быть в stderr, данные — в stdout)"
    fi
}

echo "═══ pkgi: регрессионные тесты ═══"
echo "Скрипт: $SCRIPT"
echo "Snap: $([[ $HAS_SNAP -eq 1 ]] && echo да || echo нет), Flatpak: $([[ $HAS_FLATPAK -eq 1 ]] && echo да || echo нет)"
echo

# ─── 1. CLI-гигиена ─────────────────────────────────────────
echo "── CLI-гигиена ──"
check_rc  "-h возвращает 0"            0  "$SCRIPT" -h
check_rc  "--help возвращает 0"        0  "$SCRIPT" --help
check_rc  "нет аргументов → 1"         1  "$SCRIPT"
check_rc  "неизвестная опция → 2"      2  "$SCRIPT" -x firefox
check_rc  "пустое имя → 1"             1  "$SCRIPT" ""
check_out "-h печатает справку"        'Использование:' "$SCRIPT" -h
check_out "неизвестная опция → сообщение" 'Неизвестная опция' "$SCRIPT" -x firefox

# ─── 2. Поиск: точное совпадение ────────────────────────────
echo
echo "── Точное совпадение ──"
check_rc  "bash: точное совпадение → 0"        0  "$SCRIPT" bash
check_out "bash: показан как установленный"    '✅ APT \(установлен' "$SCRIPT" bash
check_out "bash: есть команда удаления"        'Удалить: sudo apt remove' "$SCRIPT" bash
check_no_out "bash: вопрос про похожие не задаётся" 'Показать похожие' "$SCRIPT" bash

# ─── 3. Поиск: только available ─────────────────────────────
echo
echo "── Только available ──"

if dpkg-query -W -f='${Status}' cowsay 2>/dev/null | grep -q "install ok installed"; then
    skip "cowsay установлен — тест available пропущен"
else
    # Передаём N через stdin, чтобы read не ждал ввода.
    # Приглашение «Показать похожие?» (read -p) при пайпе может не печататься —
    # это нормально для bash, поэтому его не проверяем.
    out=$(printf 'N\n' | "$SCRIPT" cowsay 2>&1); rc=$?
    if [[ $rc -eq 0 ]]; then
        pass "cowsay: available → 0 (при N) (rc=$rc)"
    else
        fail "cowsay: available → 0 (при N) (ожидался rc=0, получен $rc)"
        echo "     вывод: ${out:0:200}"
    fi
    if grep -qE '📦 APT \(доступен\): cowsay' <<< "$out"; then
        pass "cowsay: показан как доступный"
    else
        fail "cowsay: показан как доступный"
    fi
    if grep -qE 'Установить: sudo apt install cowsay' <<< "$out"; then
        pass "cowsay: есть команда установки"
    else
        fail "cowsay: есть команда установки"
    fi
fi

# ─── 4. Поиск: похожие ──────────────────────────────────────
echo
echo "── Похожие ──"
check_rc  "telegram: точных нет → 0 (похожие)" 0 "$SCRIPT" telegram
check_out "telegram: есть блок похожих"        '\(похожие\) — найдено:' "$SCRIPT" telegram
check_out "telegram: есть строка похожего APT" '🔎 APT \(похожий\)' "$SCRIPT" telegram

if [[ $HAS_SNAP -eq 1 ]]; then
    check_out "telegram: есть строка похожего SNAP" '🔎 SNAP \(похожий\)' "$SCRIPT" telegram
else
    skip "snap недоступен — тест SNAP-похожих пропущен"
fi

# ─── 5. Ничего не найдено ───────────────────────────────────
echo
echo "── Ничего не найдено ──"
check_rc  "несуществующий пакет → 1"  1  "$SCRIPT" qqqzzzxxxnonexistent123
check_out "несуществующий: сообщение" '❌ Ничего не найдено' "$SCRIPT" qqqzzzxxxnonexistent123

# ─── 6. Флаг -s ─────────────────────────────────────────────
echo
echo "── Флаг -s ──"
check_rc  "-s firefox → 0"             0  "$SCRIPT" -s firefox
check_out "-s firefox: есть похожие"   '\(похожие\) — найдено:' "$SCRIPT" -s firefox
check_no_out "-s firefox: вопрос не задаётся" 'Показать похожие' "$SCRIPT" -s firefox

check_rc  "-s несуществующий → 1"      1  "$SCRIPT" -s qqqzzzxxxnonexistent123

# ─── 7. Transitional (если есть firefox) ───────────────────
echo
echo "── Transitional ──"
if dpkg-query -W -f='${Status}' firefox 2>/dev/null | grep -q "install ok installed" \
   && apt-cache show firefox 2>/dev/null | grep -qiE '^(Section: (oldlibs|metapackages)|Description-en:.*transitional)'; then
    check_out "firefox: помечен как transitional" 'переходный пакет' "$SCRIPT" firefox
    check_out "firefox: есть подсказка про реальный пакет" '(ℹ|⚠) Это transitional' "$SCRIPT" firefox
else
    skip "firefox не установлен или не transitional — тест пропущен"
fi

# ─── 8. Потоки stdout/stderr ────────────────────────────────
echo
echo "── Потоки stdout/stderr ──"
check_streams "спиннер и итоги идут в stderr, данные — в stdout" "$SCRIPT" bash

# ─── 9. Граничные случаи ────────────────────────────────────
echo
echo "── Граничные случаи ──"

# Имя с пробелом: скрипт не падает; код возврата зависит от того,
# нашлись ли похожие (snap find ищет по словам).
check_rc  "имя с пробелом: не падает (0 или 1)" 0 \
    bash -c "'$SCRIPT' 'some package' >/dev/null 2>&1; rc=\$?; [[ \$rc -eq 0 || \$rc -eq 1 ]]"
check_rc  "имя со спецсимволами → 1"   1  "$SCRIPT" 'foo;rm -rf /'

# Короткое имя (2 символа): похожие не ищутся ([[ ${#NAME} -lt 3 ]] && return).
check_no_out "короткое имя: похожие не ищутся" '\(похожие\) — найдено:' "$SCRIPT" ab

check_rc  "-- и имя с дефисом → 1"     1  "$SCRIPT" -- -weird-name

# ─── Итог ───────────────────────────────────────────────────
echo
echo "═══ Итог ═══"
echo "Пройдено: $PASS"
echo "Провалено: $FAIL"
echo "Пропущено: $SKIP"
echo
if [[ $FAIL -gt 0 ]]; then
    exit 1
fi
exit 0