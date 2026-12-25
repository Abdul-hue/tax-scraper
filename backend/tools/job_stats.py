"""Offline timing percentiles from saved Scraper API logs (Stage 4).

Run it by hand on a copy of the logs. It is not a service, reads nothing but
its input and needs only the standard library.

    docker logs <container> > api.log 2>&1
    python tools/job_stats.py api.log
    docker logs <container> 2>&1 | python tools/job_stats.py

It reads two kinds of line and ignores every other line:

* Stage 4 request lines (app/core/request_timing.py):
      request method=GET route=/scrapers/idu status=200 duration_ms=48213 outcome=ok
  grouped per method and route, statistic: duration_ms.
* Stage 5 job lines (guide, Stage 4 step 2; written from Stage 5):
      job=<name> kind=<browser|api> queue_wait_ms=… run_ms=… total_ms=…
      outcome=<ok|error|busy|timeout|cancelled_while_running> slot=<i>
  grouped per job name, statistics: queue_wait_ms, run_ms, total_ms. Extra
  key=value fields (such as EIIR's truncated / pages_read) are allowed. A
  timing field that is absent from a line (a job turned away as busy may
  never have run) is left out of that field's numbers, not counted as 0.

For each group it prints the count, the outcome counts and, per statistic,
p50 / p95 / p99 / max by the nearest-rank method (no averages). A line that
looks like a timing record but cannot be read is counted as malformed and
skipped.

Batch 4 adds, only for groups whose lines carry them (other groups print
exactly as before):

* EIIR's ``truncated`` / ``pages_read`` (Q17): the truncated count and rate,
  pages read, and how many jobs waited 1 s or more for a slot (``queued``) and
  read more than one page: the jobs a page budget measured from arrival would
  have cut short.
* ``cache_shadow`` (Q29, ``app/core/cache_shadow.py``): hits and misses, the hit
  rate, ``same`` (a hit whose data equalled the first answer), the hit rate a
  real cache with a TTL of 1 h / 6 h / 24 h would have had (hits younger than
  the TTL; approximate, since a real cache would refresh an expired entry), and
  the data size a cache would hold per entry.
* ``--caller-timeout-ms N``: per job group, how many jobs took longer than N ms
  from arrival (``total_ms``), e.g. 60000 for CAT's EIIR timeout. A caller has
  given up on those, whatever the job returned.

Unknown or unreadable extra fields are ignored, as before.
"""
from __future__ import annotations

import argparse
import io
import math
import re
import sys
from collections import Counter

REQUEST_FIELDS = ("method", "route", "status", "duration_ms", "outcome")
REQUEST_METRICS = ("duration_ms",)
JOB_REQUIRED = ("job", "kind", "outcome")
JOB_METRICS = ("queue_wait_ms", "run_ms", "total_ms")
PERCENTILES = (50, 95, 99)
SHADOW_TTLS_S = (3600, 6 * 3600, 24 * 3600)
QUEUED_MS = 1000

# The record runs from its marker to the end of the line; _fields() then
# requires every token to be key=value.
_REQUEST_MARK = re.compile(r"(?:^|\s)request (method=\S*(?:\s+\S+)*)\s*$")
_JOB_MARK = re.compile(r"(?:^|\s)(job=\S*(?:\s+\S+)*)\s*$")
_LOOKS_LIKE_JOB = re.compile(r"(?:^|\s)job=")
_LOOKS_LIKE_REQUEST = re.compile(r"(?:^|\s)request method=")

MALFORMED = object()


