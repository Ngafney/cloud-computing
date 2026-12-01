#!/usr/bin/env bash
# Build the frontend and copy it into web/dist, where the website Lambda serves it.
# Run this BEFORE `sam build` (works in AWS CloudShell, Linux and macOS):
#
#     bash scripts/build_web.sh
#     sam build
#     sam deploy
#
# It only touches local files. It does not talk to AWS.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND="$ROOT/frontend"
TARGET="$ROOT/web/dist"

if [ ! -f "$FRONTEND/package.json" ]; then
  echo "ERROR: $FRONTEND/package.json not found. Is the frontend in this checkout?" >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "ERROR: npm is not installed. Install Node.js 22.13 or newer first." >&2
  exit 1
fi
# pdfjs-dist needs Node 22.13+. CloudShell may ship an older Node.
if ! node -e 'const [a,b]=process.versions.node.split(".").map(Number);process.exit(a>22||(a===22&&b>=13)?0:1)'; then
  echo "ERROR: Node $(node --version) is too old; Node 22.13 or newer is needed." >&2
  echo "In CloudShell, install it for this session with:" >&2
  echo "  curl -fsSL https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash && . ~/.nvm/nvm.sh && nvm install 22" >&2
  echo "then run this script again." >&2
  exit 1
fi

# CloudShell has only 1 GB: drop the previous `sam build` output (rebuilt next anyway)
# and caches before npm needs the space.
if [ "${KEEP_NODE_MODULES:-0}" != "1" ]; then
  rm -rf "$ROOT/.aws-sam" "$HOME/.npm/_cacache" "$HOME/.cache/pip"
fi

cd "$FRONTEND"
echo "==> Installing frontend dependencies (npm ci)"
npm ci
echo "==> Building the frontend (npm run build)"
npm run build

if [ ! -f "$FRONTEND/dist/index.html" ]; then
  echo "ERROR: the build did not produce frontend/dist/index.html" >&2
  exit 1
fi

echo "==> Copying frontend/dist to web/dist"
rm -rf "$TARGET"
mkdir -p "$TARGET"
cp -R "$FRONTEND/dist/." "$TARGET/"

# One Lambda response can carry about 4 MB, so warn about files that are too big to serve.
BIG="$(find "$TARGET" -type f -size +4000k -print || true)"
if [ -n "$BIG" ]; then
  echo "WARNING: these files are larger than 4 MB and cannot be served by the website function:" >&2
  echo "$BIG" >&2
fi

# Free disk space: CloudShell has only 1 GB, and `sam build` needs room next.
# Set KEEP_NODE_MODULES=1 to skip this (e.g. on your own computer).
if [ "${KEEP_NODE_MODULES:-0}" != "1" ]; then
  echo "==> Removing frontend/node_modules, frontend/dist and the npm cache to free disk space"
  rm -rf "$FRONTEND/node_modules" "$FRONTEND/dist" "$HOME/.npm/_cacache"
fi

echo "==> Done: $(find "$TARGET" -type f | wc -l | tr -d ' ') files in web/dist ($(du -sh "$TARGET" | cut -f1))"
echo "Next: sam build && sam deploy"
