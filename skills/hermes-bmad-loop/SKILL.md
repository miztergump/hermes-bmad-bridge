---
name: hermes-bmad-loop
description: "Connect BMad planning, intervention, and learning."
version: 1.0.0
author: Mizte (Hermes Agent)
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [software-development, bmad, planning, intervention, skill-learning]
    related_skills: [systematic-debugging, test-driven-development]
    config:
      - key: hermes-bmad-loop.training_root
        description: Project-local directory for intervention training episodes
        default: ".hermes-bmad-loop"
        prompt: Where should training episodes be stored?
      - key: hermes-bmad-loop.handoff_root
        description: Project-local directory for BMad handoff state
        default: ".hermes-bmad-loop"
        prompt: Where should BMad handoff state be stored?
      - key: hermes-bmad-loop.hermes_command
        description: Hermes executable used when invoked from BMad
        default: "hermes"
        prompt: Which Hermes executable should BMad invoke?
---

# Hermes BMad Bridge Skill

Use this skill to connect BMad's deterministic development loop with Hermes
Agent's planning conversations, blocked-work intervention, memory, and
skill-learning lifecycle.

Hermes is not the normal BMad executor. BMad keeps stage ordering, retry
limits, acceptance gates, completion, and resume rules. Hermes owns:

- conversation-driven planning;
- epic and user-story drafting;
- blocked-work investigation;
- developer interaction;
- structured handoff and evidence;
- reusable skill creation after confirmed success.

## When to Use

Use this skill in one of four modes:

- `plan`: create or refine epics and stories for BMad.
- `intervene`: solve a BMad blocker after normal retries are exhausted.
- `status`: report persisted handoff state and pending decisions.
- `capture`: promote a successful intervention into a Hermes skill.

Do not use it for:

- normal BMad implementation, review, or verification;
- automatic skill publication;
- raw chat transcript capture;
- a planning artifact that has not been approved and committed;
- a failed or unverified intervention.

## Prerequisites

- BMad v7 setup for the BMad module surface.
- Hermes installed for the Hermes skill surface.
- A Hermes profile with repository access and restricted command approvals.
- `scripts/handoff.py` and `scripts/capture.py` in this skill directory.

The helper scripts use only the Python standard library.

## Invocation Surfaces

### Invoked from BMad

When BMad invokes `hermes-bmad-loop`, route model-facing work through Hermes.
Use a bounded one-shot for a plan or intervention request:

```bash
hermes chat --oneshot -q "<prompt>" --format stream-json
```

Use `hermes -z "<prompt>"` only when the caller needs the final answer and not
the tool transcript.

The invocation contract is:

- pass the handoff request path in the prompt;
- use `--format stream-json` for machine-readable tool and final-output events;
- treat exit `0` as a completed turn and exit `1` as failed, partial, or
  budget-limited;
- use a bounded timeout and maximum turn count;
- parse the persisted `request.json` result, not free-form chat prose;
- if Hermes is unavailable or times out, write a `blocked` handoff and let
  BMad keep the run paused.

The BMad command must keep control of:

- the active run and stage;
- retries and stop conditions;
- acceptance gates;
- resume and rollback;
- final completion.

### Invoked from Hermes

When the skill is loaded inside Hermes, use Hermes native tools directly:

- `terminal` for commands;
- `read_file` and `search_files` for repository inspection;
- `patch` for edits;
- `delegate_task` for isolated review or investigation;
- `skill_manage` and `skill_view` for skill lifecycle;
- `memory` for approved persistent knowledge.

Do not launch a nested Hermes process from inside Hermes.

### Invoked through Hermes

The dedicated Hermes profile loads this skill and uses the persisted handoff
request as context. Hermes conversation is a communication and intervention
surface, not a second source of truth.

## Quick Reference

| Mode | Input | Output |
| --- | --- | --- |
| `plan` | Goal, repository, acceptance criteria | Approved planning artifact and commit |
| `intervene` | BMad run ID, phase, failure, evidence | Structured result and BMad resume recommendation |
| `status` | Run ID or request path | Current state, pending decision, next action |
| `capture` | Successful intervention episode | Confirmed, rehearsed Hermes skill |

The handoff helper accepts:

```text
plan
intervene
event
complete
validate
show
```

The capture helper accepts:

```text
start
append
finish
validate
export
```

## Procedure

### 1. Resolve mode and repository

- Read the invocation arguments.
- Resolve the project root and handoff root.
- Confirm the mode:
  - `plan` for a conversation-driven planning request;
  - `intervene` for a blocked BMad run;
  - `status` for persisted state;
  - `capture` for skill promotion.
- Never infer a missing acceptance criterion. Ask the user to confirm it.

The handoff root defaults to `{project-root}/.hermes-bmad-loop`.

### 2. Plan epics and stories

In `plan` mode:

1. Inspect the repository and existing BMad planning conventions.
2. Confirm the requested outcome and acceptance criteria.
3. Create a handoff:

```bash
python scripts/handoff.py plan \
  --root "<handoff-root>" \
  --run-id "<run-id>" \
  --repository "<project-root>" \
  --goal "<confirmed goal>" \
  --acceptance "<confirmed acceptance>"
```

4. Ask clarifying questions in the Hermes conversation.
5. Draft the epic and user stories in the repository's BMAD-compatible format.
6. Show the user a concise diff and proposed commit.
7. Ask for explicit approval.
8. Commit only the approved planning artifacts.
9. Validate the artifact through BMad before reporting it ready.
10. Complete the handoff:

