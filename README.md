# Hermes BMad Bridge

Hermes BMad Bridge connects BMad's deterministic development loop with Hermes
Agent's conversation, intervention, memory, and skill-learning
systems.

The default architecture keeps BMad in control of normal implementation:

```text
Developer → Hermes planning conversation
    → approved epic/user-story artifacts committed to repository
    → BMad validates and executes the normal loop
    → BMad reports progress to Hermes
    → Hermes sends updates to the developer
    → on blocker: Hermes intervenes with the developer
    → BMad re-verifies and resumes
    → successful intervention can become a reusable Hermes skill
```

Hermes is not the normal BMad executor. It is the conversational planning,
blocked-work intervention, communication, and learning layer.

## Install as a BMad module

```bash
npx skills add mizte/hermes-bmad-bridge/skills/hermes-bmad-loop --skill '*'
```

Then ask the BMad Agent:

```text
bmad setup hermes-bmad-loop
```

The module registers `hermes-bmad-loop` as a BMad command. Run it from a project
that has BMad setup:

```text
hermes-bmad-loop
```

## Install as a Hermes skill

```bash
hermes skills install mizte/hermes-bmad-bridge/skills/hermes-bmad-loop
```

The skill uses the same `SKILL.md` and helper scripts as the BMad module.

## What it does

1. Lets a developer converse with Hermes to create or refine epics and stories.
2. Writes approved planning artifacts to the repository for BMad to consume.
3. Leaves normal implementation, review, verification, retry, and commit gates
   under BMad's control.
4. Sends structured progress and blocker events to Hermes.
5. Activates a dedicated Hermes intervention profile only when BMad is blocked.
6. Records only structured, redacted intervention episodes.
7. Stops for confirmation before creating or updating a Hermes skill.
8. Rehearses a promoted skill before reporting it as reusable.

## Modes

### `plan`

Use a Hermes conversation to inspect the repository, clarify requirements,
draft an epic and user stories, present a diff, and commit approved planning
artifacts. BMad validates them before implementation.

The repository remains authoritative. Hermes chat history is not a substitute
for committed planning artifacts.

### `intervene`

Use this when BMad is blocked or has exhausted its retry budget. BMad writes a
structured intervention request, pauses, and invokes a dedicated Hermes
profile. Hermes investigates, asks the developer for guidance,
applies a solution, and returns structured evidence.

BMad re-verifies the repository after every intervention. Hermes success is
not accepted as final evidence.

### `status`

Read the persisted handoff state and report the current phase, pending human
decision, blocker evidence, and next action.

### `capture`

Convert a successful intervention into a reusable Hermes skill only after
explicit confirmation and a fresh rehearsal.

## Human interaction

Hermes is the human communication surface. It should send concise status and
blocker messages and accept developer commands.

Do not let BMad communicate directly with the developer. Hermes owns
communication; BMad owns run state and deterministic gates.

Use structured event tiers:

- `phase_completed` and `retrying` — optional compact status;
- `verification_failed` and `blocked` — notify immediately;
- `needs_human` — notify and await a developer decision;
- `run_completed` — notify the developer;
- `skill_promoted` — notify only after confirmation and rehearsal.

Hermes should format these events for the developer; BMad should emit them as
machine-readable state changes.

## Hermes configuration

Create a dedicated profile for BMad planning and intervention:

```bash
hermes profile create bmad-operator \
  --description "BMad planning and intervention operator"
```

Install the bridge skill into that profile:

```bash
hermes -p bmad-operator skills install \
  mizte/hermes-bmad-bridge/skills/hermes-bmad-loop
```

The profile should have repository access, the bridge skill, a configured
provider/model, and restricted command approvals.

For a separate planning profile, create another profile and install the bridge
skill there, but omit source-code write permissions. The intervention profile
should have source-code write access and a separate approval policy.

## BMad invocation contract

BMad should invoke Hermes with a bounded one-shot:

```bash
hermes chat --oneshot -q "<handoff prompt>" --format stream-json
```

