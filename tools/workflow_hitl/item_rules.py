# CUI // SP-CTI
"""Who may see a declared decision step: the item rule each template DECLARES (icx-sec-02).

A step in ``wf_decision_steps`` is a decision about an item (a build target, a legacy application, a vulnerability
target, an exemption ...). Knowing a step id is not a right to read it. Every template under
``args/workflow_hitl_templates/`` names its rule in a top-level ``item:`` field, and ``declared.validate_template``
refuses a template with none or an unknown one. The ONE place a step's visibility is decided:

* ``/decisions/api/steps`` and ``/decisions`` list only the steps the reader may see, and deciding a step the reader
  may not see answers exactly as a step that does not exist (``declared.decide``);
* MCP ``workflow_decision_steps`` lists them for an agent (in no org);
* the twin's ``wf_step:<id>`` threads (``tools/twin_core/governance.py``).

A rule is ``(subject, opener, reader) -> bool``. ``opener`` is the actor who opened the step (who proposed it, or who
took it in one action). Every rule fails closed: no reader, an unknown subject, an unreadable item -- all False, the
same answer as a step that is not there.

Rules
-----
``platform``             a platform register's step, as open as the register (CoE standards, ADRs, golden paths,
                         conformance, CoP academy, ICDEV's own AI-BOM)
``factory_build``        ``factory_build:<target>``    the target's org and marking (tools/factory_builds)
``store_package``        ``store_package:<id>``        the package's org and marking (tools/store_publisher)
``objective_evidence``   ``objective_evidence:<sys>``  the system's org and marking (tools/evidence_collectors)
``idp_exemption``        ``exemption:<key>``           the exemption's tenant and marking (as its twin thread)
``studio_workflow``      ``<workflow id>``             the workflow's tenant and marking (as its twin thread)
``mdz_assessment``       ``<assessment id>``           its legacy application's project (tools/modernization/visibility)
``mdz_capacity``         ``capacity:<app id|name>``    the legacy application's project
``mdz_process``          ``<app id>:<process id>``     the legacy application's project
``mdz_ivv``              ``ivv:<app id>``              the legacy application's project
``mc_refactor_job``      ``<job id>``                  the CAM project's tenant (or its legacy application's project)
``aiify``                ``<source type>:<source id>`` the opener's org, cleared for the source's marking
``vr_target``            ``vr_target:<tid>`` / ``vr_findings:<tid>``  the vulnerability target's org (tools/vulnresearch)
``vr_patch``             ``vr_patch:<finding id>``     the finding's target's org
``opener_org``           any                           the org of whoever opened the step: a person's tenant, and for
                                                       an actor with none (a machine proposer) the single tenant on a
                                                       single-tenant install, no one on a shared one
                                                       (``middleware.item_org``). For items with no owner of their
                                                       own: Cortex, ACE, AI-Ify scans, discovery, FinOps, and every
                                                       service scaffolded on a golden path.
"""
from __future__ import annotations

from typing import Callable

from tools.logging.icdev_logger import get_logger

logger = get_logger(__name__)

Rule = Callable[[str, str, "dict | None"], bool]


def _prefixed(prefix: str, fn: Callable[[str, "dict | None"], bool]) -> Rule:
    def rule(subject: str, _opener: str, reader: dict | None) -> bool:
        s = str(subject or "")
        return bool(reader) and s.startswith(prefix) and bool(s[len(prefix):]) and fn(s[len(prefix):], reader)
    return rule


def _bare(fn: Callable[[str, "dict | None"], bool]) -> Rule:
    def rule(subject: str, _opener: str, reader: dict | None) -> bool:
        return bool(reader) and bool(str(subject or "")) and fn(str(subject), reader)
    return rule


def _platform(_subject: str, _opener: str, reader: dict | None) -> bool:
    # As open as the register: any observer, an in-process one (None) included -- but not an explicit no-one (a
    # console route with no person passes a falsy reader, ``decisions_blueprint._NO_ONE``).
    return reader is None or bool(reader)


def _fb(ref: str, reader: dict | None) -> bool:
    from tools.factory_builds import config, service

    t = config.target(config.load(), ref)
    return t is not None and service.visible(t, reader)


def _sp(ref: str, reader: dict | None) -> bool:
    from tools.store_publisher import config, service

    p = config.package(config.load(), ref)
    return p is not None and service.visible(p, reader)


def _ec(ref: str, reader: dict | None) -> bool:
    from tools.evidence_collectors import config, service

    s = config.system(config.load(), ref)
    return s is not None and service.visible(s, reader)


