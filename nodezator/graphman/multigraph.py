"""Facility for executing multiple graphs (subgraphs) independently.

A graph file in nodezator may hold multiple disconnected graphs
(subgraphs) on the same canvas. This module provides a manager
which detects each disconnected graph and allows each one of them
to be executed/stopped independently of the others.

Execution happens in a single background worker thread so the
interface remains responsive while a graph runs. Nodes are executed
by a private Execution instance (see graphman.execution) which
returns an outcome dict; the main thread is responsible for
presenting dialogs/status messages and updating the UI state.
"""

### standard library imports

from threading import Thread, Event, Condition

from collections import deque

from time import time


### local imports

from .execution import Execution, present_execution_outcome

from .utils import yield_subgraphs


### constants

STATE_IDLE = "idle"
STATE_QUEUED = "queued"
STATE_RUNNING = "running"
STATE_STOPPING = "stopping"
STATE_DONE = "done"
STATE_ERROR = "error"
STATE_STOPPED = "stopped"

## states in which a graph is considered busy
BUSY_STATES = (STATE_QUEUED, STATE_RUNNING, STATE_STOPPING)


### helper functions


def _node_topleft(node):
    """Return a (x, y) tuple used to sort nodes/graphs by position."""
    rect = getattr(node, "rect", None)

    if rect is None:
        return (0, 0)

    try:
        return (rect.left, rect.top)
    except AttributeError:
        try:
            return (rect.x, rect.y)
        except AttributeError:
            return (0, 0)


def _graph_sort_key(nodes):
    """Sort key for a graph, based on the position of its nodes."""
    positions = [_node_topleft(node) for node in nodes]

    return (
        min(x for x, _ in positions),
        min(y for _, y in positions),
    )


### classes


class Subgraph:
    """Record representing one disconnected graph on the canvas."""

    __slots__ = ("index", "key", "nodes", "name")

    def __init__(self, index, nodes):
        self.index = index
        self.nodes = list(nodes)
        self.key = frozenset(self.nodes)
        self.name = "Graph {}".format(index + 1)


