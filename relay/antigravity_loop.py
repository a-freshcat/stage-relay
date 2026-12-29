"""Keep the panel and the Antigravity app talking without a manual call.

`antigravity_worker` knows how to deliver one job. This module is the part that
makes it real for a user: it finds the app, keeps its cascade list advertised to
the Runtime, leases work, delivers it, and records what came back. Without it the
worker is only reachable from a test.

The loop is conservative on purpose, and each rule exists because the obvious
alternative lies:

* a session this panel is still executing is advertised as `running` — otherwise
  the Runtime would lease a second job for it and the first would be orphaned;
* leases are taken once per tick and every one of them is handed to a worker; a
  lease taken and dropped strands the job where nothing can reclaim it;
* a turn that outlives the wait window is *observed* until the app says it is
  over, never counted as finished and never released to a second delivery;
* per-session state lives in per-session structures, so one session's outcome can
  never overwrite another's;
* the model is the session's own; a guess would silently switch what runs.
"""

import os
import threading
import time

from .antigravity import AntigravityServer, antigravity_ports, cascades, locate, read_csrf_token
from .antigravity_worker import run_job
from .domain import Invalid
from .runtime import Runtime

TICK = 3.0
# A cascade may only be treated as a binding target when the app reports one of
# these; anything else means a turn is in flight.
IDLE = "CASCADE_RUN_STATUS_IDLE"
OBSERVE = 5.0


# A distinct value for "a restriction is in force and admits no model".
# An empty set already means "no restriction", so the two cannot share a
# representation without one being read as the other.
_NOTHING_ALLOWED = frozenset({"\x00none-allowed"})


