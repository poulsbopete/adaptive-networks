#!/usr/bin/env python3
"""Generate Adaptive Networks NOC dashboard NDJSON (Web Traffic-style layout, Vega + ES|QL)."""

from __future__ import annotations

import json

NAMESPACE = "adaptive-networks"
DASHBOARD_ID = "adaptive-networks-noc"
LOGS_INDEX = "logs*"
FAULT_STREAM = f"logs.otel.{NAMESPACE}, logs.otel.{NAMESPACE}.*"

SERVICE_FILTER = 'service.name == "network-controller"'
TIME_WHERE = "@timestamp >= ?_tstart AND @timestamp <= ?_tend"
FAULT_FILTER = (
    'severity_text == "ERROR" AND ('
    'body.text LIKE "*SW_MATM*" OR body.text LIKE "*SPANTREE*" OR '
    'body.text LIKE "*BGP-3*" OR body.text LIKE "*INTF-4*")'
)

FAULT_CASE = (
    'CASE('
    'body.text LIKE "*SW_MATM*", "MAC Flap", '
    'body.text LIKE "*SPANTREE*", "STP", '
    'body.text LIKE "*BGP-3*", "BGP", '
    'body.text LIKE "*INTF-4*", "Interface", '
    '"Other")'
)

FAULT_COLORS = {
    "MAC Flap": "#6092C0",
    "STP": "#BF4040",
    "BGP": "#F5A623",
    "Interface": "#54B399",
    "Other": "#888888",
}

VEGA_CONFIG = {
    "axis": {"domainColor": "#444", "tickColor": "#444", "labelColor": "#ccc", "titleColor": "#ccc"},
    "legend": {"labelColor": "#ccc", "titleColor": "#ccc"},
    "view": {"stroke": None},
}


def _vega_lite(title: str, query: str, *, subtitle: str = "", context: bool = True) -> dict:
    spec: dict = {
        "$schema": "https://vega.github.io/schema/vega-lite/v6.json",
        "title": {"text": title, "subtitle": subtitle, "anchor": "start", "color": "#ddd", "subtitleColor": "#999"},
        "autosize": {"type": "fit", "contains": "padding"},
        "config": VEGA_CONFIG,
        "data": {
            "url": {
                "%type%": "esql",
                "%timefield%": "@timestamp",
                "query": query,
            }
        },
    }
    if context:
        spec["data"]["url"]["%context%"] = True
    return spec


def _metric_spec(
    title: str,
    query: str,
    *,
    subtitle: str = "",
    field: str = "count",
    format: str = ",.0f",
    suffix: str = "",
    color: str = "#6092C0",
) -> dict:
    spec = _vega_lite(title, query, subtitle=subtitle)
    spec["mark"] = {
        "type": "text",
        "fontSize": 34,
        "fontWeight": "bold",
        "color": color,
        "baseline": "middle",
    }
    spec["encoding"] = {
        "text": {
            "field": field,
            "type": "quantitative",
            "format": format,
        }
    }
    if suffix:
        spec["transform"] = [{"calculate": f"format(datum.{field}, '{format}') + '{suffix}'", "as": "label"}]
        spec["encoding"]["text"] = {"field": "label", "type": "nominal"}
    return spec


def _percent_metric_spec(title: str, query: str, *, subtitle: str = "", warn_above: float = 25.0) -> dict:
    """Single KPI showing a percentage with traffic-light coloring."""
    spec = _vega_lite(title, query, subtitle=subtitle)
    color_scale = {
        "field": "pct",
        "type": "quantitative",
        "scale": {"domain": [0, warn_above, 100], "range": ["#54B399", "#F5A623", "#BF4040"]},
        "legend": None,
    }
    spec["layer"] = [
        {
            "mark": {"type": "rect", "cornerRadius": 6, "opacity": 0.15},
            "encoding": {"color": color_scale},
        },
        {
            "transform": [{"calculate": "format(datum.pct, '.1f') + '%'", "as": "label"}],
            "mark": {
                "type": "text",
                "fontSize": 34,
                "fontWeight": "bold",
                "baseline": "middle",
            },
            "encoding": {
                "text": {"field": "label", "type": "nominal"},
                "color": color_scale,
            },
        },
    ]
    return spec


