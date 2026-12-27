# Read only: asks Resolve for names, versions and which project, page and timeline are open.
import time, DaVinciResolveScript as dvr
def t(label, f):
    s=time.time()
    try: r=f()
    except Exception as e: r="EXC %s: %s"%(type(e).__name__,e)
    print(label, "->", repr(r)[:160], "%.2fs"%(time.time()-s), flush=True); return r
r=t("scriptapp Resolve", lambda: dvr.scriptapp("Resolve"))
t("scriptapp unknown app", lambda: dvr.scriptapp("NoSuchApp"))
t("product", lambda: r.GetProductName())
t("version", lambda: (r.GetVersion(), r.GetVersionString()))
t("page", lambda: r.GetCurrentPage())
p=t("project", lambda: r.GetProjectManager().GetCurrentProject())
t("has name", lambda: bool(p.GetName()))
tl=t("timeline", lambda: p.GetCurrentTimeline())
t("timeline count", lambda: p.GetTimelineCount())
t("video tracks", lambda: tl.GetTrackCount("video"))
t("items on V1", lambda: len(tl.GetItemListInTrack("video",1) or []))
