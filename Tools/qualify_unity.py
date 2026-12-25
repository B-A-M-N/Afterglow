"""Offline import from the exact kit using a fresh project with the installed SDK."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil
import zipfile
import unity_gate
import unity_probe

tools=Path(__file__).resolve().parent


def main(archive,expected,seed,destination):
    if hashlib.sha256(archive.read_bytes()).hexdigest()!=expected:
        raise SystemExit("unexpected package")
    root=Path(tempfile.mkdtemp(dir=destination,prefix="Rehearsal-"))
    print("Test root",root,flush=True)
    project=root/"Unity"
    for name in ("Packages","ProjectSettings"):
        shutil.copytree(seed/name,project/name)
    (project/"Assets"/"SerializedUdonPrograms").mkdir(parents=True)
    with zipfile.ZipFile(archive) as z:
        pkg=root/"Afterglow-World.unitypackage"
        pkg.write_bytes(z.read("Afterglow/World/"+pkg.name))
        print("Importing",hashlib.sha256(pkg.read_bytes()).hexdigest())
        log=root/"import.log"
        subprocess.run([unity_probe.UNITY,"-batchmode","-nographics","-quit","-projectPath",str(project),
                       "-importPackage",str(pkg),"-logFile",str(log)],capture_output=True,timeout=900,check=True)
        issues,notes=unity_gate.gate(log.read_text(errors="replace"),"Import package from :", "Batchmode quit successfully invoked")
        print("import",issues,notes)
        if issues:
            raise SystemExit(1)
        scripts=[s for s in z.namelist() if s.startswith("Afterglow/World/Assets/") and s.endswith(".cs")]
        if not scripts or any((project/s.split("/",2)[-1]).read_bytes()!=z.read(s) for s in scripts):
            raise SystemExit("imported scripts do not match kit")
    probes=project/"Assets"/"AfterglowImportProbe"/"Editor"
    shutil.copytree(tools/"UnityProbes",probes)
    for method in ("AfterglowPrepareProbe.Run","AfterglowGenerateProbe.Run","AfterglowReopenProbe.Run"):
        if unity_probe.main(["--project",str(project),"--method",method,"--logs",str(root)]):
            raise SystemExit(1)
    scene=project/"Assets"/"Afterglow"/"Afterglow-Clean.unity"
    subprocess.run([sys.executable,"-B",str(tools/"release_test.py"),str(archive),"--scene",str(scene)],check=True)
    result=subprocess.run([sys.executable,"-B",str(tools/"deployment_check.py"),str(scene)],capture_output=True,text=True)
    print(result.stdout)
    if result.returncode!=1 or "example-only" not in result.stdout:
        raise SystemExit("the sample must be refused because it is a placeholder")
    print("PASS import + prepare + generate + reopen + sample refusal")


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve(),Path(sys.argv[4]).resolve())
