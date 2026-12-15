#!/bin/sh
# Prints the current public link (service `tunnel`). A quick tunnel gets a new address on every restart.
cd "$(dirname "$0")"
if [ -z "$(docker compose ps -q tunnel 2>/dev/null)" ]; then
  echo "The public link is off: put COMPOSE_PROFILES=tunnel into .env and run ./start.sh"
  exit 1
fi
url=$(docker compose logs tunnel 2>&1 | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | tail -n 1)
if [ -n "$url" ]; then
  echo "Public link: $url"
elif docker compose logs tunnel 2>&1 | grep -q 'Registered tunnel connection'; then
  echo "A named tunnel is running: the link is the address set up in Cloudflare."
else
  echo "The tunnel is starting or cannot reach Cloudflare. Wait a minute and run this again;"
  echo "if it does not help: docker compose restart tunnel"
  exit 1
fi
