# How Proofline works

```mermaid
flowchart TD
    UI[Streamlit screen] <--> API[FastAPI backend]
    API --> O[Orchestrator]
    O --> P[Planner]
    P --> R[Researcher: collect]
    R <--> T[Read-only tools]
    T <--> DB[(SQLite + FTS5)]
    R --> W[Researcher: write claims]
    W --> C{Python: is every quote real?}
    C -- no --> X[Rejected]
    C -- yes --> V[Verifier + fresh search]
    V --> D{Python: verdict}
    D -- gaps left, first round --> R
    D --> Report
    PDF[PDF, GitHub, web] --> I[Readers and chunker] --> DB
```

| Folder | Job |
| --- | --- |
| `ingestion/` | Turn PDFs, repositories and web pages into named sections; cut them into chunks |
| `retrieval/` | Store chunks and search them |
| `verification/` | Check quotes, and decide what happens to each claim |
| `agents/` | The three roles, the orchestrator that runs them, and the limits |
| `tools/` | The three things the Researcher is able to do |
| `database/` | Sources, investigations, evidence, claims and events |
| `app/` | The backend and the screen |
| `evaluations/` | Test questions, metrics and saved results |

## From source to evidence

Every source becomes a list of **sections**: a PDF page, a repository file or a web page. Sections
are cut into overlapping **chunks** for searching. A chunk is always an exact slice of its section,
and citations are checked against the section, so changing how chunks are made can never affect
whether a citation is valid.

Each source has a **version**: the SHA-256 of a PDF or web text, or the Git commit of a repository.
Links in reports point to that commit, so they still show the cited line after the project changes.

When a passage is collected, Python gives it a number such as E3. The model can only refer to these
numbers. It cannot create one.

## Search

SQLite's FTS5 ranks chunks with **BM25**: more of the question's words, rarer words and shorter
chunks score higher. It is free, local and explainable. Two additions help it with real sources: words
broken across lines (`com-` / `pile`) are also indexed joined, and names such as `verifyPayment` are
also indexed as separate words. These are search aids only and are never shown as evidence.

## Decisions worth explaining

**Python decides, the model proposes.** Whether a quote exists is a fact, so code checks it. Whether a
quote supports a claim needs judgement, so a model does that. The final verdict is a short function,
`overall_verdict`, that you can read and test.

**Everything fails closed.** A missing, unclear or contradictory verdict rejects the claim. A conflict
the Verifier reports without a real quote is not shown as a conflict.

**Collecting and writing are separate steps.** While collecting, the Researcher has tools and its words
are ignored. While writing, it has the evidence but no tools. Hitting the tool limit therefore never
costs the answer.

**True is not the same as relevant.** The Verifier also judges whether the surviving claims answer the
question. If not, the verdict is "not found", even when every claim is true.

**There is no report-writing agent.** The plan was to have one. It was left out because it would sit
after the checks, where anything it adds goes unchecked.

**Claims are not extracted from an answer afterwards.** The Researcher writes separate claims from the
start, which avoids a step that could itself make mistakes.

**Limits are in code, not in prompts.** Two rounds, 18 model calls, 5 research turns per round, 60,000
characters of evidence, 16,000 tokens per reply and 300 seconds. When one is reached, what was already verified is kept and the
report says why it stopped. See `Limits` in `agents/casebook.py`.

**One investigation runs at a time.** Free quotas are counted per minute, so running several at once
would mostly produce refusals.
