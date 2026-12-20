# Python and macOS compatibility policy — AICommander 3.0

[Русская версия](PYTHON_COMPATIBILITY.md) · [Product specification](PRODUCT_SPEC.en.md) · [GitHub Issue #58](https://github.com/KalyuzhniyKO/AICommander-v3/issues/58)

## Mandatory principles

1. **Current Python versions.** A claimed supported minor version must pass real CI dependency installation, `compileall`, `pip check`, and the applicable test suite. New stable releases receive an independent compatibility evaluation; neither support nor incompatibility may be asserted without evidence.
2. **Cross-platform testing.** The backend is tested on Ubuntu and Windows, plus mandatory **macOS ARM64** backend and real Chromium/Playwright UI jobs. An Apple Silicon runner tests the architecture, **not** the exact MacBook Air M4 hardware or Safari/WebKit.
3. **Fix causes rather than hiding failures.** Repair project code and add regression tests; investigate and update third-party dependencies as appropriate. Do not camouflage regressions with `continue-on-error`, unjustified skips, platform omissions, or arbitrary Python downgrades.
4. **Dependency bounds require evidence.** Pins/locks for reproducibility, security constraints, upstream-supported ranges, and demonstrable incompatibilities are acceptable. A temporary upper bound requires a package/version scope, repro or upstream reference, cause, workaround or remediation, responsible owner, and review date. A pin is not a substitute for compatibility work.
5. **Safe CI.** Actions must not access live model credentials, production databases, home servers, or the owner's real tasks. Browser tests use temporary databases and mocked providers.

## Verified configuration as of 2026-10-18

| Environment | CI coverage |
|---|---|
| Ubuntu / Python 3.11, 3.12, 3.13, 3.14 | Required `pip check`, `compileall`, and `pytest` |
| Windows / Python 3.11, 3.12, 3.13, 3.14 | The same required checks |
| macOS 15 ARM64 / Python 3.14 | `pytest`, `pip check`, `compileall`, and real Chromium/Playwright UI tests |
| Ubuntu / Python 3.13 | Separate Chromium UI tests and dependency audit |
| Python 3.15 | Ubuntu + Windows, core health probe before full backend tests |

Source of configuration: [`foundation.yml`](../.github/workflows/foundation.yml); these jobs succeeded in [PR #56 CI](https://github.com/KalyuzhniyKO/AICommander-v3/actions/runs/39107082409). Subsequent changes require new evidence.

## New Python versions vs. optional Django QA fixtures

- #59 adds mandatory Python 3.15 jobs. Check both jobs at the exact PR SHA before claiming support. #56 covers the earlier matrix only.
- Fixtures retain the Django 5.2 LTS line for Python 3.11–3.14 to exercise the oldest supported interpreter (Django 6 requires Python 3.12+). On 3.15 install Django 6.1 or newer separately from runtime. CI maintainers should revisit this split at the next Python release or by March 2027.
- On every new stable Python minor release: open a compatibility issue; exercise a separate clean core environment; classify project bugs versus upstream blockers; fix or document concrete temporary blockers; expand mandatory CI and acceptance criteria when demonstrated. Experimental probing may be clearly marked separately; a probe is not proof of complete support.

## Definition of done

- Every declared Python/OS combination passes current required CI, with real job names, commit SHA, logs and failures available in PR.
- ARM64 macOS backend and Chromium tests remain mandatory, not simulated on Linux.
- New Python evaluation has reproducible test/dependency evidence.
- No concealed failures, arbitrary version caps, unexplained platform skips or downgrades; any temporary exception has proof and a remediation plan.
- Separate branch/PR; merge/deploy only after explicit owner authorization.