class AntigravityLoop(threading.Thread):
    # Seconds between port re-discovery attempts while the app is unreachable.
    DISCOVERY_COOLDOWN = 10.0

    # Names the environment variable that restricts dispatch to a set of models.
    # Empty means no policy, so nothing changes unless the user sets it.
    MODEL_POLICY_ENV = "STAGE_RELAY_ANTIGRAVITY_MODELS"

    def __init__(self, server, port, model=None):
        super().__init__(daemon=True, name="AntigravityLoop")
        self.panel = server
        self.port = port
        self.model = model
        self.stop_flag = threading.Event()
        self.state = {"running": None, "online": False, "cascades": 0, "delivered": 0, "timeouts": 0,
                      "last_error": None, "last_tick": None, "reason": "尚未启动"}
        self._reported = {}
        self._busy = set()
        self._threads = {}
        self._session_reason = {}
        self._lock = threading.Lock()
        # Discovery is throttled and its failure is kept verbatim, so the status
        # can distinguish "the app is not running" from "the lookup broke".
        self._next_discovery_at = 0.0
        self._discovery_reason = None

    def connect(self):
        """Attach to whatever instance is listening; never start one.

        The port is re-discovered rather than remembered: the app gets a new one
        every time it restarts, and a loop that pinned the first port it saw went
        offline permanently with "connection refused" while the app was running
        fine on another port. Re-discovery only happens when the remembered port
        stops answering, so a healthy connection costs nothing extra.
        """
        if self.port and self._port_answers(self.port):
            try:
                return AntigravityServer(self.port, read_csrf_token(self.port, secure=False), secure=False)
            except Exception:
                # The port answered a probe but would not serve the protocol; look
                # again rather than pinning a half-dead instance.
                pass
        if not self.can_discover():
            raise Invalid("没有发现可用的 Antigravity 语言服务器端口。")
        # A loop that is offline ticks every few seconds, and each discovery runs
        # PowerShell. Back off between attempts so an app that stays closed does
        # not cost a process spawn per tick. The first attempt after a failure is
        # always immediate, so a restart is still noticed within one tick.
        now = time.time()
        if now < self._next_discovery_at:
            # Keep the cause visible while waiting; a bare "trying again" would
            # throw away the one piece of information the status exists for.
            wait = int(self._next_discovery_at - now) + 1
            if self._discovery_reason:
                raise Invalid(f"{self._discovery_reason}（{wait} 秒后重新探测）")
            raise Invalid(f"正在等待重新探测原生应用（{wait} 秒后）。")
        self._next_discovery_at = now + self.DISCOVERY_COOLDOWN
        found = antigravity_ports()
        from . import antigravity as _antigravity
        failure = _antigravity.discovery_failure()
        self.state['running'] = None if failure else bool(found)
        if failure:
            # The lookup itself broke (permissions, a decode error, bad JSON). That
            # is a different fact from "the app is not running", and reporting both
            # as "no port found" hid the real cause.
            self._discovery_reason = f"读取原生应用进程失败：{failure}"
            raise Invalid(self._discovery_reason)
        try:
            port = locate(found)
        except Invalid:
            # locate() raises rather than returning None: a successful look that
            # yields nothing usable is still not a lookup failure.
            port = None
        if not port:
            # A successful look that found nothing: either no language server, or
            # one whose profile is not ours.
            self._discovery_reason = (
                "没有找到 Antigravity 后台服务，请打开应用或等待启动完成。"
                if not found else
                f"Antigravity 已打开，桌面协作接口尚未连接。当前版本未提供可用的旧版连接（端口 {found}）。")
            raise Invalid(self._discovery_reason)
        self._discovery_reason = None
        self.port = port
        return AntigravityServer(port, read_csrf_token(port, secure=False), secure=False)

    def can_discover(self):
        """Whether this loop may go looking for the app itself.

        A test constructs a loop with port 0 and its own fake server, and must not
        reach out to a real application on the machine.
        """
        return self.port != 0 and getattr(self, "discovery_allowed", True)

    @staticmethod
    def _port_answers(port):
        """Whether anything is listening on this port at all.

        A plain TCP connect, deliberately separate from the token/protocol read: a
        port that refuses the connection is gone, and no amount of retrying the
        protocol call will bring it back. Keeping the two checks apart also means
        the liveness question stays answerable even when the protocol step is
        stubbed out.
        """
        import socket
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return True
        except OSError:
            return False

    def snapshot(self):
        snapshot = dict(self.state)
        snapshot["busy"] = sorted(self._busy)
        snapshot["sessions"] = dict(self._session_reason)
        return snapshot

    def advertise(self, hosted):
        """Tell the Runtime which of the app's cascades really exist.

        A cascade this panel is executing is reported as `running` even when the
        app's own status still reads idle: the Runtime uses that flag to decide
        whether a second job may be leased, and it must reflect what this worker
        is actually doing.
        """
        sessions = []
        for cascade in hosted:
            if not cascade.get("workspace"):
                continue
            running = cascade["id"] in self._busy or cascade["status"] != IDLE
            sessions.append({"id": cascade["id"],
                             "status": "running" if running else "idle",
                             "workspace": cascade["workspace"], "app": "antigravity",
                             "title": cascade.get("title"), "updated": cascade.get("modified")})
        # Always poll, even with nothing to advertise: the empty catalogue is what
        # tells the Runtime this host is alive and has no bindable session.
        return self.panel.runtime.poll("antigravity", {
            "app": "antigravity", "source": "antigravity-language-server",
            "sessions": sessions,
        }) or {}

    def tick(self):
        self.state["last_tick"] = time.time()
        try:
            app = self.connect()
            hosted = cascades(app)
        except Exception as error:  # the app may simply not be running
            # connect() already composes the specific message, including the cooldown
            # countdown; fall back to the recorded reason only if it did not.
            detail = str(error) or self._discovery_reason
            self.state.update(online=False, reason=detail)
            self.state["last_error"] = detail
            return
        self.state.update(running=True, online=True, cascades=len(hosted), reason="已连接原生应用")
        self.state["last_error"] = None

        leased = self.advertise(hosted)
        jobs = leased.get("jobs") or []
        for job in jobs:
            self.start_delivery(job)

    def start_delivery(self, job):
        cascade_id = job.get("session")
        if not cascade_id:
            return
        with self._lock:
            if cascade_id in self._busy:
                # Should be unreachable now that busy sessions advertise running;
                # recorded rather than silently dropped so it can be seen.
                self._session_reason[cascade_id] = "已在执行，未重复派发"
                self.state["last_error"] = "运行时为在途会话再次派发了任务"
                return
            self._busy.add(cascade_id)
            self._session_reason[cascade_id] = "已交付，执行中"
        thread = threading.Thread(target=self._deliver, args=(job,),
                                  daemon=True, name=f"AntigravityDeliver-{cascade_id[:8]}")
        with self._lock:
            self._threads[cascade_id] = thread
        thread.start()

    def guard(self, job):
        """Re-check that this job may still be delivered right now."""
        cascade_id = job.get("session")
        projects = {p["id"]: p for p in self.panel.store.snapshot()["projects"]}
        project = projects.get(job.get("project"))
        if not project or project.get("demo"):
            return "项目不存在或为示例项目"
        if project.get("paused"):
            return "项目已暂停"
        if project.get("closed"):
            return "项目已结束"
        runtime = self.panel.runtime.snapshot()
        bindings = {b["agent"]: b for b in runtime["bindings"]
                    if b["project"] == job.get("project")}
        bound = bindings.get("antigravity")
        if not bound or bound["session"] != cascade_id:
            return "会话已换绑，原租约不再有效"
        if bound.get("generation") is not None and job.get("generation") is not None \
                and bound["generation"] != job["generation"]:
            return "绑定轮次已变更，原租约不再有效"
        pinned = project.get("discussion_workspaces", {}).get("antigravity")
        if pinned:
            host = next((h for h in runtime.get("hosts", []) if h["agent"] == "antigravity" and h["online"]), {})
            if not Runtime._advertised_workspace(host.get("sessions", []), cascade_id, pinned):
                return "Antigravity 当前未报告确认的讨论工作区，已停止派发"
        selected = (job.get("model_selection") or {}).get("model")
        return self.model_refusal(cascade_id, project, selected)

    def model_refusal(self, cascade_id, project=None, selected=None):
        """Refuse to dispatch on a model the user has ruled out.

        Check the explicit per-project choice, or the model the application
        recorded for the session when there is no explicit choice.

        `project` is threaded through explicitly rather than stashed on the
        instance: several `_deliver` threads can be running at once, and a shared
        slot would let one project's scope decide another project's dispatch.
        """
        allowed = self.allowed_models(project)
        if allowed is None:
            return "模型限制记录无法读取，不能确认真实允许范围，已拒绝派发"
        if allowed == _NOTHING_ALLOWED:
            return ("模型限制与本次收窄条件没有交集，没有任何模型被允许，已拒绝派发")
        if not allowed:
            return None
        used = selected or self.session_model(cascade_id)
        if not used:
            return "会话尚未记录所用模型，无法确认是否符合用户的模型限制"
        if used not in allowed:
            return (f"会话所用模型 {used} 不在用户允许的范围内"
                    f"（{'、'.join(sorted(allowed))}），已拒绝派发")
        return None

    def allowed_models(self, project=None):
        """Models this panel may dispatch on for `project`, or an empty set.

        Read fresh on every call: the record is a standing decision, and a caller
        must be able to lift a restriction without this process being rebuilt. An
        unusable record yields `None`, which makes every dispatch fail closed —
        "cannot confirm" must never be read as "allowed".
        """
        from . import policy
        store = getattr(self.panel, "store", None)
        data_dir = getattr(getattr(store, "path", None), "parent", None)
        recorded = policy.allowed_ids(data_dir, project) if data_dir else set()
        raw = os.environ.get(self.MODEL_POLICY_ENV, "").strip()
        extra = {m.strip() for m in raw.split(",") if m.strip()}
        if recorded is None:
            return None
        if not recorded:
            # No record covers this project, so a per-run variable may set the
            # rule. It cannot widen one that was already recorded: a restriction
            # the user asked for is not something an environment variable gets to
            # override.
            return frozenset(extra) if extra else frozenset()
        if extra:
            # Narrowing only. An intersection cannot add a model that the record
            # excluded; it can only remove ones it allowed. An empty intersection
            # means the two rules admit nothing, which must forbid dispatch rather
            # than read as "unrestricted" — the two are the same value otherwise.
            narrowed = recorded & extra
            return frozenset(narrowed) if narrowed else _NOTHING_ALLOWED
        return frozenset(recorded)

    def _deliver(self, job):
        cascade_id = job["session"]
        # `release` starts closed and is opened only by evidence that nothing is
        # running. `accepted` is set by the worker the moment the app takes the
        # message, so an exception during observation still counts as an in-flight
        # turn rather than a failed send.
        release = False
        accepted = [False]

        def mark_accepted():
            accepted[0] = True
            with self._lock:
                self._session_reason[cascade_id] = "已接受，执行中"

        try:
            app = self.connect()
            selected = (job.get("model_selection") or {}).get("model")
            if selected and not any(entry["model"] == selected for entry in app.models()):
                error = "项目选择的模型已不在 Antigravity 原生模型目录中。"
                self.panel.runtime.receipt("antigravity", {"id": job["id"], "status": "failed", "detail": error})
                release = True
                return
            reported = self._reported.setdefault(cascade_id, {})
            steps_before = app.steps(cascade_id)
            for index, step in enumerate(steps_before):
                reported.setdefault(index, step.get("status"))
            outcome = run_job(app, self.panel.runtime, "antigravity", cascade_id, job,
                              selected or self.model or self.session_model(cascade_id),
                              reported, guard=self.guard, steps_before=len(steps_before),
                              on_accepted=mark_accepted)
            result = (outcome or {}).get("outcome")
            if result == "settled":
                release = True
                with self._lock:
                    self.state["delivered"] += 1
                    self._session_reason[cascade_id] = "已交付并执行完成"
            else:
                # Not finished yet. Keep observing the app until it says the turn
                # is over; releasing the session now would let a second delivery
                # land inside a live turn.
                with self._lock:
                    self.state["timeouts"] += 1
                    self._session_reason[cascade_id] = "执行较久，仍在观察"
                settled_outcome = self.observe_until_settled(app, cascade_id, job, reported)
                release = settled_outcome
                with self._lock:
                    self._session_reason[cascade_id] = (
                        "观察结束，执行完成" if settled_outcome else "观察中断，未确认结束")
        except Exception as error:
            with self._lock:
                self.state["last_error"] = str(error)
                if accepted[0]:
                    # The app took the message, so a turn may be running. Never
                    # release the session here and never resend automatically.
                    self.state["unknown"] = self.state.get("unknown", 0) + 1
                    self._session_reason[cascade_id] = "已接受但结果未知，保留在途"
                else:
                    self._session_reason[cascade_id] = "发送失败，未自动重发"
                    release = True
        finally:
            if release:
                with self._lock:
                    self._busy.discard(cascade_id)
                    self._threads.pop(cascade_id, None)

    def observe_until_settled(self, app, cascade_id, job, reported):
        """Watch a long turn until the app reports it finished.

        Returns True when the turn ended (releasing the session) and False when
        the app went away or this loop is stopping.
        """
        from .antigravity_worker import observe_steps, settled
        while not self.stop_flag.is_set():
            self.panel.runtime.lease(job["id"])
            time.sleep(OBSERVE)
            try:
                steps = app.steps(cascade_id)
            except Exception as error:
                with self._lock:
                    self.state["last_error"] = f"观察中断：{error}"
                return False
            reported = observe_steps(self.panel.runtime, "antigravity", cascade_id,
                                     steps, reported)
            if settled(steps):
                with self._lock:
                    self.state["delivered"] += 1
                return True
        return False

    def session_model(self, cascade_id):
        """The model this session is actually running on; never a global guess.

        The cascade summary carries no model field, but every step the app
        produced records `metadata.modelUsage.model`. The newest such value is the
        session's own model, taken from the app's own record of what it ran — not
        from the catalogue order, which would silently switch models.

        Returns None when no step reports one, so the caller reports "needs a
        choice" instead of inventing one.
        """
        try:
            steps = self.connect().steps(cascade_id)
        except Exception:
            return None
        for step in reversed(steps):
            usage = (step.get("metadata") or {}).get("modelUsage") or {}
            if usage.get("model"):
                return usage["model"]
        return None

    def run(self):
        while not self.stop_flag.is_set():
            try:
                self.tick()
            except Exception as error:
                self.state["last_error"] = str(error)
            self.stop_flag.wait(TICK)

    def stop(self):
        self.stop_flag.set()
