# Host a ClauseLens document workspace on Railway

The hosted mode lets an invited user upload PDFs, Word documents, and plain text. They can ask questions over all files or one selected file. Answers link to excerpts labeled with the filename and page, paragraph, or line. The existing CUAD API and evaluation commands use their original entry points.

## Deploy

1. Connect the repository and branch containing this feature to a new Railway service. Leave the root directory at the repository root so Railway uses the checked-in Dockerfile.
2. Attach a persistent volume to the service at `/data`. The startup script uses the volume mount path for the SQLite index. Run a single replica with this local index.
3. Set `CLAUSELENS_PUBLIC_ACCESS=1` to open the site without sign-in. For an invite-only site, leave public access disabled and set `CLAUSELENS_ACCESS_CODE` to a strong, randomly generated ASCII password. Invited users sign in as `clauselens`.
4. For generated answers, set `GEMINI_API_KEY` and `GEMINI_MODEL` to a model enabled for your account. Alternatively set `GENERATOR=openai`, `OPENAI_BASE_URL`, `OPENAI_MODEL`, and `OPENAI_API_KEY` for an OpenAI-compatible provider. Keep provider keys in the host's variables.
5. Deploy and generate a Railway public HTTPS domain for the service. Confirm that `/api/health` returns HTTP 200 before sharing the link and the access password with invited users.
6. Sign in, upload a small document with a known answer, and ask for that fact. Check the cited excerpt. Upload an editable PDF or Word template and check the downloaded copy. Open the site in a private window and confirm that the previous browser's files are absent.

## Fill a form

1. Upload the sources that contain the values. Use the document picker to choose one source or all of them.
2. Under **Fill a PDF or Word template**, choose an unsigned PDF with editable text fields or a Word file with placeholders such as `{{ full_name }}` in its body or tables. Use descriptive field names. A template can contain up to 25 fields.
3. Review the downloaded copy before use. Existing PDF field values are preserved. Fields with insufficient evidence stay unfilled. Scanned or flattened PDFs can be searched as sources and need editable fields before they can be filled.

## Workspace behavior

- Browser sessions have separate document collections. Each collection is tied to that browser's workspace cookie, including when public access is enabled.
- Uploads support up to 20 documents per browser and 10 MB per file. PDFs may contain up to 100 pages, including up to 10 scanned pages. The Docker image includes English Tesseract OCR. Word files use `.docx` and text files use UTF-8 `.txt`. A 200-document limit applies across the deployment.
- ClauseLens holds the original upload in memory during extraction. It stores extracted sections, indexed excerpts, and page metadata in SQLite on the Railway volume.
- Use **Remove** in **Your documents** to delete the document's extracted text and index entries from the active database. The workspace hides documents after 30 days and purges expired entries at startup, on uploads, and hourly while the service runs. Railway backups, if configured, follow the host's backup retention.
- Generated answers and form filling share limits of 12 model requests per workspace per hour and 100 site-wide per UTC day. Search and excerpts remain available when generation reaches a limit.
- New uploads are checked against the extracted source section before an excerpt can support generation. Quoted answer text must appear in a cited excerpt. Re-upload older documents to enable verified answers. These checks confirm text provenance, while interpretation still needs review.
- Retrieval uses full-text ranking over the uploaded excerpts. Matching excerpts may be sent to the configured model provider. If generation is unavailable, the site can still show those excerpts.