def _stacked_area_spec(title: str, query: str, *, color_field: str, subtitle: str = "") -> dict:
    spec = _vega_lite(title, query, subtitle=subtitle)
    domain = list(FAULT_COLORS.keys())
    colors = [FAULT_COLORS[k] for k in domain]
    spec["mark"] = {"type": "area", "tooltip": True, "interpolate": "monotone", "opacity": 0.82}
    spec["encoding"] = {
        "x": {
            "field": "bucket",
            "type": "temporal",
            "title": None,
            "axis": {"labelAngle": 0, "tickCount": 8},
        },
        "y": {"field": "count", "type": "quantitative", "title": "Events", "stack": "zero"},
        "color": {
            "field": color_field,
            "type": "nominal",
            "title": None,
            "scale": {"domain": domain, "range": colors},
        },
    }
    return spec


def _horizontal_bar_spec(title: str, query: str, *, label_field: str = "fault", subtitle: str = "") -> dict:
    spec = _vega_lite(title, query, subtitle=subtitle)
    domain = list(FAULT_COLORS.keys())
    colors = [FAULT_COLORS[k] for k in domain]
    spec["mark"] = {"type": "bar", "tooltip": True, "cornerRadiusEnd": 4}
    spec["encoding"] = {
        "y": {
            "field": label_field,
            "type": "nominal",
            "title": None,
            "sort": "-x",
            "axis": {"labelLimit": 120},
        },
        "x": {"field": "count", "type": "quantitative", "title": "Events"},
        "color": {
            "field": label_field,
            "type": "nominal",
            "legend": None,
            "scale": {"domain": domain, "range": colors},
        },
    }
    return spec


def _severity_timeline_spec(title: str, query: str, *, subtitle: str = "") -> dict:
    spec = _vega_lite(title, query, subtitle=subtitle)
    spec["mark"] = {"type": "area", "tooltip": True, "interpolate": "monotone", "opacity": 0.75}
    spec["encoding"] = {
        "x": {
            "field": "bucket",
            "type": "temporal",
            "title": None,
            "axis": {"labelAngle": 0, "tickCount": 8},
        },
        "y": {"field": "count", "type": "quantitative", "title": "Logs", "stack": "zero"},
        "color": {
            "field": "severity",
            "type": "nominal",
            "title": None,
            "scale": {
                "domain": ["INFO", "ERROR", "WARN"],
                "range": ["#54B399", "#BF4040", "#F5A623"],
            },
        },
    }
    return spec


def _fault_logs_table_spec() -> dict:
    query = (
        f"FROM {FAULT_STREAM} "
        f"| WHERE @timestamp >= ?_tstart AND @timestamp <= ?_tend "
        f'AND severity_text == "ERROR" AND body.text LIKE "*-*" '
        f"| EVAL log_msg = COALESCE(TO_STRING(body.text), TO_STRING(message), \"(no message)\"), "
        f"fault = {FAULT_CASE}, "
        f'severity = COALESCE(TO_STRING(severity_text), "ERROR"), event_time = @timestamp '
        f"| SORT event_time DESC "
        f"| LIMIT 30"
    )
    return {
        "$schema": "https://vega.github.io/schema/vega/v6.json",
        "title": {"text": "Recent network fault logs", "color": "#ddd"},
        "autosize": {"type": "fit", "contains": "padding"},
        "padding": 8,
        "config": VEGA_CONFIG,
        "data": [
            {
                "name": "logs",
                "url": {"%type%": "esql", "%timefield%": "@timestamp", "query": query, "%context%": True},
                "format": {"type": "json", "property": "values"},
                "transform": [
                    {"type": "window", "ops": ["row_number"], "as": ["row"]},
                    {
                        "type": "formula",
                        "as": "line",
                        "expr": (
                            "isValid(datum.event_time)"
                            " ? timeFormat(toDate(datum.event_time), '%Y-%m-%d %H:%M:%S')"
                            " : '(unknown time)'"
                            " + '  [' + (datum.fault || 'Other') + ']  '"
                            " + slice(datum.log_msg || '(no message)', 0, 130)"
                        ),
                    },
                ],
            }
        ],
        "scales": [
            {
                "name": "y",
                "type": "band",
                "domain": {"data": "logs", "field": "row"},
                "range": "height",
                "padding": 0.04,
            }
        ],
        "marks": [
            {
                "type": "text",
                "from": {"data": "logs"},
                "encode": {
                    "update": {
                        "x": {"value": 4},
                        "y": {"scale": "y", "field": "row", "band": 0.5},
                        "text": {"field": "line"},
                        "fontSize": {"value": 11},
                        "fill": {"value": "#cccccc"},
                    }
                },
            }
        ],
    }