def percentile(values, p):
    """Nearest-rank percentile of a non-empty list: the smallest value with at
    least p% of the values at or below it."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def _fields(text):
    out = {}
    for token in text.split():
        key, sep, value = token.partition("=")
        if not sep or not key or key in out:
            return None
        out[key] = value
    return out


def _non_negative_int(value):
    if not value.isdigit():
        return None
    return int(value)


_BOOL = {"true": True, "false": False}


def _flags(fields):
    """The known extra fields of a job line (Q17, Q29), typed; anything
    unreadable is left out."""
    out = {}
    for key in ("truncated", "cache_shadow_same"):
        if fields.get(key) in _BOOL:
            out[key] = _BOOL[fields[key]]
    for key in ("pages_read", "cache_shadow_age_s", "cache_shadow_bytes"):
        number = _non_negative_int(fields.get(key, ""))
        if number is not None:
            out[key] = number
    if fields.get("cache_shadow") in ("hit", "miss"):
        out["cache_shadow"] = fields["cache_shadow"]
    return out


def parse_line(line):
    """A record dict, None for a line that is not a timing record, or
    MALFORMED for a timing record that cannot be read."""
    match = _REQUEST_MARK.search(line)
    if match:
        fields = _fields(match.group(1))
        if fields is None or any(not fields.get(k) for k in REQUEST_FIELDS):
            return MALFORMED
        duration = _non_negative_int(fields["duration_ms"])
        if duration is None or _non_negative_int(fields["status"]) is None:
            return MALFORMED
        return {
            "type": "request",
            "group": f"request {fields['method']} {fields['route']}",
            "outcome": fields["outcome"],
            "metrics": {"duration_ms": duration},
        }

    match = _JOB_MARK.search(line)
    if match:
        fields = _fields(match.group(1))
        if fields is None or any(not fields.get(k) for k in JOB_REQUIRED):
            return MALFORMED
        metrics = {}
        for key in JOB_METRICS:
            if key in fields:
                number = _non_negative_int(fields[key])
                if number is None:
                    return MALFORMED
                metrics[key] = number
        if not metrics:
            return MALFORMED
        return {
            "type": "job",
            "group": f"job {fields['job']}",
            "kind": fields["kind"],
            "outcome": fields["outcome"],
            "metrics": metrics,
            "flags": _flags(fields),
        }

    if _LOOKS_LIKE_REQUEST.search(line) or _LOOKS_LIKE_JOB.search(line):
        return MALFORMED
    return None


def _new_extras():
    return {"truncated": Counter(), "pages_read": [], "queued": 0, "queued_multi_page": 0,
            "queued_truncated": 0, "shadow": Counter(), "shadow_same": Counter(),
            "shadow_ages": [], "shadow_bytes": [], "over_caller_timeout": 0}


def _add_extras(extras, record, caller_timeout_ms):
    flags = record.get("flags") or {}
    metrics = record["metrics"]
    if caller_timeout_ms is not None and metrics.get("total_ms", -1) > caller_timeout_ms:
        extras["over_caller_timeout"] += 1
    if "truncated" in flags:
        extras["truncated"][flags["truncated"]] += 1
        pages = flags.get("pages_read")
        if pages is not None:
            extras["pages_read"].append(pages)
        if metrics.get("queue_wait_ms", 0) >= QUEUED_MS:
            extras["queued"] += 1
            if pages is not None and pages > 1:
                extras["queued_multi_page"] += 1
            if flags["truncated"]:
                extras["queued_truncated"] += 1
    if "cache_shadow" in flags:
        extras["shadow"][flags["cache_shadow"]] += 1
        if "cache_shadow_bytes" in flags:
            extras["shadow_bytes"].append(flags["cache_shadow_bytes"])
        if flags["cache_shadow"] == "hit":
            if "cache_shadow_same" in flags:
                extras["shadow_same"][flags["cache_shadow_same"]] += 1
            if "cache_shadow_age_s" in flags:
                extras["shadow_ages"].append(flags["cache_shadow_age_s"])


def _stat(values):
    return {"n": len(values), "max": max(values),
            **{f"p{p}": percentile(values, p) for p in PERCENTILES}}


def summarise(lines, caller_timeout_ms=None):
    groups = {}
    malformed = 0
    records = 0
    for line in lines:
        record = parse_line(line.rstrip("\r\n"))
        if record is None:
            continue
        if record is MALFORMED:
            malformed += 1
            continue
        records += 1
        group = groups.setdefault(record["group"], {
            "type": record["type"], "count": 0, "outcomes": Counter(),
            "kinds": Counter(), "metrics": {}, "extras": _new_extras(),
        })
        group["count"] += 1
        group["outcomes"][record["outcome"]] += 1
        if "kind" in record:
            group["kinds"][record["kind"]] += 1
        for key, value in record["metrics"].items():
            group["metrics"].setdefault(key, []).append(value)
        if record["type"] == "job":
            _add_extras(group["extras"], record, caller_timeout_ms)

    for group in groups.values():
        group["stats"] = {key: _stat(values) for key, values in group["metrics"].items()}
    return {"records": records, "malformed": malformed, "groups": groups,
            "caller_timeout_ms": caller_timeout_ms}


def _pct(part, whole):
    return f"{100.0 * part / whole:.1f}%" if whole else "n/a"


def _stat_text(stat):
    return (f"n={stat['n']:<6} p50={stat['p50']:<8} p95={stat['p95']:<8} "
            f"p99={stat['p99']:<8} max={stat['max']}")


def _extras_report(group, caller_timeout_ms):
    extras = group.get("extras")
    if not extras:
        return []
    out = []
    if caller_timeout_ms is not None and group["type"] == "job":
        out.append(f"  over caller timeout ({caller_timeout_ms} ms total): "
                   f"{extras['over_caller_timeout']} of {group['count']}")
    truncated = extras["truncated"]
    seen = truncated[True] + truncated[False]
    if seen:
        out.append(f"  truncated: {truncated[True]} of {seen} ({_pct(truncated[True], seen)})")
        if extras["pages_read"]:
            out.append(f"  {'pages_read':<14} {_stat_text(_stat(extras['pages_read']))}")
        out.append(f"  queued >= {QUEUED_MS} ms: {extras['queued']} (multi-page: "
                   f"{extras['queued_multi_page']}, truncated: {extras['queued_truncated']})")
    shadow = extras["shadow"]
    observed = shadow["hit"] + shadow["miss"]
    if observed:
        same = extras["shadow_same"]
        out.append(f"  cache_shadow: hit={shadow['hit']} miss={shadow['miss']} "
                   f"hit rate {_pct(shadow['hit'], observed)}; "
                   f"same={same[True]} different={same[False]}")
        ttls = " ".join(
            f"{ttl // 3600}h={_pct(sum(1 for a in extras['shadow_ages'] if a < ttl), observed)}"
            for ttl in SHADOW_TTLS_S)
        out.append(f"  cache_shadow hit rate by TTL (approx.): {ttls}")
        if extras["shadow_bytes"]:
            out.append(f"  {'cache_bytes':<14} {_stat_text(_stat(extras['shadow_bytes']))}")
    return out


def format_report(summary):
    out = [f"timing records: {summary['records']}  malformed lines skipped: {summary['malformed']}"]
    if not summary["groups"]:
        out.append("No timing records found.")
        return "\n".join(out) + "\n"
    for name in sorted(summary["groups"]):
        group = summary["groups"][name]
        heading = name
        if group["kinds"]:
            heading += "  (kind: " + ", ".join(sorted(group["kinds"])) + ")"
        out.append("")
        out.append(heading)
        outcomes = " ".join(f"{k}={v}" for k, v in sorted(group["outcomes"].items()))
        out.append(f"  count={group['count']}  outcomes: {outcomes}")
        order = REQUEST_METRICS if group["type"] == "request" else JOB_METRICS
        for key in order:
            stat = group["stats"].get(key)
            if stat is None:
                continue
            out.append(
                f"  {key:<14} n={stat['n']:<6} p50={stat['p50']:<8} p95={stat['p95']:<8} "
                f"p99={stat['p99']:<8} max={stat['max']}"
            )
        out.extend(_extras_report(group, summary.get("caller_timeout_ms")))
    return "\n".join(out) + "\n"


def _read(paths, stdin):
    if not paths or paths == ["-"]:
        yield from stdin
        return
    for path in paths:
        if path == "-":
            yield from stdin
            continue
        with open(path, encoding="utf-8", errors="replace") as handle:
            yield from handle


def main(argv=None, stdin=None, stdout=None):
    parser = argparse.ArgumentParser(
        description="Percentiles of Stage 4 request and Stage 5 job timing lines in saved logs.")
    parser.add_argument("logs", nargs="*", help="log files; none or '-' reads stdin")
    parser.add_argument("--caller-timeout-ms", type=int, default=None, metavar="N",
                        help="per job group, count jobs whose total_ms exceeds N "
                             "(e.g. 60000 for CAT's EIIR timeout)")
    args = parser.parse_args(argv)
    if args.caller_timeout_ms is not None and args.caller_timeout_ms < 0:
        parser.error("--caller-timeout-ms must be 0 or more")
    if stdin is None:
        stdin = io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8", errors="replace")
    stdout = stdout or sys.stdout
    stdout.write(format_report(summarise(_read(args.logs, stdin), args.caller_timeout_ms)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
