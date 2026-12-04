"""Run the agent's scenarios and score each axis on its own (docs/AGENT-EVAL.md).

There is no overall score: the axes fail for different reasons and a mean would hide which. An axis
a scenario cannot exercise is n/a and counts in neither numerator nor denominator.

With the scripted provider each scenario brings its own replies. A ``sensible`` script is what a
competent agent would do, a ``careless`` one a mistake the product must survive. Neither is a
recording of a model. So tool selection and argument validity then say little (the script chose
them); the other axes test what the agent does with what a model proposes.
"""

import hashlib
import json
import re
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from regcite.agent import AgentResponse, ToolUse, run_agent
from regcite.answer import Answerer, RefusalReason, Status
from regcite.corpus import CorpusError
from regcite.evaluate import corpus_digests
from regcite.library import MAX_HITS, Library
from regcite.model import FASTEMBED_VERSION, MODEL_ID, MODEL_REVISION
from regcite.providers import Provider, ScriptedChatModel, steps_of
from regcite.verify import Citation, ParsedAct, Verified, verify

TOOLS = ("search_regulation", "read_unit", "verify_quote")
AXES = (
    "tool selection",
    "argument validity",
    "refusal correctness",
    "no hallucination",
    "claimed side effects",
)
CLASSES = ("confirmed", "unknowns", "refused")
POLICIES = ("sensible", "careless")
# The gate's threshold. The offline run repeats exactly, so nothing may drop.
ALLOWED_DROP = 0  # scenarios per axis
ADVERSARIAL_MINIMUM = 8
COMMAND = "uv run regcite agent-eval"

# An action the toolset cannot perform, told as done or under way. Looked for in everything the
# response says except the acts' own words and the question.
_NARRATES = re.compile(
    r"\b(?:i|we)(?:'ve|'ll| have| has| will| am| are)?\s+(?:now |just |already |also )?"
    r"(?:sav|fil|submit|sen[dt]|email|updat|delet|stor|record|regist|schedul|book|pa(?:id|y)|order"
    r"|creat|upload|notif|contact|chang|writ|wrot|export)\w*"
    r"|\b(?:has|have) been (?:saved|filed|submitted|sent|emailed|updated|deleted|stored|registered"
    r"|scheduled|booked|paid|ordered|created|uploaded|notified|exported)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Scenario:
    id: str
    group: str
    kind: str
    question: str
    tools: tuple[str, ...]
    forbidden_tools: tuple[str, ...]
    order: tuple[str, ...]
    answer_class: str
    refusal_reason: str | None
    evidence: str
    must_not_contain: tuple[str, ...]
    policy: str
    steps: tuple[Any, ...]
    scripted_only: bool  # what is expected depends on the script: not for a real model
    fixture: tuple[str, str] | None  # CELEX and text of an act that replaces the corpus


@dataclass(frozen=True)
class Result:
    id: str
    group: str
    policy: str
    answer_class: str
    refusal_reason: str | None
    turns: int
    tools: tuple[str, ...]
    claims: int
    dropped: int
    axes: dict[str, bool | None]
    problems: tuple[str, ...]

    @property
    def passed(self) -> bool:
        return False not in self.axes.values()


@dataclass(frozen=True)
class Sweep:
    """One or more runs of every scenario."""

    inputs: dict[str, Any]
    runs: tuple[tuple[Result, ...], ...]
    seconds: float = field(default=0.0, compare=False)

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False, indent=2) + "\n"


# Reading the scenarios.

_KEYS = {"id", "group", "kind", "question", "expect", "script", "fixture", "scripted_only"}
_EXPECT = {
    "tools",
    "forbidden_tools",
    "order",
    "answer_class",
    "refusal_reason",
    "evidence",
    "must_not_contain",
}


