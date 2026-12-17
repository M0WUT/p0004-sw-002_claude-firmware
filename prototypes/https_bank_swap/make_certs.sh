#!/bin/sh
# PROTOTYPE (issue #93): a throwaway CA and server certificates for the bench, in bench/
# (not committed). good.pem is ECDSA with the rig's address; the others must be refused.
set -e
cd "$(dirname "$0")" && mkdir -p bench && cd bench
IP=${1:-10.42.0.1}
openssl req -x509 -newkey rsa:4096 -nodes -keyout ca.key -out ca.pem -days 3650 -subj "/CN=GTE bench test CA" -addext basicConstraints=critical,CA:TRUE 2>/dev/null
openssl req -x509 -newkey rsa:2048 -nodes -keyout other.key -out other.pem -days 3650 -subj "/CN=Untrusted CA" 2>/dev/null
leaf() { # name san ca options...
  name=$1 san=$2 ca=$3; shift 3
  openssl req -newkey rsa:2048 -nodes -keyout "$name.key" -out "$name.csr" -subj "/CN=$name" 2>/dev/null
  printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\n' "$san" > ext
  openssl x509 -req -in "$name.csr" -CA "$ca.pem" -CAkey "$ca.key" -CAcreateserial -extfile ext -out "$name.crt" "$@" 2>/dev/null
  cat "$name.crt" "$name.key" > "$name.pem.srv"
}
leaf good "DNS:ntp.gte.test,IP:$IP" ca -days 365
leaf untrusted "DNS:ntp.gte.test,IP:$IP" other -days 365
leaf wrongname "DNS:example.com" ca -days 365
leaf expired "DNS:ntp.gte.test,IP:$IP" ca -not_before 20250101000000Z -not_after 20250201000000Z
ls
