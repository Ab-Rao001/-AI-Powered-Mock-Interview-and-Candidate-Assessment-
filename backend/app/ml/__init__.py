"""Local machine-learning models.

- ``embedder``: the pretrained sentence-embedding model (all-MiniLM-L6-v2, ONNX, CPU).
- ``features``: feature extraction shared by training (``ml/train_models.py``) and inference,
  so the app computes exactly the features the models were trained on.
- ``models``: loads the trained scikit-learn models from ``artifacts/`` and exposes predictions.

Every function returns ``None`` when a model is unavailable, and callers fall back to the
LLM (if configured) or the rule-based logic.
"""