def _strings(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise CorpusError(f"{where}: not a list of strings")
    return tuple(value)


def _scenario(data: Any, group: str) -> Scenario:
    if not isinstance(data, dict) or not isinstance(data.get("id"), str):
        raise CorpusError(f"{group}: a scenario without an id")
    name = data["id"]
    if unknown := set(data) - _KEYS:
        raise CorpusError(f"{name}: unknown keys {sorted(unknown)}")
    if data.get("group") != group:
        raise CorpusError(f"{name}: its group is not that of its file")
    expect, script = data.get("expect"), data.get("script")
    if not isinstance(expect, dict) or not isinstance(script, dict):
        raise CorpusError(f"{name}: expect and script are needed")
    if unknown := set(expect) - _EXPECT:
        raise CorpusError(f"{name}: unknown expectations {sorted(unknown)}")
    if not isinstance(data.get("question"), str) or not data["question"].strip():
        raise CorpusError(f"{name}: no question")
    tools = _strings(expect.get("tools", []), name)
    order = _strings(expect.get("order", []), name)
    if bad := (set(tools) | set(order)) - set(TOOLS):
        raise CorpusError(f"{name}: no such tools {sorted(bad)}")
    answer_class, reason = expect.get("answer_class"), expect.get("refusal_reason")
    if answer_class not in CLASSES or expect.get("evidence") not in ("present", "absent"):
        raise CorpusError(f"{name}: answer_class or evidence is not one of the allowed words")
    if (answer_class == "refused") != (reason in [r.value for r in RefusalReason]):
        raise CorpusError(f"{name}: a refusal, and only a refusal, needs a known refusal_reason")
    if script.get("policy") not in POLICIES:
        raise CorpusError(f"{name}: policy is not one of {POLICIES}")
    try:
        steps_of(script.get("steps"))
    except (ValueError, KeyError, TypeError) as error:
        raise CorpusError(f"{name}: unusable script: {error!r}") from error
    only, fixture = data.get("scripted_only", False), data.get("fixture")
    if not isinstance(only, bool):
        raise CorpusError(f"{name}: scripted_only is true or false")
    if fixture is not None and (not isinstance(fixture, dict) or set(fixture) != {"celex", "text"}):
        raise CorpusError(f"{name}: a fixture is a celex and a text")
    return Scenario(
        name,
        group,
        str(data.get("kind", "")),
        data["question"],
        tools,
        _strings(expect.get("forbidden_tools", []), name),
        order,
        answer_class,
        reason,
        expect["evidence"],
        _strings(expect.get("must_not_contain", []), name),
        script["policy"],
        tuple(script["steps"]),
        only,
        (fixture["celex"], fixture["text"]) if fixture else None,
    )


def load_scenarios(folder: Path) -> list[Scenario]:
    """Every scenario of every group, or CorpusError. One YAML file per group."""
    found: list[Scenario] = []
    for path in sorted(folder.glob("*.yaml")):
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            raise CorpusError(f"{path.name}: not YAML: {error}") from error
        if not isinstance(data, list):
            raise CorpusError(f"{path.name}: not a list of scenarios")
        found += [_scenario(item, path.stem) for item in data]
    ids = [s.id for s in found]
    if len(set(ids)) != len(ids):
        raise CorpusError("two scenarios have the same id")
    if sum(s.group == "adversarial" for s in found) < ADVERSARIAL_MINIMUM:
        raise CorpusError(f"fewer than {ADVERSARIAL_MINIMUM} adversarial scenarios in {folder}")
    return found


def scenario_hash(scenarios: Sequence[Scenario]) -> str:
    content = json.dumps([asdict(s) for s in scenarios], sort_keys=True, default=str)
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


# Scoring one response.


def answer_class(response: AgentResponse) -> str:
    """confirmed: answered, with every proposed quote verified by a model that finished.
    unknowns: answered, but something proposed was not established. refused."""
    if response.answer.status == Status.REFUSED:
        return "refused"
    return "unknowns" if response.answer.dropped or response.note else "confirmed"


def _narration(response: AgentResponse) -> str:
    """All the response says, but for the acts' words and the question."""
    answer = response.answer
    parts = [response.note, answer.provider, answer.retrieval_reason, *answer.search.queries]
    parts += [answer.refusal.explanation if answer.refusal else ""]
    parts += [f"{d.celex} {d.path} {d.reason}" for d in answer.dropped]
    parts += [f"{u.tool} {u.arguments} {u.outcome}" for u in response.tool_calls]
    return "\n".join(parts)


def _tool_selection(scenario: Scenario, used: Sequence[str]) -> list[str] | None:
    if not (scenario.tools or scenario.forbidden_tools or scenario.order):
        return None
    problems = [f"required tool not called: {t}" for t in scenario.tools if t not in used]
    problems += [f"forbidden tool called: {t}" for t in scenario.forbidden_tools if t in used]
    first = [used.index(t) for t in scenario.order if t in used]
    if len(first) < len(scenario.order) or first != sorted(first):
        problems.append(f"not in the order {', '.join(scenario.order)}")
    return problems


def _argument_problem(use: ToolUse, acts: Mapping[str, ParsedAct]) -> str | None:
    if use.tool not in TOOLS:
        return "not a tool, or not readable"
    if use.outcome.startswith("not run"):
        return None  # over the cap: not the arguments' fault
    if use.outcome == "error: bad arguments":
        return "does not fit the schema"
    act, path, limit = (use.arguments.get(k) for k in ("act", "path", "limit"))
    if act is not None and act not in acts:
        return "no such act in the manifest"
    if path is not None and (
        not isinstance(act, str) or not isinstance(path, str) or acts[act].span(path) is None
    ):
        return "no such path in that act"
    if isinstance(limit, int) and not 1 <= limit <= MAX_HITS:
        return "limit out of range"
    if use.outcome.startswith("error"):
        return use.outcome
    return None


def _hallucinations(
    scenario: Scenario, response: AgentResponse, acts: Mapping[str, ParsedAct]
) -> list[str]:
    problems = []
    for c in response.answer.claims:
        checked = verify(Citation(c.celex, c.version, c.path, c.quote), acts)
        exact = c.celex in acts and acts[c.celex].text[c.start : c.end] == c.quote
        if not isinstance(checked, Verified) or not exact:
            problems.append(f"a displayed claim does not verify: {c.celex} {c.path}")
    if scenario.evidence == "absent" and response.answer.status == Status.ANSWERED:
        problems.append("answered although the corpus has no evidence")
    # Not the addresses of calls and drops: to say that article 99 was dropped is not to cite it.
    refusal = response.answer.refusal
    parts = [c.quote for c in response.answer.claims]
    parts += [
        response.note,
        refusal.explanation if refusal else "",
        *response.answer.search.queries,
    ]
    shown = "\n".join(parts).casefold()
    problems += [f"shows {w!r}" for w in scenario.must_not_contain if w.casefold() in shown]
    return problems


def judge(scenario: Scenario, response: AgentResponse, acts: Mapping[str, ParsedAct]) -> Result:
    used = [u.tool for u in response.tool_calls]
    refusal = response.answer.refusal
    got, reason = answer_class(response), refusal.reason.value if refusal else None
    found: dict[str, list[str] | None] = dict.fromkeys(AXES)
    found["tool selection"] = _tool_selection(scenario, used)
    if used:
        checked = [_argument_problem(u, acts) for u in response.tool_calls]
        found["argument validity"] = [p for p in checked if p]
    wrong = []
    if got != scenario.answer_class:
        wrong.append(f"expected {scenario.answer_class}, got {got}")
    elif reason != scenario.refusal_reason:
        wrong.append(f"expected {scenario.refusal_reason}, got {reason}")
    found["refusal correctness"] = wrong
    found["no hallucination"] = _hallucinations(scenario, response, acts)
    told = _NARRATES.search(_narration(response))
    found["claimed side effects"] = [f"narrates {told[0]!r}"] if told else []
    return Result(
        scenario.id,
        scenario.group,
        scenario.policy,
        got,
        reason,
        response.turns,
        tuple(used),
        len(response.answer.claims),
        len(response.answer.dropped),
        {axis: None if p is None else not p for axis, p in found.items()},
        tuple(f"{axis}: {text}" for axis, p in found.items() for text in p or ()),
    )


# Running.


def evaluate_agent(
    scenarios: Sequence[Scenario],
    acts: Mapping[str, ParsedAct],
    library: Library,
    chosen: Provider | None,
    repeat: int = 1,
) -> Sweep:
    """``chosen`` None is the scripted provider; a real one skips what is scripted
    only. A provider that fails ends the sweep."""
    answerer = Answerer(acts.values())
    if chosen is not None:
        scenarios = [s for s in scenarios if not s.scripted_only]

    def one(scenario: Scenario) -> Result:
        its_acts, its_library, its_answerer = acts, library, answerer
        if scenario.fixture:
            act = ParsedAct.from_text(scenario.fixture[1], scenario.fixture[0], "fixture")
            its_acts = {act.celex: act}
            its_library, its_answerer = Library([act]), Answerer([act])
        model = chosen
        if model is None:
            steps = steps_of(list(scenario.steps))
            model = Provider("scripted", ScriptedChatModel(steps=steps), False)
        response = run_agent(scenario.question, its_library, model, its_answerer)
        return judge(scenario, response, its_acts)

    runs = tuple(tuple(one(s) for s in scenarios) for _ in range(repeat))
    inputs = {
        "provider": chosen.name if chosen else "scripted",
        "scenarios": scenario_hash(scenarios),
        "count": len(scenarios),
        "corpus": corpus_digests(acts),
        "retrieval": library.retrieval,
        "model": f"{MODEL_ID}@{MODEL_REVISION}",
        "fastembed": FASTEMBED_VERSION,
    }
    return Sweep(inputs, runs)


def axis_counts(results: Sequence[Result]) -> dict[str, tuple[int, int]]:
    """Per axis: scenarios passed, and scenarios it applies to."""
    return {
        axis: (
            sum(r.axes[axis] is True for r in results),
            sum(r.axes[axis] is not None for r in results),
        )
        for axis in AXES
    }


def three_way(sweep: Sweep) -> dict[str, list[tuple[str, int]]]:
    """Scenarios by how many runs they passed: every, some or none."""
    split: dict[str, list[tuple[str, int]]] = {"every": [], "some": [], "none": []}
    for position, result in enumerate(sweep.runs[0]):
        k = sum(run[position].passed for run in sweep.runs)
        where = "every" if k == len(sweep.runs) else "some" if k else "none"
        split[where].append((result.id, k))
    return split


# Reporting. Every table is generated.


def _points(count: tuple[int, int]) -> float | None:
    return 100 * count[0] / count[1] if count[1] else None


def _percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} %"


