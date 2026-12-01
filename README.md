<p align="center">
  <img src="docs/banner.png" alt="Secure Local Document Q&amp;A Engine: private question answering over your own documents, fully on your machine" width="100%">
</p>

<p align="center">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white">
  <img alt="Ollama" src="https://img.shields.io/badge/Ollama-local%20LLM-000000?logo=ollama&logoColor=white">
  <img alt="ChromaDB" src="https://img.shields.io/badge/ChromaDB-vector%20store-FF6F00">
  <img alt="Docker" src="https://img.shields.io/badge/Docker-ready-2496ED?logo=docker&logoColor=white">
  <img alt="Offline" src="https://img.shields.io/badge/Works-offline-2EA043">
  <img alt="AES-256-GCM" src="https://img.shields.io/badge/Encryption-AES--256--GCM-8957E5">
  <br/>
  <img alt="Last commit" src="https://img.shields.io/github/last-commit/kushkap2005/secure-local-doc-qa?color=6f8cff">
  <img alt="Commits" src="https://img.shields.io/github/commit-activity/t/kushkap2005/secure-local-doc-qa?label=commits&color=a66bff">
  <img alt="Top language" src="https://img.shields.io/github/languages/top/kushkap2005/secure-local-doc-qa?color=3776AB">
  <img alt="Repo size" src="https://img.shields.io/github/repo-size/kushkap2005/secure-local-doc-qa?color=2EA043">
</p>

<p align="center">
  <a href="docs/screenshot.png">Screenshot</a> ·
  <a href="#features">Features</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#design-decisions">Design decisions</a> ·
  <a href="#security">Security</a> ·
  <a href="#benchmark-qwen-25-7b-vs-llama-31-8b">Benchmark</a> ·
  <a href="#run-with-docker">Setup</a> ·
  <a href="#limitations-and-next-steps">Limitations</a>
</p>

> [!NOTE]
> After setup, the app works with the internet switched off. This is tested and recorded in [`docs/offline_proof.txt`](docs/offline_proof.txt).

## Why this project

Many organisations can't paste confidential documents, such as contracts, HR files or internal reports, into cloud AI tools, because the text would leave their control. This project answers questions over such documents entirely on the user's own machine: the language model runs locally through Ollama, document text is encrypted at rest, and each user only searches the documents their role allows. An evaluation set measures how well it answers and how reliably it refuses when the documents don't contain the answer.

## Features

| | |
|---|---|
| **Upload and ask** | PDF, Word, Excel, PowerPoint, HTML, CSV, TXT and Markdown, up to 100 MB each. Answers stream in and cite their sources, for example `[Source 1: report.pdf, page 4]`. |
| **Says when it doesn't know** | If the documents don't contain the answer, it replies "I couldn't find this in the provided documents." instead of guessing. |
| **Reads scans and diagrams** | Scanned pages go through OCR (Tesseract). Pages with diagrams are described by a local vision model, so their content can be searched. |
| **Understands forms** | Admit cards and application forms are split into label/value fields, so "what is the roll number?" or "what are the details?" find the right value. |
| **Role-based access** | Each upload gets a lowest role that may see it (Guest, Staff or Admin). Search only looks at documents the user's role allows. Only the uploader or an Admin can delete a document. |
| **Accounts and admin** | Login with lockout after repeated failed attempts, password reset, saved chat history, an admin dashboard and an audit log. |

## Roles and permissions

Roles are ordered **Guest < Staff < Admin**, and each role can do everything the roles below it can. Every route checks the minimum role it needs.

| Action | Guest | Staff | Admin |
|---|:---:|:---:|:---:|
| Ask questions | ✅ | ✅ | ✅ |
| Documents searched | Marked Guest | Marked Guest or Staff | All |
| Upload documents | — | ✅ as Guest or Staff | ✅ at any level |
| Delete documents | — | Own uploads | Any |
| Change who can see a document | — | — | ✅ |
| Create users and change roles | — | — | ✅ |
| Dashboard, audit log, password-reset requests | — | — | ✅ |
| Clear the whole document store | — | — | ✅ |

New uploads are visible to Staff and Admin unless the uploader chooses otherwise. Nobody can mark a document above their own role.

## How it works

