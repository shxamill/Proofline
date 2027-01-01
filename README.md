# Proofline

[![CI](https://github.com/shxamill/Proofline/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shxamill/Proofline/actions/workflows/ci.yml)

**Don't just ask AI. Ask for evidence.**

Proofline is a research agent that answers questions about your PDFs, GitHub repositories and web
pages. Every claim in an answer carries an exact quote with its file and line. When the evidence is
not there, Proofline says so instead of guessing.

![Proofline answers a question, reports a conflict and declines an impossible question](docs/media/demo.gif)

*A real run with Qwen3 4B, a small open model, on a computer without a graphics card. Waiting is sped up, and
the animation plays 1.5 times faster than the [one-minute video](docs/media/demo.mp4).*

**In short:** agents propose, plain Python checks · 495 tests that need no key · a
[three-way comparison](docs/evaluation.md#results-with-a-small-open-model) that also reports where the
simple version won · [case study](docs/case-study.md)

## How it is different

A typical "chat with your documents" app searches, sends the results to a model and shows whatever
comes back. Proofline does not trust what comes back:

1. A **Planner** breaks the question into checks.
2. A **Researcher** collects passages with three read-only tools, then writes claims with quotes.
3. **Plain Python** looks up every quote in the stored source. One invented quote and the claim is
   rejected before any other model sees it.
4. A **Verifier** tries to reject what is left. It gets passages from a fresh search that the
   Researcher did not choose, so contradictions can surface.
5. **Plain Python** decides the verdict: supported, partially supported, conflicting or not found.

The report shows the verified claims word for word. No model gets to polish them, because it could
add something nobody checked. Rejected claims and every step taken stay visible.

| Sources that disagree | No answer in the sources |
| --- | --- |
| ![Two claims, 10 and 8 characters, each with its quote](docs/media/conflict.png) | ![Not found, with what could not be verified](docs/media/not-found.png) |

## Run it

You need Python 3.11 or newer and a Gemini API key from
[Google AI Studio](https://aistudio.google.com/apikey).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then put your key in .env
python -m evaluations.load_demo  # optional: a sample project to ask about
python -m app
```

Your browser opens the app. Reading sources, searching and checking citations by hand also work
without a key.

**Privacy:** sources are stored only on your computer, in `data/proofline.db`. When you ask a
question, the passages needed to answer it are sent to Google. Google may use what is sent through
unpaid API access to improve its products, so do not use confidential documents with a free key.

### Using another model

Proofline can also use a model on your own computer, so nothing leaves it. Run `pip install litellm`
and set, for example, `PROOFLINE_MODEL=ollama_chat/<model>` in `.env`. It was tried through an
OpenAI-compatible server, not with Ollama itself. Without a graphics card an investigation can take
longer than the limit of 300 seconds, which you can raise in `.env`.

## What has been measured

Search alone, on 42 questions about an [invented project](evaluations/corpus) of 24 files:

| Recall@1 | Recall@3 | Recall@5 | Recall@10 |
| --- | --- | --- | --- |
| 0.667 | 0.867 | 0.933 | 1.0 |

The collection is small, so expect lower numbers on real projects.

Three versions on the same 16 questions, with Qwen3 4B, a small open model:

| | Correct | Median time |
| --- | --- | --- |
| Model alone | 5/16 | 4.5 s |
| Model + one search | **15/16** | 44.5 s |
| Proofline | 14/16 | 167.2 s |

**With this small model, the full workflow did not beat a simple search.** It mistook a planted
instruction for a source and once gave no answer. An earlier run scored 13/16 and led to a fix. The
[case study](docs/case-study.md) explains what this may mean and what comes next. Proofline has never
been run with Gemini. To compare with your own key:

```bash
python -m evaluations.run_agents
```

See [docs/evaluation.md](docs/evaluation.md) for what it measures.

## Development

```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

The tests need no key or internet. They run the real agent framework with a scripted model that
invents quotes, loops forever and returns nonsense on purpose.

## Documentation

- [Case study](docs/case-study.md)
- [How it works](docs/architecture.md)
- [Evaluation](docs/evaluation.md)
- [Security](docs/security.md)
- [Limitations](docs/limitations.md)
- [Four demonstrations](docs/demo.md)

## Built with

Python, Google ADK, Gemini, FastAPI, Streamlit, SQLite FTS5, PyMuPDF and pytest.

PyMuPDF is licensed under the AGPL. Keep that in mind before using Proofline in a closed-source
product.