def _visualizations() -> list[tuple[str, str, dict]]:
    fault_eval = f"| EVAL fault = {FAULT_CASE}"
    return [
        (
            "adaptive-networks-noc-fault-events",
            "Fault events",
            _metric_spec(
                "Fault events",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"| STATS count = COUNT(*)",
                subtitle="Cisco-style ERROR signatures",
                color="#6092C0",
            ),
        ),
        (
            "adaptive-networks-noc-fault-types",
            "Active fault types",
            _metric_spec(
                "Active fault types",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"{fault_eval} | STATS count = COUNT_DISTINCT(fault)",
                subtitle="Distinct fault classes in range",
                color="#54B399",
            ),
        ),
        (
            "adaptive-networks-noc-high-severity-pct",
            "High severity (%)",
            _percent_metric_spec(
                "High severity (%)",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"| EVAL is_high = CASE(body.text LIKE \"*SPANTREE*\" OR body.text LIKE \"*BGP-3*\", 1, 0) "
                f"| STATS total = COUNT(*), high = SUM(is_high) "
                f"| EVAL pct = CASE(total > 0, ROUND(high * 100.0 / total, 1), 0.0) "
                f"| KEEP pct",
                subtitle="STP + BGP share of fault events",
                warn_above=40.0,
            ),
        ),
        (
            "adaptive-networks-noc-l2-fault-pct",
            "L2 / access (%)",
            _percent_metric_spec(
                "L2 / access (%)",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"| EVAL is_l2 = CASE(body.text LIKE \"*SW_MATM*\" OR body.text LIKE \"*INTF-4*\", 1, 0) "
                f"| STATS total = COUNT(*), l2 = SUM(is_l2) "
                f"| EVAL pct = CASE(total > 0, ROUND(l2 * 100.0 / total, 1), 0.0) "
                f"| KEEP pct",
                subtitle="MAC flap + interface errors",
                warn_above=60.0,
            ),
        ),
        (
            "adaptive-networks-noc-fault-timeline",
            "Fault types over time",
            _stacked_area_spec(
                "Fault types over time",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"{fault_eval} "
                f"| STATS count = COUNT(*) BY bucket = DATE_TRUNC(5 minutes, @timestamp), fault "
                f"| SORT bucket ASC",
                color_field="fault",
                subtitle="Stacked by fault class (CH01–CH04)",
            ),
        ),
        (
            "adaptive-networks-noc-fault-mix",
            "Fault mix by type",
            _horizontal_bar_spec(
                "Fault mix by type",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} AND {FAULT_FILTER} "
                f"{fault_eval} | STATS count = COUNT(*) BY fault | SORT count DESC",
                subtitle="Distribution across simulated channels",
            ),
        ),
        (
            "adaptive-networks-noc-controller-health",
            "Controller log volume",
            _metric_spec(
                "Controller log volume",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} "
                f"| STATS count = COUNT(*)",
                subtitle="All severities · network-controller",
                color="#9170B8",
            ),
        ),
        (
            "adaptive-networks-noc-severity-timeline",
            "Logs by severity",
            _severity_timeline_spec(
                "Logs by severity",
                f"FROM {LOGS_INDEX} | WHERE {TIME_WHERE} AND {SERVICE_FILTER} "
                f"| STATS count = COUNT(*) BY bucket = DATE_TRUNC(5 minutes, @timestamp), severity_text "
                f"| RENAME severity_text AS severity | SORT bucket ASC",
                subtitle="Baseline INFO polling vs ERROR faults",
            ),
        ),
        (
            "adaptive-networks-noc-fault-logs",
            "Recent network fault logs",
            _fault_logs_table_spec(),
        ),
    ]


