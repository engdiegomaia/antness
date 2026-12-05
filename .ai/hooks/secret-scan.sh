#!/usr/bin/env bash
# Scans staged files (or given files) for credentials that must never ship in an
# embedded image. Run as a pre-commit hook and in CI.
set -uo pipefail

files=("$@")
if [ ${#files[@]} -eq 0 ]; then
  mapfile -t files < <(git diff --cached --name-only --diff-filter=ACM 2>/dev/null)
fi
[ ${#files[@]} -gt 0 ] || exit 0

status=0
report() { echo "[SECRET] $1"; status=1; }

for f in "${files[@]}"; do
  [ -f "$f" ] || continue
  case "$f" in *.md|*/docs/*) continue ;; esac

  # Key material
  if grep -qE 'BEGIN (RSA|EC|OPENSSH|PGP|DSA|ENCRYPTED)? ?PRIVATE KEY' "$f"; then
    report "$f: private key material"
  fi

  # Common embedded credential patterns
  if grep -qiE '^\s*(CONFIG_[A-Z_]*(PSK|PASSWORD|PASSPHRASE|WIFI_PASSWORD)|.*wifi[_-]?pass)\s*=\s*"[^"]{4,}"' "$f"; then
    report "$f: Wi-Fi credential"
  fi
  if grep -qiE '(api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token)\s*[:=]\s*["'"'"'][A-Za-z0-9_\-]{16,}' "$f"; then
    report "$f: API key or token"
  fi
  if grep -qE 'root:[^*!:]{1,}:' "$f"; then
    report "$f: non-locked root password hash"
  fi

  # Yocto / Buildroot specific
  case "$f" in
    *local.conf|*.bb|*.bbappend|*defconfig|*sdkconfig*|*prj.conf)
      if grep -qE 'debug-tweaks|allow-empty-password|empty-root-password' "$f"; then
        report "$f: debug image feature — must not reach a production image"
      fi
      ;;
  esac

  # Containers
  case "$f" in
    Dockerfile*|*docker-compose*.yml|*.yaml)
      if grep -qiE '^\s*(ENV|ARG)?\s*[A-Z_]*(PASSWORD|TOKEN|SECRET|KEY)\s*[:=]\s*\S{8,}' "$f"; then
        report "$f: credential in container configuration"
      fi
      ;;
  esac
done

if [ $status -ne 0 ]; then
  cat >&2 <<'EOF'

Secrets must never be committed. Deleting the file does NOT remove it from git history.
Treat every finding as compromised: rotate the credential, then remove it from history.
See .ai/rules/shared/40-embedded-security.md.
EOF
fi
exit $status
