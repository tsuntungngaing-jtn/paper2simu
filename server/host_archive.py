"""Host-process callback only. No tool, file listener, session timer or process lookup."""
from threading import Lock


def bind_archive(subscribe, thread_id, operation, enrollment, accepted, stop):
    """Attach once to the originating client's private app-server event stream.

    Only the trusted client that owns this thread and accepted workflow_run response
    may call this function. subscribe installs a callback and returns a detach handle.
    stop invokes workflow_stop on the original service. Never expose this callback
    to model output, untrusted JSON, other transports or a general MCP tool.
    """
    if (accepted.get("state")!="QUEUED_ONLY" or not all(isinstance(v,str) and v.strip()
            for v in (thread_id,operation,enrollment,accepted.get("stop_token")))):
        raise ValueError("missing originating thread or accepted operation capability")
    token=accepted["stop_token"]
    lock=Lock()
    requested=False

    def on_notification(event):
        nonlocal requested
        if (not isinstance(event,dict) or "id" in event
                or event.get("method") not in ("thread/archived","thread/deleted")
                or event.get("params")!={"threadId":thread_id}):
            return
        with lock:
            if requested:
                return
            response=stop(operation_id=operation,enrollment_sha256=enrollment,stop_token=token)
            if response.get("state") in ("STOP_REQUESTED","OPERATION_STOPPED",
                                         "STOPPED_BEFORE_RUN","ALREADY_FINISHED"):
                requested=True
            return response

    return subscribe(on_notification)
