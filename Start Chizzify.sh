#!/bin/sh
set -e
trap 'result=$?; if [ "$result" -ne 0 ]; then printf "\nSetup stopped. Read the message above. Press Enter to close.\n"; read -r answer || :; fi' EXIT
cd -- "$(dirname -- "$0")"
usable() { command -v python3 >/dev/null 2>&1 && python3 -c 'import sys,struct;sys.exit(0 if sys.version_info >= (3,10) and struct.calcsize("P")==8 else 1)' >/dev/null 2>&1; }
if ! usable || ! python3 -c 'import venv,ensurepip' >/dev/null 2>&1; then
  printf '%s\n' 'Chizzify needs Python 3.10+ (64-bit) and its venv support. Install missing Python support using your Linux package manager?' 'You may be asked for your administrator password. Type y to continue:'
  read -r answer
  case "$answer" in y|Y|yes|YES) ;; *) echo 'Cancelled. Nothing was installed.'; exit 1;; esac
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-venv python3-pip ca-certificates
  elif command -v dnf >/dev/null 2>&1; then
    sudo dnf install -y python3 python3-pip ca-certificates
  elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed python python-pip ca-certificates
  elif command -v zypper >/dev/null 2>&1; then
    sudo zypper install -y python3 python3-pip ca-certificates
  else
    echo 'No supported package manager found. This bootstrap supports apt, dnf, pacman and zypper.'; exit 1
  fi
fi
if ! usable; then echo 'A usable 64-bit Python 3.10+ was not found after installation.'; exit 1; fi
python3 start.py
