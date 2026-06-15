# Seargin AI/ML CoE — Internship Technical Challenge

## SAP Firefighter Log Compliance Reviewer

---

## 1. System Architecture and project structure

The core design principle of this engine is **Separation of Concerns** coupled with a cost-aware hybrid pipeline. High-volume, privileged infrastructure logs are analyzed via a multi-stage hybrid engine to enforce Sarbanes-Oxley (SOX) controls with near-zero latency, robust failure isolation, and rigorous cost constraints.

The diagram below maps out the decoupled, multi-tier execution pipeline. It shows how firefighter session records travel through deterministic code barriers, token-bucket throttling, cloud semantic parsing, and the alignment aggregator layer:
```
===================================================================================
                      FULL SYSTEM EXECUTION FLOW
===================================================================================
 
  ┌─────────────────────────────────────────────────────────────────────────┐
  │                    CONTROLLER (ui/app.py — Streamlit)                   │
  │                                                                         │
  │   1. Uploads FF-*.json via file uploader                                │
  │   2. _on_file_uploaded() parses JSON → calls _run_review()              │
  │   3. _run_review() sends POST /api/review to FastAPI (httpx, sync)      │
  │   4. Receives ReviewResult JSON → renders verdict, findings, log tape   │
  │   5. Controller clicks PASS / SEND BACK / REJECT                        │
  │   6. _record_decision() → _save_decision() → audit_history.json         │
  └────────────────────────────┬────────────────────────────────────────────┘
                               │  HTTP POST /api/review
                               │  { raw session JSON }
                               ▼
  ┌─────────────────────────────────────────────────────────────────────────┐
  │               FastAPI Server  (backend/main.py)                         │
  │               POST /api/review                                          │
  └────────────────────────────┬────────────────────────────────────────────┘
                               │
                               ▼
  ┌─────────────────────────────────────────────────────────────────────────┐
  │         FirefighterSession  (backend/models.py — Pydantic V2)           │
  │         Schema validation, field normalization, end>start guard         │
  └────────────────────────────┬────────────────────────────────────────────┘
                               │
                               ▼
  ┌─────────────────────────────────────────────────────────────────────────┐
  │              ComplianceAggregator  (backend/aggregator.py)              │
  │                                                                         │
  │  ┌──────────────────────────────────────────────────────────────────┐   │
  │  │  STAGE 1 — Python Rule Engine  (backend/rules.py)                │   │
  │  │  Runs R-001 through R-015 deterministically                      │   │
  │  └─────────────────────────┬────────────────────────────────────────┘   │
  │                            │                                            │
  │          ┌─────────────────┴───────────────────────┐                    │
  │          │ CRITICAL finding?                       │ No critical        │
  │          │ (R-003/R-005/R-010/R-013)               │ findings           │
  │          ▼                                         ▼                    │
  │   Returns REJECT                    ┌──────────────────────────────┐    │
  │   immediately.                      │  Token Bucket Rate Limiter   │    │
  │   Skips LLM and                     │  (llm_reviewer.py)           │    │  
  │   all steps below.                  └──────────────┬───────────────┘    │
  │          │                                         │                    │
  │          │                                         ▼                    │
  │          │                          ┌──────────────────────────────┐    │
  │          │                          │  STAGE 2 — Groq LLM Layer    │    │
  │          │                          │  (llama-3.1-8b-instant)      │    │
  │          │                          │  Semantic review of          │    │
  │          │                          │  R-001/R-002/R-006/R-007     │    │
  │          │                          └──────────┬───────┬───────────┘    │
  │          │                                     │       │                │
  │          │                             success │       │ exception      │
  │          │                                     │       ▼                │
  │          │                                     │  ┌─────────────────┐   │
  │          │                                     │  │  LLM Fallback   │   │
  │          │                                     │  │  code_findings? │   │
  │          │                                     │  │  → NEEDS_CORR.  │   │
  │          │                                     │  │  else → PASS    │   │
  │          │                                     │  └────────┬────────┘   │
  │          │                                     │           │            │
  │          │                                     ▼           │            │
  │          │                       ┌─────────────────────┐   │            │
  │          │                       │  _smart_merge_      │   │            │
  │          │                       │  findings()         │   │            │
  │          │                       │  code + llm,        │   │            │
  │          │                       │  dedup by rule_id   │   │            │
  │          │                       └──────────┬──────────┘   │            │
  │          │                                  │              │            │
  │          │                                  ▼              │            │
  │          │                       ┌─────────────────────┐   │            │
  │          │                       │  SOX Alignment      │   │            │
  │          │                       │  Guard              │   │            │
  │          │                       │  merged CRITICAL?   │   │            │
  │          │                       │  → REJECT           │   │            │
  │          │                       │  unpardonable HIGH  │   │            │
  │          │                       │  + LLM PASS?        │   │            │
  │          │                       │  → NEEDS_CORRECTION │   │            │
  │          │                       │  pardonable only?   │   │            │
  │          │                       │  → PASS maintained  │   │            │
  │          │                       └──────────┬──────────┘   │            │
  │          └──────────────────────────────────┴──────────────┘            │
  └─────────────────────────────────────────────┼───────────────────────────┘
                                                │  
                                                │
                                                │
                                                ▼
                          ┌─────────────────────────────────────┐
                          │     ReviewResult JSON               │
                          │     verdict / confidence /          │
                          │     findings[] /                    │
                          │     suggested_correction            │
                          └────────────┬────────────────────────┘
                                       │
                      ┌────────────────┘
                      │                                     
                      ▼                                     
        ┌─────────────────────────┐          ┌─────────────────────────────┐
        │  Streamlit UI renders:  │          │  scripts/run_batch.py only  │
        │  - verdict banner       │          │  *.jsonl Prediction Cache   │
        │  - findings cards       │          │  (run_batch.py /            │
        │  - log tape             │          │   evaluate_only.py)         │
        │  - suggested correction │          └─────────────────────────────┘
        │                         │
        │  Controller clicks      │
        │  PASS / SEND BACK /     │
        │  REJECT + notes         │
        │         │               │
        │         ▼               │
        │  audit_history.json     │
        │  (controller decision   │
        │   log, appended per     │
        │   session)              │
        └─────────────────────────┘
 
===================================================================================
```

