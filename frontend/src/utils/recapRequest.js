// The saved snapshot retains the exact session object while this tab stays open.
// Returning to a pending recap changes its recipient without sending another POST.
export function createRecapRequest(load) {
  let pending = null;

  return {
    startedAt(session) {
      return pending && pending.session === session ? pending.startedAt : undefined;
    },
    show(session, receive) {
      if (pending?.session === session) {
        pending.receive = receive;
        return;
      }
      const task = { session, receive, startedAt: Date.now() };
      pending = task;
      function finish(report, error) {
        if (pending !== task) return;
        pending = null;
        task.receive(report, error);
      }
      load(session).then(data => finish(data.report), error => finish("", error));
    },
    leave(receive) {
      if (pending) pending.receive = receive;
    },
  };
}