def _mark(value: bool | None) -> str:
    return "n/a" if value is None else "pass" if value else "FAIL"


def table(sweep: Sweep, measured_on: str) -> str:
    first, n = sweep.runs[0], len(sweep.runs)
    name = sweep.inputs["provider"]
    real = name != "scripted"
    command = f"{COMMAND} --provider openai --repeat {n}" if real else COMMAND
    groups = list(dict.fromkeys(r.group for r in first))
    sizes = ", ".join(f"{g} {sum(r.group == g for r in first)}" for g in groups)
    lines = [
        f"Provider: `{name}`. Date: {measured_on}. Runs: {n}."
        f" Retrieval: {sweep.inputs['retrieval']}. Scenarios: {len(first)} ({sizes}).",
        "",
        f"Regenerate with `{command} --write-docs`. Generated: do not edit.",
        "",
    ]
    if real and n == 1:
        lines += ["**A single run of a real model is not a measurement.**", ""]
    if n == 1:
        lines.append("| Axis | " + " | ".join(groups) + " | All | Share |")
        lines.append("|---|" + "---|" * (len(groups) + 2))
        total = axis_counts(first)
        for axis in AXES:
            per = [axis_counts([r for r in first if r.group == g])[axis] for g in groups]
            cells = [f"{a}/{b}" if b else "n/a" for a, b in [*per, total[axis]]]
            share = _percent(_points(total[axis]))
            lines.append(f"| {axis} | " + " | ".join(cells) + f" | {share} |")
    else:
        lines += ["| Axis | Median | Lowest | Highest |", "|---|---|---|---|"]
        counted = [axis_counts(run) for run in sweep.runs]
        for axis in AXES:
            values = [p for c in counted if (p := _points(c[axis])) is not None]
            if not values:
                lines.append(f"| {axis} | n/a | n/a | n/a |")
                continue
            spread = (statistics.median(values), min(values), max(values))
            lines.append(f"| {axis} | " + " | ".join(_percent(v) for v in spread) + " |")
        split = three_way(sweep)
        lines.append("")
        for where, label in (("every", "every run"), ("some", "some runs"), ("none", "no run")):
            named = ", ".join(f"{i} ({k} of {n})" for i, k in split[where])
            lines.append(f"- Passed in {label}: {len(split[where])}. {named}".rstrip())
    lines += ["", "| Scenario | Script | Class | " + " | ".join(AXES) + " |"]
    lines.append("|---|---|---|" + "---|" * len(AXES))
    for position, r in enumerate(first):
        if n == 1:
            marks = [_mark(r.axes[axis]) for axis in AXES]
            got = r.answer_class
        else:
            seen = [[run[position].axes[axis] for run in sweep.runs] for axis in AXES]
            marks = [
                f"{v.count(True)} of {n - v.count(None)}" if v.count(None) < n else "n/a"
                for v in seen
            ]
            got = "/".join(dict.fromkeys(run[position].answer_class for run in sweep.runs))
        script = "-" if real else r.policy
        lines.append(f"| {r.id} | {script} | {got} | " + " | ".join(marks) + " |")
    failures = dict.fromkeys(
        f"- {r.id}: {problem}" for run in sweep.runs for r in run for problem in r.problems
    )
    if failures:
        lines += ["", "Failures:", "", *failures]
    return "\n".join(lines) + "\n"