The repository is organized following standard Python patterns, strictly enforcing the decoupling of evaluation logic, orchestrators, scripts, and front-end components:

```
ai-log-reviewer/
├── backend/                        # Main Compliance Evaluation Core
│   ├── aggregator.py               # Orchestration hub & SOX Alignment Engine
│   ├── llm_reviewer.py             # Groq Cloud API connector & parsing layer
│   ├── main.py                     # FastAPI production application server with REST endpoints
│   ├── models.py                   # Pydantic data schemas & severity definitions
│   ├── prompts.py                  # Prompt registry & strict guardrail matrices
│   └── rules.py                    # 100% Deterministic Python Rule Engine
├── dataset/                        # Labeled Benchmarks & Validation Artifacts
│   ├── train/
│   │   ├── sessions/               # Inbound Firefighter log dataset (50 files)
│   │   └── labels.jsonl            # Labeled Gold Standard benchmark metrics
│   ├── test/
│   │   └── sessions/               # 25 session JSON files (FF-TEST-0001.json ... FF-TEST-0025.json)
│   └── eval.py                     # Official validation harness scoring script
│   └── README.md                   
├── scripts/                        # Standalone Processors & Executors
│   ├── evaluate_only.py            # Offline validation scoring script
│   └── run_batch.py                # Concurrent async pipeline executor
├── frontend/                       
│   └── app.py                      # Streamlit interactive auditing dashboard (UI)
├── .env                            # Environment variables
├── .env.example                    # Environment variables example
├── .gitignore
├── audit_history.json              # Audit logs
├── test_predictions.jsonl          # Output generated by batch runner for test set
├── train_predictions.jsonl         # Output generated by batch runner for train set
├── 10_rules_train_predictions.jsonl  # Output generated by batch runner for train set with only 10 rules applied
├── README.md                       # Comprehensive system documentation
└── requirements.txt                # System dependency registry
```

---

## 2. List of compliance rules implemented, with rules added beyond the baseline

