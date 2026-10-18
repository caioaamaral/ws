#!/usr/bin/env bash
# Probes whether the current network lets Claude through, without calling Claude: no API key, no prompt.
#
# Usage: network/claude-probe.sh [--no-public] [--timeout SECONDS]
#   --no-public        do not ask Cloudflare's trace endpoint for the public IP and country
#   --timeout SECONDS  per-request timeout (default 8)
# Prints the network (interface, Wi-Fi, IPs, DNS, proxies, public IP and country), then for each endpoint Claude
# Code uses: DNS, TCP connect time, TLS certificate issuer (an unknown issuer means a proxy inspecting TLS) and the
# HTTP answer. The API answers 401 to a request without a key when it is reachable. Exit 0 when the API is reachable.
set -uo pipefail

public=true timeout=8
while [[ $# -gt 0 ]]; do
  case $1 in
    --no-public) public=false ;;
    --timeout) timeout=$2; shift ;;
    -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "claude-probe: unknown option $1 (see --help)" >&2; exit 2 ;;
  esac
  shift
done

row() { printf '  %-18s %s\n' "$1" "$2"; }

echo "Network"
iface=$(ip route show default 2>/dev/null | awk '{print $5; exit}')
row interface "${iface:-none (no default route)}"
row gateway "$(ip route show default 2>/dev/null | awk '{print $3; exit}')"
row "local IP" "$( [[ -n $iface ]] && ip -4 -o addr show "$iface" | awk '{print $4}' | head -1)"
ssid=$(nmcli -t -f active,ssid dev wifi 2>/dev/null | awk -F: '$1 == "yes" {print $2; exit}')
row wifi "${ssid:-none}"
dns=$(resolvectl dns "$iface" 2>/dev/null | sed 's/.*: *//' | tr -s ' ' | head -1)
[[ -n $dns ]] || dns=$(awk '/^nameserver/ {print $2}' /etc/resolv.conf | tr '\n' ' ')
row DNS "${dns:-unknown}"
proxies=$(env | grep -iE '^(https?|all|no)_proxy=' | tr '\n' ' ')
row proxy "${proxies:-none in the environment}"
if $public; then
  trace=$(curl -s --max-time "$timeout" https://www.cloudflare.com/cdn-cgi/trace 2>/dev/null)
  ip=$(sed -n 's/^ip=//p' <<<"$trace"); loc=$(sed -n 's/^loc=//p' <<<"$trace"); colo=$(sed -n 's/^colo=//p' <<<"$trace")
  row "public IP" "${ip:-unreachable}${loc:+ (country $loc, Cloudflare $colo)}"
fi

echo
echo "Endpoints"
printf '  %-24s %-6s %-9s %-34s %s\n' host dns connect "tls issuer" http
api_ok=false
for spec in "api.anthropic.com POST /v1/messages" "claude.ai GET /" "console.anthropic.com GET /"; do
  read -r host method path <<<"$spec"
  addr=$(getent ahostsv4 "$host" | awk '{print $1; exit}')
  if [[ -z $addr ]]; then
    printf '  %-24s %-6s\n' "$host" "FAIL"; continue
  fi
  headers=$(curl -s -o /dev/null -D - -X "$method" --max-time "$timeout" -w 'probe: %{http_code} %{time_connect}\n' \
    -H 'content-type: application/json' "https://$host$path" 2>/dev/null)
  out=$(sed -n 's/^probe: //p' <<<"$headers")
  code=${out%% *} connect=${out##* }
  challenge=$(grep -i '^cf-mitigated: *challenge' <<<"$headers")
  issuer=$(echo | timeout "$timeout" openssl s_client -connect "$host:443" -servername "$host" 2>/dev/null \
    | openssl x509 -noout -issuer 2>/dev/null | sed -n 's/.*O *= *\([^,]*\).*/\1/p')
  case $code in
    000) verdict="no answer (blocked or timeout)" ;;
    401) verdict="401: reachable, asks for a key" ;;
    403) if [[ -n $challenge ]]; then verdict="403: reachable (Cloudflare bot check, a browser passes it)"
         else verdict="403: refused (region or firewall)"; fi ;;
    407) verdict="407: a proxy wants credentials" ;;
    2??|3??) verdict="$code: reachable" ;;
    *) verdict="$code" ;;
  esac
  [[ $host == api.anthropic.com && ($code == 401 || $code == 400) ]] && api_ok=true
  case $issuer in
    ""|"Google Trust Services"|"Let's Encrypt"|"Cloudflare, Inc."|"DigiCert Inc"|"Amazon") ;;
    *) issuer="$issuer (unexpected: TLS inspection?)" ;;
  esac
  printf '  %-24s %-6s %-9s %-34s %s\n' "$host" ok "$(awk -v t="$connect" 'BEGIN {printf "%d ms", t * 1000}')" \
    "${issuer:-none}" "$verdict"
done

echo
if $api_ok; then
  echo "Verdict: the Claude API is reachable from this network."
  exit 0
fi
echo "Verdict: the Claude API is NOT reachable from this network (see the api.anthropic.com row)."
exit 1
