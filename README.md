# Lingjing Manufacturing (灵境制造)

[![CI](https://github.com/printing10101/lingjing-forge/actions/workflows/ci.yml/badge.svg)](https://github.com/printing10101/lingjing-forge/actions/workflows/ci.yml)
[![Health Check](https://github.com/printing10101/lingjing-forge/actions/workflows/health-check.yml/badge.svg)](https://github.com/printing10101/lingjing-forge/actions/workflows/health-check.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)
[![Version](https://img.shields.io/badge/Version-0.1.0-informational.svg)](VERSION)

**English** | [简体中文](README_CN.md)

**Local-First Desktop Physical AI for CNC Manufacturing**: end-to-end **Engineering Drawing (DXF/STEP) → 3D Reconstruction → Process Planning → Voxel Simulation Hard Gate → NC Code Generation → DNC Dispatch**.

> **Drawings in, verified G-code out.** Every generated NC program must pass deterministic physical & voxel-cutting verification before reaching a machine—and all models, process knowledge, and shop-floor data stay 100% on your own computer.

Built with **Tauri 2 (Rust) + Rust Compute Core (PyO3) + Vue 3 + Python/FastAPI + ONNX Runtime**.

---

## System Architecture

```mermaid
flowchart LR
    A["Engineering Drawing\n(DXF / STEP / NL2CAD)"] --> B["3D Reconstruction &\nFeature Recognition"]
    B --> C["Process Planning\n(Setup · Tooling · Cutting Params)"]
    C --> D["2.5D Toolpath &\nNC Post-Processors\n(9 Built-in + YAML Dialects)"]
    D --> E{"Hard Verification Gate\n(Rust Voxel Sim +\nKinematics K001-K009)"}
    E -- "Collision / Undercut / Violation" --> C
    E -- "Verified Safe" --> F["DNC Dispatch\n(MTConnect / OPC UA / MES)"]

    G["Local AI Core\n(LNN/LTC Chatter & Wear ·\nLocal LLM Gateway · Hybrid RAG)"] -. "Physics-Guided Assist" .-> C
    G -. "Chatter / Wear Forecast" .-> E
```

---

## Core Capabilities

| Domain | Capabilities |
| :--- | :--- |
| **Drawing & CAD** | DXF / STEP parsing, 3D reconstruction, parametric geometry, and natural-language CAD (`NL2CAD`) |
| **Process Planning** | Automatic feature recognition (holes, pockets, slots, faces), setup & operation sequencing, cutting parameter recommendations |
| **NC Post-Processing** | 9 built-in CNC post-processors + YAML dialect packs (Fanuc, Siemens, Heidenhain, Mitsubishi, Fagor, GSK, HNC, KND, xmachine) |
| **Hard Physical Verification** | Rust-accelerated (`compute-core` via PyO3) voxel cutting simulation, multi-tool switching checks, undercut/missed-cut completion gate, and kinematic safety validation (`K001–K009`) |
| **Local Physical AI** | Liquid Neural Network (`LNN/LTC`) milling chatter & tool-wear prediction via ONNX Runtime, pluggable local/cloud LLM gateway (Ollama, LM Studio, `llama.cpp`, vLLM), and hybrid RAG process knowledge base |
| **Shop-Floor & Agent Integration** | Optional MTConnect / OPC UA machine telemetry, MES/ERP adapters, and `mcp_server` (FastMCP) exposing 26 manufacturing tools |

---

## Quick Start

> Choose the deployment option that fits your environment.

### Option 1: Desktop App (Recommended for Windows)

1. Download the installer (`lingjing_<version>_x64-setup.exe`) from [GitHub Releases](https://github.com/printing10101/lingjing-forge/releases) (or build locally from `engineering/` with Tauri).
2. Run the installer—the Python FastAPI backend is bundled as a managed Tauri sidecar with no manual environment setup required.

### Option 2: One-Line Server Install (Linux / macOS / WSL2)

Zero prerequisites beyond `git`, no `sudo` required:

```bash
# Official source
curl -fsSL https://raw.githubusercontent.com/printing10101/lingjing-forge/main/deploy/install.sh | bash

# China mainland mirror (GitHub proxy + Aliyun PyPI)
LINGJING_CN=1 curl -fsSL https://raw.githubusercontent.com/printing10101/lingjing-forge/main/deploy/install.sh | bash
```

After installation:

```bash
source ~/.bashrc        # Refresh PATH
lingjing doctor         # Verify installation health
lingjing start          # Start server -> http://localhost:8765
```

Management commands: `lingjing stop` / `restart` / `status` / `update` / `uninstall`.

### Option 3: Docker (Server / Factory Deployment)

```bash
# Lightweight single-node (SQLite, no external DB required)
cp .env.sqlite.example .env.sqlite
docker compose -f docker-compose-sqlite.yml --env-file .env.sqlite up -d

# Full stack (PostgreSQL + Redis + TDengine + monitoring)
cp .env.example .env    # Configure passwords and keys
docker compose --profile full up -d
```

---

## Platform Support

| Platform | Recommended Mode | Notes |
| :--- | :--- | :--- |
| **Windows 10 / 11** | Desktop Installer | Out-of-the-box, no WSL/Docker required |
| **Linux Server** | One-Line Script or Docker | Full Docker profile recommended for production |
| **macOS** | Desktop / One-Line Script | Some models fall back to CPU on Apple Silicon |
| **WSL2** | One-Line Script | Same workflow as Linux |

---

## Documentation

- [Project Overview & Architecture](PROJECT_OVERVIEW.md)
- [Installation Guide (中文)](docs/user-guide/安装指南.md)
- [China Mirror & Offline Deployment (中文)](docs/国内部署指南.md)
- [Quick Start Tutorial (中文)](docs/user-guide/快速入门.md)
- [Safety Guidelines (中文)](docs/user-guide/安全须知.md)
- [Contributing](CONTRIBUTING.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md)

---

## Datasets & Citation

Large experimental datasets are excluded from git to keep the repository lightweight:
- `phm2010_bundle_high_resolution.csv` (12 MB) — public PHM2010 dataset available from official sources.
- `nuaa_orthogonal_bundle_high_resolution.csv` (56 MB) — refer to the corresponding paper or open an Issue.

If you use Lingjing Manufacturing in academic or industrial work, please cite it using [CITATION.cff](CITATION.cff).

## License

[Apache-2.0](LICENSE)
