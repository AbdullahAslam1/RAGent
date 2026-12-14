# RAGent Flutter client

Start the backend from the repository root:

```powershell
uv sync
uv run --project . --directory src/ragent python app.py
```

In another terminal, run the client:

```powershell
Set-Location frontend
flutter pub get
flutter run -d chrome
```

The Android emulator connects to the backend at `10.0.2.2:8080`. Web and
desktop targets use `localhost:8080`. Run `flutter analyze` and `flutter test`
from this directory to validate the client.
