# Secure Local Document Q&A Engine

Ask questions about your own documents and get answers that cite the source file and page. Everything runs on your own computer: after setup it works with the internet switched off, document text is encrypted at rest, and three roles (Guest, Staff, Admin) control who can see which documents.

## What it does

- **Upload and ask.** PDF, Word, Excel, PowerPoint, HTML, CSV, TXT and Markdown files, up to 100 MB each. Answers stream in and cite their sources, for example `[Source 1: report.pdf, page 4]`. PDF pages can be previewed next to the answer.
- **Says when it doesn't know.** If the documents don't contain the answer, it replies "I couldn't find this in the provided documents." instead of guessing.
- **Reads more than typed text.** Scanned pages go through OCR (Tesseract), and pages with diagrams are described by a local vision model, so their content can be searched too.
- **Handles form-style PDFs.** Admit cards and application forms are split into label/value fields, so questions like "what is the roll number?" or "what are the details?" find the right value.
- **Role-based access.** Each upload is given a lowest role that may see it (Guest, Staff or Admin). Search only ever looks at documents the user's role allows. Only the uploader or an Admin can delete a document.
- **Accounts.** Login with lockout after repeated failed attempts, password reset, saved chat history, an admin dashboard and an audit log.

## How a question is answered

```mermaid
flowchart LR
    Q[Question] --> R[Hybrid search<br/>vectors + BM25, merged with RRF<br/>only documents the role allows]
    R --> X[Cross-encoder rerank]
    X --> G{Refusal gate}
    G -- not relevant enough --> N[I couldn't find this]
    G -- relevant --> C[Top chunks as context]
    C --> L[Local LLM via Ollama]
    L --> A[Answer with citations]
```

