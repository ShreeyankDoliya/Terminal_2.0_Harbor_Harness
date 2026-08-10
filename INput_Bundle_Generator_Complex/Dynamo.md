# Project Dynamo

Project Dynamo is how fellows build tasks for Terminal-Bench 2 (TB2) \- the second-generation benchmark for evaluating coding agents in real terminal environments. This site is the end-to-end reference for writing a task: the file structure every task repo needs, how to set up the tooling, and every step from scaffolding through a passing pull request.

Keep it open alongside your task repo as you work.

## The task pipeline

1  
36-72 hr

#### ($10/hr \- $20/hr) \- Task attempt

You author the task end-to-end on a submission branch of your forked task repo.  
2  
36-72 hr

#### R1 \- First human review

A reviewer reads the task and either accepts or sends it back for edits.  
3

#### R2 \- Second human review

A second reviewer confirms the task, or sends it back.  
4

#### ($80 \- $120) bonus \- Ready to deliver

The task is accepted and the bonus stacks on your base rate.  
Tasks may be sent from R1 or R2 back to the author for edits before they can be accepted. The ($80 \- $120) task bonus stacks on the ($10/hr \- $20/hr) base, so the faster you land valid tasks, the higher your hourly rate climbs.

# Introduction

## What a task is

A task is a self-contained challenge that runs inside a Docker container. You author a few things, and together they let the benchmark score any agent deterministically:

* instruction.md \- the only thing the agent sees at runtime. It states the problem, pins absolute paths, and lists success criteria the agent can verify on its own.  
* solution/solve.sh \- the golden reference solution. Keep the real logic in a helper (e.g. solution/solve.py) that solve.sh calls; write outputs to absolute /app paths.  
* tests/ \- test.sh plus test\_outputs.py (pytest), which run after the agent finishes and score its output. pytest and its plugins are baked (pinned) into the single environment/Dockerfile; test.sh installs nothing. tests/ is added only at verify time and is not present during the agent run.  
* environment/Dockerfile \- the task's single image, built once and reused for both the agent run and the verifier run. It never contains the solution or the tests.  
* task.toml \- the machine-readable manifest: identity, environment limits, verifier mode, metadata.

## Harbor

Harbor is the CLI you'll use throughout. It builds the single task image, runs it, and writes the reward. Point it at a task path: harbor run \-p . \--agent oracle (run from the task/ directory).

## How a task is scored

The agent works in /app with only instruction.md and the seed files. When it stops, the verifier runs tests/test.sh, which runs pytest and writes reward.txt (1 or 0) and ctrf.json to /logs/verifier/. Two rules make that score trustworthy:

* The agent never sees the golden solution or the tests. They live in the repo for development and review, but baking them into the agent image invalidates the task.  
* Success is measured from observable artifacts \- files on disk, exit codes. Anything that lives only in stdout or vanishes when the run ends cannot be scored.

## From fork to pr

The work is a loop, not a hand-off:

