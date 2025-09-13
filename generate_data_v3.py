import pandas as pd
import uuid
import random
import json
from datetime import datetime, timedelta
from faker import Faker

from azure.kusto.data import KustoConnectionStringBuilder
from azure.kusto.ingest import QueuedIngestClient, IngestionProperties
from azure.kusto.data.data_format import DataFormat

# --- CONFIG: UPDATE THESE VALUES ---
ADX_CLUSTER_URI = "https://kustogptcluster.eastus.kusto.windows.net" 
ADX_DATABASE = "kustogptdb"  # Using your new database name
ADX_TENANT_ID = "5971718d-9fed-499e-8d87-0df2ff1a3c88" 

# --- SCRIPT SETTINGS ---
NUM_RUNS_TO_GENERATE = 100
RUN_TYPE_DISTRIBUTION = { "clean_success": 0.6, "obvious_failure": 0.2, "deceptive_failure": 0.2 }

# --- FAKE DATA SETUP ---
fake = Faker()
APP_LAYER_ERRORS = [
    "System.TimeoutException: The operation has timed out after 30000ms connecting to downstream service.",
    "Microsoft.Azure.Cosmos.CosmosException: Response status code does not indicate success: 429 Too Many Requests.",
    "System.NullReferenceException: Object reference not set to an instance of an object at Aurora.Processor.ProcessMessage(Message message)",
    "InvalidConfigurationException: The configuration key 'BlobStorageConnectionString' is missing or empty."
]
INFRA_LAYER_ERRORS = [
    "Pod status: CrashLoopBackOff. The container 'aurora-worker' is restarting repeatedly.",
    "Liveness probe failed: Get 'http://:8080/healthz': context deadline exceeded",
    "Error: No space left on device /mnt/data.",
    "Failed to pull image \"mcr.microsoft.com/aurora:1.2.4\": rpc error: code = NotFound desc = failed to resolve and fetch image.",
    "OOMKilled: Container memory limit exceeded."
]

