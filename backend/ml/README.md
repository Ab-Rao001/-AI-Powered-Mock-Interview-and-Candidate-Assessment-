# InterviewAI models

The backend runs four trained or pretrained models locally on the CPU. No API key is needed and nothing leaves the server. Each model is optional: if one is unavailable, the app falls back to the LLM (when configured) or to the rule-based logic, and labels the result accordingly.

| Task | Model | Where it is used |
| --- | --- | --- |
| Sentence embeddings | `sentence-transformers/all-MiniLM-L6-v2` (pretrained, ONNX via fastembed, 384 dimensions, ~90 MB) | Everything below, plus semantic question ranking, duplicate-question removal and hybrid (BM25 + embedding) retrieval of study material |
| Answer scoring | Gradient-boosted trees on 10 answer/reference features, trained on SciEntsBank | `services/assessment.py`: relevance, accuracy, completeness, subject knowledge |
| Follow-up decision | Gradient-boosted trees (same features), binary, tuned threshold | `services/questions.py: follow_up` |
| CV job category | TF-IDF (50,000 uni/bigrams) + logistic regression, trained on ResumeAtlas | `services/cv_analysis.py: role_fit` |
| Requirement matching | Embedding similarity between "experience with *requirement*" and each CV line | `services/cv_analysis.py`: the matched CV line is shown verbatim as evidence |
| Study topics | Document structure first; otherwise agglomerative clustering of heading embeddings | `services/topics.py` |

Code: `app/ml/embedder.py` (embedding model), `app/ml/features.py` (features shared by training and inference), `app/ml/models.py` (loading and prediction), `ml/train_models.py` (training). Trained files: `app/ml/artifacts/*.joblib`; evaluation results: `app/ml/artifacts/metrics.json`.

## Datasets

| Dataset | Content | Licence | Source |
| --- | --- | --- | --- |
| SciEntsBank (SemEval-2013 Task 7, Dzikovska et al.) | 10,804 student answers to 197 science questions, each graded by people as correct, partially correct/incomplete, contradictory, irrelevant or non-domain | CC-BY-4.0 | [nkazi/SciEntsBank](https://huggingface.co/datasets/nkazi/SciEntsBank) |
| ResumeAtlas (Heakl et al., 2024) | 13,389 CVs labelled with 43 job categories | MIT | [ahmedheakl/resume-atlas](https://huggingface.co/datasets/ahmedheakl/resume-atlas), [paper](https://arxiv.org/abs/2406.18125) |

## Results (held-out data)

### Answer scorer (5 classes)

Model selection used 5-fold cross-validation **grouped by question**, so validation answers always belong to questions the model had not seen. The test sets were never used for selection. Macro-F1 averages over the classes present in each test set.

| Test set | Answers | Accuracy | Macro-F1 | Majority-class baseline macro-F1 |
| --- | --- | --- | --- | --- |
| Unseen answers (known questions) | 540 | 52.0% | 0.451 | 0.121 |
| **Unseen questions** (closest to a mock interview) | 733 | 46.5% | **0.415** | 0.146 |
| Unseen domains | 4,562 | 47.5% | 0.429 | 0.118 |

Per class on unseen questions (F1): correct 0.65, irrelevant 0.42, partially correct 0.42, contradictory 0.18. The model separates good from weak answers far better than it detects contradictions.

Candidates compared (grouped-CV macro-F1): logistic regression on all 778 features 0.368 to 0.381; gradient boosting on the 10 interpretable features 0.385 to **0.397 (chosen)**.

### Follow-up decision (binary: answer not fully correct)

| Test set | Accuracy | Macro-F1 | Precision of "ask a follow-up" | Recall |
| --- | --- | --- | --- | --- |
| Unseen answers | 71.7% | 0.708 | 0.74 | 0.78 |
| **Unseen questions** | 70.9% | **0.703** | 0.77 | 0.72 |
| Unseen domains | 67.0% | 0.668 | 0.75 | 0.65 |

### CV job-category classifier (43 classes)

1,304 exact duplicate CVs were removed before splitting, so copies cannot appear in both training and test data. Stratified 80/20 split, regularisation chosen on a validation split of the training data.

| Test CVs | Accuracy | Top-3 accuracy | Macro-F1 | Majority-class baseline accuracy |
| --- | --- | --- | --- | --- |
| 2,417 | 81.4% | 93.4% | 0.813 | 3.2% |

The weakest categories are broad ones that overlap with others: Management (F1 0.43), BPO (0.61), Designing (0.66). The strongest are DevOps (0.98), Network Security Engineer (0.94) and Mechanical Engineer (0.94).

## Limitations

- **Domain shift.** The answer models learned from school science answers compared with a full reference answer. In the app they compare interview answers with a question's key points. They transfer to knowledge questions with clear key points; they are weaker for behavioural and opinion questions. Answers to questions without key points are scored by the LLM or rules instead.
- **Rubric mapping.** The model predicts a label distribution; the mapping from those probabilities to the four content criteria (in `services/assessment.py: model_scores`) is a design decision, not something learned. Clarity and communication are measured from the writing (sentence length, structure, filler words), not by a model.
- **CV categories** describe which field a CV reads like, not its quality. Government roles have no category in ResumeAtlas, so no role-fit percentage is shown for them.
- **ResumeAtlas text was preprocessed** (lowercase, punctuation removed); uploaded CVs are normalised the same way (`features.prepare_cv_text`), but layout differences between real CVs and the dataset remain.
- **Similarity thresholds** (0.3 for CV requirement evidence, 0.35 for key-point coverage, 0.88 for duplicate questions) were calibrated by hand on small examples, not learned.
- **English only.** Urdu answers or CVs are not supported by these models.

## Reproducing the training

From the `backend` folder, with the virtual environment active:

1. Download the data into `ml/data/` (git-ignored):
   - Or run `python ml/fetch_data.py`, which downloads all of them (and the Wikipedia syllabus corpus used for fine-tuning).
   - ResumeAtlas: `ml/data/resume_atlas/train.csv` from `https://huggingface.co/datasets/ahmedheakl/resume-atlas/resolve/main/train.csv`
   - SciEntsBank: the four splits as JSON lines (`train`, `test-ua`, `test-uq`, `test-ud`) in `ml/data/scientsbank/`, each line `{"question", "reference_answer", "student_answer", "label"}`. They can be fetched from the Hugging Face dataset viewer API, e.g. `https://datasets-server.huggingface.co/rows?dataset=nkazi/SciEntsBank&config=default&split=train&offset=0&length=100` (page through `offset`).
2. `python ml/train_models.py` (about 6 minutes on a laptop CPU: ~2 for the answer models, ~4 for the CV model). It downloads the embedding model into `ml/cache/` on first run, overwrites `app/ml/artifacts/` and rewrites `metrics.json`.
3. `pytest tests/test_ml.py`

Set `ML_ENABLED=false` to switch all local models off (the test suite does this except in `test_ml.py`).

**Security:** the `.joblib` files are loaded with joblib, which can execute code. Only use files produced by this training script.

## Local language models and fine-tuning

The trained models in this folder run alongside two local language models served by Ollama: Qwen3-4B (CV analysis, questions, follow-ups, answer feedback) and Gemma 3 4B (topic grouping, report summaries), plus Whisper small for speech recognition. The QLoRA fine-tuning pipeline for Qwen3-4B (datasets built from the app's own prompts, Colab/Kaggle notebooks, evaluation against the classifiers above, GGUF export) is in [finetune/README.md](finetune/README.md).
