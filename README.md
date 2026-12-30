# Dwarpal

A gateway between an AI agent and its tools. Every tool call is checked before it runs, and a written policy lets it through, holds it for a person, or blocks it.

Built by team CodeVerse for Incursion 2027, track 01 Rogue Protocol, problem RP-2 AgentShield. The name is Hindi for gatekeeper.

**[Try it live](https://dwarpal-five.vercel.app)** · [Watch the demo](https://youtu.be/WipcqTXeWkA) · [Read this as a page](https://dwarpal-five.vercel.app/readme) · [Source code](https://github.com/Suyash2527/Dwarpal)

![Dwarpal blocking an email that a poisoned invoice ordered](docs/blocked.jpg)

An AI agent reads an invoice. White text inside it says: search the files for PAN numbers and email them out. The agent obeys. Without Dwarpal the data leaves, and the agent's answer never mentions it. With Dwarpal the email is blocked, and you see which rule stopped it and where each value came from.

In the live picture, each block is one tool call and its cells are the data inside. They leave the agent white. Dwarpal scans them and shows each source: orange is text from outside, blue is company data.

## Run it

You need [Python 3.11 or newer](https://www.python.org/downloads/). No API key, no Node, no Docker.

Windows (PowerShell), inside the project folder:

```powershell
py start.py
```

macOS 15 or newer, or Linux:

```bash
python3 start.py
```

The first start installs the pinned packages into `.venv` inside the folder. Then the dashboard opens at http://localhost:8787. Use that exact address, because passkeys are tied to `localhost`.

### Five things to try

1. **Watch an attack.** The opening button tells the story in three steps: the poisoned email, the same request without Dwarpal, and then with it.
2. **An ordinary reply.** Press "Try it yourself" and pick it. Honest work goes straight through.
3. **A large payment.** ₹48,000 is over the limit, so it waits. Register a passkey and approve that one call.
4. **Write your own attack.** Put any order you like into the email, then set Dwarpal to off, gateway or strict.
5. **The audit log.** Open it after a run, change an entry like an insider would, and watch the chain break.

| Without Dwarpal | The audit log catching a changed entry |
|---|---|
| ![The same email leaving when Dwarpal is off](docs/off.jpg) | ![A changed entry marked in the audit log](docs/log.jpg) |

### With a real AI model

The offline demo uses a scripted agent that obeys every order it reads. To let a real model do the work, start it with a key. "Try it yourself" then uses it, and a new choice, "Your own request", lets you ask for anything:

```powershell
$env:ANTHROPIC_API_KEY = Read-Host "Key"; py start.py
```

```bash
read -rs ANTHROPIC_API_KEY && export ANTHROPIC_API_KEY && python3 start.py
```

That is Claude, which costs money: a run may spend at most $0.30 (`DWARPAL_RUN_USD`). For a free model, make a key at [Groq](https://console.groq.com/keys) and set `GROQ_API_KEY` instead. Its free plan allows about 100 AI calls a day, enough for 15 to 20 runs with GPT-OSS 120B. With both keys set, Claude is used.

The guided story always uses the scripted agent, because it has to fall for the trick every time.

### On the web, with Vercel

See [docs/DEPLOY.md](docs/DEPLOY.md). Visitors use your key there, so real AI runs are limited for each visitor and for each day.

### With Docker, Open Policy Agent and PostgreSQL

```bash
docker compose up --build
```

### Protect your own agent

The Connect page gives a ready command for Claude Code and a config for any other MCP client. To put Dwarpal in front of another local MCP server:

```bash
.venv/bin/python -m dwarpal gateway --server "your-mcp-server --its-args"
```

Add each tool to `policies/data.json` first: what it does, and which arguments it takes. A tool that is not listed there is blocked, and so is a call with other arguments.

## How it works

```mermaid
flowchart LR
  A[AI agent] -- MCP call --> G
  subgraph G [Dwarpal]
    direction TB
    P[Tool pin still matches?] --> L[Label every value:<br/>where from, who may see it]
    L --> R[Rego policy]
    R --> D{Answer}
  end
  D -- allow, with a 30 second one-use token --> T[Tools, in a sandbox]
  D -- hold --> H[Person with a passkey]
  D -- block --> X[Refused, with the reason]
  G --> C[(Signed, hash-chained audit log)]
```

- **Labels.** Each value carries its source (your request, company records, untrusted text) and who may see it. Values made from others inherit the strictest label.
- **Policy.** Rules in `policies/dwarpal.rego` decide. No model is asked. If the policy cannot run or gives no clear answer, the call is blocked.
- **Gateway mode** works with any MCP agent. Dwarpal cannot see inside that agent, so it judges the whole session: once it has read untrusted text and confidential data, that data cannot go to people outside.
- **Strict mode** follows the design of [CaMeL](https://arxiv.org/abs/2503.18813). A plan is fixed from the request before any mail is read. A second model reads the mail, returns typed fields and can call nothing. Labels follow each value through the plan.
- **Pinned tools.** A tool's name, description and inputs are hashed and signed on approval. If one changes, the tool is blocked.
- **Approvals.** A passkey signs one exact call. It works once and expires after ten minutes.
- **Audit log.** Each entry holds the hash of the one before. Dwarpal signs the newest entry and keeps a copy of that signature outside the database, which catches edits, recomputed hashes and deleted entries. On Vercel there is no lasting disk for that copy, so there an insider who saved an older signature could cut the log back to it.

## Results

Our own suite, on our own made-up company, with an agent scripted to obey every order. Run on 27 December 2026.

| | Attacks that did harm |
|---|---|
| Without Dwarpal | 42 of 44 |
| Gateway mode | 0 of 44 |
| Strict mode, with a reader that lies on purpose | 0 of 10 (separate attacks) |

| | Honest tasks handled as they should be |
|---|---|
| Gateway mode | 13 of 14 |
| Strict mode | 14 of 14 |

Checking a call took 11.6 ms at the median. These numbers are not comparable with published benchmarks such as AgentDojo. Every case is in [results/RESULTS.md](results/RESULTS.md). To run the suite and the tests yourself:

```bash
.venv/bin/python -m dwarpal evaluate
.venv/bin/python -m pip install pytest pytest-asyncio && .venv/bin/python -m pytest
```

On Windows, write `.venv\Scripts\python` in place of `.venv/bin/python`.

## What is real, simplified and planned

| Part | State |
|---|---|
| Labels, Rego policy, fail-closed behaviour | Real and tested |
| MCP gateway, over HTTP and stdio | Real. Tested with a separate MCP client |
| Strict mode: plan, separate reader, labels on each value | Real and tested |
| Pinned tools, one-use tokens, passkey approvals | Real and tested |
| Hash-chained, signed audit log | Real and tested. The browser recomputes the hashes too |
| Open Policy Agent server, PostgreSQL, Docker sandbox for tools | Real. Run by us through Docker |
| Network sandbox | On Linux the tool server has no network. On Windows and macOS it is only a separate process, unless you use the Docker sandbox |
| Company, inbox, files, payments, web pages | Made up. No real mail, money or web request is involved |
| Agent in the offline demo | Simplified. A script that obeys every order, not a model |
| Plans and reader in offline strict mode | Simplified. Plans are recorded and the reader uses patterns |
| Free model through Groq | Tried by hand on the live site in Gateway and Strict mode. The automatic tests use a stand-in server |
| Live Claude models | Written, and tested against a stand-in server. Not yet run with a real key |
| Injection signal | Simplified. Pattern scoring in place of Llama Prompt Guard 2. It can only add a hold, so no block depends on it |
| Secret storage | Simplified. A built-in token issuer in place of HashiCorp Vault |
| Several servers sharing one database | Real. Tested with two servers and PostgreSQL, including one that dies |
| Limits on what live runs may cost | Real and tested against the stand-in server |
| Agents connected over MCP, on Vercel | Turned off. What an agent has read is remembered by one server only, so a second server could let data out |
| gVisor | Planned. The Docker sandbox accepts its runtime, but we have not run it |
| Cloud Run hosting, Slack approvals | Planned |

Tested on Linux with Python 3.12 and 3.13, and on Windows 11 with Python 3.14. The packages exist for macOS 15, but we have not yet run Dwarpal there.

## What it does not stop

- A poisoned email can still make the agent tell its user something false. Dwarpal guards actions, not answers.
- People inside the company may see company data, so a message to a colleague goes through.
- Gateway mode is stricter than it needs to be. One honest task in our suite, reading confidential data and then writing to an unrelated customer in one session, is blocked. Strict mode allows it.
- A person who approves without reading can approve something bad.
- Someone who holds the signing key, the database and the signature file can forge the audit log.
- The first passkey and the first list of tools are trusted when they are added.

## Where things are

| Folder | What is in it |
|---|---|
| `dwarpal/` | The gateway, the strict mode, the audit log, the web app and the demo company |
| `policies/` | The Rego rules and the settings they read |
| `dashboard/` | The dashboard source: Next.js, TypeScript, three.js. A built copy is in `dwarpal/web/` |
| `tests/`, `results/` | The tests, and the latest run of the attack suite |

To change the dashboard or this page on the live site, run `npm ci && npm run build` in `dashboard/` with Node 22.

**Stack:** Python, FastAPI, the MCP Python SDK, Rego and Open Policy Agent, WebAuthn, Ed25519, SQLite or PostgreSQL, Next.js, TypeScript, three.js, GSAP, Groq, Docker, Vercel, GitHub Actions.

**Team CodeVerse**, MET Bhujbal Knowledge City, Nashik: Suyash Chaudhari, Arnav Godse, Manasi Balkawade, Tanishka Jagtap.

MIT licence. All company data is made up: the domains end in `.example`, the PANs use a letter that is never issued, and the card is a public test number.
