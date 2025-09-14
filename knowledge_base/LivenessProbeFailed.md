# Error: Liveness Probe Failed

## What it Means
A "Liveness Probe Failed" error in Kubernetes means that the container was running, but it stopped responding to health checks. Kubernetes checked if the application inside the container was still "alive" and healthy, and the application failed to give the "I'm okay!" signal. After a few failed checks, Kubernetes assumes the application is stuck or frozen and will terminate the pod to restart it.

## Common Causes
1.  **Application Deadlock:** The application code is stuck in an infinite loop or waiting for a resource that will never become available.
2.  **Resource Exhaustion:** The application has run out of memory (RAM) or CPU and is too overloaded to respond to the health check request in time.
3.  **Slow Startup:** The application takes longer to start and become ready than the initial delay configured for the probe, causing premature failures.
4.  **Incorrect Probe Configuration:** The health check endpoint (e.g., `/healthz`) is misconfigured, pointing to a wrong path or port.

## Suggested Solutions
1.  **Check Pod Logs for Errors:** The first step is always to get the logs from the pod just before it was terminated. Use the `kubectl logs <pod-name> --previous` command to see the logs from the last, failed instance of the container. Look for any exceptions or error messages.
2.  **Describe the Pod:** Use `kubectl describe pod <pod-name>` to get more details. Look at the "Events" section at the bottom. It will show the liveness probe failures and other potential issues like resource limits.
3.  **Review Resource Limits:** Check if the pod's CPU and memory requests/limits are too low for the application's needs. Consider increasing them in your deployment YAML file.
4.  **Verify Probe Configuration:** Double-check your `deployment.yaml` file. Ensure the `livenessProbe` path, port, and `initialDelaySeconds` are appropriate for your application. Sometimes, simply increasing the `initialDelaySeconds` can fix the issue for slow-starting applications.