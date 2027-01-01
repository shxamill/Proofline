# Limitations

Proofline reduces unsupported answers. It does not make them impossible.

**The AI**

- The Verifier can be wrong. It is the same model as the Researcher, so the two may share a blind spot.
- "Supported" means the sources say so. It does not mean the sources are right.
- "Not found" means Proofline did not find it. It may still be there, in other words or in a part that
  could not be read.
- Accuracy was measured on only 16 questions with one small open model. There, a simple search followed by
  one answer [did better](evaluation.md#results-with-a-small-open-model) than the full workflow. It has
  never been run with Gemini.
- A conflict between sources can be missed. This happened in one of two such questions.
- An instruction planted in a document can be mistaken for a source that disagrees. This happened too.

**Search**

- It matches words, not meanings. The agents try different words, but nothing guarantees they hit the
  right one. Adding local embeddings would be the next improvement.
- Related word forms count as the same word, so "registered users" also finds CPU *registers*.

**Sources**

- Scanned PDFs are not read, because there is no OCR. Tables and unusual layouts may be read in an odd
  order. Page numbers are positions in the file, not the numbers printed on the page.
- A quote that runs over a page break is rejected.
- Only public GitHub repositories work, and binary files, lock files, dependencies, minified code and
  files over 300 KB are skipped. Proofline shows how many.
- Web pages that need JavaScript cannot be read, and only the given page is read, not the ones it links
  to.

**The application**

- One user, one computer, one investigation at a time.
- A running investigation cannot be paused. Closing Proofline ends it.
