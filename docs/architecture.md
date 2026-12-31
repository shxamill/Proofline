# How Proofline works

```mermaid
flowchart LR
    PDF --> R[pdf_reader] -->|pages| C[chunker] -->|chunks| I[indexer]
    I --> DB[(SQLite)]
    Q[Question] --> S[search] --> H[Ranked passages]
    DB --> S
    Cite[Citation] --> V[citation_checker] --> Result[Found or rejected, with a reason]
    DB --> V
```

| Step | File | Job |
| --- | --- | --- |
| Read | `ingestion/pdf_reader.py` | Validate the PDF and extract text page by page |
| Split | `ingestion/chunker.py` | Cut pages into overlapping chunks |
| Store | `retrieval/indexer.py`, `database/database.py` | Save pages and chunks, all or nothing |
| Find | `retrieval/search.py` | Rank chunks against a question |
| Check | `verification/citation_checker.py` | Prove that a quote exists where it claims to |
| Show | `app/ui.py` | The Streamlit screen |

## Decisions worth understanding

**Citations are checked against pages, not chunks.** Chunks exist to make search work, and their
size will change as we experiment. The page text is the record of what the document said.

**A chunk is an exact slice of its page.** Nothing is reworded, so anything quoted from a search
result can be found again by the citation checker.

**The citation checker contains no AI.** Whether a quote exists is a fact, so ordinary code settles
it. It forgives differences caused by layout (line breaks, words hyphenated across lines, curly
quotation marks) and nothing else. "Authenticated users" does not match inside "unauthenticated
users".

**A real quote is not the same as support.** "Passwords are hashed" is a real quote that does not
support "passwords are encrypted". The checker says only that the quote was found. Judging support
is the future Verifier's job.

**A citation includes the file's fingerprint.** The SHA-256 hash ties it to one version of a
document. Source ids are never reused, so an old citation cannot drift to a new file.

**BM25 before embeddings.** It is free, local and explainable: you can see which words matched.
The price is that it compares words, not meanings (see below).

**Streamlit calls the Python code directly for now.** FastAPI will be added with the agents, when
investigations take long enough to need a separate process.

## Chunk size

500 tokens with 80 of overlap, counting four characters as one token. These are starting values.
They have not been tuned, and stage 8 will measure alternatives.

## Security

- Questions are reduced to plain words before they reach the search engine, and all SQL is
  parameterised.
- Document text is shown as plain text, so a PDF cannot add links or images to the page.
- File size, page count and extracted text are capped. Damaged and encrypted files are rejected.
- The app accepts connections only from your own computer, because it has no login.
- Text such as "ignore all previous instructions" is stored like any other text. This is harmless
  while there is no AI. It must be handled deliberately in stage 3.

## Known limitations

- **Search does not understand meaning.** "Sign-in" will not find "authentication".
- **Word endings can mislead it.** Search treats related forms as one word, so "registered users"
  also matches a paper about CPU *registers*. A match is a place to look, not evidence.
- **Scanned pages are not read.** There is no OCR. The app warns about pages without text.
- **Quotes that run over a page break are rejected.** Cite each page separately.
- **Tables and complex layouts** may come out in an odd reading order.
- **Repeated headers and footers** are not removed.
- **Page numbers are positions in the file**, which can differ from the number printed on the page.