# --- DATA GENERATION LOGIC (No changes needed here) ---
def generate_data(num_runs, distribution):
    # This function is correct, contents omitted for brevity but should be the same as the last version
    aurora_runs_list, scenario_results_list, aurora_logs_list, trace_logs_list, metrics_list = [], [], [], [], []
    tracking_ids_for_demo = {"clean_success": [], "obvious_failure": [], "deceptive_failure": []}
    run_types = random.choices(list(distribution.keys()), weights=list(distribution.values()), k=num_runs)
    for run_type in run_types:
        correlation_id, tracking_id, scenario_run_guid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
        start_time = datetime.utcnow() - timedelta(hours=random.randint(1, 72))
        duration_ms = random.randint(5000, 60000)
        end_time = start_time + timedelta(milliseconds=duration_ms)
        aurora_status, scenario_result, error_message = "Completed", "Pass", ""
        is_failure = run_type in ["obvious_failure", "deceptive_failure"]
        if is_failure:
            scenario_result = "Fail"
            aurora_status = "Failed" if run_type == "obvious_failure" else "Completed"
            failure_source = random.choice(['app', 'infra'])
            error_message = random.choice(APP_LAYER_ERRORS) if failure_source == 'app' else random.choice(INFRA_LAYER_ERRORS)
            if run_type == "obvious_failure" and len(tracking_ids_for_demo["obvious_failure"]) < 5:
                tracking_ids_for_demo["obvious_failure"].append(correlation_id)
            elif run_type == "deceptive_failure" and len(tracking_ids_for_demo["deceptive_failure"]) < 5:
                tracking_ids_for_demo["deceptive_failure"].append(correlation_id)
        else:
            if len(tracking_ids_for_demo["clean_success"]) < 5:
                tracking_ids_for_demo["clean_success"].append(correlation_id)
        aurora_runs_list.append({ "CorrelationId": correlation_id, "Status": aurora_status, "CreationTimestamp": start_time, "LastModifiedTimestamp": end_time, "Tenant": f"tenant-{random.randint(1, 5)}", "Region": fake.random_element(elements=('eastus', 'westus2', 'westeurope')), "IsDeleted": False })
        trace_logs_list.append({"PreciseTimeStamp": start_time, "WorkloadRunGuid": correlation_id, "ScenarioRunGuid": scenario_run_guid, "LogLevel": "Info", "LogMessage": "Container starting up..."})
        aurora_logs_list.append({ "TIMESTAMP": start_time + timedelta(milliseconds=100), "LogLevel": "Info", "TrackingId": tracking_id, "CorrelationId": correlation_id, "LogMessage": f"Job {correlation_id} processing initiated in service.", "errors": "", "PodName": f"aurora-svc-{fake.pystr(8).lower()}" })
        if is_failure:
            failure_time = end_time - timedelta(milliseconds=50)
            if failure_source == 'infra':
                 trace_logs_list.append({"PreciseTimeStamp": failure_time, "WorkloadRunGuid": correlation_id, "ScenarioRunGuid": scenario_run_guid, "LogLevel": "Error", "LogMessage": error_message})
            else: 
                aurora_logs_list.append({ "TIMESTAMP": failure_time, "LogLevel": "Error", "TrackingId": tracking_id, "CorrelationId": correlation_id, "LogMessage": f"Service operation failed: {error_message}", "errors": json.dumps({"type": "Exception", "message": error_message}), "PodName": f"aurora-svc-{fake.pystr(8).lower()}" })
        else:
            trace_logs_list.append({"PreciseTimeStamp": end_time, "WorkloadRunGuid": correlation_id, "ScenarioRunGuid": scenario_run_guid, "LogLevel": "Info", "LogMessage": "Container shutdown successful."})
        scenario_results_list.append({ "PreciseTimeStamp": end_time, "WorkloadRunGuid": correlation_id, "ScenarioName": "ProcessWorkload", "StartDateTime": start_time, "EndDateTime": end_time, "DurationInMs": duration_ms, "Result": scenario_result, "ErrorMessage": error_message, "CorrelationIds": json.dumps([{"CorrelationId": correlation_id, "TrackingId": tracking_id}]) })
        metrics_list.append({ "PreciseTimeStamp": end_time, "WorkloadRunGuid": correlation_id, "ScenarioRunGuid": scenario_run_guid, "MetricCategory": "Reliability", "MetricName": "FailedOperations", "MetricValue": float(random.randint(1, 10)) if is_failure else 0.0, "MetricUnit": "Count", "CustomDimensions": json.dumps({}) })
        metrics_list.append({ "PreciseTimeStamp": end_time, "WorkloadRunGuid": correlation_id, "ScenarioRunGuid": scenario_run_guid, "MetricCategory": "Performance", "MetricName": "AverageLatency", "MetricValue": float(random.uniform(80.0, 200.0)), "MetricUnit": "ms", "CustomDimensions": json.dumps({}) })
    print("--- DATA GENERATION SUMMARY ---")
    for key, value in tracking_ids_for_demo.items():
        print(f"\nSample Correlation IDs for '{key}' runs:")
        for run_id in value: print(run_id)
    print("---------------------------------")
    return (pd.DataFrame(aurora_runs_list), pd.DataFrame(scenario_results_list), pd.DataFrame(aurora_logs_list), pd.DataFrame(trace_logs_list), pd.DataFrame(metrics_list))

def ingest_data_to_adx(df, table_name, kcsb):
    print(f"Attempting to ingest {len(df)} records into table '{table_name}'...")
    ingest_client = QueuedIngestClient(kcsb)
    ingestion_props = IngestionProperties(database=ADX_DATABASE, table=table_name, data_format=DataFormat.CSV)
    ingest_client.ingest_from_dataframe(df, ingestion_properties=ingestion_props)
    print(f"Successfully queued ingestion for '{table_name}'.")

if __name__ == "__main__":
    df_runs, df_results, df_svc_logs, df_trace_logs, df_metrics = generate_data(NUM_RUNS_TO_GENERATE, RUN_TYPE_DISTRIBUTION)
    
    # THE FINAL AUTHENTICATION FIX IS HERE
    print("--> Using Azure CLI credentials for authentication. No browser will be opened by this script.")
    kcsb = KustoConnectionStringBuilder.with_az_cli_authentication(ADX_CLUSTER_URI)
    
    ingest_data_to_adx(df_runs, "AuroraRuns", kcsb)
    ingest_data_to_adx(df_results, "ScenarioResult", kcsb)
    ingest_data_to_adx(df_svc_logs, "AuroraSVCLogEvent", kcsb)
    ingest_data_to_adx(df_trace_logs, "TraceLogs", kcsb)
    ingest_data_to_adx(df_metrics, "WorkloadCertificationMetrics", kcsb)
    
    print("\nData generation and ingestion process complete. Please wait 5-10 minutes for data to become queryable.")