"""Dedicated native part. See solidworks-cad-modeling 0.2.2 native-com.md."""
import os
from pathlib import Path
import time
import subprocess



def application(directory):
    import pythoncom
    import winreg
    import win32com.client as com
    clsid=winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,r"SldWorks.Application\CLSID")
    exe=Path(winreg.QueryValue(winreg.HKEY_CLASSES_ROOT,"CLSID\\"+clsid+"\\LocalServer32").strip('"'))
    lib=pythoncom.LoadTypeLib(str(exe.with_name("sldworks.tlb")))
    a=lib.GetLibAttr()
    module=com.gencache.EnsureModule(a[0],a[1],a[3],a[4])
    def wrap(obj,name):
        return getattr(module,name)(obj._oleobj_.QueryInterface(getattr(module,name).CLSID,pythoncom.IID_IDispatch)) if obj is not None else None
    # Spawn inside the existing owned worker. Never attach to a user's active document.
    proc=subprocess.Popen([str(exe),"/r"],cwd=directory)
    try:
        context=pythoncom.CreateBindCtx(0)
        rot=pythoncom.GetRunningObjectTable()
        until=time.monotonic()+120
        while time.monotonic()<until and proc.poll() is None:
            for item in rot:
                try:
                    label=item.GetDisplayName(context,None)
                    if label.lstrip("!").lower()!=f"solidworks_pid_{proc.pid}":
                        continue
                    app=module.ISldWorks(rot.GetObject(item).QueryInterface(pythoncom.IID_IDispatch))
                    if app.GetProcessID()==proc.pid and app.RevisionNumber():
                        return app,wrap
                except pythoncom.com_error:
                    continue
            time.sleep(.4)
        raise RuntimeError("dedicated SolidWorks did not register its own PID")
    except BaseException:
        if proc.poll() is None:
            proc.terminate()
        raise


def export(program,folder):
    from .geometry_program import operations
    app,wrap=application(folder)
    part=folder/"core.SLDPRT"
    step=folder/"core.step"
    try:
        template=os.getenv("P2S_SW_TEMPLATE") or str(Path(os.environ["ProgramData"])/"SOLIDWORKS"/
                 ("SOLIDWORKS "+str(1992+int(app.RevisionNumber().split('.')[0])))/"templates"/"gb_part.prtdot")
        doc=wrap(app.NewDocument(template,0,0.,0.),"IModelDoc2")
        if not doc:
            raise ValueError("expected XY part template, set P2S_SW_TEMPLATE")
        app.CommandInProgress=True
        wrap(doc.ActiveView,"IModelView").EnableGraphicsUpdate=False
        def volume(model):
            bodies=wrap(model,"IPartDoc").GetBodies2(0,False)
            if len(bodies)!=1:
                raise ValueError("expected one contiguous solid")
            return wrap(bodies[0],"IBody2").GetMassProperties(1.)[3]*1e9
        plane=wrap(doc.FirstFeature(),"IFeature")
        while plane and plane.GetTypeName2()!="RefPlane":
            plane=wrap(plane.GetNextFeature(),"IFeature")
        sketch=wrap(doc.SketchManager,"ISketchManager")
        feats=wrap(doc.FeatureManager,"IFeatureManager")
        x,y,z=program["spec"]["extent_mm"]
        ops=[("solid_box",[0,x,0,y,0,z])]+operations(program["script"],program["parameters"])
        for i,(op,args) in enumerate(ops):
            doc.ClearSelection2(True)
            if not plane.Select2(False,0):
                raise ValueError("reference plane selection")
            sketch.InsertSketch(True)
            sketch.AddToDB=True
            try:
                *coords,lo,hi=[v/1000 for v in args]
                if op.endswith("box"):
                    u,v,w,t=coords
                    sketch.CreateCornerRectangle(u,w,0.,v,t,0.)
                else:
                    u,v,d=coords
                    sketch.CreateCircleByRadius(u,v,0.,d/2)
            finally:
                sketch.AddToDB=False

            sketch.InsertSketch(True)
            sk=wrap(doc.FeatureByPositionReverse(0),"IFeature")
            if sk.GetTypeName2()!="ProfileFeature":
                raise ValueError("expected freshly authored profile")
            if not sk.Select2(False,0):
                raise ValueError("sketch selection")
            cut=op.startswith("fluid")
            head=[True,False,cut,0,0,hi-lo,0.,False,False,False,False,0.,0.,False,False,False,False]
            offset=[3 if lo else 0,lo,False]
            raw=(feats.FeatureCut4(*head,False,True,True,False,False,False,*offset,False) if cut
                 else feats.FeatureExtrusion3(*head,True,True,True,*offset))
            feat=wrap(raw,"IFeature")
            if not feat:
                raise ValueError(f"SolidWorks feature {i} failed: {op} {args}")
            feat.Name=f"CHT_{i}_{op}"
            print("feature",i,op,flush=True)
        if not doc.ForceRebuild3(False):
            raise ValueError("native rebuild error")
        original=volume(doc)
        warnings=[]
        for file in (part,step):
            doc.ClearSelection2(True)
            ok,err,warn=wrap(doc.Extension,"IModelDocExtension").SaveAs(str(file),0,1,None,0,0)
            warnings.append(warn)
            if not ok or err or not file.stat().st_size:
                raise RuntimeError(f"save failed {file.name}: {err}")
        app.CloseDoc(doc.GetTitle())
        reopened,err,warn=app.OpenDoc6(str(part),1,3,"",0,0)
        if err or not reopened or abs(volume(reopened)-original)>1e-6:
            raise ValueError("native part reload mismatch")
        return dict(pid=app.GetProcessID(),revision=app.RevisionNumber(),features=len(ops),
                    warnings=warnings+[warn],solid_mm3=original,reopened=True)
    finally:
        app.CommandInProgress=False
        app.ExitApp()
