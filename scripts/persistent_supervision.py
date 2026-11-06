"""Foreground root supervision. Unknown descendant exit permanently blocks reuse."""
import signal
import threading
from apps.api.workbench_writer import RuntimeWriter,require_owner


def supervise(root,pidfile):
    from scripts.manage import _start_services,lifecycle_lock,write_process_record
    stop=threading.Event();previous={};children=[];state=None
    def cancel(*_):stop.set()
    control=root.parent/('.'+root.name+'-lifecycle')
    # The main thread is both signal receiver and direct parent of the roots.
    with RuntimeWriter(control):
        try:
            for sig in (signal.SIGTERM,signal.SIGINT):
                previous[sig]=signal.signal(sig,cancel)
            with lifecycle_lock(root):
                children,state=_start_services(root,pidfile,persistent=True,cancel_requested=stop.is_set)
            while not stop.wait(.1):
                require_owner(control)
                if any(child.poll() is not None for _,child in children):
                    state['reason']='ROOT_EXITED';break
        finally:
            try:
                if state is not None:
                    state['status']='SUPERVISION_STOPPING';state['tree_exit_proven']=False
                    # Even if the record cannot be written, attempt root cleanup.
                    try:write_process_record(pidfile,state)
                    finally:
                        for _,child in reversed(children):
                            try:
                                if child.poll() is None:child.terminate()
                            except OSError:pass
                        for _,child in reversed(children):
                            try:child.wait(timeout=10)
                            except Exception:pass
                    state['status']='SUPERVISION_STOPPED_TREE_UNPROVEN' if all(p.poll() is not None for _,p in children) else 'CLEANUP_REQUIRED'
                    state['roots_exited']=all(p.poll() is not None for _,p in children)
                    write_process_record(pidfile,state)
            finally:
                for sig,handler in previous.items():signal.signal(sig,handler)
    # Never remove the record: root exit is not descendant containment evidence.
    raise SystemExit('SUPERVISION_TREE_EXIT_UNPROVEN：监督已结束，记录保留，禁止自动恢复。')