1. **Hybrid search.** The question is matched two ways: by meaning (embeddings from `all-MiniLM-L6-v2`, cosine similarity) and by keywords (BM25). The two ranked lists are merged with Reciprocal Rank Fusion. Only documents the user's role may see are searched.
2. **Rerank.** A cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`) reads the question and each candidate passage together and scores how well they match.
3. **Refusal gate.** The app answers only if the best cosine similarity is at least 0.6 or the best rerank score is at least -2.0. Otherwise it refuses without calling the language model. The thresholds were tuned on the evaluation set (`eval/threshold_sweep.py`, `eval/threshold_analysis.py`).
4. **Answer.** Up to five passages that pass a minimum rerank score are given to `qwen2.5:7b-instruct` (through Ollama), which is told to answer only from them and cite them.

## Security

- **Encryption at rest (AES-256-GCM).** Document text in the vector store, the stored copies of uploaded PDFs and the cached OCR/diagram text are encrypted. The key comes from `RAG_PASSPHRASE`, which is supplied as an environment variable (or via `RAG_PASSPHRASE_FILE`) and is never written to disk by the app. On macOS, `start.sh` can read it from the login Keychain so it doesn't have to be typed at every start. Encrypted data that has been edited fails to decrypt instead of being read.
- **Login tokens** are signed with `DOCRAG_SECRET_KEY`, kept in a `.env` file that is never committed.
- **Delete means delete.** Deleting a document removes its chunks, its access setting, its stored PDF and its cached page text.
- **Duplicate detection.** A document's id is the SHA-256 hash of its content, so the same file can't be uploaded twice.
- **Prompt-injection screening.** Text such as "ignore previous instructions" is detected by `prompt_guard.py`.
- **Docker hardening.** The container runs as a normal user (not root), the port is reachable only from `127.0.0.1`, telemetry is switched off, and the search models are downloaded at build time so the running app never needs the internet.

## Proof that it works offline

`docs/offline_proof.txt` records a timed test with Wi-Fi switched off:

| Time (IST) | Check |
|---|---|
| 17:49:43 | Wi-Fi power off, internet not reachable |
| 17:50:48 | Question answered: the app log shows the request and the call to Ollama on the same machine |
| 17:51:03 | Wi-Fi still off, internet still not reachable |

The same test confirmed that a request from inside the container to an outside website fails with a name-resolution error.

## Benchmark: Qwen 2.5 7B vs Llama 3.1 8B

The answering model can be swapped with the `RAG_MODEL` environment variable. Both models were scored with [RAGAS](https://docs.ragas.io) on the same 27 questions from the evaluation set (`eval/questions.csv`). Everything else was identical: same documents, same search and rerank, same judge model. Three of the 30 sampled questions were stopped by the refusal gate before reaching either model.

| Metric (max 1.0) | Qwen 2.5 7B | Llama 3.1 8B |
|---|---|---|
| Faithfulness | **0.900** | 0.890 |
| Answer relevancy | **0.737** | 0.703 |
| Context precision | 0.929 | 0.948 |
| Context recall | 0.981 | 0.981 |

**Reading the results.** Faithfulness and answer relevancy depend on the answering model, and Qwen is slightly ahead on both. Context precision and recall measure the search step, which was identical in both runs. Recall matches exactly, but precision differs by 0.019, which shows the size of the judge's run-to-run noise. Qwen's lead is about that size, so the fair conclusion is that the two models perform about the same, with Qwen marginally better. Qwen stayed the default because it is at least as good and smaller.

**Caveat.** The judge was also Qwen 2.5 7B, which may slightly favour Qwen's own answers. Per-question scores are in `eval/ragas_qwen.csv` and `eval/ragas_llama.csv`, and the printed summaries in `eval/bench_qwen.txt` and `eval/bench_llama.txt`.

## Requirements

- macOS or Linux with about 16 GB of RAM (developed on an Apple Silicon Mac with 16 GB)
- [Ollama](https://ollama.com), running on the host, with these models:
  ```bash
  ollama pull qwen2.5:7b-instruct   # answers questions
  ollama pull qwen2.5vl:7b          # describes diagram pages
  ```
- Docker Desktop (for the Docker setup), or Python 3.12 and Tesseract (for the native setup)
- Internet is needed only for setup: installing libraries and downloading models

## Run with Docker

1. **Create the `.env` file** with a random signing key:
   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Paste the printed value after `DOCRAG_SECRET_KEY=` in `.env`.

2. **Build and start** with the start script. The first build downloads libraries and needs internet.
   ```bash
   ./start.sh --build
   ```
   The script opens Docker Desktop and Ollama if they aren't running, asks for the encryption passphrase with hidden input, starts the container in the background, waits until the app answers and opens http://localhost:8000.

3. **Create the starting accounts** (first run only):
   ```bash
   docker exec -it -w /app/src secure-doc-qa python seed_users.py
   ```

4. Open **http://localhost:8000** and log in.

| Command | What it does |
|---|---|
| `./start.sh` | Start the app |
| `./start.sh --build` | Rebuild the image after code changes, then start |
| `./start.sh stop` | Stop the app |
| `docker logs -f secure-doc-qa` | Follow the app's log |

Documents, accounts and the vector store live in the Docker volume `ragdata`, so they survive restarts.

**Optional: skip typing the passphrase (macOS).** Save it once in your login Keychain, and `start.sh` reads it from there instead of asking:
```bash
security add-generic-password -a "$USER" -s docrag-passphrase -w
```
The command prompts for the passphrase, so it never appears on screen or in your shell history. The Keychain is encrypted with your Mac login password. The trade-off is that anyone logged into your Mac account can start the app. To go back to typing it, delete the entry with `security delete-generic-password -a "$USER" -s docrag-passphrase`.

To run from any folder, add an alias such as `alias docrag='/path/to/repo/start.sh'` to `~/.zshrc`.

**Without the script**, start Ollama yourself, then:
```bash
export RAG_PASSPHRASE='your passphrase'
docker compose up --build
```
`start.sh` is written for macOS. On Linux, use these manual commands.

## Run without Docker

```bash
brew install tesseract                # OCR (Linux: apt install tesseract-ocr)
python3.12 -m venv .venv
source .venv/bin/activate
pip install torch==2.13.0
grep -v '^torch==' requirements.txt > /tmp/requirements.txt && pip install -r /tmp/requirements.txt
```

`requirements.txt` pins the CPU-only build name of torch, which exists only on some platforms, so torch is installed on its own first.

Create the starting accounts once:

```bash
cd src && python seed_users.py && cd ..
```

Start the server (Ollama must be running):

```bash
export DOCRAG_SECRET_KEY='the value from your .env'
export RAG_PASSPHRASE='your passphrase'
uvicorn api:app --app-dir src --host 127.0.0.1 --port 8000
```

Then open http://localhost:8000.

## Tests and evaluation

| Command | What it checks |
|---|---|
| `python src/test_crypto_store.py` | Encryption at rest (`crypto_store.py`) |
| `python src/test_form_fields.py` | Form label/value detection (35 checks) |
| `python eval/form_check.py` | End to end on a made-up admit card: single-field questions, overview questions and unrelated questions that must be refused |
| `python eval/ragas_eval.py --out results.csv` | RAGAS scores for the current answering model |
| `RAG_MODEL=llama3.1:8b python eval/ragas_eval.py --out results.csv` | The same, with a different model |
| `python eval/retrieval_eval.py` | Retrieval quality on the evaluation set |

The evaluation scripts need `RAG_PASSPHRASE` set, because they read the encrypted store.

## Project layout

```
src/
  api.py             FastAPI app: login, upload, ask, delete, admin routes
  ingest.py          Reads files into pages and chunks
  doc_loaders.py     Loaders for Word, Excel, PowerPoint, HTML, CSV, TXT, MD
  page_reader.py     Classifies PDF pages; OCR for scans, vision model for diagrams
  form_fields.py     Finds label/value pairs on form-style pages
  vector_store.py    ChromaDB store, hybrid search, rerank, role filter
  rag_pipeline.py    Refusal gate, prompt and model call
  streaming.py       Streams answers to the browser
  crypto_store.py    AES-256-GCM encryption at rest
  auth.py, login_lockout.py, password_reset.py, account_*.py   Accounts
  audit_log.py, admin_dashboard.py, system_health.py           Admin tools
  prompt_guard.py    Prompt-injection screening
