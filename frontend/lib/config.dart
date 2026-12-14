import 'package:flutter/foundation.dart';

class AppConfig {
  static String get baseUrl {
    if (kIsWeb) return "http://localhost:8080";
    if (defaultTargetPlatform == TargetPlatform.android) {
      return "http://10.0.2.2:8080"; // Android emulator -> your PC
    }
    return "http://localhost:8080";
  }

// Keep this list identical to ALLOWED_MODELS in config.py.
  static const List<String> models = [
    "openai/gpt-oss-120b",
    "openai/gpt-oss-20b",
    "openai/gpt-oss-safeguard-20b",
    "qwen/qwen3.8-27b",
    "allam-2-7b",
  ];

  static const String defaultModel = "openai/gpt-oss-120b";

  static const int maxUploadBytes = 10 * 1024 * 1024; // matches the backend
}