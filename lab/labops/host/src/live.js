/** In-process live state for the read-only dashboard. */
export class LiveState {
  constructor({ harness, root, context, audit }) {
    this.harness = harness;
    this.root = root;
    this.context = context;
    this.audit = audit;
    this.watch = null;
    this.taskObservation = null;
    this.auditOff = null;
    this.transcript = null;
    this.tasks = { tasks: {} };
    this.decisions = [];
    this.rev = { transcript: 0, tasks: 0, decisions: 0 };
    this.listeners = new Map([
      ["transcript", new Set()],
      ["tasks", new Set()],
      ["decisions", new Set()],
    ]);
  }

  async start() {
    this.watch = await this.root.watch(this.context, { min: 50, max: 100 });
    this.transcript = this.watch.value;
    this.watch.start(async (call) => {
      if (call.kind !== "value") {
        return;
      }
      this.transcript = call.value;
      this.rev.transcript += 1;
      this.emit("transcript");
    });

    this.taskObservation = await this.harness.observeTaskGraph(
      {
        advance: (call) => {
          if (call.kind !== "value") {
            return;
          }
          this.tasks = call.value;
          this.rev.tasks += 1;
          this.emit("tasks");
        },
        end: () => {},
      },
      this.context,
    );
    this.tasks = this.taskObservation.value;

    this.decisions = (await this.audit.tail(0, 300)).filter((row) => row.action === "gate.decision");
    this.auditOff = this.audit.onAppend((row) => {
      if (row.action !== "gate.decision") {
        return;
      }
      this.decisions.push(row);
      if (this.decisions.length > 500) {
        this.decisions.splice(0, this.decisions.length - 500);
      }
      this.rev.decisions += 1;
      this.emit("decisions");
    });
  }

  subscribe(kind, listener) {
    const set = this.listeners.get(kind);
    if (!set) {
      return () => {};
    }
    set.add(listener);
    return () => set.delete(listener);
  }

  emit(kind) {
    const set = this.listeners.get(kind);
    if (!set) {
      return;
    }
    for (const listener of set) {
      try {
        listener(this.rev[kind]);
      } catch {
        // A dead SSE client must not affect the host.
      }
    }
  }

  async stop() {
    if (this.auditOff) {
      this.auditOff();
      this.auditOff = null;
    }
    if (this.taskObservation) {
      this.taskObservation.detach();
      this.taskObservation = null;
    }
    if (this.watch) {
      await this.watch.stop().catch(() => {});
      this.watch = null;
    }
    this.listeners.forEach((set) => set.clear());
  }
}