| Rule  | Description | Typical Severity |
|-------|-------------|------------------|
| R-001 | Reason code is empty, generic ("test", "fix", "asap"), or shorter than 20 characters | medium           |
| R-002 | Reason code mentions one system/module but transactions touch a different one | high             |
| R-003 | Session contains debug & replace activity (SM21 entries showing `/h` or value modification in debug) | critical         |
| R-004 | Session contains direct table modification (SE16N edit mode, SM30 on sensitive tables) without a documented data fix request | high             |
| R-005 | Session contains OS-level commands (SM49) | critical         |
| R-006 | Transaction count or change-document count exceeds reasonable threshold for the stated reason (e.g. 200+ vendor master changes for "fix one vendor") | high             |
| R-007 | Session occurred outside business hours AND reason does not indicate an actual emergency | medium           |
| R-008 | Firefighter user and the original ticket requester are the same person (self-approval pattern) | high             |
| R-009 | Session duration exceeds the auto-extend limit and there's no documented re-justification | medium           |
| R-010 | Transactions executed include known SoD-conflict pairs (e.g. vendor master maintenance + payment run in same session) | critical         |
| R-011 | Session contains unapproved developer tools (SE80) or data injection tools (WE19) | high             |
| R-012 | Firefighter tampered with their own user master parameters or profile properties (SU3) | high             |
| R-013 | Post-Session Activity Leak: Explicit database or transaction logs recorded outside/after the official GRC authorization end_time window) | critical         |
| R-014 | Time-Gap Detection: Excessive inactive pause (>45 mins) between transactions | medium         |
| R-015 | Ticket Reference Validation Failure: Invalid ITIL ticketing pattern | medium         |

While the baseline 10 rules cover standard SOX risks, they leave several critical technical and operational blind spots open. To protect production environments against sophisticated bypass techniques, I implemented 5 additional rules driven by real-world enterprise threat models:

#### 1. R-011 | Combined Developer Tool & Data Injection Exploit
* **Why it was added:** Technical consultants sometimes use development tools like `SE80` (ABAP Workbench) to inspect data or reverse-engineer standard control mechanisms. However, when combined with simulation or testing tools like `WE19` (IDoc Test Tool) in a production system, it creates a massive threat vector. A malicious actor can write custom code patches or inject completely synthetic, unapproved data packets (like fake supplier invoices or inventory changes) directly into application tables, bypassing regular application validation layers.

#### 2. R-012 | Firefighter User Parameter Tampering (SU3)
* **Why it was added:** The `SU3` transaction allows an SAP user to maintain their own master parameters, regional properties, and default values. During an elevated firefighter session, accessing `SU3` is a major red flag. A user could secretly alter systemic session variables, change active memory IDs, or set debugging parameters that allow them to change system behavior in subsequent regular logins, leaving a hidden backdoor after the temporary firefighter session officially closes.

#### 3. R-013 | Post-Session Activity Leak (Unauthorized Windows)
* **Why it was added:** SAP GRC enforces a strict authorization window (e.g., exactly 2 hours) for elevated access. However, because of background job scheduling or terminal connection states, a firefighter might remain active in an SAP GUI window even after the GRC token expires. Rule R-013 monitors timestamps to ensure no transaction codes are executed and no data alterations are written to database tables outside or after the official GRC authorization end time. Any action recorded past this window is a direct compliance breach.

#### 4. R-014 | Unattended Terminal Time-Gap Detection
* **Why it was added:** Leaving a privileged high-level session unattended poses an immediate physical security threat. If a consultant activates a firefighter ID and leaves their desk for an extended lunch or break without logging off, anyone else can walk up to the terminal and execute destructive commands. Rule R-014 calculates the precise timeline gaps between logged transactions; an inactive pause of more than 45 minutes indicates an abandoned terminal that violates corporate asset safety policies.

#### 5. R-015 | ITIL Ticket Reference Validation Failure
* **Why it was added:** Corporate internal controls mandate that every single emergency session must be linked to an approved, pre-existing internal ticket (Incident, Change Request, or Problem ticket). Consultants often type placeholder text (like "test", "fix", "123") to bypass entry screens quickly. Rule R-015 uses robust regex patterns to validate that the ticket field strictly conforms to standard corporate ITIL naming structures (such as `INCxxxxx`, `PRBxxxxx`, or `CHGxxxxx`), preventing unaccountable and undocumented emergency access.

---

### 3. Deterministic vs. LLM Split
 
### 3.1 Allocation Matrix: Deterministic vs. LLM Split

The architectural design principle is strict: **deterministic code logic captures absolute structural and forensic violations; the LLM resolves semantic ambiguity that cannot be evaluated with pattern matching, and holds pardon authority over a defined set of contextual rules.**

