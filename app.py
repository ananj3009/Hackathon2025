import streamlit as st
import json
import os
import logging
import pandas as pd

from dotenv import load_dotenv
load_dotenv()

from azure.kusto.data import KustoClient, KustoConnectionStringBuilder
from azure.identity import DefaultAzureCredential
from azure.core.credentials import AzureKeyCredential
from azure.search.documents import SearchClient
from openai import AzureOpenAI

# ----PAGE CONFIGURATION----
st.set_page_config(page_title="KustoGPT Log Auditor", layout="wide")
st.title("🤖 KustoGPT: AI-Powered Log Auditor")

# ----HELPER FUNCTIONS & CLIENT INITIALIZATION----

@st.cache_resource
def initialize_clients():
    """Initializes and returns all necessary Azure clients."""
    try:
        kusto_cluster_uri = os.environ["KUSTO_CLUSTER_URI"]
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
            api_version="2024-02-01"
        )
        openai_deployment_name = os.environ["AZURE_OPENAI_DEPLOYMENT_NAME"]
        
        logging.info("Successfully initialized all external clients.")
        return kusto_client, search_client, openai_client, openai_deployment_name
    except KeyError as e:
        st.error(f"FATAL: Missing a required setting in the .env file: {e}. Please check your configuration.")
        return None, None, None, None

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

def get_failure_details_from_kusto(kusto_client, kusto_database, correlation_id: str) -> dict:
    query = KQL_AUDITOR_QUERY.format(correlation_id=correlation_id)
    try:
        response = kusto_client.execute(kusto_database, query)
        result_table = response.primary_results[0]
        first_row = next(iter(result_table), None)
        if first_row:
            return {"source": first_row["FailureSource"], "message": first_row["ErrorMessage"]}
    except Exception as e:
        st.error(f"Kusto query failed with an unexpected error: {e}")
    return None

def get_context_from_knowledge_base(search_client, search_text: str) -> str:
    try:
        search_results = search_client.search(search_text=search_text, top=1)
        result = next(search_results, None)
        if result:
            return f"Documentation found: {result.get('metadata_storage_name', '')}\n\nContent:\n{result['content']}"
    except Exception as e:
        st.error(f"Azure AI Search query failed: {e}")
    return "No relevant documentation found in the knowledge base."

def generate_solution_with_openai(openai_client, openai_deployment_name, error_message: str, error_source: str, context: str) -> str:
    system_prompt = """
    You are an expert AI assistant for software engineers. Your task is to analyze a failure log and its related documentation to provide a clear, concise, and actionable solution.
    The failure occurred in a specific system component, which will be provided.
    You must structure your response into three sections with markdown formatting:
    1.  **Diagnosis:** A brief, one-sentence explanation of what the error means in simple terms.
    2.  **Likely Cause:** A summary of the most probable reason for the failure, based on the documentation.
    3.  **Suggested Actions:** A numbered list of 2-3 concrete, step-by-step actions the engineer should take to resolve the issue.
    """
    user_prompt = f"""
    An operation failed.
    
    Error Source System:
    {error_source}

    Error Message:
    {error_message}

    Relevant Documentation:
    ---
    {context}
    ---
    """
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
        st.error(f"Azure OpenAI call failed: {e}")
        return "Failed to generate a solution due to an AI service error."

def generate_kql_query(openai_client, openai_deployment_name, user_prompt: str, correlation_id: str) -> str:
    system_prompt = f"""
    You are an expert KQL query generator. Your task is to convert a user's natural language question into a valid KQL query.
    
    IMPORTANT RULES:
    1.  The query MUST be scoped to a specific Correlation ID: `{correlation_id}`. Always include a `where CorrelationId == "{correlation_id}"` or `where WorkloadRunGuid == "{correlation_id}"` clause.
    2.  **NEW SYNTAX RULE:** When using the `union` operator, each part of the union must be enclosed in parentheses. Example: `(Table1 | where ...) | union (Table2 | where ...)`
    3.  **NEW COALESCE RULE:** When a user asks for "the time" of an event across multiple tables, you MUST first `project` the different timestamp columns (`PreciseTimeStamp`, `TIMESTAMP`) to a common name like `EventTime` inside each part of the union. Then, you can select that common column after the union. Example: `(TraceLogs | ... | project EventTime = PreciseTimeStamp, Message = LogMessage) | union (AuroraSVCLogEvent | ... | project EventTime = TIMESTAMP, Message = LogMessage) | project EventTime, Message`
    4.  Always select only the most relevant columns. Avoid using `project *`.
    5.  The final output MUST be only the KQL query text, with no extra explanations or markdown.

    TABLE SCHEMAS:
    - AuroraRuns(CorrelationId:string, Status:string, CreationTimestamp:datetime)
    - ScenarioResult(WorkloadRunGuid:string, Result:string, ErrorMessage:string, PreciseTimeStamp:datetime)
    - AuroraSVCLogEvent(CorrelationId:string, LogLevel:string, LogMessage:string, TIMESTAMP:datetime)
    - TraceLogs(WorkloadRunGuid:string, LogLevel:string, LogMessage:string, PreciseTimeStamp:datetime)
    - WorkloadCertificationMetrics(WorkloadRunGuid:string, MetricName:string, MetricValue:real, PreciseTimeStamp:datetime)
    """
    try:
        response = openai_client.chat.completions.create(
            model=openai_deployment_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.0,
            max_tokens=500
        )
        kql_query = response.choices[0].message.content.strip()
        if kql_query.startswith("```kql"): kql_query = kql_query[5:]
        if kql_query.startswith("```"): kql_query = kql_query[3:]
        if kql_query.endswith("```"): kql_query = kql_query[:-3]
        return kql_query.strip()
    except Exception as e:
        st.error(f"Failed to generate KQL query: {e}")
    return None