def _tenant_row(kind: str) -> Callable[[str, "dict | None"], bool]:
    def fn(ref: str, reader: dict | None) -> bool:
        from tools.twin_core.governance import tenant_row_visible

        return tenant_row_visible(kind, ref, reader)
    return fn


def _mdz(name: str) -> Callable[[str, "dict | None"], bool]:
    def fn(ref: str, reader: dict | None) -> bool:
        from tools.modernization import visibility

        return getattr(visibility, name)(ref, reader)
    return fn


def _process(subject: str, _opener: str, reader: dict | None) -> bool:
    app, sep, proc = str(subject or "").partition(":")
    return bool(reader) and bool(sep) and bool(app) and bool(proc) and _mdz("legacy_app_visible")(app, reader)


def _aiify(subject: str, opener: str, reader: dict | None) -> bool:
    from tools.modernization import visibility

    stype, sep, sid = str(subject or "").partition(":")
    return bool(reader) and bool(sep) and bool(sid) and visibility.aiify_visible(stype, sid, opener, reader)


def _vr(ref: str, reader: dict | None) -> bool:
    from tools.vulnresearch import targets

    return targets.visible_id(ref, reader)


def _vr_finding(ref: str, reader: dict | None) -> bool:
    from tools.vulnresearch import targets

    return targets.finding_visible(ref, reader)


def _vr_target(subject: str, opener: str, reader: dict | None) -> bool:
    s = str(subject or "")
    prefix = "vr_target:" if s.startswith("vr_target:") else "vr_findings:"
    return _prefixed(prefix, _vr)(s, opener, reader)


def _opener_org(_subject: str, opener: str, reader: dict | None) -> bool:
    from tools.modernization.visibility import person_org
    from tools.saas.auth.middleware import effective_org

    org = effective_org(reader)
    return bool(reader) and bool(org) and org == person_org(opener)


RULES: dict[str, Rule] = {
    "platform": _platform,
    "factory_build": _prefixed("factory_build:", _fb),
    "store_package": _prefixed("store_package:", _sp),
    "objective_evidence": _prefixed("objective_evidence:", _ec),
    "idp_exemption": _prefixed("exemption:", _tenant_row("idp_exemption")),
    "studio_workflow": _bare(_tenant_row("studio_workflow")),
    "mdz_assessment": _bare(_mdz("assessment_visible")),
    "mdz_capacity": _prefixed("capacity:", _mdz("legacy_app_by_key_visible")),
    "mdz_process": _process,
    "mdz_ivv": _prefixed("ivv:", _mdz("legacy_app_visible")),
    "mc_refactor_job": _bare(_mdz("refactor_job_visible")),
    "aiify": _aiify,
    "vr_target": _vr_target,
    "vr_patch": _prefixed("vr_patch:", _vr_finding),
    "opener_org": _opener_org,
}
RULE_NAMES = frozenset(RULES)


def opener(rows: list[dict]) -> str:
    """Who opened a step: the proposer, or, for a step taken in one action, the person who took it."""
    by_event = {str(r.get("event") or ""): r for r in rows}
    first = by_event.get("proposed") or by_event.get("decided") or {}
    return str(first.get("actor") or "")


def visible(template_id: str, subject: str, opener_id: str, reader: dict | None,
            templates: dict[str, dict] | None = None) -> bool:
    """May ``reader`` see a step of ``template_id`` about ``subject``? False for a template that declares no known
    rule, and on any error (fail closed)."""
    try:
        if templates is None:
            from tools.workflow_hitl.declared import load_templates

            templates = load_templates()
        rule = RULES.get(str((templates.get(str(template_id or "")) or {}).get("item") or ""))
        return rule is not None and bool(rule(str(subject or ""), str(opener_id or ""), reader))
    except Exception as exc:  # noqa: BLE001 — an item that cannot be judged is not visible
        logger.debug("step visibility %s %s: %s", template_id, subject, exc)
        return False


def step_visible(rows: list[dict], reader: dict | None, templates: dict[str, dict] | None = None) -> bool:
    """A step's ledger rows share one template and one subject; the step is visible when its item is."""
    tids, subjects = {r.get("template_id") for r in rows}, {r.get("subject") for r in rows}
    if not rows or len(tids) != 1 or len(subjects) != 1:
        return False
    return visible(str(next(iter(tids)) or ""), str(next(iter(subjects)) or ""), opener(rows), reader, templates)

