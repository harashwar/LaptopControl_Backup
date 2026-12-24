# LaptopControl — Phase 5 Automatic Task Queue Report

**Date:** 2026-12-24  
**Project Root:** `C:\Users\haras\Desktop\AI_agent\app_control\LaptopControl`

---

## 1. Persistent Queue Schema (SQLite Migration v4)

- `antigravity_projects`: Approved development project directories (`id`, `name`, `path`, `is_active`, timestamps).
- `antigravity_tasks`: Persistent task queue items (`id`, `project_id`, `device_id`, `client_request_id`, `prompt_text`, `status`, `queue_position`, `result_summary`, `error_message`, `confidence_score`, timestamps).
- `antigravity_queue`: Persistent queue state (`running` / `paused`, `current_task_id`, `updated_at`).
- `antigravity_events`: Audit log (`antigravity.project_registered`, `antigravity.launched`, `antigravity.task_queued`, `antigravity.task_approved`, `antigravity.task_rejected`, `antigravity.task_completed`, `antigravity.task_failed`, `antigravity.task_needs_attention`, `antigravity.task_cancelled`, `antigravity.queue_paused`, `antigravity.queue_resumed`, `antigravity.automation_stopped`).

---

## 2. Sequential Execution & Safety Rules

1. **Sequential Processing:** Only one task can occupy `current_task_id` at a time. Subsequent tasks remain `queued` until the active task reaches a verified terminal state (`completed` or `cancelled`).
2. **Windows-Side Approval Gate:** Every task enters `waiting_for_approval` before submission; Android cannot self-approve tasks.
3. **Idempotency:** Unique `(device_id, client_request_id)` prevents duplicate submissions on network retries or reconnects.
4. **Uncertain State Handling (`needs_attention`):**
   - If visible submission fails or Antigravity closes unexpectedly, the task is marked `needs_attention` and the queue automatically pauses (`state = 'paused'`).
   - On Windows Agent restart, `_recover_stale_tasks()` marks any in-flight `submitting`/`running` tasks as `needs_attention` and pauses the queue rather than silently re-submitting.
5. **Queue Controls:** Start/Approve, Pause, Resume, Cancel, Reorder (`queued`/`paused`), and Stop Automation.