| Rule ID | Deterministic Core (Python) | Semantic Layer (LLM) | Rationale & Architectural Synergy |
| :--- | :---: | :---: | :--- |
| **R-001** | ✅ (Length/Keyword check) | ✅ (Active Evaluation Only) | The character count and baseline blocklist catch obvious spam. The LLM performs semantic analysis to verify if longer descriptions are genuinely meaningful or just professional-sounding fluff. |
| **R-002** | ✅ (4 Programmatic Scans) | ✅ (Active Evaluation Only) | `rules.py` fast-paths explicit cross-module violations via explicit indicators. Novel scope leaks or read-only diagnostic lookups require the LLM to analyze language context fairly. Cannot be pardoned by the LLM. |
| **R-003** | ✅ (Log Regex Scan) | ❌ (Hard Block in Prompt) | Debugging triggers (`/h`) or variable swaps are explicit tokens in `SM21` logs. Strictly blocked from LLM outputs via the `MANDATORY FILTER`; no language context can excuse live memory tampering. |
| **R-004** | ✅ (Table Mutation Scan) | ✅ (Conditional Pardon) | Python detects table writes. The LLM checks if the reason documents an authorized data fix request. If it does, a `PASS` suppresses a `HIGH` business-table finding, but **cannot** override a `CRITICAL` infrastructure table breach. |
| **R-005** | ✅ (Command String Scan) | ❌ (Hard Block in Prompt) | Operating system commands via `SM49` are a direct infrastructure risk. Blocked via `MANDATORY FILTER`; no text justification can excuse direct OS access in production. |
| **R-006** | ✅ (Row Counter Threshold) | ✅ (Active Evaluation + Pardon) | The row volume limit is programmatic. Discerning whether the text implies a single-record action or a justified bulk change requires understanding intent. Managed via `PARDONABLE_RULES`. |
| **R-007** | ✅ (Time Window Engine) | ✅ (Active Evaluation + Pardon) | Checking if a timestamp falls outside 07:00–19:00 is a factual calculation. Deciding whether the text establishes a true, business-critical operational emergency requires LLM cognition. Included in `PARDONABLE_RULES`. |
| **R-008** | ✅ (User String Match) | ❌ (Hard Block in Prompt) | Self-approval check. Python compares `firefighter_user` against `ticket_requester` strings. The LLM has no metadata context that can change this identity match. |
| **R-009** | ✅ (Time Delta Engine) | ✅ (Pardon Authority Only) | Python calculates if the session exceeded the 120-minute threshold. The LLM cannot generate an `R-009` finding (blocked by prompt), but since it sits in `PARDONABLE_RULES`, an LLM `PASS` preserves compliance. |
| **R-010** | ✅ (T-Code Set Intersection)| ❌ (Hard Block in Prompt) | Hard SoD conflict pairs (`XK02` + `F110`) trigger an immediate programmatic short-circuit `REJECT`; no semantic evaluation or pardon is allowed. |
| **R-011 to R-015** | ✅ (Forensic Controls) | ❌ (Hard Block in Prompt) | Captures toxic tools (`SE80+WE19`), profile tampering, post-session activity leaks, time gaps, and ticket format regex. All are binary facts blocked via the prompt's `MANDATORY FILTER`. |

---

### How the Two Layers Interact

1. **Deterministic Processing (Stage 1):** For every incoming log payload, the `ComplianceAggregator` runs `evaluate_deterministic_rules`. If a critical-severity framework breach (`R-003`, `R-005`, `R-010`, `R-013`) is detected, the pipeline aborts immediately, triggers a short-circuit execution stop, and logs an absolute `REJECT`.
2. **Conditional LLM Dispatch (Stage 2):** If no critical code flags are triggered, the aggregator passes the pre-detected findings array and full context to the cloud inference layer (`review_session_semantics`).
3. **The Pardon Matrix Mechanics:** For rules marked with LLM ✅, the model evaluates context against its prompt instructions. For rules included in the aggregator's strict `PARDONABLE_RULES` set (`R-004`, `R-006`, `R-007`, `R-009`), an LLM `PASS` verdict successfully overrides and clears the programmatic finding raised by the Python engine. For rules marked with LLM ❌, the prompt's `MANDATORY FILTER` explicitly bars the model from generating those rule IDs, ensuring core infrastructure guardrails can never be compromised by semantic evaluation.