```bash
python scripts/handoff.py complete \
  --request "<request-path>" \
  --status succeeded \
  --outcome "Planning artifacts committed" \
  --result '{"commit":"<commit>","artifacts":["<path>"]}'
```

The committed artifact is authoritative. Do not rely on chat text as the
planning source of truth.

If BMad rejects the artifact, return the structured rejection to Hermes,
revise the artifact, and ask the user to approve the new revision.

### 3. Handle a blocked BMad run

In `intervene` mode:

1. Read the BMad intervention request.
2. Confirm that the run is paused and that normal retries are exhausted.
3. Create a handoff:

```bash
python scripts/handoff.py intervene \
  --root "<handoff-root>" \
  --run-id "<bmad-run-id>" \
  --repository "<project-root>" \
  --phase "<bmad-phase>" \
  --reason "<blocker>" \
  --acceptance "<acceptance>" \
  --evidence "<failure evidence>" \
  --attempted "<previous approach>" \
  --stop-condition "<stop condition>" \
  --git-commit "<commit>"
```

4. Discover applicable skills:
  - call `skills_list()` and search by the blocker’s semantic meaning;
  - load promising candidates with `skill_view(name)`;
  - rank candidates by failure match, prerequisites, acceptance criteria,
    repository technology, and verification procedure;
  - reject a candidate that conflicts with stop conditions or needs unavailable
    tools or credentials.
5. Record the selected skill and why. If no skill fits, set
  `skill_fallback: true` and report that general investigation was used.
6. Reproduce the problem and inspect the repository.
7. Apply the selected skill or bounded general investigation only within the
  stated stop conditions.
8. If the developer is needed, send a concise request:

```text
BMad run <id> is blocked at <phase>.
Reason: <one sentence>
Evidence: <file/test/command>
Reply: take over, try approach X, show evidence, or stop.
```

9. Apply an agreed intervention and run the smallest relevant tests.
10. Store and validate a structured result:

```json
{
  "schema_version": 1,
  "run_id": "<bmad-run-id>",
  "status": "succeeded | blocked | needs-human",
  "skill_selected": "systematic-debugging",
  "skill_reason": "Matches the failure and provides a verification loop",
  "skill_fallback": false,
  "changed_files": [],
  "commands_run": [],
  "tests_run": [],
  "evidence": "",
  "user_decisions": [],
  "resume_recommendation": "resume | pause | needs-human | blocked",
  "needs_human": false
}
```

Use `scripts/handoff.py validate-result` before storing it, and
`scripts/handoff.py result` to persist it. If no skill fits, set
`skill_selected` to `null`, `skill_fallback` to `true`, and explain the
fallback in `skill_reason`.

11. Complete the handoff.
12. Let BMad re-run its own review and verification before resuming.

Never accept a Hermes success as final BMad evidence.

### 4. Report status

In `status` mode:

```bash
python scripts/handoff.py show --request "<request-path>"
python scripts/handoff.py validate --request "<request-path>"
```

Report:

- mode and run ID;
- current status;
- active phase;
- pending human decision;
- blocker evidence;
- next action;
- latest event.

If the request is missing or invalid, stop and report the exact error.

### 5. Capture a successful intervention

In `capture` mode:

1. Require a succeeded intervention handoff.
2. Ask the user to confirm promotion.
3. Start an episode:

```bash
python scripts/capture.py start \
  --training-root "<training-root>" \
  --goal "<confirmed goal>" \
  --source "bmad-loop"
```

4. Append only structured, factual events. Never paste raw chat.
5. Finish and validate:

```bash
python scripts/capture.py finish \
  --episode "<episode-path>" \
  --status succeeded \
  --outcome "<verified result>"
python scripts/capture.py validate --episode "<episode-path>"
```

6. Export the authoring brief:

```bash
python scripts/capture.py export --episode "<episode-path>"
```

7. Draft a class-level Hermes skill.
8. Ask before creating or updating an existing skill.
9. Load the skill with `skill_view`.
10. Run a fresh, bounded rehearsal.
11. Report the rehearsal result and episode path.

Do not promote a failed, blocked, or repository-specific episode.

## State and Security Rules

- BMad run state is authoritative for stage order and completion.
- The repository is authoritative for committed planning artifacts.
- Hermes chat is an interaction surface, not a source of truth.
- Every user decision and repository change must produce a structured event.
- Re-read the repository and BMad state after any human intervention.
- Re-run BMad verification after every source-code intervention.
- Redact common secret patterns before writing handoff or episode JSON.
- Never capture environment variables, credentials, private keys, or raw chat.
- Never overwrite an existing skill without loading it and asking.

## Pitfalls

- Do not route normal BMad implementation through Hermes.
- Do not infer missing scope or acceptance criteria.
- Do not resume from stale evidence after a human edit.
- Do not let Hermes chat text replace committed planning artifacts.
- Do not promote a repository-specific or failed intervention.

## Verification

- A planning handoff validates and produces an approved committed artifact.
- BMad validates the artifact before implementation.
- A blocked BMad run has a structured intervention request.
- A developer request includes exact evidence and a bounded next action.
- The repository is re-read and BMad verification passes after intervention.
- A captured episode validates and contains no raw chat or secret-like values.
- A promoted skill loads with `skill_view` and passes a fresh rehearsal.
