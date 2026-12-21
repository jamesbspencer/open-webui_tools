# Open WebUI Tools

A collection of custom tools and extensions for [Open WebUI](https://github.com/open-webui/open-webui).

---

## Available Tools & Skills

### 1. OpenBao Vault — Native Async ([`tools/openbao_vault.py`](tools/openbao_vault.py))

A native async `httpx` OpenBao KV v2 tool (v1.1.1, Open WebUI 0.14.0+) with namespace support and real-time status event emitter updates.

- **Capabilities**:
  - `vault_status`: Check OpenBao server health, version, initialization, and seal state.
  - `list_secrets`: List secret names and subfolders at a KV v2 path.
  - `get_secret`: Fetch key-value pairs (or a single key) from a secret path.
  - `put_secret`: Write or update key-value pairs with optional merge (`merge=True` by default).
  - `delete_secret`: Soft-delete the latest version of a secret.
  - `search_secrets`: Recursively search KV v2 secret paths by case-insensitive substring.
- **Valves**:
  - `OPENBAO_ADDR`: Remote or local OpenBao base URL (default: `http://openbao:8200`).
  - `OPENBAO_NAMESPACE`: Optional namespace sent via `X-Vault-Namespace` header.
  - `OPENBAO_USERNAME` / `OPENBAO_PASSWORD`: OpenBao userpass credentials.
  - `SECRETS_MOUNT`: KV v2 secrets engine mount path (default: `kv`).
  - `VERIFY_TLS`: Verify TLS certificates for HTTPS connections (default: `True`).
  - `TIMEOUT_SECONDS`: HTTP request timeout in seconds (default: `10.0`).
- **UserValves**: Per-user `OPENBAO_NAMESPACE`, `OPENBAO_USERNAME`, and `OPENBAO_PASSWORD` overrides.
- **Security Features**: Per-user/namespace token caching, automatic token refresh on HTTP 403, and path sanitization blocking `..` directory traversal.
- **Skill**: [`skills/openbao_client/SKILL.md`](skills/openbao_client/SKILL.md)

---

### 2. OpenBao / Vault KV Client ([`tools/openbao_client.py`](tools/openbao_client.py))

An integration tool allowing Open WebUI and connected LLMs to interact with an [OpenBao](https://openbao.org/) (or HashiCorp Vault) Key-Value (KV v2) secrets engine using synchronous `requests` with standalone CLI support.

- **Capabilities**: Discover secret keys (`list_secrets`), retrieve key/value data (`read_secret`), and create or update secrets (`write_secret`).
- **Valves**:
  - `OPENBAO_ADDR`: Base URL of the vault instance (e.g. `https://vault.example.com`).
  - `SECRETS_MOUNT`: KV v2 mount point (default: `kv`).
  - `OPENBAO_SKIP_TLS_VERIFY`: Boolean flag for self-signed certificates.
  - `REQUEST_TIMEOUT`: HTTP connection and read timeout in seconds (default: `10`).
  - `OPENBAO_USERNAME` / `OPENBAO_PASSWORD`: Optional fallback credentials.
- **UserValves**: Personal userpass username and password saved to the user's chat profile.
- **Security Features**: Per-user token isolation (`__user__["id"]:username`), automatic token renewal on HTTP 401/403, path sanitization against directory traversal, and server-side token revocation on `logout()`.
- **Skill**: [`skills/openbao_client/SKILL.md`](skills/openbao_client/SKILL.md)

---

### 3. OpenWrt Router Client ([`tools/openwrt_client.py`](tools/openwrt_client.py))

A router management and network diagnostics tool interfacing with OpenWrt's `ubus` JSON-RPC interface (`/ubus`).

- **Capabilities**:
  - `get_system_info`: Inspect router model, OpenWrt release, uptime, CPU load, and memory usage.
  - `get_network_status`: Query active interfaces (LAN, WAN, WWAN), assigned IPv4/IPv6 addresses, DNS, and uptime.
  - `get_dhcp_leases`: Discover connected devices, hostnames, assigned IPs, MAC addresses, and lease timers.
  - `get_wireless_status`: Inspect Wi-Fi physical devices, active SSIDs, channels, and client associations.
  - `uci_get`: Query OpenWrt's Unified Configuration Interface (`network`, `wireless`, `firewall`, `dhcp`, etc.) with automatic credential masking.
  - `call_ubus`: Execute allowlisted or administrative ubus procedures.
  - `reboot_system`: Safeguarded reboot with mandatory `confirm=True` flag and administrator role verification.
- **Valves**:
  - `OPENWRT_URL`: Base URL of the OpenWrt router (e.g., `http://192.168.1.1` or `https://router.lan`).
  - `OPENWRT_RPC_PATH`: ubus endpoint path (default: `/ubus`).
  - `OPENWRT_SKIP_TLS_VERIFY`: Boolean flag to bypass self-signed router certificate verification.
  - `REQUEST_TIMEOUT`: HTTP connection and read timeout in seconds (default: `10`).
  - `OPENWRT_USERNAME` / `OPENWRT_PASSWORD`: Optional fallback credentials.
- **UserValves**: Personal OpenWrt username (e.g., `root`) and password persisted in chat session controls.
- **Security Features**: Multi-tenant token isolation, blocking of dangerous shell execution (`file.exec`), automatic redaction of Wi-Fi PSK and VPN keys in UCI queries, and admin-only enforcement on router reboots.
- **Skill**: [`skills/openwrt_client/SKILL.md`](skills/openwrt_client/SKILL.md)

---

### 4. Ubuntu SSH Client ([`tools/ubuntu_ssh_client.py`](tools/ubuntu_ssh_client.py))

A remote command execution, service management, and diagnostic tool for Ubuntu Linux servers via SSH.

- **Capabilities**:
  - `execute_command`: Run arbitrary shell commands on remote Ubuntu machines with timeout and output truncation.
  - `get_system_status`: Retrieve structured OS version, uptime, load averages, memory, and root disk usage.
  - `read_file`: Inspect remote configuration and log files.
  - `write_file`: Safely write or update remote files using Base64 encoding.
  - `manage_service`: Inspect or control systemd service units (`nginx`, `docker`, `ufw`, etc.).
- **Valves**:
  - `SSH_HOST`: Default server hostname or IP address.
  - `SSH_PORT`: SSH port number (default: `22`).
  - `SSH_TIMEOUT`: Command and connection timeout in seconds (default: `15`).
  - `MAX_OUTPUT_CHARS`: Output truncation limit (default: `8000`).
  - `SSH_USERNAME` / `SSH_PASSWORD` / `SSH_KEY`: Optional fallback credentials.
- **UserValves**: Personal host, port, username, password, or SSH private key (PEM/OpenSSH) saved per user.
- **Security Features**: Per-user credential isolation, masked secrets in UI, output bounds preventing LLM token exhaustion, and safe execution timeouts.
- **Skill**: [`skills/ubuntu_ssh_client/SKILL.md`](skills/ubuntu_ssh_client/SKILL.md)

---

### 5. Gitea API Client ([`tools/gitea_api.py`](tools/gitea_api.py))

A native async `httpx` Gitea REST API v1 tool (Open WebUI 0.14.0+) for interacting with Gitea directly over HTTP—no local CLI (`tea` or `git`) required.

- **Capabilities**:
  - `get_current_user`: Verify Personal Access Token (PAT) authentication and inspect the active user profile.
  - `list_repos`, `get_repo`, `create_repo`: List, search, inspect, and create personal or organization repositories.
  - `list_branches`: Inspect repository branches, latest commit SHAs, and branch protection status.
  - `get_file_content`, `create_or_update_file`: Read files/directories and create or update files directly via the Gitea Contents API (Base64-encoded, automatic SHA lookup on updates).
  - `list_issues`, `create_issue`, `add_issue_comment`: Manage repository issues and post comments.
  - `list_pull_requests`, `create_pull_request`, `merge_pull_request`: List, create, and merge pull requests (`squash`, `merge`, `rebase`, `rebase-merge`, `fast-forward-only`).
  - `list_releases`: List repository releases and tags.
- **Valves**:
  - `GITEA_URL`: Base URL of the Gitea instance (default: `http://gitea:3000`).
  - `GITEA_TOKEN`: Optional fallback Personal Access Token.
  - `DEFAULT_OWNER`: Optional default repository owner or organization name.
  - `VERIFY_TLS`: Verify TLS certificates for HTTPS connections (default: `True`).
  - `TIMEOUT_SECONDS`: HTTP request timeout in seconds (default: `15.0`).
  - `MAX_RESPONSE_CHARS`: File content truncation limit (default: `12000`).
- **UserValves**: Per-user `GITEA_TOKEN` and `DEFAULT_OWNER` overrides.
- **Security Features**: Per-user PAT isolation, URL path encoding, `..` traversal blocking on file paths, and bounded file content output.
- **Skill**: [`skills/gitea_cli/SKILL.md`](skills/gitea_cli/SKILL.md)

---

### 6. ntfy Push Notifications ([`tools/ntfy_api.py`](tools/ntfy_api.py))

A native async `httpx` client for [ntfy](https://ntfy.sh/) (Open WebUI 0.14.0+) allowing LLMs to send push notifications, schedule delayed reminders, and read recent cached topic messages.

- **Capabilities**:
  - `ntfy_health`: Check ntfy server health via `/v1/health`.
  - `send_notification`: Publish instant or delayed (`delay`) notifications with custom `title`, `priority` (`min`/`low`/`default`/`high`/`urgent`), emoji `tags`, `click_url`, and `markdown` support.
  - `read_recent_messages`: Poll recent cached messages from a topic (`since`, `limit`) without blocking.
- **Valves**:
  - `NTFY_URL`: Base URL of the ntfy server (default: `http://ntfy`).
  - `DEFAULT_TOPIC`: Optional default topic name when `topic` is omitted.
  - `NTFY_TOKEN`: Optional fallback Bearer access token (`tk_...`).
  - `NTFY_USERNAME` / `NTFY_PASSWORD`: Optional fallback Basic Auth credentials.
  - `VERIFY_TLS`: Verify TLS certificates for HTTPS connections (default: `True`).
  - `TIMEOUT_SECONDS`: HTTP request timeout in seconds (default: `10.0`).
- **UserValves**: Per-user `DEFAULT_TOPIC`, `NTFY_TOKEN`, and `NTFY_USERNAME` / `NTFY_PASSWORD` overrides.
- **Security Features**: Strict topic name validation (`^[A-Za-z0-9_-]{1,64}$`), `http(s)`-only `click_url` validation, and per-user token/topic isolation.

---

### 7. Gitea CLI & Open Terminal ([`skills/gitea_cli/SKILL.md`](skills/gitea_cli/SKILL.md))

An operational runbook for managing Gitea repositories, issues, pull requests, and releases directly from Open WebUI's **Open Terminal** environment.

- **Capabilities**:
  - Automated non-root installation of the official `tea` CLI binary into `~/.local/bin`.
  - Profile authentication with personal access tokens (`tea login add`).
  - Repository operations: list, clone, create, and inspect repositories.
  - Issue tracking: non-interactive creation, listing, commenting, and closing.
  - Pull requests: non-interactive PR creation, checkout, review/approval, and merging (squash, merge, rebase).
  - Releases: create and manage release tags and assets.
  - Fallback REST API: complete `curl` + `jq` recipes for headless or minimal Open Terminal environments.
- **Skill**: [`skills/gitea_cli/SKILL.md`](skills/gitea_cli/SKILL.md)

---

## Installation in Open WebUI

### Automated Deployment (`install.py`)
Deploy all tools and skills directly to Open WebUI with your API key:

```bash
# Deploy all tools and skills
python3 install.py --api-key "sk-your-openwebui-api-key"

# Or deploy selectively
python3 install.py --tools-only
python3 install.py --skills-only
```

### Manual UI Installation (Per-Tool / Per-Skill)

To install any tool individually without using `install.py`:

1. Sign in to Open WebUI as an administrator and navigate to **Workspace > Tools**.
2. Click **+** (**Create a Tool**).
3. Enter the **Name**, **ID**, and **Description** from the table below, then paste the full contents of the corresponding Python file into the code editor:

| Tool | Recommended ID | Source File | Matching Skill (Optional) |
| :--- | :--- | :--- | :--- |
| **OpenBao Vault** *(recommended)* | `openbao_vault` | [`tools/openbao_vault.py`](tools/openbao_vault.py) | [`skills/openbao_client/SKILL.md`](skills/openbao_client/SKILL.md) |
| **OpenBao KV Client** *(legacy sync)* | `openbao_client` | [`tools/openbao_client.py`](tools/openbao_client.py) | [`skills/openbao_client/SKILL.md`](skills/openbao_client/SKILL.md) |
| **OpenWrt Router Client** | `openwrt_client` | [`tools/openwrt_client.py`](tools/openwrt_client.py) | [`skills/openwrt_client/SKILL.md`](skills/openwrt_client/SKILL.md) |
| **Ubuntu SSH Client** | `ubuntu_ssh_client` | [`tools/ubuntu_ssh_client.py`](tools/ubuntu_ssh_client.py) | [`skills/ubuntu_ssh_client/SKILL.md`](skills/ubuntu_ssh_client/SKILL.md) |
| **Gitea API Client** | `gitea_api` | [`tools/gitea_api.py`](tools/gitea_api.py) | [`skills/gitea_cli/SKILL.md`](skills/gitea_cli/SKILL.md) |
| **ntfy Push Notifications** | `ntfy_api` | [`tools/ntfy_api.py`](tools/ntfy_api.py) | — |

4. Click **Save** (Open WebUI automatically installs any Python packages declared in the tool's `requirements:` header, such as `paramiko` for `ubuntu_ssh_client`).
5. Click the **Settings (Gear Icon)** next to the saved tool to configure its global **Valves** (server URL, mount/port, TLS settings, or fallback credentials).

To install an individual **Skill** (including the standalone [`gitea_cli`](skills/gitea_cli/SKILL.md) skill):

1. Navigate to **Workspace > Skills** and click **+**.
2. Enter the skill name and description, paste the full contents of `skills/<skill>/SKILL.md`, and click **Save**.

---

## Configuration & Valves

Open WebUI uses Pydantic-based **Valves** to generate interactive configuration forms.

### 1. Global / Tool-Level Valves (`Valves`)
Configured by administrators in **Workspace > Tools > [Tool] > Settings (Gear Icon)**:
- Sets default server URLs, ports, timeouts, and optional shared credentials.

### 2. User-Specific Valves (`UserValves`)
Configured by individual users directly inside chat sessions:
1. Open any chat where the tool is enabled.
2. Click **Model Controls** (sliders icon next to the chat prompt).
3. Under the **Controls** tab, click **Valves** next to the tool name.
4. Enter your personal credentials.
5. Click **Save**.

> [!NOTE]
> **Persistence & Security**: `UserValves` are stored in Open WebUI's database linked to the user's ID and persist across sessions. Session tokens and SSH credentials are strictly isolated per user.

---

## Standalone CLI Testing

You can test any tool script directly from the terminal outside of Open WebUI:

```bash
# Test OpenBao KV client
python3 tools/openbao_client.py

# Test OpenWrt router client
python3 tools/openwrt_client.py

# Test Ubuntu SSH client
python3 tools/ubuntu_ssh_client.py
```

---

## Running Automated Tests

A comprehensive test suite verifying dual-tier authentication, KV v2 URL routing, multi-user token isolation, redaction, and error recovery is provided under `tests/`:

```bash
python3 -m unittest discover tests/
```

---

## Project Structure

```text
open-webui_tools/
├── .agents/
│   └── skills/                    # Antigravity workspace skill discovery mirrors
│       ├── gitea_cli/SKILL.md
│       ├── openbao_client/SKILL.md
│       ├── openwrt_client/SKILL.md
│       └── ubuntu_ssh_client/SKILL.md
├── .github/
│   └── workflows/
│       └── test.yml               # GitHub Actions CI matrix (Python 3.10–3.13)
├── README.md                      # Project documentation
├── install.py                     # Automated Open WebUI deployment script
├── tools/
│   ├── gitea_api.py               # Gitea REST API v1 tool (native async httpx, no CLI)
│   ├── ntfy_api.py                # ntfy push notifications & reminders tool (native async httpx)
│   ├── openbao_client.py          # OpenBao KV v2 client tool (sync/CLI)
│   ├── openbao_vault.py           # OpenBao Vault KV v2 tool (native async httpx)
│   ├── openwrt_client.py          # OpenWrt ubus JSON-RPC router client tool
│   └── ubuntu_ssh_client.py       # Ubuntu Linux SSH management client tool
├── skills/
│   ├── gitea_cli/
│   │   └── SKILL.md               # Gitea CLI (tea) operational runbook and skill
│   ├── openbao_client/
│   │   └── SKILL.md               # OpenBao operational runbook and skill
│   ├── openwrt_client/
│   │   └── SKILL.md               # OpenWrt operational runbook and skill
│   └── ubuntu_ssh_client/
│       └── SKILL.md               # Ubuntu SSH operational runbook and skill
└── tests/
    ├── test_gitea_api.py          # Unit tests for native async Gitea API tool
    ├── test_install.py            # Unit tests for install.py and skills parity
    ├── test_ntfy_api.py           # Unit tests for native async ntfy push notification tool
    ├── test_openbao_client.py     # Unit and integration tests for OpenBao client
    ├── test_openbao_vault.py      # Unit tests for native async OpenBao Vault tool
    ├── test_openwrt_client.py     # Unit and integration tests for OpenWrt client
    └── test_ubuntu_ssh_client.py  # Unit and integration tests for Ubuntu SSH client
```
