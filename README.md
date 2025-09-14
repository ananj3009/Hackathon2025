# KustoGPT: AI-Powered Log Auditor

🏆 *A prototype built during a 3-day internal hackathon (September 2025).*

KustoGPT is an intelligent web application designed to revolutionize workload failure analysis. It acts as an AI-powered auditor that connects to multiple Kusto databases, audits logs and metrics for a specific run, detects the true failure cause even when high-level statuses are misleading, and provides expert-level diagnostics and actionable solutions in plain English.

---

### The Problem

In complex, distributed cloud systems, debugging a failed workload is a significant challenge:
* **Siloed Data:** Logs, traces, and metrics are often scattered across dozens of tables in different Kusto databases.
* **Misleading Statuses:** A top-level run status might report "Completed," while a critical underlying error has occurred in a different system, leading to silent or "deceptive" failures.
* **Slow Root Cause Analysis:** Engineers spend valuable time manually writing complex Kusto queries, joining tables, and correlating data to find the single log entry that explains why something failed.

### The Solution

KustoGPT solves this by acting as an intelligent agent that automates the entire auditing and diagnosis process. Given a single `CorrelationId`, the application will:
1.  **Audit:** Run a powerful Kusto query across all relevant tables to find any signal of failure, such as an error-level log, a failed scenario result, or a performance metric that has breached its threshold.
2.  **Retrieve:** Use the detected error message to perform a semantic search against a custom-built knowledge base of troubleshooting documents using **Azure AI Search**.
3.  **Generate:** Feed the original error and the retrieved documentation to a powerful Large Language Model (**Azure OpenAI's GPT-4o**) to generate a clear, context-aware, and actionable solution.

<br/>

<video src="https://github.gatech.edu/ajha338/hack2025/blob/main/KustoGPT.mp4" controls="controls">
</video>

<br/>

<br/>

[![Download Presentation](https://img.shields.io/badge/Download-Presentation-orange)](./KustoGPT.pptx)

<br/>

This **Retrieval-Augmented Generation (RAG)** pipeline ensures that the AI's suggestions are not just generic, but are grounded in the specific documentation and best practices for our systems.

### Key Features

* **Deceptive Failure Detection:** Successfully identifies failures even when high-level status tables report success.
* **Context-Aware Diagnosis:** Can distinguish between **Application Layer** failures (e.g., `TimeoutException`) and **Infrastructure Layer** failures (e.g., `OOMKilled`) to provide more relevant solutions.
* **AI-Generated Solutions:** Leverages the power of GPT-4o to provide structured, expert-level advice in three parts: Diagnosis, Likely Cause, and Suggested Actions.
* **Custom Knowledge Base:** The AI's knowledge is grounded in a custom set of troubleshooting documents, indexed by Azure AI Search, making it adaptable and specific to our internal services.
* **Interactive Web UI:** A simple and clean user interface built with Streamlit for rapid prototyping and ease of use.

### Technology Stack

* **Cloud Platform:** Microsoft Azure
* **Data Store:** Azure Data Explorer (Kusto)
* **AI Services:**
    * Azure OpenAI (GPT-4o)
    * Azure AI Search
* **Language & Framework:** Python, Streamlit
* **Environment Management:** Conda

---

## Getting Started

### Prerequisites
* Python 3.9+
* Miniconda or Anaconda
* An active Azure Subscription with permissions to create and use Kusto, AI Search, and OpenAI resources.
* Azure CLI
* Git

### 1. Clone the Repository
```bash
git clone <your-repo-url>
cd <your-repo-folder>
```

### 2. Setup the Environment
```bash
# Create the conda environment
conda create --name kustogpt-env python=3.9

# Activate the environment
conda activate kustogpt-env

# Install dependencies from the requirements file
pip install -r requirements.txt
```

### 3. Configure Environment Variables
Create a file named ```.env``` in the root of the project. Copy the content below and fill in the values for your specific Azure resources.

```env
# .env file

KUSTO_CLUSTER_URI="https://<your-cluster>.kusto.windows.net"
KUSTO_DATABASE_NAME="<your-database>"
AZURE_TENANT_ID="<your-tenant-id>"

AZURE_AI_SEARCH_ENDPOINT="https://<your-search-service>.search.windows.net"
AZURE_AI_SEARCH_KEY="<your-search-service-key>"
AZURE_AI_SEARCH_INDEX_NAME="<your-search-index-name>"

AZURE_OPENAI_ENDPOINT="https://<your-openai-service>[.openai.azure.com/](https://.openai.azure.com/)"
AZURE_OPENAI_KEY="<your-openai-service-key>"
AZURE_OPENAI_DEPLOYMENT_NAME="<your-model-deployment-name>"
```

## Usage

1. Make sure your Conda environment is active:
    ```bash
    conda activate kustogpt-env
    ```

2. Log in to Azure through your terminal. This is required for the application to authenticate to Kusto.
    ```bash
    az login --use-device-code
    ```

3. Launch the Streamlit application:
    ```bash
    streamlit run app.py
    ```

4. A new tab will open in your browser with the application running.

5. Enter a `CorrelationId` from your Kusto data (or select a sample from the dropdown) and click "Diagnose Run" to see the AI analysis.

---

*Built by Ananya Jha (SDE, Microsoft IDC)*