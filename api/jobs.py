"""오래 걸리는 작업(번역 등)을 백그라운드에서 돌리고 진행 상태를 조회하게 한다.

'번역 시작' 요청은 바로 작업 번호를 돌려주고, 화면은 GET /jobs/{번호}로 진행 상태를 묻는다.
같은 기사의 같은 종류 작업이 이미 진행 중이면 새로 만들지 않고 그 작업을 돌려준다(이중 실행·이중 과금 방지).
"""
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from common.store import KST

from .errors import error_info


def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


@dataclass
class Job:
    job_id: str
    kind: str                      # translate
    article_id: str
    status: str = "queued"         # queued | running | succeeded | failed
    step: str | None = None        # collect | translate | proofread | assemble | done
    message: str = "대기 중"
    error: dict | None = None
    result: dict | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def public(self) -> dict:
        return {"job_id": self.job_id, "kind": self.kind, "article_id": self.article_id, "status": self.status,
                "step": self.step, "message": self.message, "error": self.error, "result": self.result,
                "created_at": self.created_at, "updated_at": self.updated_at}


class JobManager:
    def __init__(self, max_workers: int = 2):
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")
        self._jobs: dict[str, Job] = {}
        self._lock = threading.Lock()

    def submit(self, kind: str, article_id: str, fn) -> tuple[Job, bool]:
        """fn(progress)를 백그라운드에서 실행한다. progress(step, message)로 진행 상황을 알린다.
        반환: (작업, 새로 시작했는지)"""
        with self._lock:
            for j in self._jobs.values():
                if j.kind == kind and j.article_id == article_id and j.status in ("queued", "running"):
                    return j, False
            job = Job(job_id=uuid.uuid4().hex[:12], kind=kind, article_id=article_id)
            self._jobs[job.job_id] = job
        self._pool.submit(self._run, job, fn)
        return job, True

    def _set(self, job: Job, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(job, k, v)
            job.updated_at = _now()

    def _run(self, job: Job, fn) -> None:
        self._set(job, status="running", message="시작하는 중")
        try:
            result = fn(lambda step, message: self._set(job, step=step, message=message))
            self._set(job, status="succeeded", step="done", message="완료", result=result)
        except Exception as e:  # noqa: BLE001  작업 실패는 상태로 알린다
            _, info = error_info(e)
            self._set(job, status="failed", message=info["message"], error=info)

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def latest(self, kind: str, article_id: str) -> Job | None:
        with self._lock:
            mine = [j for j in self._jobs.values() if j.kind == kind and j.article_id == article_id]
        return max(mine, key=lambda j: j.created_at) if mine else None

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
