# Production deployment

RepoMentor uses one API process and a bounded set of child workers. On a Linux host with systemd and cgroup v2, the API and workers run under a dedicated service account with filesystem restrictions, no Linux capabilities, and no privilege escalation. The service sets aggregate limits of two CPUs, 3 GiB memory with no additional swap, 112 tasks, and a 64 MiB non-executable temporary filesystem. One worker is enabled. Hosted interpretation and model inference are disabled by default. [systemd resource controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) · [systemd execution controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)

## Provision and start

Use Git, Python 3.10, and Node 22. Provision a dedicated mounted filesystem of at most 12 GiB at `/srv/repomentor-data` and configure its persistent mount. The systemd unit requires a mount point and the app checks its capacity before touching the store. Build each release in its own directory under `/opt/repomentor/releases`, with the final source tree and virtual environment in that directory. Run the build as a separate deployment user, and grant the service account read access to the installed release and write access to the data mount.

```sh
# Run from the versioned release directory.
python3.10 -m venv .venv
.venv/bin/python -m pip install -c constraints-langchain.txt '.[web,clang]'
.venv/bin/python -m pip check
npm --prefix apps/web ci
npm --prefix apps/web run build

getent passwd repomentor >/dev/null || sudo useradd --system --user-group --no-create-home --shell /usr/sbin/nologin repomentor
mountpoint -q /srv/repomentor-data && sudo chown repomentor:repomentor /srv/repomentor-data
sudo ln -s "$PWD" /opt/repomentor/current
sudo install -m 0640 deployment/linux.env.example /etc/repomentor.env
sudoedit /etc/repomentor.env
sudo install -m 0644 deployment/repomentor.service /etc/systemd/system/repomentor.service
sudo systemd-analyze verify repomentor.service
sudo systemctl daemon-reload
sudo systemctl enable --now repomentor
curl --fail http://127.0.0.1:8090/api/ready
```

Bind the TLS reverse proxy to the public listener and forward to `127.0.0.1:8090`. Send the configured public Host header and replace client-supplied forwarded headers. Set `FORWARDED_ALLOW_IPS` to the exact proxy peer address as seen by Uvicorn. An empty setting ignores forwarded headers, so application rate limits then see the proxy address. The service configures an explicit host and HTTPS origin allowlist, Secure and HttpOnly session cookies, a bounded request body, and per-client and aggregate traffic limits. The API scopes source and exports to the submitting browser session. [FastAPI trusted proxies](https://fastapi.tiangolo.com/advanced/behind-a-proxy/) · [OWASP API resource controls](https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/)

Git and archive acquisition use fixed GitHub HTTPS hosts, public DNS answers pinned to the connection, hostname certificate verification, and disabled redirects. Git receives an isolated credential home and connects directly without environment proxies. The API and workers share a service account and filesystem namespace. Apply a host or gateway egress policy to contain a compromised native parser. Allow replies to established loopback ingress, DNS to the approved resolver, and TCP 443 to maintained GitHub and codeload destination sets. Deny remaining outbound destinations. The service unit alone does not impose a hostname-level firewall.

## Operate and recover

- `/api/health` checks liveness. `/api/ready` checks SQLite and supervisor availability. Configure the reverse proxy or local monitor to poll readiness. Check `systemctl status repomentor` after starting or restarting.
- Read JSON application events with `journalctl -u repomentor -f -o cat`. HTTP events include duration, status, route templates, generated request IDs, and validated job IDs. Use job events for queue depth, cache reuse, completion and failure counts, cancellation, and fallback frequency. Graph-route events measure response latency. Worker events also time acquisition, graph analysis, and index construction. Retrieval events record mode, cache reuse, and latency. Configure journald retention or forward events to the existing collector.
- Keep the SQLite file and the `sources` tree together. Before a release, record `readlink -f /opt/repomentor/current`, stop the service with `sudo systemctl stop repomentor`, and back up the mounted directory to separate storage. SQLite migrations run at startup under the singleton data-directory lease. Copy the stopped store including any WAL and SHM files. Switch the release link with `sudo ln -sfn "$NEW_RELEASE" /opt/repomentor/current`, start the service, and run readiness, graph, impact, and source checks.
- Roll back if readiness fails, jobs repeatedly crash, or the canary workflows regress. Stop the service, restore the previous release link, and start it. If the newer schema prevents startup, attach the pre-release backup on a separate bounded volume and preserve the newer store. Check readiness and open an existing report.

Anonymous submissions remain resource-intensive. Place the application behind an authenticated gateway for a shared deployment or enforce gateway quotas appropriate to its usage. Keep the persistent filesystem under monitoring so operators can archive old reports and sources before it fills. Windows remains a local-development workflow with application-level worker controls. [Windows startup](web.md#windows-startup)

An earlier build passed 49 Python tests, two Vitest tests, and six production browser workflows on Windows. Ubuntu under WSL validated the unit directives and confirmed the configured CPU, memory, swap, and task values on a disposable user service. The privileged Linux install, mount setup, and namespace checks require a Linux host with administrative access. The `linux-service` CI job defines those checks for a runner. [Measured workloads](release-benchmarks.md)
