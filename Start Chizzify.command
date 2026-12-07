#!/bin/bash
set -e
cd -- "$(dirname -- "$0")"
trap 'printf "\nSetup stopped. Read the message above.\n"; read -r -p "Press Enter to close."' ERR
usable() { "$1" -c 'import sys,struct;sys.exit(0 if sys.version_info >= (3,10) and struct.calcsize("P")==8 else 1)' >/dev/null 2>&1; }
PYTHON=''
for p in /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 /usr/bin/python3; do
  if [ -x "$p" ] && usable "$p"; then PYTHON="$p"; break; fi
done
if [ -z "$PYTHON" ]; then
  /usr/bin/osascript -e 'display dialog "Chizzify needs Python. Download the verified Python 3.14.10 installer from python.org? macOS will ask for your administrator password in this Terminal during installation." buttons {"Cancel", "Install Python"} default button "Install Python" cancel button "Cancel"' >/dev/null
  mkdir -p runtime/downloads
  pkg="$PWD/runtime/downloads/python-3.14.10-macos11.pkg"
  /usr/bin/curl --fail --location --proto '=https' --tlsv1.2 --output "$pkg" 'https://www.python.org/ftp/python/3.14.10/python-3.14.10-macos11.pkg'
  actual=$(/usr/bin/shasum -a 256 "$pkg" | /usr/bin/awk '{print $1}')
  if [ "$actual" != '286c7018aa2730f6747ca433dccdc2b31be45f078a9ea0ffa44d5f06368fd2d7' ]; then echo 'Python checksum mismatch. Nothing was installed.'; exit 1; fi
  /usr/sbin/pkgutil --check-signature "$pkg"
  /usr/sbin/pkgutil --check-signature "$pkg" | /usr/bin/grep -q 'Python Software Foundation'
  echo 'macOS needs approval to install Python. Type your Mac password if asked; it will not appear as you type.'
  sudo /usr/sbin/installer -pkg "$pkg" -target /
  PYTHON='/Library/Frameworks/Python.framework/Versions/3.14/bin/python3'
  if [ -f '/Applications/Python 3.14/Install Certificates.command' ]; then /bin/bash '/Applications/Python 3.14/Install Certificates.command'; fi
fi
"$PYTHON" start.py
