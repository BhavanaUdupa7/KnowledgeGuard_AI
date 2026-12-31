# 🛡️ KnowledgeGuard AI

### Institutional Knowledge Drift and Contradiction Detection System

## 📌 Project Overview

KnowledgeGuard AI is an AI-powered institutional knowledge management system designed to detect policy changes, knowledge drift, and contradictions across different versions of institutional documents.

The system uses semantic similarity, numerical comparison, and Natural Language Inference (NLI) to identify meaningful changes and generate alerts for human verification.

It provides a centralised document library, automated detection, document comparison, and a human review dashboard.

## ✨ Key Features

- **User Authentication:** Secure login and role-based access.
- **Document Management:** Upload and manage institutional documents.
- **Version Comparison:** Compare newer documents with existing versions.
- **Semantic Similarity:** Identify related statements across documents.
- **Numerical Drift Detection:** Detect changes in numerical values, limits, deadlines, and quantities.
- **Contradiction Detection:** Use Natural Language Inference to identify conflicting policy statements.
- **Automated Alerts:** Generate alerts for detected changes.
- **Human Review:** Allow authorised users to confirm, dismiss, or investigate alerts.
- **Audit History:** Maintain a record of review decisions.
- **Interactive Dashboard:** Visualise alerts, priorities, and review progress.

## 🧠 Detection Methodology

The system follows these main steps:

1. Upload an institutional document.
2. Extract text from the uploaded document.
3. Split the document into statements and sentences.
4. Generate semantic embeddings.
5. Compare statements using semantic similarity.
6. Perform numerical comparison for matching measurements.
7. Apply Natural Language Inference to identify textual contradictions.
8. Generate alerts for meaningful changes.
9. Allow human reviewers to verify the findings.

## 🛠️ Technologies Used

| Category | Technologies |
|---|---|
| Programming Language | Python |
| Frontend | Streamlit |
| Data Processing | Pandas, NumPy |
| Machine Learning | Scikit-learn |
| NLP | Sentence Transformers, Natural Language Inference |
| Database | SQLite |
| Visualisation | Plotly |
| Development Tools | VS Code, Jupyter Notebook, Git |

## 📂 Project Structure

```text
KnowledgeGuard_AI/
│
├── app.py
├── engine.py
├── detect.py
├── database.py
├── create_admin.py
├── set_role.py
├── check_alerts.py
├── repair_database.py
├── reset_uploads.py
│
├── src/
│
├── notebooks/
│
├── models/
│   ├── semantic_model/
│   └── nli_model/
│
├── results/
│   └── generated_alerts.csv
│
├── data/
│
├── test_documents/
│
├── requirements.txt
├── .gitignore
└── README.md
```

## ⚙️ Installation and Setup

### 1. Clone the repository

```bash
git clone YOUR_REPOSITORY_URL
```

### 2. Navigate to the project directory

```bash
cd KnowledgeGuard_AI
```

### 3. Create a virtual environment

```bash
python -m venv .venv
```

### 4. Activate the virtual environment

For Windows PowerShell:

```powershell
.venv\Scripts\activate
```

### 5. Install dependencies

```bash
pip install -r requirements.txt
```

### 6. Run the application

```bash
streamlit run app.py
```

## 🚀 Application Workflow

1. Log in using an authorised account.
2. Access the institutional document library.
3. Upload a new or updated document.
4. Run automated detection.
5. View the generated alerts.
6. Compare the older and updated document statements.
7. Review and confirm the detected changes.
8. Access the audit history to view previous decisions.

## 🎯 Applications

- Institutional policy management.
- Human Resources policy monitoring.
- Employee handbook version comparison.
- Expense and reimbursement policy monitoring.
- IT guideline consistency checking.
- Organisational knowledge management.

## 🔮 Future Enhancements

- Support for additional document formats.
- Improved semantic matching and contradiction detection.
- Advanced document version tracking.
- Integration with institutional document repositories.
- More comprehensive model evaluation.
- Automated notifications for high-priority changes.

## 🔐 Security Note

Database files, credentials, private institutional documents, and sensitive user information should not be committed to the public repository.

## 👩‍💻 Project Information

**Project:** KnowledgeGuard AI

**Domain:** Artificial Intelligence and Machine Learning

**Focus:** Natural Language Processing, Semantic Similarity, and Contradiction Detection

**Status:** Developed as an AI/ML internship project.
