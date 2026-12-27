# Trigger execution

## Manual trigger

Save a valid workflow and choose **Test saved draft** in Runs. Add sample JSON to see it under the trigger's `payload` field. The test uses the saved draft and records its revision. Choose **Run published version** to test the version that has been published.

## Scheduled trigger

Configure a five-field cron expression and an IANA time zone, then publish the workflow. The Runs section shows the next occurrence. The scheduler pins the active version when dispatching an occurrence. If an earlier occurrence is still queued or running, the new occurrence is recorded as skipped. An owner can pause and enable the trigger.

## Webhook trigger

Add a signing credential in the trigger settings, select it and save the draft. Publish the workflow to obtain the hook path from Runs. Send a JSON POST with the configured delivery ID header and `X-Flowcraft-Signature`. The delivery ID uses 1 to 200 letters, digits, underscores or hyphens. The body is limited to 128 KiB.

Sign the exact bytes `delivery_id + "." + raw_json_body` with the shared secret and HMAC-SHA-256. Send the lowercase hex digest with the `sha256=` prefix. Retrying an authenticated delivery uses the same delivery ID and returns the existing run.

## Worker recovery

The API commits the run and its outbox event together in PostgreSQL. The workflow worker relays the outbox event to Temporal using the run ID as part of the stable workflow ID. Keep PostgreSQL and Temporal persistence available when restarting the worker. Restart with `docker compose restart worker-workflow`. The UI can retrieve new ordered events with the last sequence cursor. Node result previews redact recognized credential fields.

To run the backend Temporal integration test, set `FLOWCRAFT_TEST_DATABASE_URL` to a disposable PostgreSQL database and `FLOWCRAFT_TEST_TEMPORAL_ADDRESS` to a dedicated Temporal server with the configured namespace. The test uses its own task queue.
