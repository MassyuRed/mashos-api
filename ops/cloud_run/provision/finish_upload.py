"""Reconcile a trial upload. CLI access stays bound to one interrupted upload."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from urllib import request,error

PIN="46cff8653b1d71a305a95868ed6a96dea52103f2bcb2c1fe696b86a3e1e2b355"
TRIAL="5ede74505be10c304aa14d1a91b3db33bbcb116b9e692679ad04b2da161b78bb"
AR="https://artifactregistry.googleapis.com/v1/"
RUN="https://run.googleapis.com/v2/"
SM="https://secretmanager.googleapis.com/v1/"
REGION="asia-northeast1"
MARK="Emlis disposable synthetic reply trial"


def demand(value,label):
    if not value:
        raise SystemExit("Emlis-STOP "+label)


def sha(s):
    return hashlib.sha256(s.encode()).hexdigest()


def gcloud(*args):
    proc=subprocess.run(["gcloud",*args,"--quiet"],stdin=subprocess.DEVNULL,capture_output=True,
        timeout=100,env=dict(os.environ,CLOUDSDK_CORE_LOG_HTTP="false",CLOUDSDK_CORE_DISABLE_FILE_LOGGING="true"))
    demand(proc.returncode==0,"google-login")
    return proc.stdout.strip().decode()


class LocalOnly(request.HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def target():
    rows=json.loads(gcloud("projects","list","--format=json(projectId,projectNumber,name,lifecycleState,labels)"))
    matching=[(p["projectId"],str(p["projectNumber"])) for p in rows
              if p.get("lifecycleState")=="ACTIVE" and (p.get("labels") or {}).get("emlis-managed")=="production-v1"
              and sha(str(p["projectNumber"])+":"+p["projectId"])==PIN]
    demand(len(matching)==1,"target")
    return matching[0]


def session(project):
    token=gcloud("auth","print-access-token","--project="+project)
    opener=request.build_opener(LocalOnly())
    def query(url,method="GET",optional=False):
        req=request.Request(url,method=method)
        req.add_unredirected_header("Authorization","Bearer "+token)
        try:
            with opener.open(req,timeout=40) as response:
                return json.load(response)
        except error.HTTPError as exc:
            if exc.code==404 and optional:
                return None
            area="job" if url.startswith(RUN) else "settings" if url.startswith(SM) else "storage"
            raise SystemExit(f"Emlis-STOP {area}-{method}-{exc.code}") from None
    return query


def finish(q,project,number,stamp):
    demand(re.fullmatch(r"m[a-f0-9]{14}",stamp) and sha(stamp)==TRIAL,"trial")
    return _finish(q,project,number,stamp,current=False)


def finish_current(q,project,number,stamp):
    """Only called from the trial's finally block after its own job cleanup."""
    demand(sha(number+":"+project)==PIN,"target")
    demand(re.fullmatch(r"m[a-f0-9]{14}",stamp) and sha(stamp)!=TRIAL,"trial")
    return _finish(q,project,number,stamp,current=True)


def _finish(q,project,number,stamp,*,current):
    name="emlis-measure-"+stamp
    root=f"projects/{project}/locations/{REGION}/"
    path=root+"repositories/"+name
    acceptable={path,path.replace(project,number,1)}
    job=root+"jobs/"+name
    job_names={job,job.replace(project,number,1)}
    def deleted(row):
        labels=row.get("labels") or {}
        return (current and row.get("deleteTime") and row.get("name") in job_names
                and labels.get("emlis-stamp")==stamp and labels.get("emlis")=="measure")
    def check_jobs():
        row=q(RUN+job,optional=True)
        demand(row is None or deleted(row),"job-present")
        fields="name,deleteTime,labels" if current else "name"
        listing=q(RUN+root+f"jobs?pageSize=100&fields=jobs({fields}),nextPageToken")
        names=[x["name"].split("/")[-1] for x in listing.get("jobs",[]) if not deleted(x)]
        demand(not listing.get("nextPageToken") and sorted(names)==["emlis-daily","emlis-push"],"jobs")
    def check():
        check_jobs()
        repo=q(AR+path,optional=True)
        if repo is None:
            return None
        demand(repo["name"] in acceptable and repo.get("description")==MARK
               and repo.get("labels",{}).get("emlis-measure")==stamp and repo["format"]=="DOCKER"
               and repo.get("mode","STANDARD_REPOSITORY")=="STANDARD_REPOSITORY","identity")
        packages=q(AR+path+"/packages?pageSize=10")
        demand(not packages.get("nextPageToken") and all(x["name"] in {p+"/packages/trial" for p in acceptable}
               for x in packages.get("packages",[])),"other-package")
        return (repo["name"],repo["createTime"],repo.get("updateTime"),repo["labels"])
    before=check()
    if before is not None:
        demand(before==check(),"changed")
        op=q(AR+path,"DELETE")
        for _ in range(60):
            if op.get("done"):
                break
            key=op["name"]
            demand(re.fullmatch(rf"projects/({project}|{number})/locations/{REGION}/operations/[A-Za-z0-9_:.~-]+",key),"operation")
            time.sleep(2)
            op=q(AR+key)
        demand(op.get("done") and not op.get("error"),"operation-review")
        for delay in (0,2,4,8):
            time.sleep(delay)
            if q(AR+path,optional=True) is None:
                break
    demand(q(AR+path,optional=True) is None,"storage-remains")
    if current:
        check_jobs()
    # Only count enabled versions by their metadata. No secret value request.
    active=0
    for suffix in ("endpoint","api-key","model"):
        url=SM+"projects/"+number+"/secrets/emlis-worker-emlis-natural-reply-"+suffix+"/versions/1?fields=state"
        row=q(url,optional=True)
        active+=int(bool(row and row.get("state")=="ENABLED"))
    return "Emlis-CLEAN storage=0 job=0 settings="+str(active)+"/3"


if __name__=="__main__":
    try:
        arg,=sys.argv[1:]
        demand(sha(arg)==TRIAL,"trial")
        project,number=target()
        print(finish(session(project),project,number,arg))
    except (Exception,KeyboardInterrupt):
        raise SystemExit("Emlis-STOP inspection") from None
