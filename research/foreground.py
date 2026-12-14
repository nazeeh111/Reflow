"""Observe the existing host timer alongside a mapped Reflow desktop on a test runner."""
from __future__ import annotations

from pathlib import Path
import tempfile
import threading
import time

from .measure import distribution


class DesktopTimer:
    """Only Tk's own thread accesses widgets. Collect one interval at a time."""
    def __init__(self,root):
        self.root=root
        self.cv=threading.Condition()
        self.samples=[]
        self.schedule()

    def schedule(self):
        due=time.perf_counter()+.05
        self.callback=self.root.after(50,self.tick,due)

    def tick(self,due):
        actual=time.perf_counter()
        visible=bool(self.root.winfo_viewable())
        with self.cv:
            self.samples.append((actual,max(0,(actual-due)*1000),visible))
            self.cv.notify_all()
        self.schedule()

    def __enter__(self):
        with self.cv:
            self.samples.clear()
        return self

    def __exit__(self,*args):
        # Include the final callback even if the UI stalls across the boundary.
        end=time.perf_counter()
        with self.cv:
            if not self.cv.wait_for(lambda:self.samples and self.samples[-1][0]>=end,timeout=5):
                raise RuntimeError("desktop callback stopped")
            if not all(shown for _,_,shown in self.samples):
                raise RuntimeError("desktop hidden")
            self.delay=distribution(t for _,t,_ in self.samples)


def run(fn):
    """Exercise the real UI and its normal event pump with a temporary empty library."""
    import tkinter
    from reflow.desktop import Desktop
    with tempfile.TemporaryDirectory() as directory:
        root=tkinter.Tk()
        app=Desktop(root,Path(directory))
        result=[]
        def measure():
            try:
                result.append((True,fn(timer)))
            except BaseException as exc:
                result.append((False,exc))
        root.update()
        if not root.winfo_viewable():
            raise RuntimeError("desktop unavailable")
        timer=DesktopTimer(root)
        def finish(_):
            root.after_cancel(timer.callback)
            app.close()
        def begin():
            if app.busy:
                root.after(60,begin)
            else:
                app.job(measure,finish,"Measuring local responsiveness…")
        begin()
        root.mainloop()
        [(ok,out)]=result
        if not ok:
            raise out
        return out