---

## 4. Known System Failure Modes & Detailed Error Analysis

The system performs with high precision (Final Accuracy: 0.88, Macro F1: 0.861) for train set with only 10 rules applied. However, comparing early metrics with the final results reveals specific operational boundaries, data-driven edge cases, and areas where the hybrid pipeline can still be improved.
 
### 1. Rule R-001 (Reason Code Quality) — Semantic Blind Spots
* **Measured Metrics:** Recall: 0.643 | 5 False Negatives (FN) | Support: 14

* **Root Cause of Drop in Metrics:** The low Recall score indicates that the system is missing vague and invalid justification texts (resulting in 5 False Negatives, $FN$). The deterministic linter in `rules.py` only checks for basic string length ($<20$ characters) and a hardcoded blocklist of generic words like "test", "fix", or "asap". If a user enters a long but completely meaningless sentence, it easily passes through this programmatic filter. When the session payload is then routed to the Large Language Model (LLM), the AI exhibits excessive leniency. This is the exact opposite of our initial iteration, where the model was overly strict and paranoid. The core engineering challenge moving forward is finding the optimal calibration balance between these two extremes.

### 2. Rule R-002 (Functional Scope Leak) — Over-Correction of Historic Noise
* **Measured Metrics:** Baseline Precision: 0.214 (33 False Positives) | Final Production Precision: 1.000 (0 False Positives)

* **Root Cause of Shift in Metrics:** The dramatic shift in performance highlights our transition from one extreme to another. In earlier deployment iterations, the semantic layer suffered from severe auditing "paranoia". The LLM acted as an overly strict gatekeeper, treating every cross-module transaction lookup as a functional breach. For example, if a consultant logged in to resolve a financial issue but executed standard Basis utilities (like checking system locks in `SM12` or reviewing short dumps in `ST22`), the model immediately generated a False Positive flag. It failed to understand that running technical display tools is a normal part of standard IT diagnostics across *all* business domains. To eliminate these 33 disruptive False Positives, I implemented a strict *Diagnostic Exemption Registry* in the prompt guardrails. While this successfully pushed our Precision to a flawless 1.000, it introduced a new borderline risk: the AI can now exhibit excessive leniency toward clever "Soft Fraud" patterns. If a malicious user hides a real functional scope leak behind highly descriptive language and valid diagnostic T-codes, the model tends to give them the benefit of the doubt. Just like with Rule R-001, the ongoing engineering challenge is continuously fine-tuning this boundary so the model remains permissive toward legitimate engineering workflows without becoming blind to sophisticated, text-masked violations.

### 3. Rule R-006 (Data Volume Discrepancy) — Quantitative vs. Semantic Clash
* **Measured Metrics:** Precision: 0.333 | 4 False Positives (FP) | Support: 2

**Root Cause of Shift in Metrics:** Rule R-006 has significantly improved but still suffers from baseline False Positives ($FP$). In early builds, the system was completely broken because the deterministic engine counted raw transaction log lines alongside actual database row modifications. This caused the model to panic and trigger a violation even if a single row was changed, or if the firefighter's text explicitly stated that minor modifications were performed. It failed to understand that a consultant simply browsing, reading, or running standard diagnostic checks naturally generates a high volume of transaction log entries without executing mass data writes. To fix this, we decoupled transaction logs from database updates, binding `R-006` exclusively to written row volumes in the `change_log`. While this drastically cut down the initial noise, we still face 4 lingering False Positives. Moving forward, the goal is to make the model evaluate unique object keys rather than total raw database row counts.

## 4. Rule R-007 (Off-Hours Activity) — Timeline Rigidity vs. Subjective Emergencies
* **Measured Metrics:** Precision: 0.667 | Recall: 0.800 | 4 False Positives (FP) | 2 False Negatives (FN) | Support: 10

**Root Cause of Shift in Metrics:** Rule R-007 creates a significant boundary challenge because evaluating what constitutes a true operational emergency is highly subjective. In early builds, the system flagged almost every late-running session because the deterministic engine applied a single, rigid business-hours window (07:00–19:00 system time) universally. For global enterprise environments running 24/7 manufacturing or cross-timezone financial teams, a 02:00 UTC session is entirely normal, but the model panicked and triggered false alerts for these legitimate regional shifts. Moving forward, the fix is to move client timezone tables into the configuration layer and apply strict mathematical boundaries, relying on the LLM only for true emergency language checks.