### Answering a question

```mermaid
flowchart LR
    Q([Question]) --> R[Hybrid search<br/>vectors + BM25, merged with RRF<br/>only documents the role allows]
    R --> X[Cross-encoder rerank]
    X --> G{Refusal gate}
    G -- not relevant enough --> N([I couldn't find this])
    G -- relevant --> C[Top passages as context]
    C --> L[Local LLM via Ollama]
    L --> A([Answer with citations])

    classDef io fill:#1f6feb,stroke:#1f6feb,color:#ffffff
    classDef step fill:#30363d,stroke:#8b949e,color:#ffffff
    classDef gate fill:#9e6a03,stroke:#d29922,color:#ffffff
    classDef stop fill:#da3633,stroke:#da3633,color:#ffffff
    classDef good fill:#238636,stroke:#238636,color:#ffffff
    class Q io
    class R,X,C,L step
    class G gate
    class N stop
    class A good
```

1. **Hybrid search.** The question is matched by meaning (embeddings from `all-MiniLM-L6-v2`, cosine similarity) and by keywords (BM25). The two ranked lists are merged with Reciprocal Rank Fusion. Only documents the user's role may see are searched.
2. **Rerank.** A cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`) reads the question and each candidate passage together and scores how well they match.
3. **Refusal gate.** The app answers only if the best cosine similarity is at least 0.6 or the best rerank score is at least -2.0. Otherwise it refuses without calling the language model. The thresholds were tuned on the evaluation set (`eval/threshold_sweep.py`, `eval/threshold_analysis.py`).
4. **Answer.** Up to five passages that pass a minimum rerank score go to `qwen2.5:7b-instruct` through Ollama, which is told to answer only from them and cite them.

### Uploading a document

```mermaid
flowchart LR
    U([File]) --> H[SHA-256 of content<br/>reject exact duplicates]
    H --> E[Extract text<br/>typed text, OCR for scans,<br/>vision model for diagrams,<br/>form fields]
    E --> K[Split into chunks<br/>and embed]
    K --> S[(Encrypted ChromaDB<br/>+ role for each document)]

    classDef io fill:#1f6feb,stroke:#1f6feb,color:#ffffff
    classDef step fill:#30363d,stroke:#8b949e,color:#ffffff
    classDef store fill:#8957e5,stroke:#8957e5,color:#ffffff
    class U io
    class H,E,K step
    class S store
