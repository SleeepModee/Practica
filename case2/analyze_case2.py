"""Discover the observed purchase process using Python's standard library.

Reproduce: python analyze_case2.py --input students.csv --output .
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path

START = "Регистрация заявки"
CHECK = "Первичная проверка"
MANAGER = "Согласование руководителем"
BUDGET = "Проверка бюджета"
EXTRA = "Дополнительное согласование"
EXECUTE = "Исполнение закупки"
REWORK = "Доработка заявки"
SUCCESS = "Заявка выполнена"
REJECTED = "Заявка отклонена"
CANCELLED = "Заявка отменена"
ENDS = {SUCCESS, REJECTED, CANCELLED}


def write_csv(path, fields, rows):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def description(route, outcome):
    returns = route.count(REWORK)
    if outcome == "cancelled":
        return "Отмена руководителем"
    if outcome == "rejected":
        return "Отказ на первичной проверке" if route[-2] == CHECK else "Отказ руководителя"
    if returns:
        return ("Один возврат" if returns == 1 else f"Возвратов: {returns}") + (" и дополнительное согласование" if EXTRA in route else "")
    return "Дополнительное согласование без возвратов" if EXTRA in route else "Прямой маршрут без возвратов"


def trie_accepts(root, route):
    node = root
    for action in route:
        if action not in node["next"]:
            return False
        node = node["next"][action]
    return node["terminal"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(__file__).resolve().parents[2] / "students.csv")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with args.input.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    groups = defaultdict(list)
    for r in rows:
        r["index"] = int(r["EventIndex"])
        r["time"] = datetime.fromisoformat(r["Timestamp"])
        r["amount"] = Decimal(r["Amount"])
        assert r["time"].tzinfo is not None
        groups[r["ProcessInstanceId"]].append(r)
    for g in groups.values():
        g.sort(key=lambda r: r["index"])

    checks = {
        "duplicate_event_ids": len(rows)-len({r["EventId"] for r in rows}),
        "duplicate_event_rows": len(rows)-len({tuple((k, v) for k, v in r.items() if k not in ["index", "time", "amount"]) for r in rows}),
        "bad_indices": sum([r["index"] for r in g] != list(range(1, len(g)+1)) for g in groups.values()),
        "backwards_time": sum(any(a["time"] > b["time"] for a, b in zip(g, g[1:])) for g in groups.values()),
        "bad_boundaries": sum(g[0]["EventType"] != "process_started" or g[-1]["EventType"] != "process_completed" or
            sum(r["EventType"] == "process_started" for r in g) != 1 or sum(r["EventType"] == "process_completed" for r in g) != 1 for g in groups.values()),
        "context_changes": sum(any(len({r[c] for r in g}) != 1 for c in ["Amount", "TemplateVersion"]) for g in groups.values()),
        "unexpected_event_types": sum(r["EventType"] not in {"process_started", "task_completed", "process_completed"} for r in rows),
        "missing_human_executor_or_task": sum(not r["UserId"] or not r["TaskId"] or not r["Role"] for r in rows if r["EventType"] == "task_completed"),
        "bad_technical_fields": sum(bool(r["UserId"] or r["TaskId"]) or r["Role"] != "system" for r in rows if r["EventType"] != "task_completed"),
        "invalid_end_result": sum(g[-1]["Result"] != {SUCCESS: "fulfilled", REJECTED: "rejected", CANCELLED: "cancelled"}.get(g[-1]["ActivityName"]) for g in groups.values()),
        "human_outside_work_calendar": sum(r["time"].weekday() >= 5 or not (9 <= r["time"].hour < 18) for r in rows if r["EventType"] == "task_completed"),
    }
    human_ids = [r["TaskId"] for r in rows if r["EventType"] == "task_completed"]
    checks["duplicate_task_ids"] = len(human_ids)-len(set(human_ids))
    id_names, name_ids = defaultdict(set), defaultdict(set)
    for r in rows:
        id_names[r["ActivityId"]].add(r["ActivityName"])
        name_ids[r["ActivityName"]].add(r["ActivityId"])
    checks["ambiguous_activity_ids"] = sum(len(v) != 1 for v in id_names.values())
    checks["ambiguous_activity_names"] = sum(len(v) != 1 for v in name_ids.values())
    assert not any(checks.values()), checks

    route_ids = defaultdict(list)
    route_outcomes = {}
    process_info = []
    pairs, pair_cases, pair_results = Counter(), defaultdict(set), defaultdict(Counter)
    activity_events, activity_cases, activity_roles = Counter(), defaultdict(set), defaultdict(Counter)
    result_next = defaultdict(Counter)
    for pid, g in sorted(groups.items()):
        route = tuple(r["ActivityName"] for r in g)
        route_ids[route].append(pid)
        route_outcomes[route] = g[-1]["Result"]
        process_info.append({"id": pid, "route": route, "amount": g[0]["amount"], "result": g[-1]["Result"], "returns": route.count(REWORK), "extra": EXTRA in route})
        for r in g:
            activity_events[r["ActivityName"]] += 1
            activity_cases[r["ActivityName"]].add(pid)
            activity_roles[r["ActivityName"]][r["Role"]] += 1
        for a, b in zip(g, g[1:]):
            key = (a["ActivityName"], b["ActivityName"])
            pairs[key] += 1
            pair_cases[key].add(pid)
            pair_results[key][a["Result"]] += 1
            result_next[(a["ActivityName"], a["Result"])][b["ActivityName"]] += 1
    variants, variant_detail = [], []
    for i, (route, ids) in enumerate(sorted(route_ids.items(), key=lambda p: (-len(p[1]), p[0])), 1):
        variant = f"V{i}"
        variants.append({"Variant": variant, "Route": " > ".join(route), "NumberOfCases": len(ids), "Share": f"{len(ids)/len(groups):.6f}"})
        variant_detail.append({**variants[-1], "Description": description(route, route_outcomes[route]),
                               "Result": route_outcomes[route], "ReturnCount": route.count(REWORK), "ExtraApproval": EXTRA in route,
                               "ExampleProcessInstanceId": min(ids), "Actions": list(route)})
    assert sum(v["NumberOfCases"] for v in variants) == len(groups)
    assert sum(Decimal(v["Share"]) for v in variants) == Decimal(1)
    write_csv(out / "variants.csv", ["Variant", "Route", "NumberOfCases", "Share"], variants)
    write_csv(out / "student_transitions.csv", ["SourceActivity", "TargetActivity"],
              [{"SourceActivity": a, "TargetActivity": b} for a, b in sorted(pairs)])
    transitions = [{"SourceActivity": a, "TargetActivity": b, "Occurrences": n, "NumberOfCases": len(pair_cases[a,b]),
                    "SourceResults": "; ".join(f"{k or '(empty)'}:{v}" for k, v in sorted(pair_results[a,b].items()))} for (a,b),n in sorted(pairs.items())]
    write_csv(out / "transition_frequencies.csv", ["SourceActivity", "TargetActivity", "Occurrences", "NumberOfCases", "SourceResults"], transitions)
    # Keep registration and the three meaningful ending activities. No artificial start/end or gateways.
    assert sum(pairs.values()) == len(rows)-len(groups)

    # Prefix trie accepts exactly the observed complete activity sequences.
    trie = {"terminal": False, "next": {}}
    trie_nodes = 1
    for route in route_ids:
        node = trie
        for a in route:
            if a not in node["next"]:
                node["next"][a] = {"terminal": False, "next": {}}
                trie_nodes += 1
            node = node["next"][a]
        node["terminal"] = True
    assert all(trie_accepts(trie, r) for r in route_ids)
    followers = defaultdict(set)
    for a, b in pairs:
        followers[a].add(b)
    max_length = max(map(len, route_ids))
    dfg_routes = set()
    def enumerate_dfg(path):
        if path[-1] in ENDS:
            dfg_routes.add(tuple(path))
        elif len(path) < max_length:
            for a in sorted(followers[path[-1]]):
                enumerate_dfg(path+[a])
    enumerate_dfg([START])
    unseen = sorted(dfg_routes-set(route_ids), key=lambda r:(len(r), r))
    assert not any(trie_accepts(trie, r) for r in unseen)
    success = [p for p in process_info if p["result"] == "fulfilled"]
    no_extra = [p["amount"] for p in success if not p["extra"]]
    with_extra = [p["amount"] for p in success if p["extra"]]
    activities = [{"ActivityName": a, "Events": activity_events[a], "NumberOfCases": len(activity_cases[a]),
                   "Roles": "; ".join(activity_roles[a])} for a in [START,CHECK,MANAGER,REWORK,BUDGET,EXTRA,EXECUTE,SUCCESS,REJECTED,CANCELLED]]
    write_csv(out / "activity_frequencies.csv", ["ActivityName", "Events", "NumberOfCases", "Roles"], activities)
    result_counts = Counter(p["result"] for p in process_info)
    summaries = {
        "events": len(rows), "cases": len(groups), "activities": len(activity_events), "human_events": len(human_ids),
        "variants": variant_detail, "transitions": transitions, "activity_counts": activities,
        "outcomes": dict(result_counts), "return_distribution": {str(k):v for k,v in sorted(Counter(p['returns'] for p in process_info).items())},
        "source_time_min": min(r["Timestamp"] for r in rows), "source_time_max": max(r["Timestamp"] for r in rows),
        "checks": checks, "source_sha256": hashlib.sha256(args.input.read_bytes()).hexdigest(), "python": platform.python_version(),
        "conditional_extra": {"eligible_successful_cases":len(success), "with_extra":len(with_extra), "without_extra":len(no_extra),
            "max_amount_without_extra":str(max(no_extra)), "min_amount_with_extra":str(min(with_extra)),
            "separated_by_amount":max(no_extra)<min(with_extra)},
        "result_conditioned_transitions": [{"SourceActivity":a,"SourceResult":r,"Targets":dict(c)} for (a,r),c in sorted(result_next.items())],
        "discovery_comparison": {"dfg_nodes":len(activity_events), "dfg_edges":len(pairs), "trie_nodes":trie_nodes,
            "observed_complete_routes":len(route_ids), "max_observed_route_length":max_length,
            "dfg_complete_routes_up_to_max_length":len(dfg_routes), "unobserved_routes_up_to_max_length":len(unseen),
            "unobserved_examples":[" > ".join(r) for r in unseen[:3]], "all_observed_accepted":True, "unobserved_examples_rejected_by_trie":True},
        "verification": {"variant_case_sum":sum(v['NumberOfCases'] for v in variants), "variant_share_sum":"1.000000",
            "direct_transition_occurrences":sum(pairs.values()), "every_route_edge_in_dfg":all((a,b) in pairs for r in route_ids for a,b in zip(r,r[1:])),
            "all_source_rows_used":True, "observed_models_coverage":1.0},
    }
    (out / "summary.json").write_text(json.dumps(summaries,ensure_ascii=False,indent=2),encoding="utf-8")
    (out / "observed_route_trie.json").write_text(json.dumps(trie,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({k:v for k,v in summaries.items() if k not in ["variants","transitions","activity_counts","result_conditioned_transitions"]},ensure_ascii=False,indent=2))


if __name__ == "__main__":
    main()