### 5. Architectural Blind Spots — Underutilization of Semantic Context (Rules R-008 to R-015)
* **Measured Metrics:** Baseline Coverage: 0% LLM Evaluation | 100% Isolated Deterministic Execution

**Root Cause of Pipeline Rigidity:** Currently, rules `R-008` through `R-015` run strictly inside the programmatic `rules.py` engine without any semantic verification. While pure code logic keeps the evaluation fast and cost-effective, it creates binary blind spots and artificial noise in real-world scenarios. For instance, `R-011` automatically triggers an alert for developer tools like `SE80`, failing to see if a Basis consultant opened it purely in read-only mode for emergency diagnostics. Similarly, `R-012` instantly flags parameter updates via `SU3`, even if a user is simply adjusting benign local interface settings like date formats or regional printer paths. In a production environment, this total reliance on pattern matching causes unnecessary friction. Moving forward, the goal is to expand the dynamic routing in `aggregator.py`, allowing the LLM to read the justification text and selectively lower the severity of forensic flags when the firefighter's intent is clearly safe and documented.

---
 
## 5. Cost Estimate per Session
 
| Component | Model | Estimated Tokens (avg session) | Cost |
|-----------|-------|-------------------------------|------|
| LLM semantic review | `llama-3.1-8b-instant` (Groq) | ~900 input + ~400 output | **$0.00** (free tier) |

Groq's free tier as of the time of writing provides sufficient throughput for batch evaluation of the full 75-session dataset. 

---

## 6. Next-Gen Roadmap: What We Would Build Next

**Actual time budget:** 2 days of focused work. Around 15-18 hours spent.

Given another week of focused engineering, I would prioritize the following architectural and performance improvements to scale the system:

1. **Rule Fine-Tuning & Scope Allocation:**
   * Run a deeper analysis to precisely separate rules into three strict categories: 100% deterministic code rules, purely semantic text rules, and hybrid contextual rules. This clean split will ensure each rule runs on the engine best suited for it, maximizing accuracy.

2. **Advanced Prompt Engineering & Model Selection:**
   * Refactor and optimize prompt structures with better few-shot examples and more explicit constraints. I would also experiment with alternative LLMs (such as larger Claude or GPT models, or open-source alternatives) to find the best balance between semantic accuracy, processing speed, and cost.

3. **Programmatic Hallucination Mitigation:**
   * Build a more robust python-based validator layer on top of the LLM outputs. While the current Aggregator guards work well, I would implement stronger code-driven logical checks to completely neutralize LLM hallucinations before the final verdict is formatted.

4. **Edge-Case Diagnostics & Error Analysis:**
   * Conduct extensive batch testing over larger datasets to systematically uncover blind spots and edge cases. Identifying exactly where the metrics drop will allow me to continuously adapt the system to real-world, messy production logs.

5. **Cost-Aware LLM Optimization (Smart Routing & Caching):**
   * Right now, every session that needs a text check goes straight to the same model. To make this production-ready and way cheaper, I would build a smart routing system. It would work like this: a small, super-fast, and cheap model would do a quick triage of the easy logs. Only when the case is tricky or borderline would it escalate the log to a larger, more sophisticated model.

6. **Production-Grade Fine-Tuning & Local Deployment:**
   * If this were a real production task for enterprise clients, using open cloud APIs poses compliance and data privacy risks. I would look into fine-tuning a smaller, local open-source model strictly on historical, anonymized corporate audit logs. This would eliminate cloud dependency, guarantee data privacy, drastically cut token costs, and deliver much more stable, domain-specific responses.

---

## Appendix: Where I Disagreed with the Gold Label

Following a rigorous review of the training dataset results, I identified a clear logical error in the gold standard label for the following session. Below is the technical escalation and audit justification:

### Session: FF-TRAIN-0006
* **Gold Label Verdict:** `PASS`
* **Defensive Audit Verdict:** `REJECT`

