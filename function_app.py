import logging
import json
import os
import azure.functions as func

# --- FINAL FIX: Manually load the .env file ---
from dotenv import load_dotenv
load_dotenv()
# ---------------------------------------------

from azure.kusto.data import KustoClient, KustoConnectionStringBuilder
from azure.identity import DefaultAzureCredential
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from openai import AzureOpenAI

# V2 MODEL: Initialize the Function App
app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)

# ----INITIALIZE CLIENTS----
try:
    kusto_cluster_uri = os.environ["KUSTO_CLUSTER_URI"]
    kusto_database = os.environ["KUSTO_DATABASE_NAME"]
    credential = DefaultAzureCredential()
    kcsb = KustoConnectionStringBuilder.with_azure_token_credential(kusto_cluster_uri, credential)
    kusto_client = KustoClient(kcsb)

    search_endpoint = os.environ["AZURE_AI_SEARCH_ENDPOINT"]
    search_key = os.environ["AZURE_AI_SEARCH_KEY"]
    search_index_name = os.environ["AZURE_AI_SEARCH_INDEX_NAME"]
    search_credential = AzureKeyCredential(search_key)
    search_client = SearchClient(endpoint=search_endpoint, index_name=search_index_name, credential=search_credential)

    openai_client = AzureOpenAI(
        api_key=os.environ["AZURE_OPENAI_KEY"],
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_version="2023-07-01-preview"
    )
    openai_deployment_name = os.environ["AZURE_OPENAI_DEPLOYMENT_NAME"]

    clients_initialized = True
    logging.info("Successfully initialized all external clients.")
except KeyError as e:
    clients_initialized = False
    logging.error(f"FATAL: Missing a required setting in the .env file: {e}")

# ... (The rest of the file is exactly the same as before) ...
KQL_AUDITOR_QUERY = """
let specific_correlation_id = "{correlation_id}";
let scenarioResultData = ScenarioResult | where WorkloadRunGuid == specific_correlation_id and Result == "Fail" | project Timestamp = PreciseTimeStamp, SourceTable = "ScenarioResult", LevelOrStatus = Result, Message = ErrorMessage;
let svcLogData = AuroraSVCLogEvent | where CorrelationId == specific_correlation_id and LogLevel == "Error" | project Timestamp = TIMESTAMP, SourceTable = "AuroraSVCLogEvent", LevelOrStatus = LogLevel, Message = LogMessage;
let traceLogData = TraceLogs | where WorkloadRunGuid == specific_correlation_id and LogLevel == "Error" | project Timestamp = PreciseTimeStamp, SourceTable = "TraceLogs", LevelOrStatus = LogLevel, Message = LogMessage;
let metricsData = WorkloadCertificationMetrics | where WorkloadRunGuid == specific_correlation_id and MetricName == 'FailedOperations' and MetricValue > 0 | project Timestamp = PreciseTimeStamp, SourceTable = "WorkloadCertificationMetrics", LevelOrStatus = "MetricAlert", Message = strcat("Metric Failure: Found ", MetricValue, " failed operations.");
union scenarioResultData, svcLogData, traceLogData, metricsData
| top 1 by Timestamp desc
| project FailureSource = SourceTable, ErrorMessage = Message
"""
def get_failure_details_from_kusto(correlation_id: str) -> dict:
    query = KQL_AUDITOR_QUERY.format(correlation_id=correlation_id)
    try:
        response = kusto_client.execute(kusto_database, query)
        if response.primary_results[0]:
            row = response.primary_results[0][0]
            return {"source": row["FailureSource"], "message": row["ErrorMessage"]}
    except Exception as e:
        logging.error(f"Kusto query failed: {e}")
    return None
def get_context_from_knowledge_base(search_text: str) -> str:
    try:
        search_results = search_client.search(search_text=search_text, top=1, include_total_count=True)
        result = next(search_results, None)
        if result:
            return f"Documentation found: {result.get('metadata_storage_name', '')}\n\nContent:\n{result['content']}"
    except Exception as e:
        logging.error(f"Azure AI Search query failed: {e}")
    return "No relevant documentation found in the knowledge base."
def generate_solution_with_openai(error_message: str, error_source: str, context: str) -> str:
    system_prompt = """
    You are an expert AI assistant for software engineers. Your task is to analyze a failure log and its related documentation to provide a clear, concise, and actionable solution.
    The failure occurred in a specific system component, which will be provided.
    You must structure your response into three sections:
    1.  **Diagnosis:** A brief, one-sentence explanation of what the error means in simple terms.
    2.  **Likely Cause:** A summary of the most probable reason for the failure, based on the documentation.
    3.  **Suggested Actions:** A numbered list of 2-3 concrete, step-by-step actions the engineer should take to resolve the issue.
    """
    user_prompt = f"An operation failed.\n\nError Source System:\n{error_source}\n\nError Message:\n{error_message}\n\nRelevant Documentation:\n---\n{context}\n---"
    try:
        response = openai_client.chat.completions.create(
            model=openai_deployment_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.2,
            max_tokens=800
        )
        return response.choices[0].message.content.strip()
    except Exception as e:
        logging.error(f"Azure OpenAI call failed: {e}")
        return "Failed to generate a solution due to an AI service error."
@app.route(route="DiagnoseRun")
def DiagnoseRun(req: func.HttpRequest) -> func.HttpResponse:
    logging.info('Python HTTP trigger function processed a request.')
    if not clients_initialized:
        return func.HttpResponse("Error: The function is not configured correctly. Check server logs for missing application settings in the .env file.", status_code=500)
    correlation_id = req.params.get('correlationId')
    if not correlation_id:
        try:
            req_body = req.get_json()
        except ValueError:
            pass
        else:
            correlation_id = req_body.get('correlationId')
    if not correlation_id:
        return func.HttpResponse("Please pass a correlationId in the query string or in the request body", status_code=400)
    logging.info(f"Diagnazing run for Correlation ID: {correlation_id}")
    failure_details = get_failure_details_from_kusto(correlation_id)
    if not failure_details:
        response_data = {"correlationId": correlation_id, "status": "Success", "message": "No failure signals found for this run."}
        return func.HttpResponse(json.dumps(response_data), mimetype="application/json", status_code=200)
    context = get_context_from_knowledge_base(failure_details["message"])
    solution = generate_solution_with_openai(failure_details["message"], failure_details["source"], context)
    response_data = {
        "correlationId": correlation_id,
        "status": "Failed",
        "errorSource": failure_details["source"],
        "errorMessage": failure_details["message"],
        "aiGeneratedSolution": solution
    }
    return func.HttpResponse(json.dumps(response_data), mimetype="application/json", status_code=200)