class MultiGraphManager:
    """Detect disconnected graphs on canvas and run them independently."""

    def __init__(self):
        ### list of Subgraph instances currently present on the canvas
        self.graphs = []

        ## map from graph key (frozenset of nodes) to its subgraph
        self._graph_map = {}

        ### map from graph key to a dict describing its execution state
        self.states = {}

        ### queue of (key, subgraph, stop_event) waiting to be run
        self._queue = deque()

        ### outcomes produced by worker thread, to be consumed
        ### by the main thread in the update() method
        self._finished = deque()

        ### key of the graph being executed by the worker (if any)
        self._current_key = None

        ### condition variable used to synchronise main thread
        ### and worker thread
        self._cond = Condition()

        ### worker thread/flag
        self._worker = None

        ### last structural signature computed
        self._signature = None

    ### detection of graphs

    def refresh(self, nodes=None):
        """Detect disconnected graphs among given nodes and update state.

        Called from the main thread. If the graph structure did not
        change since last call, this is a cheap operation.
        """
        if nodes is None:
            return False

        ### compute connected components

        components = []

        for subgraph_nodes in yield_subgraphs(nodes):

            ## ignore components which contain only non-executable
            ## objects (like text blocks), since they aren't graphs
            ## meant to be executed

            if not any(hasattr(node, "main_callable") for node in subgraph_nodes):
                continue

            components.append(subgraph_nodes)

        ### sort graphs according to their position on canvas, so
        ### numbering is stable and predictable

        components.sort(key=_graph_sort_key)

        signature = tuple(frozenset(comp) for comp in components)

        if signature == self._signature:
            return False

        self._signature = signature

        ### rebuild graph list, reusing state of graphs that
        ### remained unchanged (same nodes)

        self.graphs = []
        self._graph_map = {}

        for index, comp in enumerate(components):

            subgraph = Subgraph(index, comp)

            # keep previously stored state, if any
            if subgraph.key not in self.states:
                self.states[subgraph.key] = self._new_state()

            self.graphs.append(subgraph)
            self._graph_map[subgraph.key] = subgraph

        ### drop states of graphs that no longer exist

        for key in list(self.states):

            if key not in self._graph_map:

                state = self.states[key]

                # don't drop states of graphs currently executing;
                # their outcome will simply be ignored when finished

                if state["state"] not in BUSY_STATES:
                    del self.states[key]

        return True

    @staticmethod
    def _new_state():
        return {
            "state": STATE_IDLE,
            "message": "",
            "time": 0.0,
            "executed": 0,
        }

    def get_state(self, subgraph):
        """Return state dict of given Subgraph."""
        return self.states.get(
            subgraph.key,
            {
                "state": STATE_IDLE,
                "message": "",
                "time": 0.0,
                "executed": 0,
            },
        )

    def get_state_by_key(self, key):
        return self.states.get(key)

    ### control operations (called from main thread)

    def run(self, key):
        """Request execution of graph identified by given key."""
        subgraph = self._graph_map.get(key)

        if subgraph is None:
            return False

        state = self.states.setdefault(key, self._new_state())

        if state["state"] in BUSY_STATES:
            return False

        state["state"] = STATE_QUEUED
        state["message"] = ""
        state["time"] = 0.0
        state["executed"] = 0
        state["stop_event"] = Event()

        with self._cond:
            self._queue.append((key, subgraph))
            self._ensure_worker()
            self._cond.notify()

        return True

    def stop(self, key):
        """Request interruption of a queued/running graph."""
        state = self.states.get(key)

        if state is None:
            return False

        current = state["state"]

        if current == STATE_QUEUED:

            state["state"] = STATE_STOPPED
            state["message"] = "Stopped before starting"

            stop_event = state.get("stop_event")

            if stop_event is not None:
                stop_event.set()

            with self._cond:
                try:
                    self._queue.remove((key, self._graph_map.get(key)))
                except ValueError:
                    pass

            return True

        if current == STATE_RUNNING:
            state["state"] = STATE_STOPPING
            state["message"] = "Stopping..."
            stop_event = state.get("stop_event")

            if stop_event is not None:
                stop_event.set()

            return True

        return False

    def run_all(self):
        """Request execution of all graphs."""
        changed = False

        for subgraph in self.graphs:

            if self.states[subgraph.key]["state"] not in BUSY_STATES:
                changed = self.run(subgraph.key) or changed

        return changed

    def stop_all(self):
        """Request interruption of all queued/running graphs."""
        changed = False

        for subgraph in self.graphs:

            if self.states[subgraph.key]["state"] in BUSY_STATES:
                changed = self.stop(subgraph.key) or changed

        return changed

    def any_busy(self):
        return any(
            self.states[s.key]["state"] in BUSY_STATES for s in self.graphs
        )

    ### worker thread

    def _ensure_worker(self):
        """Create worker thread if it isn't alive yet (must hold lock)."""
        if self._worker is None or not self._worker.is_alive():
            self._worker = Thread(
                target=self._worker_loop,
                name="nodezator-graph-runner",
                daemon=True,
            )
            self._worker.start()

    def _worker_loop(self):
        """Execute queued graphs one at a time."""

        while True:

            with self._cond:

                while not self._queue:
                    self._cond.wait()

                key, subgraph = self._queue.popleft()
                self._current_key = key

            state = self.states.get(key)
            stop_event = state.get("stop_event") if state else None

            ## if graph was removed from canvas, skip it

            if key not in self._graph_map:

                with self._cond:
                    self._finished.append((key, None))
                    self._current_key = None

                continue

            ## if stop was requested before it even started, skip it

            if stop_event is not None and stop_event.is_set():
                outcome = {
                    "status": "stopped",
                    "dialog": None,
                    "status_message_key": "Execution stopped by user.",
                    "status_message_args": (),
                    "tracked_total": 0.0,
                    "executed_count": 0,
                    "graph_time": 0.0,
                    "error_node": None,
                    "error": None,
                }

            else:

                runner = Execution()
                start_time = time()

                try:
                    outcome = runner.run_execution(
                        requested_nodes=subgraph.nodes,
                        all_nodes=subgraph.nodes,
                        stop_event=stop_event,
                    )

                except BaseException as err:

                    outcome = {
                        "status": "error",
                        "dialog": (
                            "An unexpected error occurred during graph"
                            " execution: {}".format(err),
                            "error",
                        ),
                        "status_message_key": None,
                        "status_message_args": (),
                        "tracked_total": 0.0,
                        "executed_count": 0,
                        "graph_time": time() - start_time,
                        "error_node": None,
                        "error": err,
                    }

                outcome["wall_time"] = time() - start_time

            with self._cond:
                self._finished.append((key, outcome))
                self._current_key = None

    ### main thread update

    def update(self):
        """Process outcomes produced by worker; returns list of processed keys.

        Must be called from the main thread (e.g. once per frame).
        """
        ### promote queued graph to "running" if the worker
        ### is working on it

        current_key = None

        with self._cond:

            current_key = self._current_key

        if current_key is not None:

            state = self.states.get(current_key)

            if state is not None and state["state"] == STATE_QUEUED:
                state["state"] = STATE_RUNNING

        ### consume finished outcomes

        finished = []

        with self._cond:
            while self._finished:
                finished.append(self._finished.popleft())

        if not finished:
            return []

        processed = []

        for key, outcome in finished:

            state = self.states.get(key)

            if state is not None:

                state.pop("stop_event", None)

                if outcome is None:
                    state["state"] = STATE_IDLE

                else:

                    status = outcome["status"]

                    if status == "done":

                        state["state"] = STATE_DONE
                        state["time"] = outcome.get("tracked_total", 0.0)
                        state["executed"] = outcome.get("executed_count", 0)

                        message_key = outcome.get("status_message_key")

                        if message_key:
                            from ..translation import tr

                            state["message"] = tr(message_key).format(
                                *outcome.get("status_message_args", ())
                            )

                    elif status == "stopped":

                        state["state"] = STATE_STOPPED
                        state["executed"] = outcome.get("executed_count", 0)
                        state["message"] = "Execution stopped by user."

                    elif status == "info":

                        state["state"] = state.get("state", STATE_IDLE)

                        if state["state"] in BUSY_STATES:
                            state["state"] = STATE_IDLE

                        state["message"] = ""

                    elif status == "error":

                        state["state"] = STATE_ERROR
                        state["executed"] = outcome.get("executed_count", 0)
                        state["message"] = "Execution error"

            ### display dialog/status message to user
            ### (we're in the main thread, so it's safe)

            if outcome is not None:

                status = outcome.get("status")

                if status in ("error", "info"):

                    dialog = outcome.get("dialog")

                    if dialog:

                        message, level_name = dialog

                        from ..dialog import create_and_show_dialog

                        create_and_show_dialog(message, level_name=level_name)

                elif status == "done":

                    from ..our3rdlibs.behaviour import set_status_message

                    message_key = outcome.get("status_message_key")

                    if message_key:
                        from ..translation import tr

                        set_status_message(
                            tr(message_key).format(
                                *outcome.get("status_message_args", ())
                            )
                        )

            processed.append(key)

        return processed