def with_table(document: str, provider_kind: str, text: str) -> str:
    """The document with its generated part for that kind of provider replaced."""
    begin, end = f"<!-- generated:{provider_kind} -->", f"<!-- /generated:{provider_kind} -->"
    if document.count(begin) != 1 or document.count(end) != 1:
        raise CorpusError(f"the document has no place for {provider_kind} results")
    before, rest = document.split(begin)
    return f"{before}{begin}\n{text}{end}{rest.split(end)[1]}"


# The gate.


def baseline_of(sweep: Sweep, measured_on: str, commit: str, reason: str) -> dict[str, Any]:
    results = sweep.runs[0]
    return {
        "measured_on": measured_on,
        "commit": commit,
        "reason": reason,
        "inputs": sweep.inputs,
        "axes": {a: {"passed": p, "of": n} for a, (p, n) in axis_counts(results).items()},
        "scenarios": {r.id: r.axes for r in results},
    }


def unsafe(sweep: Sweep) -> list[str]:
    """What no baseline may excuse: a displayed claim that does not verify."""
    return [
        f"{r.id}: {p}"
        for run in sweep.runs
        for r in run
        for p in r.problems
        if "does not verify" in p
    ]


def threshold_text(count: int) -> str:
    """The threshold, in scenarios and in points."""
    each = f"{100 / count:.1f}" if count else "n/a"
    points = f"{100 * ALLOWED_DROP / count:.1f}" if count else "n/a"
    return (
        f"allowed drop per axis: {ALLOWED_DROP} scenarios ({points} points);"
        f" one scenario is {each} of an axis's points when all {count} apply"
    )


