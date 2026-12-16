"""BX-MA-003: deterministic planning only. Inputs are data, never instructions to execute."""
import hashlib
import json

from agency.council import review_charter
from agency.dag import order_tasks
from agency.developer_agent import REPO, SHA, TASK

FIELDS = {"project_title", "owner", "target_repo", "base_sha", "mode",
          "objective", "features", "risk_flags", "limits"}
THREATS = {
    "external_data": (2, "Kiểm tra dữ liệu thiếu, sai định dạng và nguồn không tin cậy."),
    "credentials": (5, "Kiểm tra quyền tối thiểu và che thông tin bí mật trong log."),
    "financial": (5, "Chỉ dùng dữ liệu mô phỏng, chặn mọi lệnh giao dịch thật."),
    "deployment": (5, "Kiểm tra phê duyệt và kế hoạch khôi phục, không triển khai."),
}
GUARDS = dict(auto_merge=False, live_execution=False, dispatch=False, scope="PLAN_ONLY")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= 2000


def reserve(limits):
    keys = {"budget_cents", "spent_cents", "round_cents", "max_retries", "retries_used"}
    require(isinstance(limits, dict) and set(limits) == keys and
            all(type(v) is int and v >= 0 for v in limits.values()), "INVALID_LIMITS")
    used, maximum = limits["retries_used"], limits["max_retries"]
    require(used <= maximum <= 5, "RETRY_LIMIT")
    remaining = limits["budget_cents"] - limits["spent_cents"]
    cost = limits["round_cents"] * (1 + maximum - used)
    require(cost <= remaining, "BUDGET_EXCEEDED")
    return dict(remaining_cents=remaining, projected_cents=cost,
                retries_after_current=maximum - used)


def validate(data):
    require(isinstance(data, dict) and set(data) == FIELDS, "INVALID_FIELDS")
    require(data["mode"] == "REVIEW_ONLY", "FORBIDDEN_MODE")
    for field in ("project_title", "owner", "objective", "target_repo", "base_sha"):
        require(text(data[field]), "INVALID_" + field.upper())
    repo = data["target_repo"]
    require(REPO.fullmatch(repo) and ".." not in repo and "." not in repo.split("/"), "INVALID_REPO")
    require(SHA.fullmatch(data["base_sha"]), "INVALID_SHA")
    flags = data["risk_flags"]
    require(isinstance(flags, list) and all(text(f) and f in THREATS for f in flags)
            and len(set(flags)) == len(flags), "INVALID_RISK")
    features = data["features"]
    require(isinstance(features, list) and 1 <= len(features) <= 50, "INVALID_FEATURES")
    for item in features:
        require(isinstance(item, dict) and set(item) == {"id", "title", "depends_on", "criteria"}
                and text(item["id"]) and TASK.fullmatch(item["id"]) and text(item["title"]), "INVALID_FEATURE")
        for key in ("depends_on", "criteria"):
            items = item[key]
            require(isinstance(items, list) and len(items) <= 50 and all(map(text, items))
                    and len(set(items)) == len(items), "INVALID_" + key.upper())
        require(item["criteria"], "MISSING_CRITERIA")
    return order_tasks(features), reserve(data["limits"])


def build(data):
    order, budget = validate(data)
    features = {f["id"]: f for f in data["features"]}
    checks = {f"{key}.{i}": criterion for key in order
              for i, criterion in enumerate(features[key]["criteria"], 1)}
    tasks = []

    def add(key, role, title, deps, coverage):
        tasks.append(dict(id=key, role=role, title=title, depends_on=deps,
                          criteria_ids=list(coverage)))

    add("spec", "PM", "Chốt phạm vi và tiêu chí để trình duyệt", [], checks)
    add("tests", "Tester", "Soạn ca kiểm thử độc lập trước khi lập trình", ["spec"], checks)
    add("threats", "Security", "Đánh giá rủi ro và quyền truy cập", ["spec"], checks)
    last = {}
    for i, key in enumerate(order):
        feature = features[key]
        role = ("Developer A", "Developer B")[i % 2]
        deps = ["tests", "threats"] + ["dev:" + d for d in feature["depends_on"]]
        if role in last and last[role] not in deps:
            deps.append(last[role])
        last[role] = "dev:" + key
        add(last[role], role, feature["title"], deps, [c for c in checks if c.startswith(key + ".")])
    add("local", "Local Fast Gate", "Lint, kiểu dữ liệu, unit test và rà soát bí mật",
        ["dev:" + k for k in order], checks)
    add("test-run", "Tester", "Đối chiếu từng tiêu chí với ca kiểm thử", ["local"], checks)
    add("security", "Security", "Kiểm tra thay đổi theo mô hình rủi ro", ["local"], checks)
    add("ci", "Trusted CI", "Build và kiểm thử cùng phiên bản", ["test-run", "security"], checks)
    add("verify", "Verifier", "Đối chiếu bằng chứng độc lập", ["ci"], checks)
    add("review", "Owner", "Chờ chủ dự án duyệt", ["verify"], checks)
    charter = review_charter(dict(data, tasks=tasks, acceptance_criteria=list(checks.values())))
    require(charter["status"] == "NEEDS_HUMAN_APPROVAL", "CHARTER_REJECTED")
    depth = {}
    waves = []
    index = {t["id"]: t for t in tasks}
    for key in charter["planned_order"]:
        level = 1 + max((depth[d] for d in index[key]["depends_on"]), default=-1)
        depth[key] = level
        if level == len(waves):
            waves.append([])
        waves[level].append(key)
    score = min(10, sum(THREATS[f][0] for f in data["risk_flags"]))
    contract = dict(version="BX-MA-003.1", request=data, tasks=tasks, criteria=checks,
                    waves=waves, budget=budget, risk_score=score,
                    controls=[THREATS[f][1] for f in data["risk_flags"]])
    payload = json.dumps(contract, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    return dict(**GUARDS, status=charter["status"], contract=json.loads(payload),
                plan_sha256=hashlib.sha256(payload).hexdigest(),
                summary=f"{len(features)} tính năng, {len(waves)} đợt. Rủi ro khai báo {score}/10. "
                        f"Dự trù {budget['projected_cents']} cent USD. Chờ {data['owner']} duyệt kế hoạch.")


def plan(data):
    try:
        return build(data)
    except ValueError as exc:
        return dict(**GUARDS, status="BLOCKED", reasons=[str(exc)])