def execute_kql_query(kusto_client, kusto_database, query: str) -> pd.DataFrame:
    try:
        response = kusto_client.execute(kusto_database, query)
        df = pd.DataFrame(response.primary_results[0].to_dict()['data'])
        return df
    except Exception as e:
        st.error(f"KQL query execution failed: {e}")
    return None


# ----MAIN APP LOGIC----
kusto_client, search_client, openai_client, openai_deployment_name = initialize_clients()
kusto_database = os.environ.get("KUSTO_DATABASE_NAME")

if 'correlation_id' not in st.session_state:
    st.session_state.correlation_id = ""

if kusto_client:
    sample_failure_ids = [
        "0520d0f1-8682-4905-a575-0b3738d4408b",
        "13c99031-bd22-4254-ab13-ddc17ef6e35a",
        "7818bc3f-d7b4-4b98-9572-e90333ab48c2",
        "7dffb6cc-3429-4713-af51-f78543ba4e22",
        "08b4ec85-e434-407a-ab9f-53a61365c4b2"
    ]
    
    st.header("1. Enter Correlation ID")

    def update_text_from_sample():
        st.session_state.correlation_id = st.session_state.sample_selector
        
    col1, col2 = st.columns([3, 1])
    with col1:
        st.text_input("Enter Correlation ID to diagnose:", key="correlation_id")
    with col2:
        st.selectbox("Or select a sample failure ID:", [""] + sample_failure_ids, key="sample_selector", on_change=update_text_from_sample)
    
    st.write("---")
    
    st.header("2. Automated Failure Diagnosis")
    if st.button("🤖 Diagnose Failure"):
        if st.session_state.correlation_id:
            with st.spinner("Auditing run..."):
                failure_details = get_failure_details_from_kusto(kusto_client, kusto_database, st.session_state.correlation_id)
                
                if not failure_details:
                    st.success(f"**Status: Success** for ID: {st.session_state.correlation_id}")
                else:
                    st.error(f"**Status: Failure Detected** for ID: {st.session_state.correlation_id}")
                    st.code(failure_details['message'], language="text")
                    context = get_context_from_knowledge_base(search_client, failure_details["message"])
                    solution = generate_solution_with_openai(openai_client, openai_deployment_name, failure_details["message"], failure_details["source"], context)
                    st.subheader("AI Generated Solution")
                    st.markdown(solution)
        else:
            st.warning("Please enter or select a Correlation ID first.")
    
    st.write("---")

    st.header("3. Interactive Query (Natural Language to KQL)")
    user_question = st.text_input("Ask a question about the selected ID:", placeholder="e.g., what was the final status?")
    if st.button("🔍 Generate & Run KQL"):
        if st.session_state.correlation_id and user_question:
            with st.spinner("Generating and running KQL..."):
                generated_kql = generate_kql_query(openai_client, openai_deployment_name, user_question, st.session_state.correlation_id)
                
                if generated_kql:
                    st.subheader("AI-Generated KQL Query")
                    st.code(generated_kql, language="kql")
                    results_df = execute_kql_query(kusto_client, kusto_database, generated_kql)
                    if results_df is not None:
                        st.subheader("Query Results")
                        if results_df.empty:
                            st.warning("Query ran successfully but returned no results.")
                        else:
                            st.dataframe(results_df)
        else:
            st.warning("Please provide a Correlation ID (in section 1) and ask a question.")