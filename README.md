# RAGent

RAGent is a document-grounded chat application: a FastAPI/LangGraph backend
serves a Flutter client. The backend uses Gemini for chat and optional Tavily
web search.

## Requirements

- Python 3.14 and [uv](https://docs.astral.sh/uv/)
- Flutter (for the client)
- A Google AI API key

## Configure and run the backend

From the repository root in PowerShell:

```powershell
uv sync --group dev
if (!(Test-Path src\ragent\.env)) { Copy-Item .env.example src\ragent\.env }
```

Add `GOOGLE_API_KEY` to `src\ragent\.env`. Add `TAVILY_API_KEY` if you want to
enable web search. Do not overwrite an existing `.env` file.

Start the API:

```powershell
uv run --project . --directory src/ragent python app.py
```

The API listens on `http://127.0.0.1:8080`; verify it at
`http://127.0.0.1:8080/health`.

## Run the Flutter client

In a second terminal:

```powershell
Set-Location frontend
flutter pub get
flutter run -d chrome
```

The Android emulator uses `10.0.2.2:8080` to reach the backend on the host.
Other supported targets use `localhost:8080`.

## Validate

From the repository root:

```powershell
uv run --project . --directory src/ragent pytest -q
Set-Location frontend
flutter analyze
flutter test
```

See [the backend guide](src/ragent/guide.md) for architecture, configuration,
evaluation, migration, and API details.