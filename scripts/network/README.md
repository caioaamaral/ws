# network

- **`claude-probe.sh`:** whether the current network lets Claude Code through, without calling Claude (no key, no
  prompt). It prints the network (interface, DNS, proxies, public IP), then for each endpoint Claude Code uses: DNS,
  TCP connect time, the TLS certificate's issuer and the HTTP answer. An unknown issuer means a proxy that inspects
  TLS; the API answers 401 to a request without a key when it is reachable. Exit 0 when it is. Run by hand, on a new
  network.

```sh
network/claude-probe.sh               # --no-public skips the public IP lookup
```
