# Security

Proofline is a local, single-user application. It has no login and must not be put on a public server.

| Risk | What Proofline does |
| --- | --- |
| **A document gives the AI orders** (prompt injection) | Document text is never placed in the instructions. It is wrapped in tags with a random name it cannot guess, and every agent is told to treat it as material. More importantly, the agents only have tools that read stored sources, and an invented quote is rejected by code even if the model was fooled. |
| **The model invents a source** | Evidence numbers are created by Python, and every quote is looked up in the stored text. |
| **A repository contains harmful code** | Nothing is executed, installed or written to disk. Files are read in memory from one archive. Links inside it are ignored. |
| **A web address leads inside your network** (SSRF) | The address is checked at the moment of connecting, including after redirects. Private, local and cloud-metadata addresses are refused. |
| **A huge or booby-trapped file** | Limits on file size, unpacked size, pages, files and text. |
| **Another website uses the backend through your browser** | The backend listens only on 127.0.0.1, accepts only local host names and refuses requests from other sites' pages. |
| **Text from a source or the AI attacks the screen** | It is shown as plain text or in tables, never as Markdown or HTML, so it cannot load images or add links. |
| **SQL or search syntax in a question** | All values are parameters, and questions are reduced to plain words. |
| **A leaked key** | The key is read from `.env`, which Git ignores. It is never logged. Error messages from Google are replaced with Proofline's own. |
| **Data left behind** | Deleting a source also deletes its quotes from old reports, and SQLite overwrites deleted text. |

These have tests in `tests/security`, `tests/unit` and `tests/integration/test_api.py`.

## What remains

- **Prompt injection cannot be ruled out.** A hidden instruction could still make the Researcher look
  in the wrong place or the Verifier judge badly.
  [This has been seen](evaluation.md#a-first-trial-with-a-real-model) with a small model. The damage is limited to a wrong report, because the
  agents cannot do anything else. Always open the evidence for claims that matter.
- **Passages are sent to Google** when you ask a question.
- **The timeline stores search queries**, and claims are kept in a report after their source is deleted.
  Delete the investigation too if that matters.
