#!/bin/bash

# === ПЕРЕМЕННЫЕ ===
APP_NAME="pkgi-desktop"

# Каталог сборки
BUILD_DIR="./bin"

# === Сборка бинарника из python-скрипта
echo "📦 Сборка бинарника из python-скрипта в каталоге $BUILD_DIR ..."

python3 -m nuitka --mode=onefile --enable-plugin=pyqt5 --output-dir=$BUILD_DIR $APP_NAME.py
# удаление каталогов сборки
find $BUILD_DIR -maxdepth 1 -type d -name "$APP_NAME.*" -exec rm -r {} +
