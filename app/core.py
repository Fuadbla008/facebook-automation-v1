"""
core.py
-------
Worker pool manager.

Algorithm:
  - start(): spawn `max_concurrent` workers
  - Each worker loop:
        while not stopped:
            claim next pending from DB
            if none → exit
            process → update DB status
  - When last worker exits → bot auto-stops

User sees: "500 numbers, 3 concurrent browsers" → 3 workers process 500
           in queue fashion, then all workers exit, bot stops.
"""
import threading
import time

from .process import process_number


class AutomationCore:
    def __init__(self, log, database):
        self.log = log
        self.db = database

        self.lock = threading.Lock()
        self.global_stop = threading.Event()
        self.pause_event = threading.Event()
        self.pause_event.set()

        self.running = False
        self._worker_seq = 0
        self.active_workers: dict[int, dict] = {}

        self.total_processed = 0
        self.total_success = 0
        self.total_errors = 0

    # ------------------------------------------------------------
    def start(self, config: dict):
        with self.lock:
            if self.running:
                self.log("[Core] Already running")
                return

            # quick check: any pending numbers?
            counts = self.db.get_counts()
            if counts.get("pending", 0) == 0:
                self.log("[Core] No pending numbers — nothing to do")
                return

            self.running = True
            self.global_stop.clear()
            self.pause_event.set()
            self._worker_seq = 0
            self.total_processed = 0
            self.total_success = 0
            self.total_errors = 0

        # reset any leftover "processing"
        self.db.reset_processing()

        n = int(config.get("max_concurrent", 3))
        self.log(f"[Core] Starting {n} concurrent worker(s) "
                 f"| pending={counts.get('pending', 0)}")

        for _ in range(n):
            threading.Thread(
                target=self._worker_loop,
                args=(config,),
                daemon=True,
            ).start()

    # ------------------------------------------------------------
    def _worker_loop(self, config: dict):
        with self.lock:
            self._worker_seq += 1
            wid = self._worker_seq
            self.active_workers[wid] = {"number": "-", "status": "idle"}

        self.log(f"[W{wid}] Started")
        try:
            while not self.global_stop.is_set():
                # grab next pending (atomic)
                claim = self.db.claim_next()
                if claim is None:
                    self.log(f"[W{wid}] No more pending — exiting")
                    break

                num_id, number = claim

                with self.lock:
                    self.active_workers[wid] = {
                        "number": number, "status": "processing",
                    }

                # wait if paused (still allow stop)
                while not self.pause_event.is_set():
                    if self.global_stop.is_set():
                        self.db.update_status(num_id, "pending")
                        return
                    time.sleep(0.2)

                self.log(f"[W{wid}] Processing {number}")
                ok, err = process_number(
                    config, number, self.log, wid,
                    self.pause_event, [self.global_stop],
                )

                # --- handle result ---
                if err == "stopped":
                    # requeue so user can retry later
                    self.db.update_status(num_id, "pending")
                    self.log(f"[W{wid}] {number} → requeued (stopped)")
                    break
                elif ok:
                    self.db.update_status(num_id, "done")
                    with self.lock:
                        self.total_processed += 1
                        self.total_success += 1
                    self.log(f"[W{wid}] {number} → ✔ done")
                else:
                    self.db.update_status(num_id, "error", err)
                    with self.lock:
                        self.total_processed += 1
                        self.total_errors += 1
                    self.log(f"[W{wid}] {number} → ✘ {err}")

                with self.lock:
                    self.active_workers[wid] = {
                        "number": "-", "status": "idle",
                    }

        except Exception as e:
            self.log(f"[W{wid}] Crashed: {e}")

        finally:
            # cleanup + auto-stop if last worker
            with self.lock:
                self.active_workers.pop(wid, None)
                is_last = (len(self.active_workers) == 0)
                if is_last and self.running:
                    self.running = False
                    self.log("[Core] All workers finished — AUTO-STOP")
            self.log(f"[W{wid}] Finished")

    # ------------------------------------------------------------
    def stop(self):
        self.log("[Core] STOP requested")
        self.global_stop.set()
        self.pause_event.set()   # unblock pause waiters
        with self.lock:
            self.running = False

    def pause(self):
        self.pause_event.clear()
        self.log("[Core] PAUSED")

    def resume(self):
        self.pause_event.set()
        self.log("[Core] RESUMED")

    def is_running(self) -> bool:
        return self.running

    def get_snapshot(self):
        """Returns list of (wid, number, status)."""
        with self.lock:
            return [
                (wid, st["number"], st["status"])
                for wid, st in self.active_workers.items()
            ]