The prompt must include the handoff request path and require Hermes to persist
the result through `scripts/handoff.py`. BMad should:

- use a bounded timeout and maximum turn count;
- treat exit `0` as a completed turn;
- treat exit `1` as failed, partial, or budget-limited;
- treat unavailable Hermes or a timeout as `blocked`;
- parse the persisted request/result, not free-form chat output;
- re-read the repository and re-run BMad verification before resume.

## Handoff contract

The helper creates:

- `.hermes-bmad-loop/planning/<planning-id>/request.json` for `plan`;
- `.hermes-bmad-loop/runs/<run-id>/request.json` for `intervene`.

Each request contains:

- mode (`plan` or `intervene`);
- repository and source;
- goal or blocker reason;
- acceptance criteria;
- attempted approaches;
- evidence;
- status;
- ordered events;
- human decisions;
- result and next action.

The repository's committed artifacts remain the source of truth. Hermes chat
context is an interaction surface, not a second source of truth.

Handoff transitions are strict:

```text
pending → in_progress → succeeded
pending → in_progress → blocked
pending → in_progress → cancelled
pending → cancelled
```

Terminal states cannot transition again. Repeated events with the same
idempotency key are ignored; conflicting repeats are rejected.

## Training-data format

The helper script writes an `episode.json` file. It contains:

- schema version, episode id, source, goal, status, and timestamps;
- ordered phase events (`understand`, `plan`, `implement`, `review`, `verify`,
  `promote`, or `complete`);
- event kinds (`observation`, `decision`, `command`, `user_correction`,
  `evidence`, or `outcome`);
- short summaries, outcomes, evidence, and user decisions.

The script always redacts common secret patterns. It does not record raw chat
messages, environment variables, or credential values.

## Helper commands

Run the helper from the skill directory:

```bash
python scripts/capture.py start --training-root .hermes-bmad-loop \
  --goal "Describe the remediation" --source bmad-method

python scripts/capture.py append --episode <episode-path> \
  --phase understand --kind observation --summary "Observed..."

python scripts/capture.py finish --episode <episode-path> \
  --status succeeded --outcome "The remediation passed..."

python scripts/capture.py validate --episode <episode-path>
python scripts/capture.py export --episode <episode-path>
```

`export` creates `training.jsonl` and `authoring_prompt.md` beside the episode.
The prompt is a bounded authoring brief for the model; it is not executable
code and is not automatically promoted.

Create and validate a structured planning or intervention handoff:

```bash
python scripts/handoff.py plan \
  --root .hermes-bmad-loop \
  --run-id <run-id> \
  --repository "<project-root>" \
  --goal "Create an epic and stories for..." \
  --acceptance "Artifacts validate under BMad"

python scripts/handoff.py intervene \
  --root .hermes-bmad-loop \
  --run-id <run-id> \
  --repository "<project-root>" \
  --phase review \
  --reason "BMad cannot resolve..." \
  --acceptance "Tests and review pass"

python scripts/handoff.py event \
  --request <request-path> \
  --kind observation \
  --summary "..."

python scripts/handoff.py complete \
  --request <request-path> \
  --status succeeded \
  --outcome "..."

python scripts/handoff.py validate --request <request-path>

python scripts/handoff.py validate-result \
  --run-id <run-id> \
  --result '<json-result>'

python scripts/handoff.py result \
  --request <request-path> \
  --result '<json-result>'
```

## Repository layout

```text
skills/hermes-bmad-loop/
├── SKILL.md
├── bmod.toml
├── help/
│   ├── routing.toml
│   └── overview.md
├── scripts/
│   ├── capture.py
│   └── handoff.py
└── templates/
    ├── episode.schema.json
    ├── handoff.schema.json
    └── result.schema.json
```

The module is intentionally a single-skill module: one `bmod.toml` carries both
the module record and the skill metadata. This shape is accepted by BMad v7
setup and is also a valid Hermes skill directory.