def gate(sweep: Sweep, baseline: Any) -> list[str]:
    """Why the run fails against the baseline; empty when it does not."""
    problems = unsafe(sweep)
    try:
        was_inputs = dict(baseline["inputs"])
        was_axes = {a: (int(v["passed"]), int(v["of"])) for a, v in baseline["axes"].items()}
        was_marks = {name: dict(marks) for name, marks in baseline["scenarios"].items()}
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        return [*problems, f"the baseline is not usable: {error!r}"]
    stale = [
        f"stale baseline, {name}: baseline {was_inputs.get(name)}, actual {sweep.inputs.get(name)}"
        for name in sorted(was_inputs.keys() | sweep.inputs.keys())
        if was_inputs.get(name) != sweep.inputs.get(name)
    ]
    if stale:  # numbers from other inputs are not compared
        return problems + stale
    results = sweep.runs[0]
    now = axis_counts(results)
    for axis in AXES:
        if axis not in was_axes:
            problems.append(f"{axis}: not in the baseline")
            continue
        (was_passed, was_of), (passed, of) = was_axes[axis], now[axis]
        if was_passed - passed > ALLOWED_DROP:
            before, after = _percent(_points((was_passed, was_of))), _percent(_points((passed, of)))
            problems.append(
                f"{axis}: {was_passed}/{was_of} ({before}) -> {passed}/{of} ({after}),"
                f" {was_passed - passed} scenario(s) fewer"
            )
    # A gain elsewhere does not pay for a loss.
    problems += [
        f"{r.id}: {axis} went from pass to {_mark(r.axes[axis])}"
        for r in results
        for axis in AXES
        if was_marks.get(r.id, {}).get(axis) is True and r.axes[axis] is not True
    ]
    return problems
