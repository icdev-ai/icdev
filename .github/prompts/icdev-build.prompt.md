---
mode: agent
description: ""Build code using true TDD (RED → GREEN → REFACTOR) with automatic test generation and compliance tracking. Use when implementing new features or bug fixes that require test-driven development.""
tools:
  - terminal
  - file_search
---

# icdev-build

Implements the full TDD cycle for a feature:
1. **RED** — Generate failing tests from feature description
2. **GREEN** — Generate minimal code to make tests pass
3. **REFACTOR** — Clean up code while keeping tests green
4. All artifacts get CUI markings and NIST 800-53 control mappings

## Steps

1. **Load Project Context**
```bash
!cat args/project_defaults.yaml
```

2. **RED Phase — Write Failing Tests**
Run the equivalent CLI command for write_tests:
- Feature description: `$ARGUMENTS`
- Generates Gherkin BDD feature file (.feature) with scenarios

3. **GREEN Phase — Write the Implementation**
Write the minimal implementation that makes the failing tests pass. Headless, the same
cycle runs as the ANVIL build: `python tools/anvil/build.py --json`. (The builder's code
generator was retired 2026-12-07; see changelog.d/retire-code-generator.removed.md.)

4. **REFACTOR Phase — Clean Up**
Run the equivalent CLI command for format:
- Run black + isort (Python) or prettier (JS)
Run the equivalent CLI command for lint:

5. **Compliance Mapping**
Run the equivalent CLI command for control_map:
- Map `code.commit` activity to NIST controls (SA-11, CM-3)

6. **Output Summary**
Display:
- Tests written (count, types)
- Code generated (files, lines)

## Example
```
#prompt:icdev-build "User authentication with JWT tokens, login/logout endpoints, password hashing with bcrypt"
```