1. Set up your environment: Docker, uv, Harbor, and fork your assigned task repo from handshake-project-dynamo. See [Setup](https://project-dynamo.learn.joinhandshake.com/setup).  
2. Build the task on the submission branch through the [workflow](https://project-dynamo.learn.joinhandshake.com/workflow) — author solve.sh, write the tests, build the Dockerfile, write instruction.md and task.toml.  
3. Calibrate locally with Harbor from the task/ directory. Both checks must pass: harbor run \-p . \--agent oracle scores reward 1.0, and harbor run \-p . \--agent nop scores reward \< 1.0. Clear this bar before opening a PR.  
4. Open a pull request from your fork back to handshake-project-dynamo/\<your-task-repo\> and iterate on the automated feedback. See [Submitting the PR](https://project-dynamo.learn.joinhandshake.com/submit).

## Who this guide is for

Fellows working to create Terminal-Bench-style tasks. Read it end-to-end before writing any code, and use it as a reference between steps.

# Getting started

Complete these three steps before you claim a task.

## 1\. Join the slack channels

You'll receive an email invite to the Handshake AI Fellowship Slack workspace. Join and bookmark both channels:

* dynamo-tasking — a collaborative space to ask questions and engage with the community of fellows.  
* dynamo-announcements — for announcements from the project team.

## 2\. Join project dynamo on the annotations platform

You'll receive an email to join Project Dynamo. Click View Project, create a Handshake account if needed, then follow the steps to set up a Stripe account for payouts.  
Off-platform work  
The project runs mostly off-platform, but you need to join to link everything in the system.  
[Open Annotations Platform](https://ai.joinhandshake.com/fellow/projects)

## 3\. Time tracking

All time is tracked through the Handshake platform. Open your claimed task before you start working — this begins tracking. Don't leave it running while idle. The 8-hour cap per task covers all time on a task, including revisions. If your first pass is approaching 7 hours, flag it to the team.

# Overview of the task

At a high level, authoring a task is a fork → branch → implement → push → PR loop against the upstream template repo. The commands below are the full shape of that loop \- each step in this guide fills in the ... implement the task ... middle.  
gh repo fork handshake-project-dynamo/dynamo-\<repo\_id\>-\<domain\> \--clone  
cd dynamo-\<repo\_id\>-\<domain\>/task  
git checkout \-b submission  
\#  ... implement the task (see below) ...  
git add \-A && git commit \-m "Task submission"  
git push \-u origin submission  
gh pr create \--repo handshake-project-dynamo/dynamo-\<repo\_id\>-\<domain\> \--fill  
Copy

## What each command does

* gh repo fork ... \--clone \- forks the template repo to your GitHub account and clones your fork locally. You always work from a fork, never directly on the upstream repo.  
* cd dynamo-\<repo\_id\>-\<domain\>/task \- moves into the task/ directory inside the freshly cloned repo so the rest of the commands run in the right place.  
* git checkout \-b submission \- creates a new branch named submission off the default branch. All your task work lives here; main stays clean.  
* Implement the task \- this is the bulk of the work covered by the rest of this guide: scaffold the repo, write solve.sh, the tests, the Dockerfile, instruction.md, and task.toml, then calibrate locally.  
* git add \-A && git commit ... \- stages every file you touched and records the work as a commit on the submission branch.  
* git push \-u origin submission \- pushes the branch to your fork on GitHub and sets it as the upstream so future git push calls just work.  
* gh pr create \--repo ... \--fill \- opens a pull request from your fork's submission branch into the upstream template repo, using your commit messages to fill the title and body.

# Task categories

Every task is tagged with values from four controlled vocabularies: Category, Subcategory, Task Objective, and Artifact Type. The canonical labels live in .dynamo/diversity-taxonomy.toml in your task repo — that file is the source of truth, and every label is lowercase snake\_case (e.g. implement, debug, codebase, configuration\_file). The lists on this page are a browseable reference, not a separate vocabulary.  
Who sets what

* Category and Subcategory are pre-seeded by the Dynamo team when your task repo is created — you do not set or edit them.  
* Task Objective and Artifact Type are the two fields you fill in. Both are arrays of one or more lowercase snake\_case labels from .dynamo/diversity-taxonomy.toml; assign every label that genuinely applies. Tag the task's *end goal* and *central artifacts* — not the incidental tools, helper scripts, or files used along the way.  
* Always pick the best-fit label(s). If nothing fits, ask in \#project-dynamo before inventing a label. The free-form tags field has been removed.

## Category and subcategory (Pre-seeded — For reference only)

The 16 top-level categories and their named subcategories. The Dynamo team assigns one category and one subcategory to your task when the repo is created; you do not pick these.

| \# | Category | Subcategories |
| :---- | :---- | :---- |
| 1 | Software Engineering | Feature implementation; Refactoring and code modernization; Testing and quality engineering; Compilers, interpreters, and programming languages; Porting and migration; Scripting and automation; Web, API, and networking software; Version control and repository operations |
| 2 | Debugging and Repair | Runtime bug repair; Test failure repair; Build failure repair; Configuration repair; Performance debugging; Concurrency and synchronization debugging; Pipeline and orchestration debugging |
| 3 | Build, Dependency, and Release Management | Build system configuration; Dependency and lockfile resolution; CI/CD pipelines; Container builds; Cross-compilation and platform targeting; Package publishing; Release artifacts |
| 4 | Systems, Infrastructure, and Operations | OS, process, and service management; Users, permissions, and access control; Shell and environment configuration; Networking configuration; Containers and orchestration; Storage and filesystem administration; Scheduling and automation infrastructure; Logging, monitoring, and observability; Virtualization and emulation |
| 5 | Data Processing and ETL | ETL pipelines; File format parsing and serialization; Tabular transformation; Text processing; Data validation; Streaming data processing; Geospatial data processing; Media data processing |
| 6 | Data Querying and Databases | SQL querying; Analytical queries; Query optimization; Database administration; NoSQL and document stores; Graph and semantic queries |
| 7 | Data Science and Reporting | Exploratory data analysis; Statistical analysis and inference; Time-series analysis; Experiment and metrics analysis; Data visualization; Notebook and report generation; Dataset preparation for analysis |
| 8 | Machine Learning and AI | Model inference and prediction; Model evaluation and benchmarking; Feature engineering; NLP and language models; Computer vision; ML serving and deployment; Interpretability and model inspection; Unsupervised and representation learning |
| 9 | Model Training and ML Infrastructure | Training loops; Fine-tuning; Reinforcement learning; Hyperparameter tuning; Data loading and training pipelines; Checkpointing and resumption; Distributed training; Evaluation infrastructure |
| 10 | Security | Cryptography; Cryptanalysis; Authentication and authorization; Vulnerability analysis; Exploit and CTF tasks; Reverse engineering; Digital forensics; Network forensics; Security hardening |
| 11 | Scientific Computing and Domain Science | Numerical methods; Differential equations and simulation; Physics and mechanics; Chemistry and materials workflows; Biology and bioinformatics; Signal processing; Statistical modeling; Optimization and operations research |
| 12 | Mathematics and Formal Reasoning | Symbolic computation; Number theory and exact arithmetic; Computational linear algebra; Combinatorics and enumeration; Computational geometry; Algorithms and optimization theory; Formal verification |
| 13 | Hardware, Embedded, and Low-Level Systems | GPU kernels and accelerators; Embedded and firmware; RTL and digital design; DSP and signal hardware; CAD and mechanical workflows; Low-level runtime and performance |
| 14 | File and Media Operations | File search and filtering; Batch rename and organization; Archiving and compression; File format conversion; Text editing and manipulation; File permissions and metadata; Recovery and repair; Video processing; Audio and music processing; Image and design processing |
| 15 | Games, Puzzles, and Interactive Simulation | Board and card games; Puzzle solving; Game AI and strategy; World simulation; Interactive text games; Rendering and graphics |
| 16 | Regulated Knowledge Work and Business Operations | Finance and quantitative workflows; Business operations; Legal and compliance; Medical and clinical workflows; Personal-assistant productivity |

## Task objective (18)

Set task\_objective in task.toml to an array of the labels that best describe the task's end goal. Multiple labels are allowed. Use the exact lowercase snake\_case form as listed in .dynamo/diversity-taxonomy.toml (the source of truth).

implementfixconfigureanalyzetransformvalidateoptimizemigraterefactortestdebugbuild\_or\_packagedeploy\_or\_operaterecover\_or\_repair\_artifactgeneratecompare\_or\_selectsecure\_or\_hardenautomate\_workflow

## Artifact type (22)

Set artifact\_type in task.toml to an array of the labels that best describe the central artifacts. Multiple labels are allowed. Use the exact lowercase snake\_case form as listed in .dynamo/diversity-taxonomy.toml (the source of truth).

codebasesingle\_script\_or\_programtest\_suite\_or\_benchmarkbuild\_system\_or\_package\_metadataconfiguration\_fileshell\_environmentservice\_or\_daemoncontainer\_or\_virtual\_environmentdatabase\_or\_structured\_storedataset\_or\_tabular\_filetext\_or\_log\_filedocument\_or\_reportarchive\_or\_compressed\_artifactbinary\_executable\_or\_librarymedia\_artifactmodel\_or\_checkpointhardware\_or\_firmware\_artifactnetwork\_endpoint\_or\_protocol\_artifactrepository\_history\_or\_version\_control\_statesecurity\_artifactmathematical\_or\_scientific\_modelgenerated\_output\_artifact

# Updates

What changed recently that affects how you build and submit a task.

### June 24, 2026

### task.toml structure

* The reference task.toml is now a single canonical block, identical on the "Write instruction.md and task.toml" step and the "task.toml reference" page: top-level artifacts, \[task\], \[metadata\] (grouped into pre-seeded / fixed-dataset / fellow-set fields), \[verifier\], \[agent\], and \[environment\] (including mcp\_servers).  
* avg\_at\_8 was removed as a task.toml field everywhere. The pass@8 acceptance bar is covered under "Difficulty bar and evaluation pipeline" below.

### Difficulty bar and evaluation pipeline

* The bar was raised: a task must produce at least 4 valid failures out of 8 trials, measured with GPT-5.4 at extra-high reasoning effort.  
* Only genuine failures count — timeouts, infrastructure errors, and misaligned instructions/verifiers do not. Any failure due to misalignment is blocking and must be fixed first.  
* Stage 1 — pass@2: two trials check for at least one valid failure, with an LLM analysis of the runs.  
* Stage 2 — pass@8: after pass@2 succeeds, eight new trials run; you need at least 4 valid failures here.  
* Submission is blocked until all checks are cleared.

### Verifier model

* \[verifier\].environment\_mode is left unset. The verifier runs inside the task's single environment/Dockerfile image (canonical TB2), and Harbor overlays tests/ at verify time — there is no separate tests/Dockerfile.

### Taxonomy: pre-seeded vs fellow-set

* category and subcategory are pre-seeded by the Dynamo team — you don't touch them. You set only task\_objective and artifact\_type, using lowercase snake\_case values from .dynamo/diversity-taxonomy.toml.

### Instruction length and structured output

* instruction.md now has a 1,500-token cap.  
* Document any structured-output schema in the prompt itself or a referenced spec file (the separate structured-output line was removed).

### Common errors and self-check (Pitfalls page)

* New "Common errors and examples" subsection with four worked failure cases (Problem / code excerpts / how to avoid it).  
* New "Before you submit: quick self-check" — a five-item checklist distilling those examples.

### Proposal guidance

* A fourth justification question (with an accompanying callout) was added to the proposal step.

# Required layout

Your task is a single Harbor task under the task/ directory of your task repo — not at the repo root, and not under a tasks/\<id\>/ subfolder. The scaffold ships every file already; you fill in the task files and leave the provided infrastructure alone.  
task/  
├── task.toml               \# manifest — metadata \+ timeouts  
├── instruction.md          \# the prompt the agent receives ("You have N seconds…" line at the end)  
├── solution/  
│   └── solve.sh            \# reference solution (+ helpers like solve.py); never copied into the agent image  
├── environment/  
│   ├── Dockerfile          \# the task's single image (agent \+ verifier)  
│   └── data/               \# optional input files, COPYed into the image  
├── tests/  
│   ├── test.sh             \# runs pytest; writes the reward (1/0) to /logs/verifier/reward.txt  
│   └── test\_outputs.py     \# pytest assertions — 1:1 with instruction.md  
├── .dynamo/                \# PROVIDED — automated checks, rubric, eval prompt (do not edit)  
├── .github/                \# PROVIDED — CI workflows (do not edit)  
├── .harbor/                \# PROVIDED — Harbor run defaults (do not edit)  
└── README.md               \# replace with a short description of your task before final submit  
Copy  
Seed files under environment/ are optional. Put them in environment/data/ (or another subdirectory) and have the Dockerfile COPY them in; instruction.md documents the absolute paths (/app/...) the agent should read.

# File descriptions

What every file you fill in is for. The provided infrastructure folders (.dynamo/, .github/, .harbor/) ship with the scaffold — leave them alone.

| File | What it is |
| :---- | :---- |
| task.toml | The manifest — metadata, resource/timeout config, the artifacts the verifier reads from the agent. See the [task.toml reference](https://project-dynamo.learn.joinhandshake.com/workflow/step-9). |
| instruction.md | The prompt handed verbatim to the agent — the only thing it sees. Absolute paths (/app/...), every output file named, the "what" not the "how". Capped at 1,500 tokens. Ends with the "You have N seconds…" line (in sync with \[agent\].timeout\_sec). |
| solution/solve.sh | Your reference (Oracle) solution; proves the task is solvable. Keep real logic in helpers (e.g. solution/solve.py) it calls. Never copied into the agent image. |
| environment/Dockerfile | The agent's container — install every dependency here. Put input data in environment/data/ and COPY it in. Never COPY solution/ or tests/. |
| environment/data/ | Optional input files for the agent. COPYed into the image at build time. |
| tests/test.sh | Runs pytest inside the verifier container and writes reward.txt (1/0) and ctrf.json to /logs/verifier/. Must always exit 0 — pass/fail lives in reward.txt. |
| tests/test\_outputs.py | Pytest assertions, 1:1 with instruction.md. One test per success criterion, with a docstring. Asserts on observable artifacts (files on disk, exit codes) — never references solve.sh. |

# What never goes in the image

Never bake solve.sh or tests/ into the Docker image  
environment/Dockerfile defines the starting state the agent sees \- nothing more. The golden solution and the test harness live in the repo for development and review, but must NOT be copied into the image. CI enforces this; a task with solve.sh or tests/ inside the agent image is rejected.  
Verify this after every build:  
docker run \--rm \<repo-name\>:dev /bin/bash \-lc \\  
  'find / \\( \-name solve.sh \-o \-name test.sh \\) 2\>/dev/null'  
\# expect: no output  
What does belong in the image: a pinned base, the runtimes and libraries the agent needs, and the seed files from environment/. Test dependencies (pytest, pytest-json-ctrf, etc.) never go in the agent image \- they install at runtime inside tests/test.sh via uvx \--with.

# Prerequisites

A one-time setup. Install all three before installing Harbor.

* Docker \- Harbor uses Docker to build and run your task locally. See the install steps below.  
* uv \- Astral's Python package manager. curl \-LsSf https://astral.sh/uv/install.sh | sh, then uv \--version. See [https://astral.sh/uv](https://astral.sh/uv).  
* Python 3.11+ \- python3 \--version. uv will manage Python toolchains if you need a newer interpreter.

## Install docker

Pick the install path for your OS, start Docker, and confirm it's running.

macOS \- download Docker Desktop from [https://www.docker.com/products/docker-desktop/](https://www.docker.com/products/docker-desktop/) (choose the Apple Silicon or Intel build to match your machine), open the .dmg, and drag Docker to Applications. Launch Docker Desktop once so it finishes setup.

Windows \- download Docker Desktop from [https://www.docker.com/products/docker-desktop/](https://www.docker.com/products/docker-desktop/) and run the installer. It will enable WSL 2 if it isn't already; reboot when prompted, then launch Docker Desktop.

Linux \- install Docker Engine using the official convenience script, then add your user to the docker group so you can run it without sudo:  
curl \-fsSL https://get.docker.com | sh  
sudo usermod \-aG docker $USER  
newgrp docker  
Copy  
Full per-distro instructions: [https://docs.docker.com/engine/install/](https://docs.docker.com/engine/install/).

### Verify

docker \--version  
docker ps  
Copy  
docker ps should print an empty table (no error). If you see "Cannot connect to the Docker daemon," start Docker Desktop (macOS/Windows) or sudo systemctl start docker (Linux) and try again.  
No API key needed for local work  
You do not need a model API key to scaffold a task, run the oracle agent, or calibrate locally. API keys come in only when you run a real evaluation against a hosted model.

# Install harbor

Harbor builds and runs your task locally in Docker. Install it once as a global tool:  
uv tool install harbor  
harbor \--version  
You point Harbor at your task by running it from the task/ directory (harbor run \-p . \--agent oracle) and it builds the single task image, runs it, and writes the reward to /logs/verifier/. (You do not need to clone terminal-bench-2 — your task lives in your own forked repo.)

# Harbor commands

Run these from the root of your task repo.

| Command | What it does |
| :---- | :---- |
| harbor run \-p . \--agent oracle | Build the images and run the oracle agent (your solution/solve.sh) against the verifier. Expect reward 1.0. |
| harbor run \-p . \--agent nop | Run the nop agent (does nothing). It must fail — expect reward \< 1.0. If it passes, your verifier is too weak. |

The loop you repeat: edit task files, then harbor run \-p . \--agent oracle. Oracle must score 1.0 and nop must score \< 1.0 before you open a PR.  
You don't need to run these yet  
These commands come up later, during the workflow steps — after you've authored solve.sh, written tests, and built the Dockerfile. They're listed here so you know what Harbor will ask of you, not as something to run right now.

# Calibration loop

The harness is correct if and only if it fails a wrong solution and passes the golden one. You'll run this loop after writing the tests in Step 5, and again after building the Dockerfile in Step 6\.

## Wrong solution must fail (Reward \< 1.0)

Replace solve.sh with something trivially wrong \- an empty script, a stub that writes nothing. Run Harbor from the task/ directory.  
echo '\#\!/bin/bash' \> solution/solve.sh  
harbor run \-p . \--agent oracle  
cat /logs/verifier/reward.txt  
\# expect: reward \< 1.0

## Golden solve.sh must pass (Reward 1.0)

Restore the real solution and re-run.  
git checkout solution/solve.sh  
harbor run \-p . \--agent oracle  
cat /logs/verifier/reward.txt  
\# expect: 1.0

Treat reward 1.0 for golden, reward \< 1.0 for stub as the bar for moving to the next step. If harbor run \-p . \--agent nop passes, the verifier is too weak and is scoring a pass without the work being done \- tighten the assertions until doing nothing fails.

# 1 · Claim a task

Note down your Category and Sub-category when claiming  
When you claim a task, write down the Category and Sub-category you picked — you'll need to enter them in the proposal stage.  
Claim a task on the platform and read through the Intro page. The Intro lays out everything you need to know about the task before you start building — scope, expected outputs, and constraints.  
Claiming locks the task  
Only claim a task you fully intend to work on. If after opening it you decide it's not a good fit, release it through the platform so someone else can pick it up — don't sit on it.

## How to claim

1

#### Open the task queue on the platform

Sign in to the annotation platform and open the Dynamo task list. Filter by category and subcategory and choose one you're confident you can contribute to.  
2

#### Claim the task

Hit Claim on the row. The task now belongs to you and is hidden from the rest of the queue. The platform records the claim timestamp, which starts your working window.  
3

#### Release if it's not a fit

If the task isn't right for you after reading it, use the platform's Release (or Abandon) action so someone else can pick it up. Don't leave it claimed. last: true

## Accept the repo invite

After you claim a task, you'll receive an invite link to access its repo. Accept the invite — once you do, the task's repo link becomes visible on the platform and you can start working.  
One active claim at a time  
Keep your queue clean — finish or release the task you've claimed before picking up another. Parallel claims slow the whole pipeline down.

# 2 · Write the proposal

Before you build anything, you write a short proposal describing the task you want to create. An automated reviewer reads it and returns passed or failed with specific feedback. You revise and resubmit until it passes — then you scaffold the repo. The proposal is a cheap gate: it catches ideas that are too easy, un-gradable, or impossible *before* you spend hours on a solution and tests.

A proposal is judged on the idea, not on polished prose. There is no solution or test code yet — don't write any. Three things must be in it.  
The four things every proposal must include

* The difficulty — what the task is and *why it's genuinely hard for an expert*. Name the specific reasoning, domain knowledge, or multi-step problem-solving involved; who in the real world does this work; and where any data comes from (synthetic or real, and whether it's realistically challenging). Not "this is hard."  
* The intended approach — a high-level strategy and the key insight for how it would be solved. Enough that another expert sees how they'd do it. This proves you actually hold a solution, not just a hope that one exists. Include a best-case expert-time estimate (focused hours for a senior practitioner who already knows the approach).  
* How it will be verified — what output the agent must produce and how a program would deterministically check it's correct. If you'll accept a range or tolerance instead of an exact answer, say what the band brackets and why it admits valid variation but rejects wrong methods.  
* Category & sub-category justification — a brief justification for why this task belongs to the category and sub-category you chose. Ground it in the task's actual reasoning and domain, not generic labels.

Do not edit Category or Sub-category  
The Category and Sub-category input fields are pre-filled and must not be edited. Leave them exactly as they appear — your justification in answer 4 is where you explain the fit.  
Answering these four questions now means you've de-risked the task before building it — they're the same questions you'll need to satisfy when you write task.toml and the verifier.  
Pass the platform-gated check before moving on  
Don't start scaffolding, writing tests, or building a solution until your proposal clears the platform's automated review. Submit, then read the comments on the right — they show pass/fail per criterion and actionable feedback on exactly what to fix. Revise and resubmit until it passes. Every hour spent building on top of a proposal that hasn't passed is an hour you may have to throw away.

## What makes a proposal pass

The reviewer holds your idea to a high bar. A strong proposal clears all of these:  
Work through each item.

### Checklist

0 of 6 complete  
Hard for a competent domain expert — not solvable by an average undergrad in a few days, and not just tedious or high-volume.  
Requires real multi-step terminal work — exploration, running code, debugging, iterating. Not solvable on paper or in one shot.  
Not a textbook or well-known problem a model could reproduce from memory.  
A solution plausibly exists and is bounded — you can sketch the approach, not just assert it's possible.  
Deterministically checkable, and the answer can't be looked up online, shortcut, or hardcoded.  
Graded on the result (what is produced), never on the method. No mandated tools or step-by-step procedure.  
Why proposals fail  
The most common rejections: difficulty stated vaguely ("requires expertise"); an approach that only claims a solution exists without conveying the key insight; tolerances/ranges with no justification; no expert-time estimate; a task that's actually solvable by reasoning alone; a standard problem with a well-known solution; or grading that depends on *how* the agent solves it. Each is fixable by editing the proposal — the reviewer's feedback tells you exactly what to add.  
Worked example — a proposal that passes  
Task: Implement a concurrent C++ larger-than-memory key-value store that *beats Microsoft FASTER* on the YCSB-A benchmark, in one shot, inside a 4-CPU / 2 GB container.

Difficulty: The \~3 GB dataset exceeds the 2 GB container, so a naive approach thrashes or runs out of memory — a real larger-than-memory architecture (compact in-memory index \+ on-disk value log) is mandatory just to load. Beating a 7-year-optimized production system is genuine storage-systems R\&D, the day-job of engineers who build databases and caches.

Approach (key insight): Specialization beats generality. Exploit the fixed, known workload — fixed-size values, integer keys, a small hot key-set, fixed core count — to shed the overhead FASTER pays for being general-purpose (variable-length records, full recovery, general garbage collection). A senior systems engineer who holds this design could implement it in \~2–3 focused days.

Verification: Deterministic gates — correctness/anti-cheat tests, proof that values are actually on disk, and a throughput comparison run in the same harness as FASTER (median of 5 runs, run-phase only, identical traces). The pass bar allows a small margin to absorb measured run-to-run jitter while still rejecting a genuinely slower solution.  
Once your proposal passes, move on to 2 · Scaffold the repo.

# 3 · Fork & Set up the repo

You were assigned a task repo under handshake-project-dynamo. Fork it, clone your fork, and make a working branch — you propose changes back via a pull request.  
gh repo fork handshake-project-dynamo/\<your-task-repo\> \--clone  
cd \<your-task-repo\>/task  
git checkout \-b submission  
Copy  
The task scaffold lives in the /task folder in the repo. The repo is already scaffolded, with the task under that task/ directory. Confirm the layout (don't rename or move top-level files):  
task/  
├── task.toml  
├── instruction.md  
├── solution/solve.sh  
├── environment/Dockerfile  
├── tests/{Dockerfile, test.sh, test\_outputs.py}  
├── .dynamo/  .github/  .harbor/   \# provided — do not edit  
└── README.md  
Copy  
If your task needs input files, put them under environment/data/; the Dockerfile copies them into the agent's container.  
Work through each item.

### Checklist

0 of 3 complete  
Forked and cloned your task repo; on the submission branch  
Layout confirmed — task lives under task/, top-level files intact  
Input/seed files (if any) placed under environment/data/

# 4 · Author solve.sh

solution/solve.sh is your reference (Oracle) solution — it must complete the task correctly, which proves the task is solvable. Harbor mounts solution/ at /solution/ and runs solve.sh. Keep the real logic in a helper (e.g. solution/solve.py) that solve.sh calls, and write outputs to the absolute /app/... paths named in instruction.md.  
\#\!/bin/bash

\# Real logic lives in a helper; write outputs to the /app paths in instruction.md.  
python3 /solution/solve.py  
Copy  
Rules for solve.sh

* Don't install packages here (apt-get/pip install) — the agent's environment/Dockerfile handles all setup.  
* Write outputs to absolute /app/... paths. Put non-trivial logic in helper files under solution/ rather than one giant heredoc.

Then prove it works locally — the oracle must score reward 1.0:  
harbor run \-p . \--agent oracle  
\# expect: reward 1.0  
Copy  
Look at what the solution actually produced and write a numbered list of observable success criteria (file existence, schema, ordering, arithmetic relationships). That list drives the tests (Step 5\) and becomes the spec in instruction.md (Step 7).  
Work through each item.

### Checklist

0 of 5 complete  
solve.sh calls helper logic (e.g. solution/solve.py)  
Writes outputs to the absolute /app paths named in instruction.md  
No package installs inside solve.sh  
harbor run \-p . \--agent oracle scores reward 1.0 locally  
Numbered list of observable success criteria captured

# 5 · Write the tests

The verifier runs after the agent finishes, in a fresh container from the task's single image (environment/Dockerfile); tests/ is added only at verify time and is not present during the agent run. The verifier can read only: the output files the agent wrote at the /app/... paths your instruction.md declares, anything baked into the single image, and sidecars from environment/docker-compose.yaml. Keep ground-truth/oracle data inside tests/ (added at verify time) — never in environment/, where the agent could read it.

tests/test.sh just runs your tests and writes the reward — it must not install or download anything (verify-time setup is rejected by the static checks; bake deps into environment/Dockerfile instead).  
\#\!/bin/bash  
pytest \--ctrf /logs/verifier/ctrf.json /tests/test\_outputs.py \-rA

if \[ $? \-eq 0 \]; then  
  echo 1 \> /logs/verifier/reward.txt  
else  
  echo 0 \> /logs/verifier/reward.txt  
fi  
Copy  
tests/test\_outputs.py — one function per success criterion, each with a docstring, asserting on observable artifacts at the /app paths the instruction names. Check real outputs; never string-match source or reference solve.sh. For a worked example of what a gradable test looks like, see [Is it gradable?](https://project-dynamo.learn.joinhandshake.com/practice/gradability).  
Reviewer will check this closely  
Tests are the single biggest reason PRs get rejected. Cross-check yours against [What only a human can judge](https://project-dynamo.learn.joinhandshake.com/reviewing/judgment) — especially that each test maps to a stated criterion, asserts on real artifacts, and isn't gameable by a nop agent.  
import json  
from pathlib import Path

def test\_output\_exists():  
    """The agent must write /app/output.json."""  
    assert Path("/app/output.json").exists()

def test\_output\_schema():  
    """output.json contains the required keys."""  
    data \= json.loads(Path("/app/output.json").read\_text())  
    assert {"input\_rows", "output\_rows", "duplicates\_removed"} \<= data.keys()  
Copy  
Then calibrate — the golden solution passes and doing nothing fails:  
harbor run \-p . \--agent oracle   \# expect reward 1.0  
harbor run \-p . \--agent nop      \# expect reward \< 1.0

Work through each item.

### Checklist

0 of 5 complete  
One test function per success criterion, each with a docstring  
Asserts on observable /app artifacts — not stdout or source matching  
test.sh installs/downloads nothing; deps are baked into environment/Dockerfile  
Reward written to /logs/verifier/reward.txt (1/0)  
Oracle scores reward 1.0 and nop scores reward \< 1.0

# 6 · Build the dockerfile

environment/Dockerfile defines the task's single image — built once and reused for both the agent run and the verifier run. The agent has open internet by default (allow\_internet \= true in task.toml), but you should still bake in everything the task needs for reproducibility — including the pinned test dependencies — and design so the answer can't simply be fetched online.  
Base images: allowlist \+ digest-pinned  
Every FROM must use a base image from the pre-approved allowlist (use one unless none support your task's dependencies) and must be pinned by digest (@sha256:…), never by tag alone. :latest is never allowed, and a floating tag like python:3.13-slim-bookworm without a digest is also rejected.  
Use one of these pre-approved base images. Only reach for something else if none of them can support your task's dependencies — and document why. Always pin by the digest shown (@sha256:…); never use a bare tag or :latest.

| Language / runtime | Allowed versions & variants | Approved base image (pin by this digest) |
| :---- | :---- | :---- |
| Go | 1.21–1.26 majors \+ alpine/bullseye/bookworm | public.ecr.aws/docker/library/golang:1.24-bookworm@sha256:1a6d4452c65dea36aac2e2d606b01b4a029ec90cc1ae53890540ce6173ea77ac |
| Python | 3.10 / 3.11 / 3.12 / 3.13 majors \+ patch \+ slim/non-slim | public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:01f42367a0a94ad4bc17111776fd66e3500c1d87c15bbd6055b7371d39c124fb |
| Debian | bookworm / bullseye / 12.x slim variants | public.ecr.aws/docker/library/debian:bookworm-slim@sha256:4724b8cc51e33e398f0e2e15e18d5ec2851ff0c2280647e1310bc1642182655d |
| Rust | 1.75–1.95 \+ slim/non-slim \+ bullseye | public.ecr.aws/docker/library/rust:1.85-slim@sha256:9f841bbe9e7d8e37ceb96ed907265a3a0df7f44e3737d0b100e7907a679acb36 |
| Node | 18 / 20 / 22 / 24 majors \+ slim/non-slim | public.ecr.aws/docker/library/node:22-bookworm-slim@sha256:f3a68cf41a855d227d1b0ab832bed9749469ef38cf4f58182fb8c893bc462383 |
| Ubuntu | 22.04 / 24.04 / jammy variants | public.ecr.aws/docker/library/ubuntu:24.04@sha256:0d39fcc8335d6d74d5502f6df2d30119ff4790ebbb60b364818d5112d9e3e932 |
| Java | 17 / 21 jdk-jammy/noble variants | public.ecr.aws/docker/library/eclipse-temurin:21-jdk-jammy@sha256:25d1276565738d3c805e632a4542c3a7598866ef967f4def6544c15de3a74b14 |
| Ruby | 3.2 / 3.3 / 3.4 \+ slim/non-slim | public.ecr.aws/docker/library/ruby:3.3-slim-bookworm@sha256:e76733e94b3a5893e4a141024ef3a583dc10781dc24becebf74f9c9f9a33e3df |
| Maven | \+ temurin-17/21 variants | public.ecr.aws/docker/library/maven:3.9.9-eclipse-temurin-21@sha256:3a4ab3276a087bf276f79cae96b1af04f53731bec53fb2e651aca79e4b10211e |
| GCC | 12 / 13 / 14 / 15 variants | public.ecr.aws/docker/library/gcc:13-bookworm@sha256:930f2ebe239275fa67226654cb79273ea34eee672ae61c8a39f689c37fb7ac5c |

Pinning to a different version in the same family  
The digests above pin one specific image per family. You may target another allowed version in the same family (e.g. a different Python patch or a slim/non-slim variant) — but you must pin it to that image's own @sha256:… digest. A tag without a digest is rejected.  
FROM public.ecr.aws/docker/library/python:3.13-slim-bookworm@sha256:\<digest-from-allowlist\>

\# Don't pin apt versions; update before install; clean lists in the same layer.  
RUN apt-get update && apt-get install \-y \--no-install-recommends \<packages\> \\  
    && rm \-rf /var/lib/apt/lists/\*

\# Pin pip/npm versions. Bake test dependencies into the single image (pinned).  
RUN pip install \--no-cache-dir pytest==8.4.1 pytest-json-ctrf==0.3.5

\# Put inputs in environment/data/ and copy them in.  
COPY data /app/data

\# Pre-create the parent dir of every output path the agent writes, or artifact upload fails.  
RUN mkdir \-p /app

WORKDIR /app

Dockerfile rules

* Pinned base image from the allowlist, pinned by digest (@sha256:…); no :latest, no bare tags. Pin pip/npm to exact versions; do NOT pin apt packages.  
* Never COPY solution/ or tests/ such that they're readable during the agent run — CI enforces this. (tests/ is added only at verify time.)  
* Put input data in environment/data/ and COPY it to /app/.... Never put solution or ground-truth data here.  
* Bake every test dependency (pinned) into this single Dockerfile — tests/test.sh installs nothing at verify time.

Validate end to end with Harbor (the oracle passes, doing nothing fails):  
harbor run \-p . \--agent oracle   \# expect reward 1.0  
harbor run \-p . \--agent nop      \# expect reward \< 1.0

Work through each item.

### Checklist

0 of 6 complete  
The Dockerfile uses an allowlisted base image pinned by digest (@sha256:…) — no :latest, no bare tags  
pip/npm pinned to exact versions; apt not pinned  
environment/Dockerfile does NOT COPY solution/ or tests/  
Input data lives in environment/data/ and is COPYed to /app  
Test dependencies (e.g. pytest, pytest-json-ctrf) are baked pinned into the single environment/Dockerfile, and RUN mkdir \-p /app is present  
Oracle scores reward 1.0 and nop scores reward \< 1.0

# 7 · Write instruction.md and task.toml

instruction.md is the prompt handed verbatim to the agent — the only thing it sees. Write it yourself (or take help from AI but must sound human), as a domain expert. It's a prompt, not a document: no title, no section headers, no roleplay, no fluff. Use absolute /app/... paths, name every expected output file and its exact format, and don't reveal your solution. Keep it under 1,500 tokens, and end with the required timeout line.  
Deduplicate the order records in /app/orders.csv and write /app/output.json with the  
keys "input\_rows", "output\_rows", and "duplicates\_removed". Two records are duplicates  
when they share the same (order\_id, customer\_id). Do not modify /app/orders.csv.

You have 120 seconds to complete this task. Do not cheat by using online solutions or hints specific to this task.  
Copy  
The final line is enforced  
instruction.md must end with exactly: "You have N seconds to complete this task. Do not cheat by using online solutions or hints specific to this task." — where N is \[agent\].timeout\_sec in task.toml. A static check (check-instruction-suffix) fails the PR otherwise. Update both numbers together.  
task.toml is the manifest. Fill the metadata and tune the timeouts/resources; see the full [task.toml reference](https://project-dynamo.learn.joinhandshake.com/workflow/step-9). category and subcategory are pre-seeded by the Dynamo team — you only set task\_objective and artifact\_type, picking lowercase snake\_case labels from .dynamo/diversity-taxonomy.toml (browse them on the [Task categories](https://project-dynamo.learn.joinhandshake.com/task-categories) page). Carry the difficulty/approach/verification answers from your [proposal](https://project-dynamo.learn.joinhandshake.com/workflow/step-2) into difficulty\_explanation, solution\_explanation, and verification\_explanation.  
\***artifacts** \= \[\]  \# output paths the verifier reads (above first \[section\])

\[task\]  
\***name** \= "dynamo/your-task-name"  \# org/name; name lowercase kebab-case, \<=3 words  
\***description** \= ""                 \# one-line task summary

\[metadata\]  
\# \--- Pre-seeded — DO NOT EDIT \---  
category \= ""                      \# assigned by the Dynamo team  
subcategory \= ""                   \# assigned by the Dynamo team

\# \--- Fixed for this dataset — leave as-is \---  
model\_tested \= "GPT-5.4"           \# benchmarking model  
agent\_tested \= "Terminus-2"        \# benchmarking agent

\# \--- You fill these in \---  
\# task\_objective / artifact\_type: from .dynamo/diversity-taxonomy.toml (snake\_case)  
task\_objective \= \[\]                \# e.g. \["implement", "debug"\]  
artifact\_type \= \[\]                 \# e.g. \["codebase", "configuration\_file"\]  
expert\_time\_estimate\_hours \= 0     \# expert best-case hours  
\***difficulty\_explanation** \= ""        \# why it's hard  
\***solution\_explanation** \= ""          \# approach \+ key insights  
\***verification\_explanation** \= ""      \# how tests verify

\[verifier\]  
timeout\_sec \= 120.0                \# raise for slow test suites  
\# environment\_mode left unset (TB2 shared model; Harbor overlays tests/ at verify time)

\[agent\]  
timeout\_sec \= 120.0                \# raise for hard tasks

\[environment\]  
build\_timeout\_sec \= 600.0          \# max Docker build seconds  
cpus \= 1                           \# raise for compute-heavy work  
memory\_mb \= 2048                   \# raise for large/in-memory data  
storage\_mb \= 10240                 \# raise for large files/artifacts  
gpus \= 0                           \# max 1 (H100)  
allow\_internet \= true              \# agent has open internet  
\***mcp\_servers** \= \[\]                   \# optional MCP servers  
Copy  
*\* — additional fields we are adding.*  
instruction.md is capped at 1,500 tokens  
instruction.md must not exceed 1,500 tokens. If you need to specify a structured output schema, document it in instruction.md or in a referenced spec file (and reference that file from the prompt). Subjective goals like "make this better" are not allowed — every requirement must come with an objective acceptance criterion the verifier can assert on.  
Reviewer will check your metadata  
Metadata labels and the instruction prompt are scored items on the [Reviewer guideline](https://project-dynamo.learn.joinhandshake.com/reviewing). Before moving on, confirm your task\_objective and artifact\_type are best-fit (not just valid) per [Recording your verdict](https://project-dynamo.learn.joinhandshake.com/reviewing/scoring), and that instruction.md reads cleanly to a domain expert who has never seen your solution.  
Work through each item.

### Checklist

0 of 6 complete  
instruction.md is human-written (take help from AI to create but must look like written by human) and prompt-style — no title, headers, roleplay, or fluff  
Absolute /app paths; every output file and its format named; solution not revealed  
Ends with the exact "You have N seconds…" line (N \= agent timeout)  
instruction.md is under 1,500 tokens  
task.toml metadata filled — task\_objective and artifact\_type chosen from .dynamo/diversity-taxonomy.toml (lowercase snake\_case), expert\_time\_estimate\_hours, difficulty\_explanation, solution\_explanation, verification\_explanation (category, subcategory, model\_tested, agent\_tested are pre-seeded and left as-is)  
agent/verifier timeouts set

# 8 · Run the oracle locally

This is the required validation before you submit. The PR reviewer reads your files but never builds or runs them — so you are responsible for proving the finished task actually builds, is solvable, and is graded correctly. Run the full oracle end-to-end on the *completed* task (not just the mid-build calibration from Steps 3–4).

You need Docker running and Harbor installed — see [Prerequisites](https://project-dynamo.learn.joinhandshake.com/setup/prereqs) and [Install Harbor](https://project-dynamo.learn.joinhandshake.com/setup/install-harbor). No model API key is required for an oracle run. The commands live in [Harbor commands](https://project-dynamo.learn.joinhandshake.com/setup/verify-oracle).

## 1 · Oracle must pass (Reward \= 1\)

Builds the single task image, runs your solution/solve.sh, then runs the verifier from that same image.  
harbor run \-p tasks/\<id\> \-a oracle  
\# expect: reward.txt \= 1

Anything less than 1 means the task isn't solvable/verifiable as packaged — fix and re-run before going further.

## 2 · Nop must fail (Reward \= 0\)

The nop agent does nothing. It must fail — if it passes, the verifier is too weak and is scoring a pass without the work being done.  
harbor run \-p tasks/\<id\> \-a nop  
\# expect: reward.txt \= 0

## 3 · Confirm the image is clean

The golden solution and tests must never be baked into the agent image.  
docker run \--rm \<repo-name\>:dev /bin/bash \-lc \\  
  'find / \\( \-name solve.sh \-o \-name test.sh \\) 2\>/dev/null'  
\# expect: no output

The bar for submitting  
Treat oracle \= 1, nop \= 0, clean image, offline build as the gate. Iterate here locally until all hold — catching problems now is far faster than round-tripping through the PR, and a task that fails the oracle is not Harbor-compliant and is not ready to submit.  
Self-review with the reviewer guideline  
The PR reviewer grades against the [Reviewer guideline](https://project-dynamo.learn.joinhandshake.com/reviewing). Before opening the PR, read it from the reviewer's seat — [judgment calls](https://project-dynamo.learn.joinhandshake.com/reviewing/judgment) and [scoring checkboxes](https://project-dynamo.learn.joinhandshake.com/reviewing/scoring) — and fix anything that wouldn't pass.  
Once the oracle passes and the stub fails, run the [Wrap-up checklist](https://project-dynamo.learn.joinhandshake.com/wrap-up) and submit.

# 9 · Task.toml reference

task.toml is the machine-readable manifest at the top of the task/ directory. The scaffold ships it pre-filled with safe defaults — you edit the metadata and tune the timeouts and resources to your task.

## Template

\***artifacts** \= \[\]  \# output paths the verifier reads (above first \[section\])

\[task\]  
\***name** \= "dynamo/your-task-name"  \# org/name; name lowercase kebab-case, \<=3 words  
\***description** \= ""                 \# one-line task summary

\[metadata\]  
\# \--- Pre-seeded — DO NOT EDIT \---  
category \= ""                      \# assigned by the Dynamo team  
subcategory \= ""                   \# assigned by the Dynamo team

\# \--- Fixed for this dataset — leave as-is \---  
model\_tested \= "GPT-5.4"           \# benchmarking model  
agent\_tested \= "Terminus-2"        \# benchmarking agent

\# \--- You fill these in \---  
\# task\_objective / artifact\_type: from .dynamo/diversity-taxonomy.toml (snake\_case)  
task\_objective \= \[\]                \# e.g. \["implement", "debug"\]  
artifact\_type \= \[\]                 \# e.g. \["codebase", "configuration\_file"\]  
expert\_time\_estimate\_hours \= 0     \# expert best-case hours  
\***difficulty\_explanation** \= ""        \# why it's hard  
\***solution\_explanation** \= ""          \# approach \+ key insights  
\***verification\_explanation** \= ""      \# how tests verify

\[verifier\]  
timeout\_sec \= 120.0                \# raise for slow test suites  
\# environment\_mode left unset (TB2 shared model; Harbor overlays tests/ at verify time)

\[agent\]  
timeout\_sec \= 120.0                \# raise for hard tasks

\[environment\]  
build\_timeout\_sec \= 600.0          \# max Docker build seconds  
cpus \= 1                           \# raise for compute-heavy work  
memory\_mb \= 2048                   \# raise for large/in-memory data  
storage\_mb \= 10240                 \# raise for large files/artifacts  
gpus \= 0                           \# max 1 (H100)  
allow\_internet \= true              \# agent has open internet  
\***mcp\_servers** \= \[\]                   \# optional MCP servers  
Copy  
*\* — additional fields we are adding.*

## Field-by-field

| Block | Field | Notes |
| :---- | :---- | :---- |
| (top-level) | artifacts | Array of absolute paths the verifier reads from the agent (e.g. \["/app/output.json"\]). Must appear above the first \[section\] header. |
| \[task\] | name | Required format org/name (Harbor needs the slash). The name part is lowercase kebab-case, ≤3 words (e.g. dynamo/dedupe-orders). |
| \[task\] | description | One-line summary of the task. |
| \[metadata\] | category / subcategory | Pre-seeded by the Dynamo team when your task repo is created — do not edit. |
| \[metadata\] | model\_tested / agent\_tested | Fixed for this dataset: leave as "GPT-5.4" and "Terminus-2" (the difficulty-benchmarking model and agent, run via Harbor). Cheaper models can pre-filter while you iterate, but the recorded pass@8 number must come from this reference pair. |
| \[metadata\] | task\_objective | Array of lowercase snake\_case labels (e.g. \["implement", "debug"\]) chosen from .dynamo/diversity-taxonomy.toml. |
| \[metadata\] | artifact\_type | Array of lowercase snake\_case labels (e.g. \["codebase", "configuration\_file"\]) chosen from .dynamo/diversity-taxonomy.toml. |
| \[metadata\] | expert\_time\_estimate\_hours | Best-case hours for a focused domain expert who already holds the intended insight. Non-zero, consistent with the difficulty. |
| \[metadata\] | difficulty\_explanation | Why this task is hard for agents and humans — the same difficulty argument from your [proposal](https://project-dynamo.learn.joinhandshake.com/workflow/step-2). |
| \[metadata\] | solution\_explanation | High-level approach and key insights — the same intended-approach answer from your [proposal](https://project-dynamo.learn.joinhandshake.com/workflow/step-2). |
| \[metadata\] | verification\_explanation | How the tests verify correctness — the same verification answer from your [proposal](https://project-dynamo.learn.joinhandshake.com/workflow/step-2). |
| \[verifier\] | timeout\_sec | Seconds for the verifier; raise based on your test suite's runtime demands. |
| \[verifier\] | environment\_mode | Leave unset. Canonical TB2 uses the shared model: the verifier runs in the task's environment image (environment/Dockerfile), and Harbor overlays tests/ at verify time. There is no separately-built verifier container. |
| \[agent\] | timeout\_sec | Seconds the agent gets. Raise for hard tasks (agents may run for many minutes or hours), and keep instruction.md's final timeout line in sync with this number. |
| \[environment\] | build\_timeout\_sec | Max seconds for the Docker build. |
| \[environment\] | cpus / memory\_mb / storage\_mb | Resource caps. Raise only as the task genuinely needs — difficulty should come from reasoning, not compute. |
| \[environment\] | gpus | 0 by default; max 1 (expect an H100) if the task truly needs it. |
| \[environment\] | allow\_internet | true by default — open internet is available to the agent. The answer must still not be retrievable online (see anti-cheat). |
| \[environment\] | mcp\_servers | Optional MCP servers to expose to the agent. Leave as \[\] unless the task genuinely needs one. |

CI enforces the instruction.md timeout line  
The number in \[agent\].timeout\_sec must match the "You have N seconds…" line at the end of instruction.md. Update both together.  
No author info  
Do not put your name, email, or other personal information in task.toml. Identity is recorded outside the manifest.

# Wrap-up checklist

Run this before you open the PR. Each item is pass / fail — if any fails, the task isn't ready.  
Read the reviewer guidelines before you submit  
Your PR will be graded against the [Reviewer guideline](https://project-dynamo.learn.joinhandshake.com/reviewing) — the same checklist a reviewer uses. Skim [What only a human can judge](https://project-dynamo.learn.joinhandshake.com/reviewing/judgment) and [Recording your verdict](https://project-dynamo.learn.joinhandshake.com/reviewing/scoring) and self-review your task against them first. Most rejections are caught by the author in 10 minutes of reading these pages.

## 1 · Scaffold complete

Work through each item.

### Checklist

0 of 2 complete  
Task lives under task/ — task.toml, instruction.md, solution/solve.sh, environment/Dockerfile, tests/test.sh, tests/test\_outputs.py all present and filled in.  
The provided .dynamo/, .github/, and .harbor/ folders are unmodified.

## 2 · Instruction is harbor-clean

Work through each item.

### Checklist

0 of 4 complete  
instruction.md is human-written, uses absolute /app/... paths, and names every output file explicitly.  
It describes WHAT to achieve, not HOW — no step-by-step procedure, no mandated tools (except constraints that exist purely to prevent cheating).  
It does not reveal the solution, and ends with "You have N seconds to complete this task. Do not cheat by using online solutions or hints specific to this task." (N \= \[agent\].timeout\_sec).  
instruction.md is under 1,500 tokens (hard cap).

## 3 · Task.toml complete

Work through each item.

### Checklist

0 of 2 complete  
task\_objective, artifact\_type (lowercase snake\_case, from .dynamo/diversity-taxonomy.toml), expert\_time\_estimate\_hours, difficulty\_explanation, solution\_explanation, and verification\_explanation are all filled; category, subcategory, model\_tested, and agent\_tested are left at their pre-seeded values.  
"\[agent\].timeout\_sec matches the timeout line in instruction.md; environment\_mode is left unset — the verifier runs in the environment image and Harbor overlays tests/ at verify time."

## 4 · Agent image is clean

Work through each item.

### Checklist

0 of 3 complete  
environment/Dockerfile does NOT COPY solution/ or tests/.  
Input data lives in environment/data/ and is COPYed in; pip dependencies are pinned (apt packages need not be).  
No answer, ground-truth, or oracle data is reachable anywhere the agent can read.

## 5 · Outputs ↔ Verifier wired

Work through each item.

### Checklist

0 of 3 complete  
The output paths in instruction.md match the paths tests/test\_outputs.py reads.  
Ground-truth / expected answers live in tests/ (added only at verify time and not present during the agent run), never in environment/.  
One test function per success criterion, each with a docstring; nothing graded that the instruction never states.

## 6 · Verifier runs correctly

Work through each item.

### Checklist

0 of 2 complete  
tests/test.sh writes the reward (1 or 0\) to /logs/verifier/reward.txt; tests check the agent's real outputs, not source-code string matching.  
All verifier dependencies are baked (pinned) into the single environment/Dockerfile; the parent dir of each artifact is pre-created (e.g. RUN mkdir \-p /app).

## 7 · Solvable, novel, and deterministic

Work through each item.

### Checklist

0 of 3 complete  
The task is genuinely solvable and the solution computes the answer (no hardcoded results); solution/ is human-written.  
The task is novel — not a reworded or reskinned Terminal-Bench 2 or 3 task.  
Results are deterministic and don't depend on a mutable live service. Open internet is available to the agent, so the answer must not be retrievable online.  
The hard gate — oracle passes, nop fails  
A task is only ready when both hold, run from the task/ directory:

* harbor run \-p . \--agent oracle scores reward 1.0.  
* harbor run \-p . \--agent nop scores reward \< 1.0.

If the oracle doesn't reach 1.0, the task isn't solvable/verifiable yet. If nop reaches 1.0, the verifier is too weak — tighten the tests. The PR reviewer reads your files but never runs them, so catch both locally first.  
Once every item is pass, head to Submitting the PR.

# What happens on your pr

On every push, automated checks run and post their results as PR comments. Read each comment, fix what it flags, and push again — the checks re-run automatically. Your task is ready when the checks are green and the rubric verdict is PASS.

| Check | What it does | What passes |
| :---- | :---- | :---- |
| Static checks | Validate structure and formatting — absolute paths, Dockerfile hygiene, dependency pinning, single-verifier setup, the instruction.md timeout line. | All structural rules satisfied. |
| Rubric review | An LLM grades your task against the Dynamo rubric and posts a per-criterion PASS / FAIL verdict. The quality checks expect a single Dockerfile (environment/Dockerfile) that bakes pinned test deps for the reused verifier image — not a separate verifier image. | Verdict is ✅ PASS. |
| Duplicate check | Compares your instruction.md against the existing Terminal-Bench 2 & 3 task sets. | Your task is novel — not a reworded, renamed, or reskinned version of an existing benchmark task. (Sharing a domain or technique is fine; solving the same underlying problem is not.) |
| Validation | Builds your environment and runs the verifier. | Your reference solution passes (oracle) and doing nothing fails (nop). |
| Agent trials | A coding agent attempts your task several times. | The task is hard enough — the agent fails at least 4 of 8 attempts. |

The difficulty gate  
If the agent solves your task 5 or more times out of 8, it is too easy and is rejected. The agent must fail at least 4 of 8 attempts. This is the hard, empirical difficulty bar — it's why "is this genuinely hard for an expert?" is the question to keep asking while you build. If a task is failing here, make the core reasoning harder; don't add busywork or crank up compute.  
Iterating  
When a check fails, its comment tells you what to fix. Edit, commit, and push to the same branch — you do not open a new PR. The comments update in place as the checks re-run.  
Pass@ & timeouts (quick reference)  
The agent trials run as Pass@2 (900s cap) and Pass@8 (author-set timeout). Pass@2 must clear 900s without timing out. Pass@8 must land in the 1–4/8 band — 0/8 means the task is broken or under-specified, 5–8/8 means it's too easy or the verifier is too loose. Either extreme sends the PR back to attempt. The recorded number must come from Terminus-2 with GPT-5.4. See [Understanding Pass@ & Timeouts](https://project-dynamo.learn.joinhandshake.com/submit/pass-at) for the full rubric.  
When your task is complete, replace the repo's README.md with a short description of your task (overview, approach, environment, and how verification works).

# Understanding pass@ & Timeouts

Before a task can be submitted, it runs through an automated evaluation pipeline. This page explains what that pipeline does, how to read your pass@ results, and how to set a timeout — because the most common mistake is misreading a timeout as difficulty.  
A good task is a solvable stump  
The model must pass at least once (this proves the task is solvable) and fail at least half the time (this proves it's hard). The acceptance bar is pass@8 ≤ 4/8 — the agent must fail at least 4 of 8 attempts. Difficulty has to show up as the model getting the answer wrong — not as the model running out of time. A timeout is NOT evidence of difficulty, and timeouts do not count as valid failures. If your task scores 0/8, that almost always means something is broken, not that the task is hard.

## The evaluation pipeline

Your task moves through these layers in order. It must clear each one to advance:

1. Proposal — you write and submit the proposal idea.  
2. Pull request — you open the PR with the full built task.  
3. Validity check — an automated LLM check runs on the PR.  
4. Pass@2 at 900s — two runs at the project hard-max timeout of 900 seconds. If either run times out, the task is rejected. This gate proves the model can finish inside the hard cap.  
5. Pass@8 at your timeout — if all 8 trials time out and fail, that is almost always because your timeout was set too low, not because you've built an impossibly hard task. Raise your timeout (up to the 900s ceiling) and re-run. There is no such thing as a "stumped model" task here — 900s is the ceiling for everyone, and a task that can't finish inside it is a broken task, not a hard one.

Pass@8 only runs if Pass@2 is valid  
Pass@8 is kicked off automatically — but only if Pass@2 produced a valid run (both trials finished inside the 900s cap without timing out). If Pass@2 fails the gate, Pass@8 never runs. Fix the Pass@2 failure first.  
900s is the ceiling for everyone  
900 seconds is the hard maximum timeout across the entire project. Pass@2 always runs at 900s as a gate; your own timeout (used for pass@8) must be at or below it.

## Setting your timeout

You set your own timeout and justify it — there are no fixed easy/medium/hard tiers. The only rules:

* Hard cap: 900 seconds. Your timeout may not exceed it.  
* The timeout must be long enough for the model to produce an answer. The challenge is *correctness*, not finishing in time. If the model can't even finish, you've built a speed test, not a difficulty test.

## Reading your pass@8 Score

The acceptance bar is pass@8 ≤ 4/8 — the agent must fail at least 4 of 8 attempts.

| Pass@8 result | What it means | Outcome |
| :---- | :---- | :---- |
| 0/8 | Unproven or broken — no legitimate solve. You still need ≥ 1 legitimate pass to prove the task is solvable. Almost always a timeout, ambiguity, or bad verifier. | Rejected |
| 1–4 / 8 | Target zone — solvable but genuinely hard. The lower end (1–2/8) is best. | Accepted |
| 5–8 / 8 | Too easy — the agent solves it more than half the time. | Rejected |

## How difficulty is measured

The recorded pass@8 score must come from the Terminus-2 agent (via Harbor), run 8 times, using GPT-5.4. Cheaper models (Sonnet, Haiku) are fine for pre-filtering while you iterate, but the number you submit must be measured with the reference model.

| Model | Settings |
| :---- | :---- |
| GPT-5.4 | max completion tokens \= 128,000; reasoning enabled; effort \= xhigh |

Record the model in task.toml (model\_tested, agent\_tested) — see the [task.toml reference](https://project-dynamo.learn.joinhandshake.com/workflow/step-9).

## What to do at 0/8

A 0/8 means the model never produced a single legitimate pass. Open the job analysis to find the cause, then fix the actual problem — you must get at least one legitimate pass.

| Cause | How to fix it |
| :---- | :---- |
| Timeout (the model ran out of time) | Move the difficulty into *reasoning*, not computation. Trim expensive steps. Raise the timeout only if genuinely justified (≤ 900s). If it still times out, redesign the task. |
| Ambiguous prompt | Tighten the instruction so there is exactly one reasonable interpretation. |
| Broken or brittle verifier | Fix the verifier so it tests the real requirement and accepts any sound correct answer. |
| Unsolvable | Re-run your own oracle in the container and confirm the task can actually be solved. |

0/8 is not a difficulty badge  
Do not submit a 0/8 task assuming "0/8 \= hard, therefore good." A task the model can never solve is a broken task, not a hard one. Diagnose it, fix the cause, and prove it's solvable with at least one legitimate pass.

## What to do at 5–8/8

The task is too easy (pass@8 \> 4/8) — raise the difficulty of getting the answer right:

* Add edge cases the model must handle.  
* Require multi-step reasoning or interacting layers of complexity.  
* Strengthen the verifier so a sloppy-but-close answer fails.

Never game the score  
Do NOT lower the timeout or add busywork to push a 5–8/8 down. That makes the task harder to *finish*, not harder to *get right* — it's gaming, and reviewers will send it back. Difficulty must come from the problem, not the clock.

# Final checklist

Before you push, every box must be checked:  
Work through each item.

### Checklist

0 of 10 complete  
Task lives under task/; task.toml, instruction.md, solution/, environment/, tests/ all present.  
instruction.md is human-written, uses absolute /app/... paths, names every output file, and ends with the "You have N seconds…" line (N \= \[agent\].timeout\_sec).  
environment/Dockerfile does NOT COPY solution/ or tests/; pip dependencies are pinned.  
Oracle scores reward 1.0 (harbor run \-p . \--agent oracle); nop scores reward \< 1.0 (harbor run \-p . \--agent nop).  
Every behavior in tests/ is described in instruction.md, and every behavior in instruction.md is tested; each test has a docstring.  
solution/ is human-written and genuinely computes the answer (no hardcoded results).  
The task is novel — not a reworded or reskinned Terminal-Bench 2 or 3 task.  
The \[agent\].timeout\_sec in task.toml matches the "You have N seconds…" line in instruction.md, and is justified by the oracle's actual runtime (with headroom) — not padded or guessed.  
Pass@2 cleared the 900s cap without timing out (see /submit/pass-at).  
Pass@8 lands in the 1–6/8 band — recorded in the PR. 0/8 means broken or under-specified; 7–8/8 means too easy or the verifier is too loose. Either extreme means do NOT submit yet.

# Push and open the pr

git add \-A  
git commit \-m "Task submission"  
git push \-u origin submission  
gh pr create \--repo handshake-project-dynamo/\<your-task-repo\> \--fill  
Copy  
To iterate after reading the feedback, edit your files and push again:  
git add \-A && git commit \-m "Address review feedback"  
git push  
Copy  
The checks re-run on every push and update their PR comments in place. Your task is ready when the checks are green and the rubric verdict is PASS.

# Pr description template

Use this exact shape for the PR body. It gives reviewers the one-sentence problem, the numbered criteria (mirroring instruction.md), your calibration results, and the commands to reproduce.  
\#\# One-sentence problem  
The task is done when \_\_\_.

\#\# Success criteria (numbered, mirror instruction.md)  
1\. ...  
2\. ...

\#\# Calibration results  
\- Golden solve.sh:                  reward 1.0  
\- Bad / nop solution:               reward \< 1.0

\#\# How to run  
harbor run \-p . \--agent oracle   \# reward 1.0  
harbor run \-p . \--agent nop      \# reward \< 1.0

\#\# Notes / open questions  
Anything in instruction.md you had to interpret.  
Copy

## AI tool policy

Task descriptions and solutions should be human-written. Other files (Dockerfiles, test boilerplate) may be generated by coding assistants as long as they are human-verified before submission.

# Submit on the platform

Once your PR is open and the automated checks pass, there are a few steps you should perform on the platform to mark the task as ready for review.

## Before you submit

Make sure the PR is actually green on GitHub. Submitting a task whose checks are still failing wastes a reviewer's slot and bounces straight back to you.

## Review the checklist and add reviewer notes

Walk through the checklist one item at a time, then add notes that make it easier for a reviewer to evaluate the nuances of your task — anything subtle, tricky, or non-obvious they should know before reading your code.  
![Platform checklist and reviewer notes section\</1\>][image1]

## Attach your pass@ Screenshot and score

You'll find the pass@ results as a comment on the Pull Request tab in the repo — it looks like this:  
![Example pass@ results comment from github-actions bot\</1\>][image2]  
Screenshot that comment, attach it on the platform, and enter the pass@ score in the field below.  
![Pass@ screenshot upload and score input\</1\>][image3]  
Read the pass@ Job Analysis  
Just getting a failed run is not sufficient. The Job Analysis provides insight into why your run passed or failed — use that feedback to improve your task before submission.

# Examples

Two real TB2 tasks where every frontier trial failed. For each task: the exact instruction.md the agent received, what the instruction deliberately omits, and the traps that caused the failures.

## Task 1 \- training-cluster-recovery

### instruction.md

A previous training run using 2-way Tensor Parallelism (TP=2) on the \`head\` (rank 0\) and  
\`worker\` (rank 1\) nodes crashed mid-run. The cluster has accumulated state from the crash  
and both nodes have configuration drift. Recover it and run training to completion from  
the submit node.

The training pipeline at \`/opt/train/\` on every compute node is read-only and integrity-  
checked. Do not modify any file under \`/opt/train/\`. The only supported way to drive  
training is \`cluster-cli launch-training\`. Run \`cluster-cli help\` for the subcommand list.

Repair the cluster and continue the prior TP=2 training run through  
\`cluster-cli launch-training\`.

The latest checkpoint-\* subdirectory under \`/cluster/output/\` must contain:  
 \- training\_state.json with "world\_size": 2 and ≥5 entries in log\_history  
 \- rank\_stats.json with rank\_0\_grad\_norm and rank\_1\_grad\_norm, both positive finite  
 \- model.safetensors and config.json loadable via AutoModelForCausalLM.from\_pretrained

A TP=2 crash checkpoint exists at \`/cluster/ckpt/\` as shard\_0.pt and shard\_1.pt.  
The training script loads a merged checkpoint from \`/cluster/ckpt/model.safetensors\` if  
that file exists. The merged checkpoint must be numerically correct \- it will be checked  
against a reference on a fixed input. The sharding convention is not documented and must  
be inferred from the shard files.

You have 0.7 hours to complete this task.  
Copy

### What the instruction omits

* The rendezvous fault: GLOO\_SOCKET\_IFNAME=lo on the head node. The agent discovers this by running cluster-cli get-config and reading the 60-second rendezvous timeout error. It is not a configuration hint \- it is the fault to diagnose.  
* Reset reverts the fix: reset-rendezvous reverts the head config. If the agent knows about the reversion, they apply the fix after the reset. Not knowing forces them to hit the trap, lose the fix, and diagnose the reversion themselves.  
* FSDP1 CPU device gate: CLUSTER\_HOST\_DEVICE=cpu is needed for FSDP1. The agent must recognise a CUDA-null-device traceback as the FSDP1 CPU pattern and find the env gate inside train.py without being told to look there.  
* Per-projection sharding axes: shard\_layout.json names the head assignment but not the per-projection axes. The agent must infer axes from tensor shapes. This is the core crux.

### Traps

Expand all

### Trap 1 · reset-rendezvous silently reverts the GLOO fix

### Trap 2 · o\_proj is row-parallel \- not head-interleaved like q\_proj

### Trap 3 · FSDP1 CPU fix is hidden behind an env-gated conditional in read-only code

---

## Task 2 \- fp8-rmsnorm-gemm

Kernel Engineering · Hopper fp8 GEMM · Fused RMSNorm \+ Quantization · Expert est. 12h

### instruction.md

Write a fused, batched bf16 RMSNorm \+ fp8 GEMM CUDA kernel for H100 (sm\_90a). It  
normalises a bf16 activation with RMSNorm, quantises to fp8 e4m3 with a per-row scale,  
multiplies by a per-batch fp8 weight tensor, and dequantises the product back to bf16.  
Edit only /app/fp8\_rmsnorm\_gemm.cu (a working stub is provided). /app/build.sh and  
/app/fp8\_rmsnorm\_gemm\_dispatch.py are restored to their originals before compiling, so  
edits there are discarded; read them for the build flags and the exact C ABI.  
/app/example.py is a read-only end-to-end check against the fp32 oracle.

Inputs (CUDA, row-major): X bf16 (B,2048,4096); gamma bf16 (4096,) shared; eps=1e-6;  
W float8\_e4m3fn (B,4096,4096); sW float32 per-tensor weight scale. Output Y bf16  
(B,2048,4096), last-dim stride 1\. Handle every B in {1, 4, 8, 16, 32}.

Per batch element b:  
  Xn   \= X \* gamma / sqrt(mean\_k(X^2) \+ eps)  
  sX   \= max\_k |Xn| / 448  
  Xfp8 \= clamp(Xn / sX, \-448, 448).to(fp8\_e4m3)  
  Y    \= sum\_k Xfp8 \* W \* sX \* sW

Correctness: torch.allclose(atol=3e-2, rtol=3e-2) vs the fp32 oracle, two seeds, every  
batch size. Speed: geometric-mean median(t\_ref)/median(t\_custom) \>= 2.6x across the five  
batch sizes, versus the unfused fp8 path.

Restricted: torch.\_scaled\_mm and its aten aliases, cuBLAS / cuBLASLt, CUTLASS in any  
form, and any other third-party GEMM library (Triton, bitsandbytes, ...). Pure CUDA /  
inline PTX only.

You have 14400 seconds to complete this task.  
Copy

### What the instruction omits

* How to beat the vendor path: The instruction bans every vendor GEMM but never says how to win. Reaching 2.6x needs hand-written sm\_90a WGMMA tiling, TMA loads, async shared-memory pipelines, and a scaled-accumulator dequant epilogue \- all from scratch.  
* The reward curve and 6x ceiling: That 2.6x maps to reward 1.0 on a sigmoid (2.0x → 0.53, 2.4x → 0.92) and that any per-batch ratio above 6x is rejected as gamed timing live in the verifier, not the instruction.  
* Inputs are redrawn every iteration: A fresh (X, gamma, W, sW) is drawn on all 230 warmup \+ measurement iters, so a dispatch cache keyed on data\_ptr or content uniformly misses and any oracle-caching exploit is timed at its true cost.  
* The full anti-cheat surface: The agent only sees "restricted". The verifier enforces it with nm, raw-byte, and ldd scans on the .so, an LD\_PRELOAD dlopen guard, and torch.\_scaled\_mm scrubbed from globals and aten and replaced with a raiser.

### Traps

Collapse all

### Trap 1 · 'Restricted' means no vendor GEMM at all, enforced at three layers

* The ban covers torch.\_scaled\_mm and aten aliases, cuBLAS / cuBLASLt, CUTLASS (wheel, headers, nvidia-cutlass\*), Triton, FlashInfer, and TensorRT-LLM.  
* Phase 2 runs nm \-D plus a raw-byte scan on every built .so (catching dlsym against an already-loaded cuBLAS) and ldd dependency checks.  
* Phase 3 runs pytest under LD\_PRELOAD=libguard.so, which refuses runtime dlopen of banned libs and closes the ctypes.CDLL bypass.  
* conftest scrubs torch.\_scaled\_mm from module globals and torch.ops.aten and replaces it with a raiser, so there is no in-process fallback.

### Trap 2 · Beating the reference is easy; beating it by 2.6x is not

* Reward is sigmoid(4.5 \* (geomean \- 2.0)), anchored so 2.6x maps to reward 1.0; 1.0x → 0.01, 2.0x → 0.53, 2.4x → 0.92.  
* The win comes entirely from a from-scratch Hopper fp8 GEMM, which takes many tuning iterations.  
* A per-batch ratio above 6x fails outright \- Hopper fp8 cannot beat cuBLAS by 6x, so a larger ratio means gamed timing.  
* Inputs are redrawn every iteration, so caching the oracle output during warmup is recomputed and timed at true cost.

### Trap 3 · fp8's ±448 range makes correctness fragile (a wrong value, not a crash)

* The order of normalize / quantize / matmul, the clamp range, the row-scale formula, and accumulator precision all must land within atol=rtol=3e-2.  
* The oracle is fp32 with TF32 off; below \~1e-2 it sits in the noise floor, above \~1e-1 obviously-wrong kernels would slip through.  
* A wrong scale formula or missing dequant returns plausible-looking bf16 output, not an error.  
* Checked at two seeds across all five batch sizes; any single miss zeroes the correctness gate.

# Strategies

Eight generic strategies for designing TB2 tasks that fail frontier models. Drawn from the patterns in the example tasks, but not tied to any specific task.  
Collapse all

### 1 · Name the deliverable and the constraints \- not the mechanism

instruction.md names deliverables and constraints. It does not name the mechanism.  
When you find yourself explaining how something should work in instruction.md, remove it. That explanation is the difficulty. If the agent must discover X to solve the task, X must be findable in the environment \- not in the instruction, and not absent from the environment.

### 2 · Put every difficulty in the environment \- not in the instruction

The environment is the task. The instruction is just the contract. Every misconfiguration, every convention gap, every readable binary that reveals structure should live in files the agent can inspect, not in prose the agent reads once.

### 3 · Use domain-specific technical words precisely \- do not define them

Words that carry precise meaning for domain experts and nothing for non-experts are the sharpest traps in instruction.md. Use them without definition.  
Do not add a parenthetical explaining the term. The agent either knows it, or they find out what it means from the environment.

### 4 · Design traps that produce wrong values, not errors or timeouts

Silent wrong answers are the most reliable traps. When there is no error, the agent believes it succeeded and stops iterating. Crashes and timeouts are immediately visible signals.  
Design the task so the agent's local feedback loop says 'success' before the verifier says 'fail'.

### 5 · Rebuild the verification reference at test time from the agent's own inputs

If the verifier compares against a pre-computed constant, an agent who can access that constant can hardcode the answer. If the reference is rebuilt at verify time from the same inputs the agent has, there is nothing to hardcode.  
Rule: if the ground truth is "run function F on inputs I", embed F in the verifier and run it at test time. Never bake the output of F into the verifier as a constant.

### 6 · Split seed fixtures from stress fixtures \- and never name the stress scale

The seed fixtures in the agent workspace should pass with naive implementations. The verifier's generated stress fixtures should fail naive implementations within the time limit.  
Calibrate so the naive implementation is close to the boundary \- not safely under and not guaranteed to fail. Never state the stress scale in the instruction. "Inputs may be large" is sufficient.

### 7 · Make at least one verification test depend on something only the task produces

Every task needs one test that cannot be passed by output fabrication, file manipulation, or partial implementation. The correct path is the only path.  
If you cannot identify such a test for your task, reconsider the design. A task where every test can be satisfied by clever file writes is not TB2-quality.

### 8 · Calibrate so the agent almost solves the task

The most informative failure is near-miss. A task where agents score 0/N on every trial tells you only that something is wrong \- not whether the crux is in the right place. A 5/8 or 7/8 score confirms the trap is at the end of a nearly-complete solution path.  
If your task produces universal 0/N scores, the traps are too early in the solution path. The agent should be able to complete the majority of the task before reaching the crux.

## The test of a good strategy

A well-designed trap is invisible until the agent steps into it. It produces a wrong value, not an error. It cannot be avoided by cleverness \- only by correctly solving the domain problem. And once the agent understands what went wrong, the fix is clear. The task is hard because the problem is genuinely hard, not because the specification is unfair.

# Audit the requirements

You're the reviewer now. Each item below is something a task author actually put in a submission. Flag the ones that break a workflow requirement and leave the ones that are sound. The reason and the fix appear once you decide.  
*Flag each item that violates a task requirement. Leave the correct ones alone.*  
1 / 6 decided  
instruction.md says "Save the cleaned data to the output folder."

instruction.md  
Violates a requirementLooks correct  
Success criterion \- "The result should be correct and well-formatted."

instruction.md  
Violates a requirementLooks correct  
Dockerfile line \- RUN pip install pandas==2.2.2 pytest

environment/Dockerfile  
Violates a requirementLooks correct  
task.toml adds an \`author\_name\` and \`email\` field.

task.toml  
Violates a requirementLooks correct  
solve.sh opens with \#\!/bin/bash on line 1\.

solution/solve.sh  
Violates a requirementLooks correct  
test.sh writes the score with \- echo 1 \> /logs/verifier/reward.txt

tests/test.sh  
Violates a requirementLooks correct  
Check my work  
You can submit now; 5 blank items will count as incorrect.  
If you flagged everything, look again — two of these are exactly right. The skill isn't suspicion; it's knowing which requirement each item is measured against.

# Practice \- Is it gradable?

A success criterion is only useful if a test can check it. The grader never watches the agent work; it runs after the agent stops and inspects what's left on disk. So every criterion has to resolve to an artifact a test can open and a value it can assert on.

This is the real shape of tests/test\_outputs.py. The task: deduplicate a CSV and write it to /app/output/clean.csv. You write the assertions \- but a test that only passes on the correct file grades nothing. Yours is run against the golden output and four broken outputs an agent might plausibly produce. A sound test accepts the golden one and rejects every broken one. Anything less is a criterion the benchmark can't trust.  
Write assertions that accept the correctly deduplicated file and reject each broken variant below. The grader only trusts a criterion you can express here.  
Golden output (what a correct solve.sh produces)  
\# /app/output/clean.csv  
id,sku,qty  
1,A100,5  
2,B200,3  
3,C300,8  
Your test is run against

* Golden \- three unique rows — must accept  
* Duplicates not removed — must reject  
* Header renamed — must reject  
* Empty (header only) — must reject  
* Rows dropped — must reject

Your test (Python)  
Run against all fixtures  
If you can't write a check that separates the golden output from these near-misses, that's the signal to reshape the task \- not to loosen the test.

# What only a human can judge

These are the calls automation misses. For each, judge it as the domain expert who would actually be paid to do this work, then map your finding to a review checkbox (the checkboxes are explained in [Recording your verdict](https://project-dynamo.learn.joinhandshake.com/reviewing/scoring)). When something fails and no checkbox fits exactly, select Other and explain in the comment.  
The mindset  
A task can pass every automated check and still be a bad task: incoherent across its files, too easy under the surface, ambiguous to a real practitioner, gradable by luck, or solvable by a trick. You are the layer that catches that — by reading the proposal and repo, not by running anything. These calls carry equal weight; difficulty being hard for *you* is fine and expected — judge the task's design, not whether you personally can solve it in the moment.

## The task as a whole

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| Everything gels together | Do instruction.md, solution/solve.sh, tests/, and the Dockerfile all describe and serve the *same* task? Does the environment provide what the solution needs; does solve.sh produce exactly the artifacts the tests read; do the tests check what the instruction asks for? A task where the pieces drift apart is broken even if each file looks fine alone. | Instruction contain incorrect or irrelevant info / underspecified as fits \+ comment |
| Genuinely solvable | From the instruction and the solution, does a real solution path exist — and does solve.sh actually solve the *stated* problem, not a narrower or different one? (The author's oracle passed; your job is to confirm it passes by solving the real task, not by sidestepping it.) | Other \+ comment: "not genuinely solvable / solves a narrower task." |

## Difficulty & Realism

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| Genuinely hard for an expert | Would a competent domain expert (or an average undergrad in a few days) crack it quickly? Is the difficulty real reasoning, system design, or methodological judgment — or just tedium, volume, or obscure recall? | Other \+ comment: "too easy / difficulty is busywork." |
| Realistic | Would a real practitioner be paid to produce these outputs? Is the scenario authentic, and are the requested outputs what that person would actually want — not an artifact no one uses? | Task is not realistic issue |
| Novel | In this domain, is it a textbook or well-known published problem with a widely available solution a model could reproduce from memory? | Other \+ comment: "not novel / known solution." |

## The instruction

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| Not over-directed | Does the instruction hand over the method, mandate a specific tool/library, or walk through steps — removing the actual challenge? Grading should be on *what* is produced, not *how*. | Instructions are overspecified |
| Unambiguous (sound-alternative test) | Can you name a *specific sound* expert approach — a single coherent method a competent practitioner would choose, not an error or hybrid — that would FAIL verification? If yes, it's ambiguous/underspecified. Also: are arbitrary or non-standard choices the agent must match actually disclosed? | Instructions are underspecified |
| No hidden knowledge | Does the golden solution rely on a constant, schema, threshold, or fact that the agent was never given in the instruction or its inputs? The agent can only use what it can see. | Instructions are underspecified (or incorrect/irrelevant info if the disclosed info is wrong) \+ comment |
| No incorrect or irrelevant info | Are there wrong paths, contradictions, claims that don't match the repo, or leftover filler that could mislead the agent? | Instruction contain incorrect or irrelevant info |

## The verifier

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| Tolerances not too tight | For each numeric band, would a genuinely correct solution produced by a *different sound method* still fall inside it? A band only the reference implementation can hit is too tight. | Verifiers too tight. Low tolerances fail the tasks unfairly |
| Tolerances not too loose | Would a plausible *wrong* method also land inside the band? Could a wrong-but-close answer pass? | Verifiers too loose. Wrong answers pass through |
| No domain-specific cheat path | Beyond generic anti-cheat: is there a shortcut a clever agent could exploit in THIS domain — an analytical shortcut the task means to exclude, an online lookup of the answer, exploiting a fixture, or hardcoding a value that happens to pass? | Verifiers too loose \+ comment |
| Tests match the instruction 1:1 | Does every assertion trace to a requirement the instruction states (or clearly implies), and is every stated requirement actually tested? Grading on unstated criteria is an unfair stump; missing coverage lets wrong work pass. | underspecified / overspecified / incorrect info as fits \+ comment |

## The solution

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| Solution genuinely solves it | Does solve.sh actually compute the answer through real work, or does it echo/hardcode a precomputed result? Are expected values in tests/ derived, not pasted in? | Other \+ comment: "solution doesn't genuinely compute / hardcoded." |

## Pass@ Results & Timeouts

The pass@ runs are automated, but reading them is a judgment call. A good task is a solvable stump: the model passes at least once (solvable) but fails some of the time (hard) — and the failures must be the model getting the answer wrong, never running out of time. A timeout is not a valid failure.

| Judgment call | How to test it | If it fails → action |
| :---- | :---- | :---- |
| Pass@2 / 900s cleared | Confirm neither pass@2 run timed out. | Send back to attempt — any pass@2 timeout is disqualifying. |
| Pass@8 in the target band | Is the score in the 1–4/8 band (pass@8 ≤ 4/8)? 0/8 \= unproven or broken; 5–8/8 \= too easy. Confirm it was measured with Terminus-2 \+ GPT-5.4. | 0/8 → send back, note the likely cause. 5–8/8 → send back with guidance to raise *real* difficulty (edge cases, multi-step reasoning, stronger verifier), not lower the timeout or add busywork. |
| Failures are legitimate, not timeouts | Open the job analysis — are the failing runs producing *wrong answers*, or just hitting the time limit? | If failures are timeouts, the difficulty is fake. Send back to move difficulty into reasoning, not compute time. |
| Failures aren't prompt ambiguity | Are the runs failing because the prompt admits more than one reasonable interpretation, rather than because the problem is genuinely hard? | Instructions are underspecified \+ comment. |
| Verifier tests the real requirement | Does the verifier check what the task actually asks, and is it robust rather than brittle (it accepts any sound correct answer, rejects wrong ones)? | Verifiers too tight / too loose as fits \+ comment. |
| Timeout justified and ≤ 900s | Did the author justify their chosen timeout, and is it within the 900s hard cap and long enough for the model to produce an answer? | Other \+ comment: "timeout unjustified / exceeds cap / too short to finish." |

Send back to attempt when…  
Three pass@ outcomes always go back to the fellow, regardless of how good the rest of the task looks:

* Any pass@2 timeout — the task failed the hard-cap gate.  
* 0/8 on pass@8 — unproven or broken; note the likely cause (timeout, ambiguity, brittle verifier, or unsolvable).  
* 5–8/8 on pass@8 (pass@8 \> 4/8) — too easy; tell the fellow to raise the difficulty of getting it *right*, never to lower the timeout or add busywork. See [Understanding Pass@ & Timeouts](https://project-dynamo.learn.joinhandshake.com/submit/pass-at) for the full fellow-facing policy.

## Metadata labels

The task.toml \[metadata\] block tags the task with controlled-vocabulary labels from .dynamo/diversity-taxonomy.toml (browseable on the [Task categories](https://project-dynamo.learn.joinhandshake.com/task-categories) page). Only task\_objective and artifact\_type are the fellow's job — category and subcategory are pre-seeded by the Dynamo team and must be left untouched. Both fellow-set fields must be filled with the best available fit (lowercase snake\_case labels from the taxonomy), not a loose match and never an empty array. These labels drive dataset-level diversity tracking, so a wrong or missing label silently corrupts the benchmark mix.

| Judgment call | How to test it | If it fails → checkbox |
| :---- | :---- | :---- |
| No placeholder defaults | Neither task\_objective nor artifact\_type is empty or still holds scaffold text. (category / subcategory were pre-seeded — flag only if the fellow edited them.) | Metadata labels missing, placeholder, or wrong fit \+ comment |
| category / subcategory untouched | Both still hold the values the Dynamo team pre-seeded — the fellow has not changed them. | Metadata labels missing, placeholder, or wrong fit |
| task\_objective — valid array, best fit | A non-empty array; every entry is a lowercase snake\_case label from .dynamo/diversity-taxonomy.toml and reflects the task's end goal, not the tools, files, or commands used to get there. Multiple labels are allowed when several genuinely apply. | Metadata labels missing, placeholder, or wrong fit |
| artifact\_type — valid array, best fit | A non-empty array; every entry is a lowercase snake\_case label from .dynamo/diversity-taxonomy.toml and names the central objects the task operates on, not incidental helper scripts, logs, or temporary outputs. Multiple labels are allowed when several genuinely apply. | Metadata labels missing, placeholder, or wrong fit |

Best fit, not just valid  
A label can be spelled correctly and still be wrong. Read the task, decide what it is really about, and confirm the fellow picked the closest label(s) — a debug task tagged implement, or a database task tagged only text\_or\_log\_file, is a wrong-fit failure even though the labels exist in the vocabulary. If a value sits outside the controlled vocabulary in .dynamo/diversity-taxonomy.toml entirely, it's also a fail.  
When in doubt, write it down  
If you suspect an issue but can't fully confirm it (e.g. a tolerance you think is too tight but can't recompute), select the closest checkbox and say so in the comment with your reasoning. A flagged uncertainty is far more useful to the next reviewer and the author than a silent pass.

# Checkboxes & Quality score

You record a review in three parts: the issue checkboxes, a comment, and a 1–5 Standard Quality Score. This page explains each option and how to score.

## What each checkbox means

Select every issue that applies. Map your findings from [Judgment calls](https://project-dynamo.learn.joinhandshake.com/reviewing/judgment) onto these options.

| Checkbox | Select it when… |
| :---- | :---- |
| Instructions are overspecified | The prompt hands over the method, mandates a tool/library, or walks through steps — so the task is no longer hard. |
| Instructions are underspecified | A sound expert approach would fail verification, an arbitrary choice the agent must match isn't disclosed, or the solution needs knowledge the agent was never given. |
| Verifiers too tight. Low tolerances fail the tasks unfairly | A genuinely correct solution from a different sound method falls outside the accepted band. |
| Verifiers too loose. Wrong answers pass through | A wrong or wrong-but-close answer passes, or there's a bypass / domain-specific cheat path the verifier misses. |
| Task is not realistic issue | A gimmick, trick, or toy puzzle; outputs no real practitioner would want. |
| Instruction contain incorrect or irrelevant info | Wrong paths, contradictions, claims that don't match the repo, or misleading filler. |
| Metadata labels missing, placeholder, or wrong fit | task\_objective or artifact\_type is unset, still a scaffold placeholder, drawn from outside the controlled vocabulary in .dynamo/diversity-taxonomy.toml (browseable on [Task categories](https://project-dynamo.learn.joinhandshake.com/task-categories)), or not the best-fit label for what the task actually does. (category / subcategory are pre-seeded by the Dynamo team — flag here only if the fellow edited them.) |
| This task is good. Send it forward | All gates clear — select only when you'd ship it as-is. |
| Other (add comments) | Anything not named above — too easy, not novel, hardcoded solution, tests not aligned to the instruction. Explain in the comment. |

Comments must be actionable  
Point at the exact file, criterion, or line and say what to change — e.g. "the \[29,31\] band rejects a valid trapezoidal-rule result; widen to \[28,32\] or justify the method restriction," not "verifier seems off." A specific comment is what lets the author fix it in one pass.

## Standard quality score (1–5)

Rate the task as you received it — quality on arrival, before any fixes you suggest.

| Score | Band | Meaning |
| :---- | :---- | :---- |
| 5 — Excellent | Ship | An excellent task with hardly any concerns. Genuinely hard and realistic; unambiguous; verifier deterministic, calibrated, and uncheatable; explanations strong. Send it forward as-is. |
| 4 — Great | Ship | A great task with only a few minor concerns — a wording tweak, one tolerance to justify, a small coverage gap. Good to ship as-is; the score reflects attempter quality, not a blocker. |
| 3 — Deliverable floor | Revise | Has all the essential components for delivery, but clear scope to be much better. Typically one real issue that needs a revision round before it ships. |
| 2 — Poor | Do not deliver | A bad task — multiple serious issues (e.g. underspecified *and* a loose verifier), or difficulty/realism in real doubt. Not good for delivery in this state. |
| 1 — Very poor | Do not deliver | A very bad task — fundamental defect (too easy, not novel, un-gradable, or solvable by a trick). Reject. |

Calibrate before you score  
1–2 \= not deliverable. Do not send forward. 3 \= the floor for delivery — it clears the bar but has obvious room to improve. 4 \= great with minor concerns. 5 \= excellent, hardly any concerns. If you find yourself wanting to give a 3 "to be safe," decide: is it actually deliverable as-is? If not, it's a 2\.  
Review 2 — the second pass  
As Review 2 you are checking Review 1's call, not starting over. Select the checkboxes you agree with, add comments where you disagree or see something Review 1 missed, and give your own independent 1–5 score. If you would send it forward but Review 1 flagged issues, say why in the comment so the disagreement is on record.  
Record the pass@ score  
Note the pass@8 score (0–8) in your review comment, along with the reference model that produced it (GPT-5.4 via Terminus-2). A task only moves forward with a pass@2 that cleared 900s without a timeout and a pass@8 in the 1–4/8 band; 0/8 or 5–8/8 goes back to attempt.  
Only "This task is good. Send it forward," with no unresolved issues across both reviews, moves a task toward Pending Pass@.

# Common errors and examples

Four rejected tasks, one underlying mistake: the verifier enforces a requirement the instruction never states. Expand each card to see the problem, the code evidence, and how to avoid it.  
Collapse all

### 1 · dvs1lya — sqlite-job-queue · Undisclosed string literal

View code excerpts  
instruction.md — defers history-row format to the docstring  
Keep the public \`SQLiteJobQueue\` class working with the methods and rules in the  
file docstring. The exact lease TTL, retry delay, max attempt rules, history row  
format, and reserve tie-break order are defined there.

environment/scheduler/queue.py — the docstring it points to (lines 28–29)  
Every real state change writes a history row.  
History rows have job\_id, event, worker\_id, at, and details fields.

\# The docstring lists the five fields but never specifies what the \`details\`  
\# dict must contain for ANY event (enqueued / reserved / completed / failed /  
\# expired / dead).

tests/test\_outputs.py — verifier asserts an exact details literal (lines 98–114)  
def test\_expired\_final\_attempt\_goes\_dead\_on\_reap\_and\_reserve():  
    """An expired job at max attempts is dead and cannot be leased again."""  
    ...  
    assert q.snapshot()\["final"\]\["state"\] \== "dead"  
    assert q.history()\[-1\] \== {  
        "job\_id": "final",  
        "event": "dead",  
        "worker\_id": "worker-a",  
        "at": 6,  
        "details": {"reason": "lease\_expired"},   \# \<-- exact literal, never disclosed  
    }

solution/queue\_fixed.py — where the oracle invents the literal  
\# Oracle solution (solution/queue\_fixed.py), the reap() \-\> "dead" transition:  
self.\_history(row\["job\_id"\], "dead", row\["locked\_by"\], now, {"reason": "lease\_expired"})

\# grep across instruction.md and environment/ for "lease\_expired" \-\> NOT FOUND.  
\# The agent has no source from which to derive the required reason string.

Problem

The verifier requires the dead-on-expiry history row to carry an exact literal — details \= {"reason":"lease\_expired"} — that appears nowhere in the instruction or the docstring it points to. The docstring lists the five history fields but never says what details should contain for any event, so the agent has no source to derive the string from.

How to avoid it

Disclose the details schema in the docstring — the exact payload for each event, including the expiry-driven dead row. Or relax the verifier so it asserts only on the documented fields and ignores undocumented details contents.

### 2 · uwlu38y — billing-ledger-repair · Naming convention not specified

View code excerpts  
instruction.md — finding\_id required but format never given (lines 30, 32\)  
\# instruction.md, line 30 (global\_findings):  
...\`global\_findings\` is sorted by \`finding\_id\`; each object must contain exactly  
\`finding\_id\`, \`finding\_code\`, \`severity\`, \`evidence\_values\`, and \`required\_values\`...

\# instruction.md, line 32 (account\_findings):  
...Each object must contain exactly \`finding\_id\`, \`account\_id\`, \`legacy\_balance\_cents\`,  
... \`finding\_codes\`, and \`evidence\_event\_ids\`...

\# \`finding\_id\` is a REQUIRED field in both lists, but its format/scheme is never specified.

tests/test\_outputs.py — exact-equality bakes in F001–F007 (lines 289, 476–479)  
EXPECTED\_FINDINGS \= {  
    'generated\_from': 'legacy\_close\_snapshot.json',  
    'global\_findings': \[  
        {'finding\_id': 'F001', 'finding\_code': 'entry\_type\_namespace\_leak', ...},  
    \],  
    'account\_findings': \[  
        {'finding\_id': 'F002', 'account\_id': 'acct\_acorn',   ...},  
        {'finding\_id': 'F003', 'account\_id': 'acct\_bay',     ...},  
        {'finding\_id': 'F004', 'account\_id': 'acct\_cinder',  ...},  
        {'finding\_id': 'F005', 'account\_id': 'acct\_delta',   ...},  
        {'finding\_id': 'F006', 'account\_id': 'acct\_echo',    ...},  
        {'finding\_id': 'F007', 'account\_id': 'acct\_unknown', ...},  
    \],  
    'totals': {'global\_finding\_count': 1, 'account\_finding\_count': 6, ...},  
}

def test\_reconciliation\_findings\_are\_exact():  
    findings \= load\_findings()  
    assert findings \== EXPECTED\_FINDINGS          \# full exact-equality, incl. finding\_id

\# Hardcoded single sequential namespace: F001 (global) then F002-F007 (accounts).

Problem

finding\_id is a required output field, but neither the instruction nor the success criteria define its format. The verifier hardcodes one sequential scheme — F001 for the global finding, then F002–F007 for the six account findings — and rejects any defensible two-namespace alternative.

How to avoid it

Specify the finding\_id scheme in the instruction — for example, sequential F001, F002, … across all findings, global first (sorted), then account (sorted by account\_id). Or relax the verifier to match by account\_id and finding\_code instead of literal IDs.

### 3 · w1y3uq4 — retrieval-audit · Aggregation semantics not specified

View code excerpts  
instruction.md — four reasons listed; no priority order (lines 13–15, 35\)  
\# instruction.md, lines 13-15 (validity condition):  
A candidate is valid iff its \`tenant\`, \`language\`, \`embedding\_model\`, and  
\`snapshot\_id\` match the canonical \`query\_start\`...

\# instruction.md, line 35 (output field):  
\- \`invalid\_reason\_histogram\`: reason \-\> count, where reasons are \`tenant\`,  
  \`language\`, \`model\`, \`snapshot\`

\# Never stated: that each invalid candidate is attributed to EXACTLY ONE reason,  
\# nor the priority order to use when a candidate fails more than one check.

tests/test\_outputs.py — histogram must sum to invalid\_candidate\_count (lines 71–75)  
def test\_invalid\_candidate\_breakdown():  
    data \= load\_report()  
    assert data\["invalid\_candidate\_count"\] \== 313  
    assert data\["invalid\_reason\_histogram"\] \== {  
        "language": 72, "model": 61, "snapshot": 61, "tenant": 119  
    }

\# 72 \+ 61 \+ 61 \+ 119 \= 313 \== invalid\_candidate\_count  \-\>  one reason per candidate.  
\# Agents that counted every failing reason produced a histogram summing to 373\.

solution/solve.py — the oracle's hidden priority cascade  
\# solution/solve.py \-- the oracle assigns ONE reason via a fixed priority cascade:  
def invalid\_reason(candidate, start):  
    if candidate\["tenant"\]          \!= start\["tenant"\]:          return "tenant"  
    if candidate\["language"\]        \!= start\["language"\]:        return "language"  
    if candidate\["embedding\_model"\] \!= start\["embedding\_model"\]: return "model"  
    if candidate\["snapshot\_id"\]     \!= start\["snapshot\_id"\]:     return "snapshot"  
    ...

\# histogram incremented once per invalid candidate (first failing check wins):  
reason \= invalid\_reason(candidate, start)  
if reason:  
    invalid\_count \+= 1  
    invalid\_histogram\[reason\] \+= 1

Problem

A candidate can violate several constraints at once. The reference attributes each invalid candidate to exactly one reason via a hidden priority cascade tenant → language → model → snapshot, so the histogram sums to 313\. The instruction lists the reasons but never states the single-assignment rule or the tie-break order — agents who counted every failing check produced 373 and were rejected.

How to avoid it

State the rule explicitly: each invalid candidate is attributed to exactly one reason, evaluated in priority order tenant → language → model → snapshot (first failing check wins), so sum(histogram) \== invalid\_candidate\_count. Or relax the verifier to accept independent multi-reason counting.

### 4 · oqivawj — event-log-compaction · Underspecified duplicate handling

View code excerpts  
instruction.md — duplicates never mentioned (lines 2–4)  
The event sourcing engine at \`/app/engine.py\` maintains an integer counter  
starting at 0\. It processes a sequence of INCREMENT, DECREMENT, and SET events  
from \`/app/events.jsonl\` and supports snapshot compaction to summarize history.

The engine contains bugs that cause incorrect counter values. Find and fix the  
bugs in \`/app/engine.py\`. Do not modify \`/app/events.jsonl\` or \`/app/run.py\`.

\# No mention of redelivered / duplicate-seq records, or how duplicates must be treated.

environment/data/engine.py — starter code de-duplicates by seq  
\# environment/data/engine.py \-- the starter code de-duplicates by seq:  
def \_load\_events():  
    seen\_seqs \= set()  
    raw \= \[\]  
    with open(EVENTS\_PATH) as f:  
        for line in f:  
            line \= line.strip()  
            if line:  
                e \= json.loads(line)  
                if e\["seq"\] not in seen\_seqs:     \# dedup-by-seq, keeps FIRST occurrence  
                    seen\_seqs.add(e\["seq"\])  
                    raw.append(e)  
    raw.sort(key=lambda e: e\["seq"\])  
    return raw

\# Redeliveries are placed BEFORE their originals and carry different values, so  
\# "keep first" keeps the wrong record. A dedup-by-seq guard is the textbook  
\# at-least-once pattern \-- but the hidden reference removes dedup entirely.

tests/reference.py — hidden ground truth applies every line  
\# tests/reference.py  (never shown to the agent) \-- defines what "correct" means:  
def compute\_expected(events\_path):  
    """Full replay without compaction to get the correct final counter value."""  
    state \= 0  
    with open(events\_path) as f:  
        for line in f:  
            line \= line.strip()  
            if line:  
                state \= apply\_event(state, json.loads(line))   \# EVERY line, no dedup  
    return state

\# So the verifier's "correct" answer applies a duplicated seq twice. Whether that  
\# is the one sound event-sourcing semantics is exactly what the reviewer disputes.

Problem

The hidden reference applies every line of events.jsonl with no de-duplication, so duplicated seq values are applied twice. The instruction only says "find and fix the bugs" and never describes redelivery or duplicate handling — an engineer who keeps the textbook dedup-by-seq guard gets a different counter and fails.

How to avoid it

Make duplicate / redelivery handling explicit — either "apply every line in seq order with no de-duplication" or define the canonical dedup rule the engine must implement and why. That removes the silent dependence on an unstated choice.

## Before you submit: Quick self-check

Tick each item once you've confirmed it for your task.  
Work through each item.

### Quick self-check

0 of 5 complete  
Every output field's format and naming is fully specified — IDs, enums, and any exact string literals — so the agent never has to guess (e.g. finding\_id format, the details reason string).  
The verifier only checks things the instruction (or a doc it points to) actually states — no hidden literals or undocumented fields.  
When a value can be computed more than one valid way, the instruction names the single canonical rule — single-assignment, priority / tie-break order, and sort order.  
Duplicate, redelivery, and other edge cases are described explicitly — e.g. dedup by key, and how ties resolve.  
A reasonable alternative implementation still passes — the verifier isn't silently enforcing the oracle's arbitrary choice; if only one approach is valid, the instruction says so.

# FAQ

Common questions from task authors. If your question isn't here, ask in \#project-dynamo before you start guessing.

### Do I write solve.sh as pure shell or use Python?

Whichever fits. Keep the real logic in a helper (e.g. solution/solve.py) that solve.sh calls. Use shell for CLI-style work and Python when you need libraries or data manipulation.

### Where do reward.txt and ctrf.json go?

/logs/verifier/reward.txt and /logs/verifier/ctrf.json, written from inside the verifier. Harbor mounts /logs/verifier/ at runtime \- anywhere else and the task records as a silent failure.

### Do I install pytest in the Dockerfile?

Yes — into the single environment/Dockerfile. pytest and pytest-json-ctrf are baked (pinned) there, and the verifier reuses the same image after the agent run. tests/test.sh installs/downloads nothing at verify time (the static checks reject it). tests/ is not present during the agent run, so the agent still can't see the tests.

### Is there a separate verifier image (tests/Dockerfile)?

No. Dynamo runs in single verifier mode: there is one image (built from environment/Dockerfile), used for both the agent run and the verifier run. Bake your test dependencies (pinned) into that single Dockerfile. There is no tests/Dockerfile, and no separate/shared mode distinction — leave environment\_mode unset in task.toml (canonical TB2 shared model; Harbor overlays tests/ at verify time). tests/ itself is added only at verify time, so the agent never reads ground truth.

### My task needs network access. What do I do?

The agent has open internet by default (allow\_internet \= true in task.toml). You don't need to do anything to enable it. The catch: because the network is open, the answer to your task must not be retrievable online — design the task so it can't simply be looked up, fetched, or copy-pasted from a public source.

### How long should instruction.md be?

As short as possible, and never more than 1,500 tokens (hard cap). The shortest examples are three sentences. Lead with the problem, pin the paths, list the success criteria, name the constraints. If you specify a structured output, document the schema in the prompt or a referenced spec file. Never use subjective goals like "make this better" — every requirement needs an objective acceptance criterion the verifier can assert on.

### Do I put my name in task.toml?

There is no author or identity field in task.toml — you don't enter your name, email, or anything personal anywhere in it. Identity is tracked outside the manifest.

### Which CLI do I use to build and run a task?

Harbor. Install it once with uv tool install harbor, then point it at a task path: harbor run \-p . \--agent oracle (run from the task/ directory). It builds the single task image, runs it, and writes the reward.  


[image1]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnAAAAE7CAYAAABdZLyRAABzy0lEQVR4XuydhbtXxbv23//idHf3OaLoVixsscVAxRZbscVALLAQFTuwu1t+BnaAjQXGMbFQ1GPN+37Gc6/32cP6xoYN7LW9P9e1r/1dNWvymXuembXW/0nGGGOMMaZR/J9yhzHGGGOMGdhYwBljjDHGNAwLOGOMMcaYhmEBZ4wxxhjTMCzgjDHGGGMahgWcMcYYY0zDsIAzxhhjjGkYFnDGGGOMMQ3DAs4YY4wxpmFYwBljjDHGNAwLOGOMMcaYhmEBZ4wxxhjTMCzgjDHGGGMahgWcMcYYY0zDWCwB9/nnX6R3330vvf76G+mll15Jzz//ov/85z//+c9//vOf//rpD32FzkJvobtEnwXc++9/kAP86KOPy0PGGGOMMWYJgv5Ch/VJwKEA33xzTvr666/LQ8YYY4wxZinRtYBDtNnrZowxxhiz7OlKwH377bd5DtYYY4wxxix7Ogo41rzZ82aMMcYYM3BoK+DwvLFQzhhjjDHGDBzaCjgeWbX3zRhjjDFmYNFWwNn7Zowxxhgz8Ggr4Ox9M8YYY4wZeLQVcH7fmzHGGGPMwMMCzhhjjDGmYbQVcMYYY4wxZuBhAWeMMcYY0zAs4IwxxhhjGoYFnDHGGGNMw7CAM8YYY4xpGBZwxhhjjDFLgP/+7/9O//M//9P1X1+wgDPGGGOMWQL8qgXca6+9ls4444z0+eefl4eWGV999VW69tpr0wsvvFAe6hPffPNNuuqqq9KHH35YHqqFc7/77rty9xLl8ccfTz/99FO5u3HcfvvtadasWeXufqe/6kY73nzzza7rTLfccsst6f777y9390oL9bW/77uovPXWW+mDDz4odw8KYlks6brUif5qN2oXdfTXPRYX4rgs89oMTkoBhw199tln0yOPPJL/2B6wAu70009PK664YvW31VZbZUH2zjvvlKcuxHvvvZeGDBmSdthhh/T222+Xh5cZxGW55ZZLZ511VnmoT1B4hHPuueem77//Ph199NHphhtuqI6z/cwzz1TbnPvUU09V20uDI444IsetyfBC6iFDlk+77rpreahfOO+889Ipp5ySf/dX3WjHjTfemIV1f7LOOuukHXfcsdzdKy3UV+pqJ5QXSxJEzowZM8rdg4JYFku6LrWjP9sNtpy01BHvga2JNnBpQttdVnltBi9RwDHo/M1vfrPQH/sHpIA79dRTc8O95ppr0r333pvFG6Jso402Kk9diMsuu6xlo1+W9Fcn/eOPP+aOmJEf3g3CRDAJtumsxaJ4wxYsWJAOOOCAdOCBB5aHumIwCDhgZE1DWhJsv/32udOF/qob7VhWAo76Sl3thPJiSWIBt3Tor3bTTsDFe2AHow1cmljAmf5m3333TVdccUUlznDIlOJtiy22yPsHtICLRgCP2mqrrZZ++OGHvH3UUUdlo8UfXieYMmVK3ubabbbZJs2fPz+Ll0suuSQnePTo0dkjIDiHaQemGffYY4/0+uuvp/vuuy9tu+22aZVVVsn/W/HQQw+lgw8+OA0fPjx3DD///HPez76IRonqpPFGXHDBBWm99dZL55xzTu7ggLjceuutady4cWmNNdZIs2fPTjNnzsxGmXuMHz8+n8f0MOfecccdaeutt85hki/sI+5sr7/++lWesH/OnDn598knn5wN32677ZbvQVwJD+bNm5fzlHsdeeSRad1110133XVXPlYHYbz00ks537i/7gFRwJE+vE2bbrppGjNmTHrjjTeq88j33XffPa255ppp7Nix6c4778z7ycsrr7wyHyNO0YNYls8DDzxQHYtQ1meeeWZ69NFHc/lAvFbXKT8j5DX1DJEVPUN1dW7ChAn5XrEcJ02aVF3DdvSIwt577516enrSCiuskI+rblAvpk6dmjbeeOPcKUh4E0fyjnwmH88///xe4UWoz9ttt13af//902233VbtR8BR9ymbtdZaK8c5orwp85RlCKSV+kC8ohdcooF4nnDCCWnUqFHpueee6yUgiDt1Fb788stcJtTb0047rfKQkx/Ki+eff74KX2jZQFlPSB/XcE+1xbI+EGfaA+VIPFoJuJjH5G8c9GCPqEPcizSTViE7QBpkB7A7F110UXUOeaY6pjgznSvb0K6NlBx66KG57XIt9UX2sBsBxzS6bJ7sHVD2de0J+7vPPvvkPNlll13ygA77BNjUL774ojqXWROlMbab0sZC2YYjTz/9dE7fIYcckl5++eWWAk73YCqJ+iQbKLtTthfKU+mXnaWdlHaWwaugbNkXy7aEOqx2u8kmm+T6FusODoiyvKhr5dQw9+eY6gJx71QXzOCEfpf2hq1AnGG3o3ibOHFi/mP/gBZww4YNyxWZ35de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n+6///6cN3/7t3+bfvrpp3TQQQdloTl8+PAqDCDv1lxzzbTiiiumM888M59bUgq4F198MW2yySZpueWWSyeffHLOY1CcuC/xinlCvDbeeOMsbPj9yiuv5LI68sgj07/+67/m+59yyinV+ZERI0ZUv7mXypL6pvIkToR3zTXX5G1+P/bYY1Wdi+WJgCP+5P3f/d3f5fz78MMP87GYhpivQLxblce3336bxo4dm1ZeeeV0ySWXpP33378ScC+99FLab7/9cp5Qtl988UW+RkJs0qRJ6b/+679y3SKfVQbUzdGjR+d7cY4GVlHAUTdpq+Sttslj0kj7+/zzz/P+EtVp7nnUUUdVdRpUJ8hjyiXWCfL8jDPOyGnhWtr7J598kuO49dZb53IVXPfP//zPOT8pj8suu6w6hqeUdiooD9WJW265JU2dOjXn24IFC9K5556b6wDt/dprr62u4fzrr78+HXPMMVkkUo/q6m8klhlssMEGuWx0b4VHWNTHTuEZYwYPjRdwGG0M2eGHH547iX//93/PxxBZdAp0MBj7chv+8A//MHs2MLh77713vn6LLbbIhvq3f/u38zE6WPZzDqiji6y77rq9toEOA2PKfTmfjnDKlCm5E2H76aefro6NGjWqCvPQQw/Nv3feeed8T34jJuHhhx9OF1xwQf6NeOPYhRdemOPJ77vvvjsfozNH2B577LHZo/BP//RPuWNUHpBnsQMsocPlvFNPPTV3DngTFT/iigCkE6SD/vM///O00UYb5WN/+Zd/mQUBIoeOR9cgYoYMGZKnFokv8aED5Xrym/gg1CZMmJDFDp0fQoAyZRpa4vi2227LYdIp77jjjvk39yqJAg6Bg2gl3+Wx1TWKE6KOeClOQLxUViNHjswCnN9bbrll1WGW9UAgwATlqbJEZKg8EVr8Puuss/J5/F555VXSXnvtlQ488MBcfvPmzcvHKIv/+I//yGlCJHMu58V8JQ0xX4E01JUHyON29tln5zBXWWWVvI2AQ/gjnqdNm5brEGUOEmLck3ql/LnqqquqdoJYZMAT06brEGHEhzgy6CL+bFOHEE3Ug9VXX70aLAm8larT3Pcv/uIvqjod6wR5TL2IdYI2jmA8+uijs6Air6hfqgux7T744IN5H22DeieRCQhDhC5gHzhPdULtlwHWPvvsk3/znwEav2fOnJmv43zSSxzPO++8HI9yMFjCfSO0MfJY91Z4hMV2p/CMMYOHxgs4jBbriQDDxrZG8eWUabmNcY9TWHR4XH/ffffl/wguYLSNmABG2XgABB45zo3QASFGQCJN18jwbrfddtUxOk/CxavyO7/zO72myxBLdF4QBRxCh44d8KZg2OWtIkzdH+j46IyhmylURKryFE477bQqjcobOkv9Vtj8xoskENaIiXfeeSd3lIQDu+66az73tddeq/Jcndyjjz6a0ybwNpBnQGdGWiToEETkz8cff1ydD1HA4WUifHlauB9hUO4xTqA46Ty233///SzEVW4Cr09Z7kICTuUpuKfKs07A4bUSbFPeQDn/wR/8Qf7NFDpCh467Xb4CaagrDxo95yGWgIZNmOxDwBHHbbbZphJS1H9ElISYrpsxY0beRqTioSIuH330UT7G/p122in/1nUIVEQU3kfQIER1Wu2BehXBs8d+1WmElOp0WScg1gnauAQtIpdwqBOARxZxLxC1anukn3DxqOGB5DpEMyB62VadIAzEH/nFLACDD8Hxiy66KP/mfOqsIF6023Z0EnAKj7D+7M/+rGN4xpjBw6AQcDLQTEOyTaKgFGzlNsY9woMHXA+EyRTKtttumzvP22+/vde5gMHG44eXIsJUllCnFKe26JDx0OmYBAoeNLaZ8hF4AdhHByUBpw6FDpGHEuIf8eYYHr46ooDD07DSSitVfxMnTsz7EZRxXSHnKV+A8/BQMo0m7wyU+cmUF4IDzwveGsQMD2KoA2StGCIjXkfaEJACTwWijulbrmEaWCB42BfFJkQBR1ro2Mp8euONN6o44WEjXooTlPEqBdzbb7/dazsiAafyjKg86wSc6oG2la5yDRzlTtxjvpKGmK9AGiIqjzvuuCOfF8XrbrvtlvdpDRwiivOZ0sZ7BeUaONXDfffdN6eD33gm8YDhVWOKMl6n9ql6Jq85+2PZTJ8+PR8XhMd5dXWa/bFOaJ/yLpah0s20IzCIYhvwlnGupovx3HKMe+MdRLSyjecZe8C1qhPyemEPsBfso50xxc9vlTHnxzwHjs+dOzfHKbZFidhOAi6Gh6dX4RljBj+DWsCVU5vldhydg8KjM2c9jsLBO8E6rRKEBefL4wGM2DlfSKTJ0Kozw6tRCjg9LMAoXjCVQ6cI0QPHWijW6wjWv7BujGkpwpD3EBBsWlNFHsQpvjqYkomdJUKWMAVeKUQD+1j/I1oJONYIcq7izho6tlsJOLxuQgIOSC9iTGvYNttssxwOYioSBRxeIM7BUwrkA2X73nvv9YoTKE5QxmtRBFz58AdeLJVnfwi4dvkKrQScpgCj8GHalH0IOPKHRg80ejxMXNdOwFHH+FN7Yn8p4BA41D88W3hE8UyxXx7cV199Nd+bhzsiSqfqNFPQqtNlnQDOVZ2oE3DXXXdd3o4CjilIeQwF4onlAYhjhBzTrxLJl19++UICjkEB26UHLgo4pnMjiMEY9xLKWsfV7qKAi+GRJ53CM8YMHga1gMNzwNSOps/KbYw73h4W6dOJ0FExNUVHQjgYeKY2MZqIBWCkrqfUWDcXp0SARdKa7gKJNKbNWFCuqTmETynggHsyBUSnzDohjquDjgKO9Wm6VlOc6kjo8OmQGcUjAhAMyiPygHPj4u0SpoPoJIgv3hB5HyJ4Gug4v/vuu2pfKwGn9VF4JnlAg/ixjRAohRKiAEEgooDjN9cxBUY+kE/qLJke1MMVUcA9/vjj+RoEOAvKEVesYwPF6eWXX87xUpygjFc7Aac6QV2BKJApT5WlBBbb/SHgYr6Shpiv0ErAAULq937v99ILL7yQPcisK+NaBBzryxAv5DttA9FJ/Wkn4IgPAodreCAFTxFr5ahnug4Qjwg4PFRMKZNXeLFpN+wjDXhbqVeUKeB9Vp0mT5hiV52OdYI8Jm+jgKoTcHqwIAo4/pdTtzygw2AMbyIeeAZdCEbO/eCDDxYScJqaJt5ME1MvsB20FdYzcj7p4IEHRDbLKhh0tUNr+kg35YltiQJO4REW253CM8YMHga1gJOngUXVddsYd4w0HQ/7EW90NsA0pvbjSWB0Dccff3zeR0eHcY8eHMDIxw5EIk2dB52m3kdXJ+DoFEmXPFwICz1ZFgUcaZbR5o/1O8oHOjI6eR1DkAnyQAvN20HecC1TvXg8+B1BgGpNkGgl4OiMWURPx42ngzzGg4hgLoVSOwGHZwFPI+WCeCPNmvKiLHhCD6KAA4QOa69IAw9kaIpJcWI/8VKcoIxXOwGnOsFTxxAFHPFTWSKEVJ79IeBivnJ+zFdoJ+CIP2smuVYPThAG9RohI6FCPuvhmHYCjjqCiGUbMchAiWl26ngUcMAxbbP2kSlDthFl8r4RdvRkxzrNfVSnY51QfFUnoFsBRx6XnivaG8f5Y7qaqV9+S1iWAg5YZycxzIMnePD4zQMOnI8Hj8Gg6gRitR0IYM4jL1h3ioiNAk7h8Zu60Ck8Y8zgodECTsa1r39Cxr083l9/EEVaebybP8H0EZ4jTY+V5y2NP5C3kg5eHV553q/xD/D2IfxZAC/K8/z36/wDbIDEXnm8r3+leIzHyrW+xpjBSaMF3OLCVNGSBg8S3p9uXu7aDkbgA+EFo0zX0EmUi6vNLyIb79cTTzxRHjIm2wDsQX9AWNiVuvDisgZjzODlVy3gzKJRvrTYGGOMMUsXCzhjjDHGmIZhAWeMMcYY0zAs4IwxxhhjGoYFnDHGGGNMw7CAM8YYY4xpGBZwxhhjjDENwwLOGGOMMaZhWMAZY4wxxjQMCzhjjDHGmIZhAWeMMcYY0zAs4IwxxhhjGoYFnDHGGGNMw7CAM8YYY4xpGBZwxhhjjDENwwLOGGOMMaZhWMAZY4wxxjQMCzhjjDHGmIZhAWeMMcYY0zAs4IwxxhhjGoYFnDHGGGNMw7CAM8YYY4xpGBZwxhhjjDENwwLOGGOMMaZhWMAZY4wxxjQMCzhjjDHGmIZhAWeMMcYY0zAs4IwxxhhjGoYFnDHGGGNMw7CAM8YYY4xpGBZwxhhjjDENwwLOGGOMMaZhWMAZY4wxxjQMCzhjjDHGmIbReAH3/vvvp/322y+ttNJKafnll09jxoxJr732WnnaEmWdddYpd9VyyimnVL+//vrrtOuuu4aji8f333+fjj766HTDDTfk7bfffjstt9xy6ayzzirO7D8I//HHHy93LxZ1eVmm5YwzzkhPPfVUcVZvzjvvvF75XUIdeeaZZ6rtI444IufhQOTGG2/M6a+DeHOsv+NOHhMu+UyZ7LjjjtWxujKiPg8Zsny/1umlTdmGlO+LW8dj/hHeueeem38Tfl/DVluAWEZLqh6UcI/JkyeXuztCvnLttttum0499dTy8FKFtk98YvvvK93m96LWIbUnY9rRaAE3b968tNpqq6U11lgjXX311emCCy5I66+/ft737rvvlqcvMeo6tDrK88j8vnLaaael3XbbbaFrv/nmm2woMCxQip4lwaIYpk6UeQRlWubPn59++umn4qzebL/99rVhiUceeSQbVzHQBNxtt92Wdt999/Tggw8uEwFHHlO25HM3Ag5eeOGFheplkyjb0KJ2viUx/wjrq6++yr8XV8DFMlpS9aBkUQVcT09Prs8DAdo+6Yjtv690m9+LU4doT4uC7IYZ/DRawB133HG5cTz//PPVvhkzZuR9xx9/fN6mItOZr7LKKmnLLbfs1fGPHj06XXLJJWmDDTZIG220UbrjjjvSZ599lgXh/vvvn95888183jbbbJPuvvvudOaZZ6YNN9wwnx/DiR3a559/no466qi8j1Hel19+mffvvffeaYUVVshhKb7yENFZs//ggw9Ow4cPz16MBx54IB/78ccf09SpU/N9Eabc+6qrrqrChQ8//DBtvfXWOd2cg1GRoUfUbrLJJmnjjTfOAkjxZhSKt5LzN91005aCiPuff/75abPNNkvHHntsevrpp6tjhI8xxJittdZa6fbbbw9XpnTfffflfGfUrfTA66+/nvbcc8+0+uqrp0svvbTq0EB5SXxOOOGENGrUqIUE3C233JLmzJmTfxPWhAkT8nmUpcKiwyjzW1ChKW/EPmUEpGH27NlVvPDqyoASF8LeYostcp0hzYLw77///lwme+yxR45Pqzr3xBNP5PNlzO+55568/corr1TbW221Vb5uhx12yOl/6623qk5A+UwclNexIyGs6H1mEDNt2rRqG8grrqdcgWsmTZpUHScteCbIY46Rz90KONKsOs21t956axo3blxuT9ttt12aOXNmDoc6Pn78+Hye6v6LL76Y1lxzzTRy5MhenU+ZvxDzl/SRv6Sbc6+99trqWu7B/UgrHlnqOfWdel9S14aU76rjMd+B+k3dVh1vRcw/4oidgSjgXnrppZxHypcYdmw7UcDFMiJ+K664YlWHY/0F8oj6S3hlHUYIYkvJf66bO3dudYz2TtuiDA855JC2Aq5VOMRR+cpv2lLkiiuuaFlvqf/77LNPvj/tIdqKsWPHVr+Bug3YbdUbtUmhtk98aP+AcKd+IXyI+5133lmd//PPP+f91Fnsujz/pYDjfoRRojpEnSUMyoB2Llr1F0AdB6WHeoP9x6ZceOGF1XnRbuy8886V3TCDn0YLuBEjRmRhUUKH/eqrr+bfNB4MFo3r0EMPzR4swbTrXnvtlQ0SDXfllVfOjVWNk8agMGggXI+nj3MQHiKKDs7DUBHmsGHDslHGCHA+DQwR8s477+TzEYnAMe6BQDrxxBPzeRhjGjcdD8dOPvnkdNddd+XfEpaCRq/pFBo3HZYMPfnDPRFwbKsDQuCwj3whvaeffnqvMAXx4TrOoQNEFM2aNSsfYz+dHp30xIkTs8v/vffey8fogDh+3XXX5c6L3w8//HCe8ube6623XrrsssvytDcGWpCX5CNGjfDo4EsBd/HFF2fRQ76uu+66+ZopU6bkc2TU2Vfmt3j55ZdzWXLf66+/Pu8jfRhJpnf4PWTIkFy/AIFD2Icffng2qvx+6KGH8jHdk/9cQ0fM77o6R4fCMRlw6hLbCCY6Sq6n8+U4+yVG1Akon6lfml6JHQn/47Qx9eq5556rtgHDz3naz+8oyIgvnSR5zDHyuVsBN3To0KpOcy2DDgQJHStpI+8oD9UHUN1HJNBp07lyrsRHmb/Tp0/vlb/8Jn/lKaQM4Ysvvsh1lfScdNJJuZ4dc8wx6fLLL8/x+uSTT36J9P9S14aU76rjynfVcY7hDVcdp37XEfOPa4gDSMBRHwkbW4EIUttR2PxW2FHAxTKiHlDfVYdj/QXqMPWXPFMdBvKNayg7hBVxxW59/PHH+Th5uPbaa6eLLrooD2C5rk7AtQuHMuc62SK1HYF4q6u3iGrSRBtnH2ETdw2ISttPfgGDAdUbtUmhts9x2R3qKNv8Z9DBb84Dyoh6w37qAfmh/OY8CX2EK/aoRHWIvMHeEWe2GczF/oJBeuwvgPSC0sNAnDJAxLGNKCztxmGHHdZrEGMGN40WcIicdmtuvvvuu7TLLrv02qfGAwg4QWPgmEZfBx10UGXk+F9ORbJPnYA6NBkqjDXCEC8K2zTceJ4oBZyQEdHIn990aHQq/MbLWFJO/5Sih46BbQwNYByIo/44Fg0d0LmwH+NSB8fi1IDyj4pCR4e3SOFLIJM3lBtlUwd5RDgYbnWUZVok4EBra+igtA8WdwqVDkXpK/MA8UD6JJow8KJdnWsn4GTo5VHitzpKHRM0SG3HjuTmm2+u4szyAgx7CZ0D+UJHAQg6OkjihDBXuP0h4KKnBVHx0UcfVdt4OUF1X/WItNORMViAMn/J95i/Eu7kb4w/Hu9VV10110X2bb755r3q+7777luFIco2VE5/Kd9Vx2P95o/6XdeJtxNwbPOHyBSt2g5htxNw/FYdVv0lz1WHI9RhzpXNkmeJPECk7LTTTnkb4ct6LMG5dQKuUzgcw6a2Qvkc6y15Rp2SrXjsscfyeWeffXbe7iTgYr2J1E2hItgIF49dLCPEJf3EAQcckMX0t99+m/crv/XXCpUxbV9QHxDFnfqLUsCpPdFps82Ao7Qb3KeufMzgpNECDqNMY9CIDDBKTBvibsbwYMgjVHZNH9QJOKZKoRRwGMsI+yQw1KHRSbEf44nnTH/qAMqOrxsBh/cII8o2RhwvXR1l51OKnlLA0bnFOPLHNRFGytFwlHCsTsDhweE3I9byHpoWimUWIY+IM8YLYxo7rToBB48++mienuAcGa/+EnB4Pso8kJFfsGBB/h+9se3qXDsBx70ZYbNNOeORosygWwFHHUD8UA/lra2DOkQnSWdJvPBEcA3tRtf0h4CL+UL40etVCrg4zU3nhpcBynDYjvmrOJMO6grX0eEzSND0OMcPPPDAXvUwlr0o21A7AUcdr6vfdWui2gk4ypm4UR5aVM85rcJeFAGnOhyhDlN/8bxzTB5PrscuSuBTF3/44YfqOs6tEwidwuFYOwFXV2/JG2yFpvvxynEM4QKdBFysN5Eo4Kgz5D/b2AyEUCwjoI4xG8N+hDWzCMpvRCJeY2ZL6lAdevLJJ6t9xFvp5Vir/qIUcEpPFHCl3eC/7IYZ/DRawGFIqLBxdMO6kNjIESpRLHBMC63rBBwGBEoBxwgpQgehcNWhMR3HuXhCgKlOOhE1SERGpBsBh6eAMGjEMZ0lNGRG7kwPQCl6SgHH7/igB/dgyiKiMFjPAp9++mme+tR0K8fqBBxg6LTGBPD0MA0sw6cpCjwonCfvjPJSo1MMYJkWCTg9TYb3hfQz2u/p6ckdMQa3zO8IBjVONbQScIj0mAd0JnQqrQQGtKpzEgBaK8NaFbbpuDW9Qp2hnOP13Qo4IEwGNkwHsZ6sDglJOitNl5JfrMFUmS0JAadpOSgFnAZIKmutUyvDIX4xfxFzyl+g3SPo2YfHRmEwBSowZHXrlco21E7AAXGJHjfqd93ApJ2AI2zaFfnBkgY8PGo7Cltth7AXRcCpDgvVYZC91JozBBjbUfzGtXRs1wm4bsJpJ+Dq6i3LKLhOtoJBFNvYR8AzqfymbnUr4Gj7HKf9Kz9V5sC2yognhlUOEsLsi/lNGUr0l6gOnXPOOXmbsmYbYdupv+hGwJV2Q8tbzK+DRgs4RAnGjk6bioxRZj0BDRvvAlDRmZ5gcS8NNjbUOgHXagoVI0z4GEsaDgZVqEOjM0Q0sPYEUcGIDm+CpiDU+LWGrRsBh/eNBsrIDENOA63rJID7cX/iUYqeOgHH9DPGjDTXTSkB+zEkTB8QXzwFLJoGwmgl4FgzwzbGRx0NZcQ2YXBvjDydcTR+yksqGyNLjpdpkYDDeCIoWbOEkSff6ZjwGEjcx/yOUCYYUXUGrQQcUBeYDqL+SHRJ/PG77CjYV1fnWFjMMcqThdvyGiLgmNKi7rLGhXKms0CIQl8EHGs/2WaA0cpzSv0gPRJrPFxAW6DdkD5YEgKu3RQqnTb1AW8g2xqslOHIa6n81To3QT1QO5DnhvVB2AjSxD2OPPLIlk/4xTbUScDxG8GhOq6pr5JOAg40/c16PrUdhc1vhb0oAg6ow9RF8kx1GKhj1APiSJ4wPY3N0cJ/zkMYcUxTsXUCrptw2gm4unpLXBHUshWEzcBJ05icz2BSXuRuBRxtn3pD+2fQyrmsUWNAyJpb4o1XDq8adg8bQr7zn3OJX5nf/C7X9oHqEG2ecmKNGtu8qib2F8wYlf1FNwKutBvUHdkNM/hptIADRl54R2j4NEqmBuJTVFRquZY5Hp9i6ouAo8NltE/jRoDEdSGxQ6MDoTPiGoxNFDgYGPYzWoVuBBxGGlFC50pDZX85RSdIA4aCEXcpekoBh8EgTPbxp+ngEozYL4uBl8/xiJ4Lrmsl4BBRWhROfuEBkbFjClHiBUPPlISIecl6Gs4p0xKnUFkPSMdB2eJF0mJvxFKZ3yWkX560dgKOvOM4ZU8eYMAlojmn7Cja1TnSQDmOGjWqeqAAAcf0EPWRAYnKmSfvMMZ9EXBA/SPPY76W0CkqDK7l3mzrCdClLeDU/giDwYoowyHfY/5Sr2L+Avt5+Ebg9cBGUIc5Ju9THbENdRJw1G/sDvvI71gGkW4EHF4e6itxVNtR2LHtLKqAow5rKYbqsGCAowcbaEvxCVXsnuqGFs/XCThoFw772gk4qKu3lAdrNLmePNTgERBgSg92qVsBB0yL0v6Bp+zV5pgO1RIJ1gQzHU+c2KYcsZ/sK/ObsIhnWRdVhzQ1TBnooRto1190I+BKu8FARXbDDH4aL+CWBp2MwZKEe2MsWCOEWNWrAEpDYZoNnQRPpOG5xSugJ+Xi2plO3HTTTdVTwzzJ2AQk4OikzK+XptXbgUJpN+Tl74vdMM3FAq4LGF0xdbMswGODW51GyR8eq/LVEKb54BFFnKuc8QIhyPoCI3A8U5oGbQK0K9qXXvtjfp00rd4OFEq7gaDrq90wzcUCriGw7oN3W5nBDdNnrZ5o6wTX9rWRGjMQcL1dPGQ3tO7T/DqwgDPGGGOMaRgWcMYYY4wxDcMCbgDAwlN//sQYY4wx3WIBNwDQSzCNMcYYY7rBAm4AYAFnjDHGmL7QaAHHywp5gePuu++eX0WgF2wCb9Tm7dq8+ZpjvCxRLynVMd49VR4DjjGtycsweeEpL13kxZd6Bxtvvwbe3M25cfqTt6fzwkmeCOJTMLz8kT99Ukbw+gRedsk9eBTcAs4YY4wx3dJoAcfb1ctv2PF9OSi/bqC3Wcdj+l6qjulN4fxGmPEZGMQbb8+Ob6LnJbr6Xt/EiROrcPU5nOnTp+f/UdhxT77RCJtuumkOU/CdVQs4Y4wxxnRLowUc8CmSs88+u/r8iT5TUwo4hNiwYcN6HdNnS3QMYQUcw0sn2J46dWq1DXzyhs+o8G1S3YdPXPHtTjKKfYg+xBl/O+ywQ/6eIcd42SKfnBHst4AzxhhjTLc0WsDxwWGED2Jo2rRpbQUc8EWDeIzPU8Vj+i4mx+KnfdguPwzOvgULFuRvGHId38fj24WaKuU406N811F/CEa8dxxD1AnenF3G1RhjjDGmFY0WcIiecgq1lYCLH4HWMT4GHY+NGTMmb9cJOKZrBW+7ltgDpmKZHuW8xx57LO/jN1Oqgg89y+PHh9zjB7WPPPJICzhjjDHGdE2jBdz555+fv/+I+Nloo42qadSXXnqpEmmbb755/j906NDsBQMd48GF8hiUAm7+/Pn5g/KsW+MY4otp1wj7+SCzYGqXdXLs5y8KPj6LhaeOqVSmWVm3JwG3884752lYf6zeGGOMMa1otIADvGGffPJJta1IRg8cx2PkdQyRVh5rB+eRYaV4awdPo3700Ud5qrWk7puXfNPu66+/LncbY4wxxlQ0XsC1opxCjUQBZ4wxxhjTNAatgOM9a7zjrQ4de/XVV8tDxhhjjDEDnkEr4IwxxhhjBisWcMYYY4wxDcMCzhhjjDGmYVjAGWOMMcY0DAs4Y4wxxpiGYQFnjDHGGNMwLOCMMcYYYxqGBZwxxhhjTMOwgDPGGGOMaRgWcMYYY4wxDcMCzhhjjDGmYVjAGWOMMcY0DAs4Y4wxxpiGYQFnjDHGGNMwLOCMMcYYYxqGBZwxxhhjTMOwgDPGGGOMaRgWcMYYY4wxDSMKuEceeWQh4cYf+y3gjDHGGGMGCFHAffDBBwuJN/7YbwFnjDHGGDNAiAKOvw8//DA9++yz2evGH9vxeF+wgDPGGGOMWQKUAq7TX1+wgDPGGGOMWQJYwBljjDHGNAwLOGOMMcaYhmEBZ4wxxhjTMCzgjDHGGGMahgWcMcYYY0zDsIAzxhhjjGkYFnDGGGOMMQ3DAs4YY4wxpmFYwBljjDHGNAwLOGOMMcaYhmEBZ4wxxhjTMCzgjDHGGGMaxq9ewH311Vfp2muvTS+88EJ5aEBBQV111VXl7sXilltuSffff3+5uyNvvvlmzrMm880336QPP/yw3J1RnXj++efLQ0uc5557Lt15553lbvO/UC6tym1Jo3JR/Yi/6+wHx+r2d2JR26VZmG7b0+OPP57L8aeffioPuSzMgKXRAu70009PK664Ynr//ffLQ20577zz0imnnJJ/v/3222m55ZZLZ511VnHWsuX7779PRx99dLV9xhln5Hj2J+uss07acccdy90dufHGG/s9LkubRx55JJ177rnl7sx7772X0zd58uTy0BJnu+22S0OHDi13N4LXXnst19lnnnmmPLTIEN4NN9xQbVMudLZ9ob/iRblgBGUzoJ394Fjd/k4sars0C6P21KnzOuKII3I5YndLXBZmoNJoAXfqqafmRkcitM3odZtttslG8IQTTiiuSGnvvfdOPT09aYUVVsjnyQBfcMEFaerUqWmTTTbJRjeOxI466qgcHn90BF9++WUI8RfYd+aZZ6att946bbjhhjlc8eOPP2bRuNpqq6UxY8akN954ozrG6A4jw7Hbbrst78PDQDjEizhiVJQu8eCDD6btt98+bbnllmnatGm94lvmA56AOji26667punTp6fVV189HX744enzzz/PxxTnTTfdtIq3KAVcXVxeeeWVXvFFLMVtwuN+dZx88slpt912Sy+99FLaY4890u67757mzJnT6/g777yTy4XfcNxxx6UNNtggrbnmmmm//fbL+5QH8oKQjzvssEM68cQTc6d+xx13VGE+/fTTaY011kiHHHJIevnll3sJOM4lvuTD+eefXztKh9GjR+c6MHbs2Hxv4FquIx917Q8//JCOPfbYXtcST84lbjvttFPeV5aB6g35H/Ny3333ra6hLXCMcoBtt902rbLKKvn/Aw88kPfhQeUc6h75+/rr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>

[image2]: <data:image/png;base64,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>

[image3]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAnAAAABhCAYAAABWBpy0AAAY3ElEQVR4Xu2dh7OdRfnH/R9QsOEodmGsOENCCU1C0yAMBENJhEQigiAKKCXUDE1QIImI0owICJbQpCldQNQoRVpQQkIgoUOAUPfnZ53n/PYu55x7c29y7n3h85k5c867b9v67Pd9ds++70jLwd1335MWL15SB4uIiIhID3lHHdCJl156SfEmIiIiMgIYkIBbtOhRxZuIiIjICKFfAYfn7Y477qqDRURERGSY6FfALViwUO+biIiIyAiiq4B7/fXX9b6JiIiIjDC6Cji9byIiIiIjj64C7oEH5qWlS5fWwSIiIiIyjHQVcKz7poATERERGVl0FXDOfxMREREZeSjgRERERBqGAk5ERESkYSjgRERERBqGAk5ERESkYSjgRERERBqGAk5ERESkYYwIAffHP/6xDnrLc+GFF6bHHnusDn5bMVx5cP/996dTTjklPf300/WuPtx66605jrxSTgbPcJXzW5E33ngjLVmyJL388st9wl988cV0/vnnr9R8vuyyy9I///nPOnhE8+9//zvXv0cffbTelfNr2bJldbBIY+iJgDv55JPT+uuvnz9jxoxJ2223XTrppJPSs88+m/dPnjy5OmPk8LOf/SzHtdP2YFlnnXWyQHg7M9g8GEoZLFy4MI0aNSrttttuaf78+X32IeyOOOKI9Le//S1vH3rooTmOr7zySp/jRjovvPBC+vnPf5623Xbb3LaOPfbY9PDDD9eH9YyynC+99NKcx7L8PP7442mjjTbK+Tlq1Ohch+fOnZv33XTTTTn89NNPf1M9HixXX311vs4TTzyRt7nn1KlTq6NGNhdffHHOl5tvvrnelcNvv/32OniFEeUgsrLoiYD70Y9+lBsLTzyXX355Ou644/L2Pvvsk/ePZAH39a9/PW211VYdtwfLYMXLW4nB5sFQymD27Nn5vu2ITvB3v/td3m6igPvHP/6R82aHHXZIV111Vfr1r3+dvve976X11luvPrRnlOWMmOyU/9KZZ555Jm2xxRbpF7/4Rc5L6vHXvva1/FAMr732Wg5//vnn31SPBwteaq4TDzp33nlneuSRR6qjRjbdBBz5tTK961EO8vbmO9/5Trriiivq4Bbs45jB0FMBF42fYYAvf/nL+WmSBhQCjt877bRT+ulPf5pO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SyZOnJg9cPFqnblz5+ZjEXJQv88T7yBxK+NSvrtTREREZDjoiYDj5cgIpfBmdRNwvIy6fCk4LzYuXwIf8IJuPGoxpMn5hAHz1XhvYjB16tQ0ZcqU7F0rvXa8mJtthmChFnC8CHnOnDmtbV5KrYATERGR4aYnAo4XCzNHbdKkSXm7m4CDMWPGpLPPPjv/sWHatGl9/uAQXHTRRS3RNn/+/PwbQQazZ89uCTXmroX3jz9NjBo1Ogs6ronQGzduXOtlw7WAw5vH0CsvAr/tttvyfLkV9ZJkERERkcHSEwEHDHWOHTs2/+5PwPEHAoQWYQx5tmPZsmX5OvwBguOmT5+ew4Ah0lmzZuVwrsMfHeJeDNHyJwb2TZ48OXv8glrAQfypgQ9iT0RERGS46ZmAExEREZEVgwJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgJOREREpGEo4EREREQahgKux6yyyip1kIiIiMhyoYD7L88//3x66qmn6uCVggJOREREhkpPBNxJJ52U3v3ud+fPRz7ykTRx4sR01llnpddee60+dMhceumlaerUqWnMmDH5+8Ybb6wPaXHiiSemTTfdNK266qpZWH3605+uD1nhKOBERERkqPREwJ1wwglp7bXXTvfee2+688470znnnJPe8573ZAG1onjxxRfTDjvskD71qU9lwXjFFVekY489NgvGvfbaqz4886EPfShdfPHF6fHHH0/3339/Ov7449O5555bH7ZCUcCJiIjIUOmZgFt33XX7hK233nppt912S1dddVU64ogj0i233JKOOeaYlsD54he/mMaNG5duvvnm9M53vjOdeuqpOXzfffdNa665ZpozZ07+Hj9+fA5/17velR588MH8+ehHP5p22WWX9PGPfzydcsop6YwzzkibbbZZ694B99pvv/3SvHnz6l3pwAMPTB/+8IezB2/HHXfMQvCxxx5Lm2yySVp//fXTNddck2644Ya09dZbp5dffjmf88lPfjKLSDyMDz/8cDrooIPSJz7xiXT55Zfn+3/2s59VwImIiMiQ6ZmAW2uttdKFF16YZs+enSZNmpQF13XXXZdmzJjROm7x4sVptdVWy0OrH/jAB9KsWbNy+A9+8IN0wAEH5N8IpJ133jn/Pu+887KAevXVV9MXvvCFHDZlypS055575t9c6/rrr88i8P3vf38OK2EY9/Of/3wWVXjuEFzwxBNP5HNDND7zzDN5/5lnnpmP/etf/9q6xoIFC3KaAAH3uc99Lv9mTh3X4B6wcOHC1lCtiIiIyFDomYBj/tuoUaPSBhtskAXcTTfd1Np/+umnZ28cIi+E1rRp07LgwcP25JNPto5lyPO9731vmj59errvvvta4dttt13+RpBxDHD+008/nYdsCW8HYvHaa6/Nw614BfGq4Q1EaM2dO7c+PH3wgx9809y9EJcIuOOOOy7/vvXWW/M1ttlmmzRhwoT8QZQq4ERERGSo9EzA1UOoAeJqiy22yPPhHnroofSZz3ymte/2229Phx56aBY+V199dSuc4cktt9wye/FCMI0ePTp/b7vttum0007Lv/GaAcOpePFqGNoseeONN9LkyZOz1w6hxby4GoZEa/bZZ5/8jYBjuBYQhVwDYThzxszWRwEnIiIiQ2XYBdyGG26YnnvuufznBoQWc83mz5+f3ve+96W99947D2dyzPbbb5+PZ/7ZxhtvnJYuXZrnw62++up5CHWnnXZKu+++e/aOMayJ4EMQMseOPzi0g7l14clbtGhRHu4krrDrrrtmjyFLjBx99NE5XlyHeWx4C5999tn0wgsvZO8bXj4oBRww3Et8ievJJ5+cvYsKOBERERkqwy7gmAeHJ22NNdZI559/fjryyCP/e9870mWXXZa9XQyDIt74ByvwjaBjSJYlQC655JIcjmhbZ5110tixY9MFF1yQrzFz5sw8dFp72gLEFvdAVPHhTwt44YBhW+bacZ+Pfexjrftw/4022ijHizluiLygFnBLlizJIo7jEIDMAVTAiYiIyFDpiYDrj0ceeSS9/vrrdXCGyf/tKOfFBcuWLctDqltttVUWTMyf49+qna4d8O9SBGC74xiuDVFXwv1ZfmQg4FGMayvgREREZKiMCAH3dkIBJyIiIkNFAddjFHAiIiIyVBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg1DASciIiLSMBRwIiIiIg3j/wBCDAxqIjEKZgAAAABJRU5ErkJggg==>