```

## Design decisions

| Decision | Instead of | Why |
|---|---|---|
| **Hybrid search** (vectors + BM25, merged with RRF) | Vector search only | Embeddings can miss exact terms such as names, codes and numbers; BM25 catches them. RRF merges the two rankings by position, so their different score scales don't need to be balanced. |
| **Cross-encoder rerank** | Using the search order directly | A cross-encoder reads the question and the passage together, so it judges relevance better than comparing two separate embeddings. It only runs on the few candidates from search, so it stays fast. |
| **Refusal gate before the model** | Always letting the model answer | Given weak context, a model tends to guess. Refusing when no passage is relevant enough avoids made-up answers and skips an unnecessary model call. |
| **Local model through Ollama** | A cloud model API | Documents never leave the machine, it works offline, and there is no cost per question. The trade-off is that a 7B model is weaker and slower than large cloud models. |
| **Role filter inside search** | Filtering answers afterwards | Documents a user may not see are never retrieved, so they can't leak into an answer. |
| **Document id = SHA-256 of the content** | File name or a random id | The same file uploaded twice is caught even under a different name, and ids never change. |
| **AES-256-GCM with the key from a passphrase in the environment** | Plain storage, or a key file next to the data | GCM encrypts and detects tampering in one step. Keeping the key out of the data folder means a copied disk or backup can't be read. |
| **OCR and diagram descriptions at upload, cached** | Doing them at question time | The slow work happens once per document instead of on every question. |
| **Docker, with Ollama on the host** | Ollama inside the container | The large models stay out of the image, and Ollama can use the Mac's GPU, which containers on macOS can't. |

## Security

- **Encryption at rest (AES-256-GCM).** Document text in the vector store, the stored copies of uploaded PDFs and the cached OCR/diagram text are encrypted. The key comes from `RAG_PASSPHRASE`, supplied as an environment variable (or via `RAG_PASSPHRASE_FILE`) and never written to disk by the app. Encrypted data that has been edited fails to decrypt instead of being read.
- **Login tokens** are signed with `DOCRAG_SECRET_KEY`, kept in a `.env` file that is never committed.
- **Delete means delete.** Deleting a document removes its chunks, its access setting, its stored PDF and its cached page text.
- **Duplicate detection.** A document's id is the SHA-256 hash of its content, so the same file can't be uploaded twice.
- **Prompt-injection screening.** Text such as "ignore previous instructions" is detected by `prompt_guard.py`.
- **Docker hardening.** The container runs as a normal user (not root), the port is reachable only from `127.0.0.1`, telemetry is switched off, and the search models are downloaded at build time, so the running app never needs the internet.

> [!IMPORTANT]
> There is no way to recover a lost passphrase. Without it, the encrypted documents can't be read.

## Proof that it works offline

[`docs/offline_proof.txt`](docs/offline_proof.txt) records a timed test with Wi-Fi switched off:

| Time (IST) | Check |
|---|---|
| 17:49:43 | 🔴 Wi-Fi power off, internet not reachable |
| 17:50:48 | 🟢 Question answered: the app log shows the request and the call to Ollama on the same machine |
| 17:51:03 | 🔴 Wi-Fi still off, internet still not reachable |

The same test confirmed that a request from inside the container to an outside website fails with a name-resolution error.

## Benchmark: Qwen 2.5 7B vs Llama 3.1 8B

The answering model can be swapped with the `RAG_MODEL` environment variable. Both models were scored with [RAGAS](https://docs.ragas.io) on the same 27 questions from the evaluation set (`eval/questions.csv`). Everything else was identical: same documents, same search and rerank, same judge model. Three of the 30 sampled questions were stopped by the refusal gate before reaching either model.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/benchmark-dark.png">
    <img src="docs/benchmark-light.png" alt="Bar chart of RAGAS scores. Faithfulness: Qwen 0.900, Llama 0.890. Answer relevancy: Qwen 0.737, Llama 0.703. Context precision: Qwen 0.929, Llama 0.948. Context recall: both 0.981." width="820">
  </picture>
</p>

| Metric (max 1.0) | Qwen 2.5 7B | Llama 3.1 8B | Depends on |
|---|:---:|:---:|---|
| Faithfulness | **0.900** | 0.890 | Answering model |
| Answer relevancy | **0.737** | 0.703 | Answering model |
| Context precision | 0.929 | 0.948 | Search (identical in both runs) |
| Context recall | 0.981 | 0.981 | Search (identical in both runs) |

**Reading the results.** Qwen is slightly ahead on both metrics that depend on the answering model. The two search metrics should match, because search was identical. Recall does, but precision differs by 0.019, which shows the size of the judge's run-to-run noise. Qwen's lead is about that size, so the fair conclusion is that the two models perform about the same, with Qwen marginally better. Qwen stayed the default because it is at least as good and smaller.

> [!NOTE]
> The judge was also Qwen 2.5 7B, which may slightly favour Qwen's own answers. Per-question scores are in `eval/ragas_qwen.csv` and `eval/ragas_llama.csv`, and the printed summaries in `eval/bench_qwen.txt` and `eval/bench_llama.txt`.

## Requirements

- About 16 GB of RAM. Built and tested on macOS (Apple Silicon, 16 GB). The Docker setup should also work on Linux and on Windows with Docker Desktop, but hasn't been tested there.
- [Ollama](https://ollama.com), running on the host, with these models:
  ```bash
  ollama pull qwen2.5:7b-instruct   # answers questions
  ollama pull qwen2.5vl:7b          # describes diagram pages
  ```
- Docker Desktop (for the Docker setup), or Python 3.12 and Tesseract (for the native setup)
- Internet only for setup: installing libraries and downloading models

## Run with Docker

1. **Create the `.env` file** with a random signing key:
   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_urlsafe(48))"
   ```
   Paste the printed value after `DOCRAG_SECRET_KEY=` in `.env`.

2. **Build and start.** The first build downloads libraries and needs internet.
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

