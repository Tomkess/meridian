# Jira AIS-55

- Source: https://gooddata.atlassian.net/browse/AIS-55
- Kind: jira
- External ID: AIS-55
- Feature: FEAT-029
- Fetched: 2026-09-23
- Fetched by: claude-opus-5 (agent) via mcp__claude_ai_Atlassian__getJiraIssue

## Content

# AIS-55 — Infobip: multi-workspace A2A demo

- Type: Story
- Status: Hacking (In Progress)
- Priority: Major
- Assignee: Peter Tomko
- Reporter: Jan Pansky
- Created: 2026-09-11
- Updated: 2026-09-22

## Description

Demo: one prompt, one merged answer drawn from **two workspaces** over A2A, on our own environment.

**Owner:** Peter Tomko. Start: **week of 22 Sep**.
**Consultant:** Evžen Vasiljev — the orchestration approach is his; check the design with him before building.

### Infobip's actual setup

Confirmed by Dominik via Pavel, 27 Aug — **1 workspace = 1 product**, per Infobip end-customer:

- Conversation
- Answers
- Moments
- Overview — a combination of the three, but data-limited: meant for customer-journey analysis, lacks the detailed conversation data and metrics

That last point is the whole reason the requirement exists. They already have the "one workspace that sees everything" option and it is **not sufficient** — so aggregating into a single workspace is not an answer we can offer.

Since April their v2 agentic product gives every customer access to all four (previously customers picked modules). A **5th workspace per client** is already being discussed.

**So: four different products, therefore four different data models — not four children of one parent sharing an LDM.** The demo's two workspaces must have **different LDMs**. That makes this federation — query each, then synthesise — not a cross-workspace join.

*Not yet confirmed:* whether Infobip uses parent→child hierarchy underneath for their own multi-tenancy (children per end-customer under each product). Worth asking Dominik, as it changes how an orchestrator enumerates and authorises workspaces.

### Their orchestrator already exists

**Portal Copilot** — an orchestrator sitting on ~10 internal tools that picks the right one per task, with plans to expose it externally. **GoodData is meant to fill the analytics-tool slot** (Dominik via Pavel, 10 Sep). Their direction is to open the whole platform via MCP/A2A so customers work from their own apps; long-term they expect customers never to open the Infobip UI.

So this is not "convince them to build an orchestrator" — they have one. We need to be a good tool inside it.

### Starting point

`Tomkess/broadridge-a2a-mcp-debugging`, branch `ptom/a2a-optimization` — `simulate_a2a.py` already brings up the front end that sends a prompt through A2A. Extend it; it plays the role of Portal Copilot in the demo. The repo is private on a personal account; add whoever needs to run or demo it.

### Scope

- Two of our workspaces with **different LDMs** — modelling two IB products, not two tenants of one model
- One prompt that needs both, producing one merged answer — not two answers side by side
- The orchestrator picks which workspaces to call **from the question**, not hard-coded
- The answer shows which workspace each part came from

### Write down

What an orchestrator needs from us, and what is missing — this is what goes to product:

- agent discovery: findable, or wired by hand
- auth: one token or one per agent; user with access to only one workspace
- routing quality: how reliably the question picks the right workspaces, across **different** models
- attribution of merged results
- latency at 2 agents vs their 4 (soon 5)

### Done when

1. Demoable end to end — prompt in, merged two-workspace answer out
2. Routing driven by the question
3. Gap list written up for the product conversation
4. Pavel and Jasna have seen it, and we can say what does and does not work at 4-5 workspaces

### Note

IB is fine with MCP or A2A — the choice is ours (Pavel, 27 Aug). Jan Brandejs' preliminary view after talking to Chris: A2A is the better fit. MCP owners are Chris Bonilla and Rosta Striz; A2A is Jan Brandejs and Jakub Svehla.

Presales has no A2A asset, so build it to be reusable beyond Infobip.

## Comments

**Jan Pansky** (2026-09-21):

**Peter's question — are the 4 workspaces children under one parent (same LDM) or independent (different LDMs)?**

Independent. **Different LDMs.**

Confirmed by Dominik via Pavel Doubek, 27 Aug in `#cust-infobip`: **1 workspace = 1 product**, per Infobip end-customer — Conversation, Answers, Moments, Overview. Four products, four data models. Not siblings under one parent.

**The Overview workspace is the key detail.** It is their own attempt at "one workspace that sees everything" — a combination of the other three — and it is *not sufficient*. It is data-limited: built for customer-journey analysis, missing the detailed conversation data and metrics. That is precisely why they need the agent to reach all four. So "just merge it into one workspace" is not an answer we can offer; they already tried that and it is the thing that failed.

Scale: since April their v2 agentic product gives every customer all four workspaces (previously customers picked modules), and a **5th workspace per client is already being discussed**.

**What this changes for the demo:**

- Our two demo workspaces need **different LDMs** — two IB-like products, not two tenants of the same model
- This is **federation**: query each workspace, then synthesise. Not a cross-workspace join
- Routing has to work across *different* semantic models, which is the harder version — the orchestrator cannot assume a shared vocabulary

**Still unconfirmed:** whether Infobip uses parent→child hierarchy underneath for their own multi-tenancy (a child per end-customer beneath each product parent). Nothing in Slack says either way. Worth asking Dominik, since it changes how an orchestrator enumerates and authorises workspaces — and the answer likely differs per product line.

**One more thing worth knowing:** their orchestrator already exists. **Portal Copilot** sits on ~10 internal tools and picks the right one per task, with plans to expose it externally; GoodData is meant to fill the analytics slot (Dominik via Pavel, 10 Sep). So we are not proposing they build an orchestrator — we are trying to be a good tool inside the one they have.

Description updated with all of this.
