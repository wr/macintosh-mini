#!/bin/bash
# SPDX-FileCopyrightText: 2026 Wells Riley
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Print the full setup guide (uses web fonts), or pass --booklet to print
# two folded pack-ins per Letter sheet at actual size, duplex, long-edge flip.
set -euo pipefail
cd "$(dirname "$0")"
chrome=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
case "${1:-}" in
  "") html=setup-guide.html; pdf=macintosh-mini-setup-guide.pdf ;;
  --booklet) html=booklet/index.html; pdf=macintosh-mini-booklet-letter-two-up.pdf ;;
  *) echo "Usage: $0 [--booklet]" >&2; exit 2 ;;
esac
"$chrome" --headless=new --disable-gpu --no-pdf-header-footer --virtual-time-budget=20000 \
  --print-to-pdf="$PWD/$pdf" "file://$PWD/$html" 2>/dev/null