> [!TIP]
> **Skip typing the passphrase (macOS).** Save it once in your login Keychain, and `start.sh` reads it from there instead of asking:
> ```bash
> security add-generic-password -a "$USER" -s docrag-passphrase -w
> ```
> The command prompts for the passphrase, so it never appears on screen or in your shell history. The Keychain is encrypted with your Mac login password. The trade-off is that anyone logged into your Mac account can start the app. To go back to typing it: `security delete-generic-password -a "$USER" -s docrag-passphrase`.
>
> To run from any folder, add an alias such as `alias docrag='/path/to/repo/start.sh'` to `~/.zshrc`.

<details>
<summary><b>Without the start script</b> (Linux, Windows, or by hand)</summary>

`start.sh` is written for macOS. Elsewhere, start Ollama yourself, then:

```bash
# Linux
export RAG_PASSPHRASE='your passphrase'
docker compose up --build
```

```powershell
# Windows (PowerShell)
$env:RAG_PASSPHRASE = 'your passphrase'
docker compose up --build
```

</details>

<details>
<summary><b>Run without Docker</b></summary>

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

</details>

<details>
<summary><b>Tests and evaluation</b></summary>

| Command | What it checks |
|---|---|
| `python src/test_crypto_store.py` | Encryption at rest (`crypto_store.py`) |
| `python src/test_form_fields.py` | Form label/value detection (35 checks) |
| `python eval/form_check.py` | End to end on a made-up admit card: single-field questions, overview questions, and unrelated questions that must be refused |
| `python eval/ragas_eval.py --out results.csv` | RAGAS scores for the current answering model |
| `RAG_MODEL=llama3.1:8b python eval/ragas_eval.py --out results.csv` | The same, with a different model |
| `python eval/retrieval_eval.py` | Retrieval quality on the evaluation set |

The evaluation scripts need `RAG_PASSPHRASE` set, because they read the encrypted store.

</details>

<details>
<summary><b>Project layout</b></summary>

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
docs/                Offline proof, screenshot and README images
start.sh             Starts and stops the app in Docker with one command
```

</details>

## Limitations and next steps

| Limitation | Why | Possible next step |
|---|---|---|
| **Slow first upload of diagram-heavy PDFs.** A 22-page textbook chapter with 16 diagram pages took about 5 minutes; text PDFs take seconds. | The local vision model needs about 10-25 s per diagram page. Deleting a document also deletes its cached page text (on purpose), so a re-upload repeats the work. | Index the typed text first so the document is searchable at once, and describe diagrams in the background. |
| **One upload is processed at a time.** | A lock keeps the store consistent while a document is written. | Hold the lock only for the duplicate check and the final write, and read files in parallel. |
| **No follow-up questions.** "What about the second one?" isn't understood. | Every question is answered on its own. | Rewrite the question using the previous turn before searching. |
| **Broad questions** like "what is this document about?" are often refused. | No single passage matches them well enough to pass the refusal gate. | Store a short summary passage for each document at upload. |
| **Forms and tables.** Forms are detected only when the label is left of the value; tables are read as flat text. | Form detection uses a simple layout rule and a hand-written synonym list. | Support labels above values, and keep tables as rows and columns. |
| **Page preview for PDFs only.** | Originals of other file types aren't stored. | Show the stored source passage for other file types. |
| **Not everything is protected.** The embedding vectors and the audit log are unencrypted, the passphrase is visible to `docker inspect`, and CORS allows all origins. | ChromaDB needs plain vectors to search. The port is bound to localhost, which limits the CORS risk. | Use an encrypted disk volume, Docker secrets via `RAG_PASSPHRASE_FILE`, and restrict CORS to the app's own address. |

## Tech stack

<p align="center">
  <img src="https://skillicons.dev/icons?i=python,fastapi,pytorch,docker,js,html,css&theme=dark" alt="Python, FastAPI, PyTorch, Docker, JavaScript, HTML, CSS">
</p>

Python 3.12 · FastAPI · LangChain · ChromaDB · sentence-transformers · Ollama (Qwen 2.5 7B Instruct, Qwen 2.5 VL 7B) · PyMuPDF · Tesseract · RAGAS · Docker · HTML/CSS/JavaScript with pdf.js