frontend/            HTML, CSS and JavaScript for the web app (pdf.js for previews)
eval/                Evaluation set, benchmark results and diagnostic scripts
docs/                Offline proof
start.sh             Starts and stops the app in Docker with one command
```

## Known limitations

- **Slow first upload of diagram-heavy PDFs.** Each diagram or scanned page that OCR can't read takes about 10-25 seconds with the local vision model. A 22-page textbook chapter with 16 such pages took about 5 minutes. Text-only PDFs take seconds. Deleting a document also deletes its cached page text, so uploading it again repeats the work.
- **One upload is processed at a time**, so a small file waits behind a large one.
- **Every question is answered on its own.** Follow-ups like "what about the second one?" don't use the previous turn.
- **Broad questions** such as "what is this document about?" often aren't answered, because no single passage matches them well enough to pass the refusal gate.
- **Form detection** assumes the label is on the left and the value on its right. Labels above values, multi-column tables and forms that are only scanned images aren't detected as forms. The synonym list for common labels is written by hand.
- **Tables** are read as flat text, so row and column structure is lost.
- **Page preview** is available for PDFs only. Originals of other file types are not stored.
- **Not everything is encrypted.** The embedding vectors and the audit log are stored unencrypted.
- **A lost passphrase can't be recovered**, and the encrypted data is then unreadable.
- **The passphrase is visible** to anyone who can run `docker inspect` on the machine. Docker secrets via `RAG_PASSPHRASE_FILE` avoid this.
- **CORS allows all origins.** The port is bound to localhost, so the risk is low, but it could be restricted.

## Tech stack

Python 3.12, FastAPI, LangChain, ChromaDB, sentence-transformers, Ollama (Qwen 2.5 7B Instruct, Qwen 2.5 VL 7B), PyMuPDF, Tesseract, RAGAS, Docker, and plain HTML/CSS/JavaScript with pdf.js.