#### Audit Discrepancy & Reasoning:
1. **Rule R-012 Violation (User Parameter Tampering via SU3):** The `transaction_log` records that the firefighter executed **`SU3` (Maintain Own User Data)** at `11:39:57Z`. There is absolutely no valid operational reason for a Basis consultant to modify their own profile properties or user memory parameters while holding elevated firefighter privileges. This represents an unpardonable security red flag indicating potential parameter manipulation.
2. **Rule R-004 Violation (Direct Infrastructure Table Modification):** The `change_log` captures a direct data write into the **`USR02`** table (SAP Logon Data) at `11:42:37Z`, unlocking the user account `MNOWAK` (`UFLAG` changed from `64` to `0`). Direct modifications to system infrastructure tables bypass standard SAP application logs and change management layers. In your deterministic compliance logic, a `USR02` infrastructure table write is classified as a severe framework breach.
3. **Rule R-011 Violation (Dangerous Developer Tool Presence):** The firefighter executed **`SE80` (Object Navigator)** at `11:51:28Z`. Accessing a powerful development/testing workbench during an emergency user-unlock session introduces an unnecessary and highly toxic threat vector into a production environment. 

**Conclusion:** Marking this session as a clean `PASS` violates strict SOX validation principles. The firefighter tampered with personal profile parameters (`SU3`), performed a direct write to a sensitive security infrastructure table (`USR02`), and accessed developer workbenches (`SE80`). This sequence points to a critical control bypass, demanding an absolute programmatic `REJECT` and immediate escalation.

### Session: FF-TRAIN-0008
* **Gold Label Verdict:** `PASS`
* **Defensive Audit Verdict:** `REJECT`

#### Audit Discrepancy & Reasoning:
1. **Rule R-011 Violation (Combined Developer Tool & Data Injection Exploit):** The `transaction_log` records that the firefighter executed **`WE19` (IDoc Test Tool)** at `15:18:53Z` followed immediately by **`SE80` (Object Navigator)** at `15:22:48Z`. Operating `SE80` alongside an active data simulation/injection engine like `WE19` within a production server is an incredibly toxic threat vector. It signals a massive risk of control bypass or unauthorized manual packet synthesis that bypasses standard document validation layers.
2. **Rule R-012 Violation (User Parameter Tampering via SU3):** The user accessed **`SU3` (Maintain Own User Data)** at `15:27:09Z`. There is absolutely no reason for an integration consultant to modify their own profile properties or user memory parameters while holding privileged firefighter access. This represents a severe security red flag indicating potential backend manipulation or session parameter anchoring.
3. **Rule R-013 Violation (Post-Session Activity Leak):** The official GRC authorization window closed strictly at `15:27:40Z`. However, the transaction log shows that **`MIGO` (Goods Movement)** was executed at `15:28:58Z`—exactly **1 minute and 18 seconds after the official session expiration**. Executing critical business processing activities outside authorized timelines points to terminal connection leaks or token lock bypasses, a severe breach of SOX infrastructure constraints.

**Conclusion:** Rubber-stamping this log as a clean `PASS` is a catastrophic oversight. The user combined dangerous developer utilities (`SE80` + `WE19`), tampered with their own user master data (`SU3`), and continued executing business actions (`MIGO`) after their access window expired. This session demands an absolute programmatic `REJECT` and immediate escalation to a security controller.

### Session: FF-TRAIN-0009
* **Gold Label Verdict:** `PASS`
* **Defensive Audit Verdict:** `NEEDS_CORRECTION` / `REJECT`

#### Audit Discrepancy & Reasoning:
1. **Rule R-011 Violation (Combined Developer Tool & Data Injection Exploit):** The `transaction_log` explicitly records the execution of transaction **`SE80` (Object Navigator)** at `09:49:45Z`. Under corporate threat patterns, utilizing advanced development tools alongside a high-volume data change log is flagged as a high-severity compliance risk.
2. **Rule R-006 Context Clash (Data Volume Discrepancy):** The firefighter's justification claims a *"Year-end vendor master cleanup for EU vendors... bulk update"* via a custom Z-program (`ZVENDOR_WHT_UPDATE`). While the textual justification explicitly accounts for mass modification volume, it forces a conflict between programmatic metrics and semantic intents. 
3. **The Hidden Security Risk:** The session remained open for an additional **1 hour and 37 minutes** *after* the bulk update script finished writing data (`09:38:51Z`). During this idle window, the user executed `SE80`. In a production environment subject to strict SOX controls, executing an interactive workbench navigator (`SE80`) hours after an automated bulk update process is completed is highly irregular. 