def _build_vis_object(viz_id: str, title: str, spec: dict) -> dict:
    spec_string = json.dumps(spec, indent=2)
    vis_state = {
        "title": title,
        "type": "vega",
        "params": {"spec": spec_string},
        "aggs": [],
    }
    return {
        "attributes": {
            "description": "",
            "kibanaSavedObjectMeta": {"searchSourceJSON": "{}"},
            "title": title,
            "uiStateJSON": "{}",
            "visState": json.dumps(vis_state),
        },
        "coreMigrationVersion": "8.8.0",
        "id": viz_id,
        "managed": False,
        "references": [],
        "type": "visualization",
        "typeMigrationVersion": "8.5.0",
    }


def _dashboard_panels() -> tuple[list[dict], list[dict]]:
    # Web Traffic-style grid (48 columns)
    layout = [
        ("adaptive-networks-noc-fault-events", 0, 2, 12, 7),
        ("adaptive-networks-noc-fault-types", 12, 2, 12, 7),
        ("adaptive-networks-noc-high-severity-pct", 24, 2, 12, 7),
        ("adaptive-networks-noc-l2-fault-pct", 36, 2, 12, 7),
        ("adaptive-networks-noc-fault-timeline", 0, 9, 30, 14),
        ("adaptive-networks-noc-fault-mix", 30, 9, 18, 14),
        ("adaptive-networks-noc-controller-health", 30, 23, 9, 7),
        ("adaptive-networks-noc-severity-timeline", 39, 23, 9, 7),
        ("adaptive-networks-noc-fault-logs", 0, 23, 30, 12),
    ]

    panels: list[dict] = [
        {
            "type": "DASHBOARD_MARKDOWN",
            "embeddableConfig": {
                "content": (
                    "## Adaptive Networks NOC\n"
                    "Telemetry sources on **otel-demo**:\n"
                    "- **OTel logs** — Cisco syslog mnemonics → `logs.otel.adaptive-networks`\n"
                    "- **OTel metrics** — `network.*` gauges via OTLP → `metrics-*`\n"
                    "- **Prometheus metrics** — otel-demo shop/K8s scrape targets (hybrid RCA)\n\n"
                    "Inject faults via the [demo UI](https://adaptive-networks.vercel.app) or "
                    "`python simulator/chaos_inject.py on <1-4>`."
                )
            },
            "panelIndex": "p_intro",
            "gridData": {"h": 2, "i": "p_intro", "w": 48, "x": 0, "y": 0},
        }
    ]
    references: list[dict] = []

    for index, (viz_id, x, y, w, h) in enumerate(layout):
        panel_index = str(index + 1)
        panel_ref = f"panel_{index}"
        panels.append(
            {
                "embeddableConfig": {},
                "gridData": {"x": x, "y": y, "w": w, "h": h, "i": panel_index},
                "panelIndex": panel_index,
                "panelRefName": panel_ref,
                "type": "visualization",
            }
        )
        references.append({"id": viz_id, "name": panel_ref, "type": "visualization"})

    return panels, references


def generate_dashboard_ndjson() -> str:
    lines: list[str] = []

    for viz_id, title, spec in _visualizations():
        lines.append(json.dumps(_build_vis_object(viz_id, title, spec), separators=(",", ":")))

    panels, references = _dashboard_panels()
    dashboard = {
        "attributes": {
            "description": "Network operations center view for simulated router/switch faults (Adaptive Networks demo)",
            "kibanaSavedObjectMeta": {
                "searchSourceJSON": json.dumps(
                    {
                        "query": {
                            "language": "kuery",
                            "query": 'service.name: "network-controller"',
                        },
                        "filter": [],
                    }
                )
            },
            "optionsJSON": json.dumps(
                {
                    "hidePanelTitles": False,
                    "useMargins": True,
                    "syncColors": False,
                    "syncCursor": True,
                    "syncTooltips": True,
                }
            ),
            "panelsJSON": json.dumps(panels),
            "refreshInterval": {"pause": False, "value": 30000},
            "timeFrom": "now-24h",
            "timeRestore": True,
            "timeTo": "now",
            "title": "Adaptive Networks NOC",
            "version": 1,
        },
        "coreMigrationVersion": "8.8.0",
        "id": DASHBOARD_ID,
        "managed": False,
        "references": references,
        "type": "dashboard",
        "typeMigrationVersion": "10.3.0",
    }
    lines.append(json.dumps(dashboard, separators=(",", ":")))
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(generate_dashboard_ndjson(), end="")
