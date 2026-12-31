# Proofline

**Evidence before answers.** An evidence-first research agent, built in stages.

Proofline would rather say "I couldn't verify that" than invent an answer, and every
answer it gives should trace back to an exact place in a source.

> **Status: foundation only.** There is no AI in Proofline yet. What works today is the
> part the AI will depend on: reading documents, finding passages and checking citations.

## What works today

- **Read PDFs** and keep every page number. Pages without readable text are reported, not hidden.
- **Search** with SQLite full-text search and BM25 ranking. It also tells you which words of
  your question appear nowhere in your documents.
- **Check a citation**: is it the right source, version and page, and is the quote really there?
- **Workspaces** keep projects apart, and deleting one removes its text from the database.

Everything runs on your computer. No API key, account or paid service is needed.

## Run it

Needs Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
streamlit run app/ui.py
```

Run the tests with `pytest`, and the style checks with `ruff check .` and `ruff format --check .`.

Your data is stored in `data/proofline.db`, which Git ignores. Set `PROOFLINE_DB` to use another
location.

## Roadmap

- [x] 1. Document reader
- [x] 2. Search engine
- [ ] 3. Gemini integration, with one agent and controlled tools
- [ ] 4. GitHub repositories as sources
- [ ] 5. Planner, Researcher and Verifier with a Python orchestrator
- [ ] 6. Evidence verification (exact citation checks are done; claim extraction, semantic review,
      conflict detection and abstention are not)
- [ ] 7. Execution timeline
- [ ] 8. Evaluation dataset, and a comparison of Gemini alone, with search, and with verification
- [ ] 9. Full interface
- [ ] 10. Portfolio release

See [how it works and what it cannot do](docs/architecture.md).