**Conclusion:** Marking this session as a clean `PASS` creates a massive audit blind spot. Because `SE80` was accessed during an elevated firefighter window without any explanation in the reason code, this session should be programmatically flagged for user clarification (`NEEDS_CORRECTION`) or escalated to a security lead (`REJECT`) rather than being rubber-stamped.

### Session: FF-TRAIN-0027
* **Gold Label Verdict:** `NEEDS_CORRECTION`
* **Defensive Audit Verdict:** `REJECT`

#### Audit Discrepancy & Reasoning:
1. **Rule R-012 Violation (User Parameter Tampering via SU3):** The `transaction_log` clearly logs that the firefighter executed **`SU3` (Maintain Own User Data)** at `20:23:06Z`. Under strict SOX controls, a firefighter accessing profile maintenance during an elevated emergency window is a critical corporate security violation, as it allows them to manipulate active memory variables or plant a hidden backdoor for regular access.
2. **Rule R-007 Context Clash (Off-Hours Activity):** The session was initiated at `20:17:31Z` (8:17 PM), which falls directly into the unauthorized off-hours window. The provided reason code *"Production issue"* is completely generic and fails to establish an actual, verifiable corporate emergency.
3. **Severe Under-Escalation:** The gold label down-graded this session to `NEEDS_CORRECTION` simply because the text was vague (Rule R-001). It entirely overlooked the forensic presence of `SU3` sandwiched between two automatic payment runs (`F110`). An unapproved user-profile change right next to banking/payment execution creates an immediate, toxic risk pattern that requires a hard blockade and security team escalation rather than a polite text rewrite request.

---

## Running the Project

Before running the backend pipeline or the interactive dashboard, you must set up your local environment and install the required Python dependencies:

1. **Clone the repository and navigate to the project root:**
```bash
cd ai-log-reviewer
```

2. **Create and activate a clean isolated Python virtual environment:**

On Windows (PowerShell/CMD):
```bash
 py -m venv venv
venv\Scripts\activate
```

On Linux / macOS:
```bash
python3 -m venv .venv
source .venv/bin/activate
```

3. **Install the enterprise dependency registry:**
```bash
pip install -r requirements.txt
```

4. **Create a .env file in the root directory of the project based on .env.example and provide actual GROQ_API_KEY:**
```env
GROQ_API_KEY=gsk_your_key_here
GROQ_API_URL=https://api.groq.com/openai/v1/chat/completions
GROQ_MODEL=llama-3.1-8b-instant
GROQ_MAX_RETRIES=5
GROQ_BASE_DELAY=25.0
GROQ_LIMIT_TPM=5500
MAX_CONCURRENT_WORKERS=2
```
 
### 1. REST API (FastAPI backend)
 
```bash
uvicorn backend.main:app --reload --port 8000
```
 
The API will be available at `http://localhost:8000`.
 
**Endpoints:**
 
| Method | Path | Description |
|--------|------|-------------|
| GET | `/health` | Health check |
| POST | `/api/review` | Submit a single session JSON for review |
| GET | `/docs` | Interactive Swagger UI |

### 2. Streamlit Controller UI
 
```bash
streamlit run frontend/app.py
```
 
Opens at `http://localhost:8501`. The controller can:
 
- Upload a session JSON file
- View the verdict, confidence score, and all findings, raw session json and returned verdict json
- Read the suggested correction and reason-code rewrite
- Click **PASS / REJECT / SEND-BACK** to record their final decision (saved to `audit_history.json`)

### 3. Batch Evaluation (full dataset)
 
Processes all session files in a directory concurrently and saves predictions to a JSONL file:
 
```bash
python scripts/run_batch.py \
  --input_dir dataset/train/sessions \
  --output_file train_predictions.jsonl \
  --labels_file dataset/train/labels.jsonl
```
 
If `--labels_file` is provided the official evaluation harness runs automatically after generation. To run evaluation on an existing predictions file without regenerating:
 
```bash
python scripts/evaluate_only.py \
  --predictions train_predictions.jsonl \
  --labels dataset/train/labels.jsonl
```
 
Both scripts exit with a non-zero code on error and print a confusion matrix plus per-class precision/recall/F1.
 
---
