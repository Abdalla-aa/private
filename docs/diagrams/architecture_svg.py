#!/usr/bin/env python3
"""Draws docs/images/implemented-architecture.svg: the containers and Docker networks of the implemented system.

Each horizontal line is one Docker network; a dot marks a container attached to it (architecture F.3). Re-run
after changing compose.yaml:  python docs/diagrams/architecture_svg.py
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape

OUT = Path(__file__).resolve().parents[1] / "images" / "implemented-architecture.svg"
W, H = 1600, 900
INK, MUTED, RULE, PAPER = "#1d2b3a", "#566475", "#c3cbd2", "#f7f8f6"
FONT = "IBM Plex Sans, Segoe UI, Helvetica, Arial, sans-serif"

BOX_Y, BOX_H, BOX_W, GAP, X0 = 250, 150, 158, 12, 222
CONTAINERS = [
    ("edge", ["nginx", "TLS 1.3, CSP, HSTS", "single-page app", "reverse proxy", "sign-in rate limit"], "solid"),
    ("api", ["FastAPI", "sessions + CSRF", "unit scope (RLS)", "forecasts + flags", "jobs, briefs, admin"], "solid"),
    ("worker", ["job claim", "hybrid retrieval", "prompt v4", "Ollama or mock", "8 output checks"], "solid"),
    ("scheduler", ["ingestion 02:00", "calibration", "pre-warm, purge", "job reaper", "probe every 60 s"], "solid"),
    ("tools", ["tools profile", "one-off CLI", "generate, ingest", "accounts", "restore-deletions"], "dashed"),
    ("forecast", ["statsmodels", "ETS + seasonal naive", "policy auto-cv-v2", "stateless", "2.5 s budget"], "solid"),
    ("db", ["PostgreSQL 16", "+ pgvector", "36 tables, forced RLS", "four-eyes trigger"], "db"),
    ("llm", ["gpu profile", "Ollama", "qwen2.5 7B Q4_K_M", "bge-m3", "embeddings"], "dashed"),
]
NETWORKS = [  # name, colour, members, dash
    ("edge_api", "#2f6f8f", ["edge", "api"], None),
    ("data_net", INK, ["api", "worker", "scheduler", "tools", "db"], None),
    ("ai_net", "#5b5ba8", ["api", "worker", "scheduler", "tools", "forecast"], None),
    ("llm_net", "#b42318", ["worker", "scheduler", "tools", "llm"], None),
    ("probe_net", "#1e6a43", ["edge", "scheduler", "tools"], "7 5"),
]
RAIL_Y0, RAIL_STEP = 440, 40


def cx(name: str) -> float:
    i = [c[0] for c in CONTAINERS].index(name)
    return X0 + i * (BOX_W + GAP) + BOX_W / 2


def text(x: float, y: float, s: str, *, size: float = 13, weight: int = 400, fill: str = INK, anchor: str = "start") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-family="{FONT}" font-size="{size}" font-weight="{weight}" '
        f'fill="{fill}" text-anchor="{anchor}">{escape(s)}</text>'
    )


def box(name: str, lines: list[str], kind: str, i: int) -> str:
    x = X0 + i * (BOX_W + GAP)
    parts = []
    if kind == "db":
        rx, ry = BOX_W / 2, 14
        top, bottom = BOX_Y + ry, BOX_Y + BOX_H - ry
        parts.append(
            f'<path d="M{x},{top} A{rx},{ry} 0 0 1 {x + BOX_W},{top} V{bottom} A{rx},{ry} 0 0 1 {x},{bottom} Z" '
            f'fill="#ffffff" stroke="{INK}" stroke-width="1.6"/>'
        )
        parts.append(f'<path d="M{x},{top} A{rx},{ry} 0 0 0 {x + BOX_W},{top}" fill="none" stroke="{INK}" stroke-width="1.6"/>')
        y = BOX_Y + 48
    else:
        dash = ' stroke-dasharray="6 4"' if kind == "dashed" else ""
        parts.append(
            f'<rect x="{x}" y="{BOX_Y}" width="{BOX_W}" height="{BOX_H}" rx="8" fill="#ffffff" stroke="{INK}" '
            f'stroke-width="1.6"{dash}/>'
        )
        y = BOX_Y + 30
    parts.append(text(x + BOX_W / 2, y, name, size=17, weight=600, anchor="middle"))
    for k, line in enumerate(lines):
        italic_profile = line.endswith("profile")
        parts.append(
            text(x + BOX_W / 2, y + 24 + k * 19, line, size=12.5, fill=MUTED if italic_profile else INK, anchor="middle")
        )
    return "\n".join(parts)


def main() -> None:
    y0 = RAIL_Y0 + len(NETWORKS) * RAIL_STEP + 64  # top of the monitoring and egress notes
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="RFA containers and networks">',
        f'<rect width="{W}" height="{H}" fill="#ffffff"/>',
        text(40, 46, "RFA as implemented: containers and networks", size=24, weight=600),
        text(
            40,
            74,
            "One lab host, Docker Compose project rfa. Each coloured line is a Docker network; a dot attaches a container. "
            "Dashed boxes are optional profiles.",
            size=14,
            fill=MUTED,
        ),
    ]
    # users outside the host
    out.append(f'<rect x="40" y="100" width="250" height="64" rx="8" fill="{PAPER}" stroke="{RULE}" stroke-width="1.4"/>')
    out.append(text(165, 126, "Browser", size=15, weight=600, anchor="middle"))
    out.append(text(165, 147, "React SPA, English + Arabic (RTL)", size=12.5, anchor="middle"))
    out.append(f'<rect x="310" y="100" width="230" height="64" rx="8" fill="{PAPER}" stroke="{RULE}" stroke-width="1.4"/>')
    out.append(text(425, 126, "rfa admin CLI", size=15, weight=600, anchor="middle"))
    out.append(text(425, 147, "administration over the admin API", size=12.5, anchor="middle"))
    edge_x = cx("edge")
    out.append(
        f'<path d="M165,164 V222 H{edge_x - 18} V{BOX_Y}" fill="none" stroke="{INK}" stroke-width="2" marker-end="url(#arrow)"/>'
    )
    out.append(
        f'<path d="M425,164 V222 H{edge_x + 18} V{BOX_Y}" fill="none" stroke="{INK}" stroke-width="2" marker-end="url(#arrow)"/>'
    )
    out.append(text(560, 128, "Both reach the edge over HTTPS on port 443 (edge_public),", size=13, fill=MUTED))
    out.append(text(560, 148, "the only way into the host.", size=13, fill=MUTED))
    out.insert(
        1,
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker></defs>',
    )
    # host boundary
    out.append(
        f'<rect x="22" y="190" width="{W - 44}" height="{y0 + 116 - 190}" rx="14" fill="none" stroke="#9aa6b2" '
        f'stroke-width="1.4" stroke-dasharray="8 6"/>'
    )
    out.append(text(W - 40, 214, "Lab host", size=13, weight=600, fill=MUTED, anchor="end"))
    out.append(text(40, BOX_Y + 24, "Containers", size=13, weight=600, fill=MUTED))
    out.append(text(40, BOX_Y + 44, "api, worker, scheduler", size=12, fill=MUTED))
    out.append(text(40, BOX_Y + 60, "and tools share the", size=12, fill=MUTED))
    out.append(text(40, BOX_Y + 76, "rfa-backend image", size=12, fill=MUTED))
    for i, (name, lines, kind) in enumerate(CONTAINERS):
        out.append(box(name, lines, kind, i))
    # stubs from each container to its lowest network, then rails and junction dots
    lowest: dict[str, float] = {}
    for k, (_, _, members, _) in enumerate(NETWORKS):
        for m in members:
            lowest[m] = max(lowest.get(m, 0), RAIL_Y0 + k * RAIL_STEP)
    for name, y in lowest.items():
        out.append(f'<line x1="{cx(name)}" y1="{BOX_Y + BOX_H}" x2="{cx(name)}" y2="{y}" stroke="#8a97a5" stroke-width="2"/>')
    for k, (net, colour, members, dash) in enumerate(NETWORKS):
        y = RAIL_Y0 + k * RAIL_STEP
        xs = sorted(cx(m) for m in members)
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(
            f'<line x1="{xs[0]}" y1="{y}" x2="{xs[-1]}" y2="{y}" stroke="{colour}" stroke-width="4" '
            f'stroke-linecap="round"{dash_attr}/>'
        )
        for x in xs:
            out.append(f'<circle cx="{x}" cy="{y}" r="6.5" fill="{colour}" stroke="#ffffff" stroke-width="2"/>')
        out.append(text(196, y + 5, net, size=14, weight=600, fill=colour, anchor="end"))
    notes = {
        "edge_api": "the edge's proxy to the API; the API has no other way in",
        "data_net": "SQL; each service signs in with its own PostgreSQL role",
        "ai_net": "forecast calls, authenticated with X-Internal-Token",
        "llm_net": "generation and embeddings (gpu profile only)",
        "probe_net": "synthetic sign-in through TLS every 60 s (NFR-02)",
    }
    ly = RAIL_Y0 + len(NETWORKS) * RAIL_STEP + 4
    for k, (net, colour, _, dash) in enumerate(NETWORKS):
        col, row = k % 3, k // 3
        x, y = 222 + col * 455, ly + row * 24
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        out.append(f'<line x1="{x}" y1="{y - 4}" x2="{x + 26}" y2="{y - 4}" stroke="{colour}" stroke-width="4"{dash_attr}/>')
        out.append(text(x + 34, y + 1, f"{net}: {notes[net]}", size=12, fill=INK))
    # monitoring and egress notes
    out.append(
        f'<rect x="40" y="{y0}" width="740" height="96" rx="8" fill="#ffffff" stroke="{INK}" stroke-width="1.6" '
        f'stroke-dasharray="6 4"/>'
    )
    out.append(text(60, y0 + 28, "monitoring profile", size=15, weight=600))
    out.append(text(60, y0 + 52, "Prometheus with 11 alert rules, Alertmanager to the lab mail relay, and exporters for", size=12.5))
    out.append(text(60, y0 + 71, "PostgreSQL, nginx and the host. Each scrape target sits on its own scrape_* network;", size=12.5))
    out.append(text(60, y0 + 90, "db and llm are on none, so monitoring cannot be used to reach them.", size=12.5))
    out.append(f'<rect x="800" y="{y0}" width="{W - 840}" height="96" rx="8" fill="{PAPER}" stroke="{RULE}" stroke-width="1.4"/>')
    out.append(text(820, y0 + 28, "Egress", size=15, weight=600))
    out.append(text(820, y0 + 52, "Every network above is internal: no container can open a connection outside the host.", size=12.5))
    out.append(text(820, y0 + 71, "Only edge_public (port 443), mon_ui (Prometheus on 127.0.0.1) and alert_egress (SMTP relay)", size=12.5))
    out.append(text(820, y0 + 90, "leave the host; scripts/check_networks.py and scripts/egress_test.sh verify this.", size=12.5))
    out[0] = out[0].replace(f'height="{H}" viewBox="0 0 {W} {H}"', f'height="{y0 + 130}" viewBox="0 0 {W} {y0 + 130}"')
    out[2 if out[1].startswith("<defs") else 1] = f'<rect width="{W}" height="{y0 + 130}" fill="#ffffff"/>'
    out.append("</svg>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
