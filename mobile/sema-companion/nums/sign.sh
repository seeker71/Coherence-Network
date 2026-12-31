#!/usr/bin/env bash
# sign.sh KEYSTORE FILE : writes FILE.sig, signed with the app's key, and checks it against the certificate.
set -euo pipefail
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT; chmod 700 "$work"
keytool -importkeystore -noprompt -srckeystore "$1" -srcstorepass android -srcalias androiddebugkey \
  -destkeystore "$work/key.p12" -deststoretype PKCS12 -deststorepass android 2> /dev/null
openssl pkcs12 -in "$work/key.p12" -passin pass:android -nocerts -nodes -out "$work/key.pem" 2> /dev/null
openssl pkcs12 -in "$work/key.p12" -passin pass:android -nokeys -out "$work/cert.pem" 2> /dev/null
openssl x509 -in "$work/cert.pem" -noout -pubkey > "$work/public.pem"
openssl dgst -sha256 -sign "$work/key.pem" -out "$2.sig" "$2"
openssl dgst -sha256 -verify "$work/public.pem" -signature "$2.sig" "$2"
