# Error: OOMKilled - Container Memory Limit Exceeded

## What it Means
`OOMKilled` stands for "Out of Memory Killed." This is not an application error, but a signal from the underlying Linux kernel within the Kubernetes node. It means that the application process inside your container tried to use more memory (RAM) than the limit allocated to it. To protect the stability of the entire node, the kernel's OOM Killer stepped in and terminated the process, which caused the container to exit.

## Common Causes
1.  **Memory Leaks:** The application code has a bug that causes it to continuously allocate memory without ever releasing it, eventually exceeding its limit.
2.  **Under-provisioned Memory Limits:** The memory limit set in the Kubernetes deployment file (`deployment.yaml`) is simply too low for the application's normal operating needs, especially under load.
3.  **Unexpected Traffic Spikes:** A sudden surge in requests causes the application to temporarily need more memory to handle the load than it's provisioned for.
4.  **Inefficient Data Handling:** The application is loading very large files or datasets into memory at once, instead of streaming them or processing them in smaller chunks.

## Suggested Solutions
1.  **Describe the Pod:** The first step is to confirm the OOMKill. Run `kubectl describe pod <pod-name>` and look at the `State` and `Last State` of the container. You will see the `Reason` listed as `OOMKilled`.
2.  **Review Resource Limits:** Check your Kubernetes `deployment.yaml` file. Look for the `resources` section for the container and examine the `limits` and `requests` for `memory`. A common value might be `memory: "512Mi"`. If the application legitimately needs more memory, increase this limit.
3.  **Application Profiling:** Use a memory profiler tool appropriate for your application's language (e.g., dotMemory for .NET, `memory-profiler` for Python) to run the application locally under load. This can help you identify specific functions or objects that are causing a memory leak or high allocation.
4.  **Set Up Monitoring and Alerts:** Configure monitoring tools like Prometheus/Grafana or Azure Monitor for Containers to track the memory usage of your pods over time. Set up alerts to notify you when a pod's memory usage approaches its limit, so you can investigate before it gets OOMKilled.