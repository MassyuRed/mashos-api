"""Recover a lost aggregate report or a stale single trial. No creation or execution path."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import runpy
import sys
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
M = runpy.run_path(str(HERE / "measure_tokyo.py"))
I, G, require = M["I"], M["G"], M["require"]
PREFIX = "emlis-measure-"
STAMP = r"m[a-f0-9]{14}"


def query_name(value):
    return re.fullmatch(PREFIX + "(" + STAMP + ")",value)


def reports(q, config, now):
    cutoff = (now - timedelta(hours=24)).isoformat(timespec="seconds")
    payload = dict(resourceNames=["projects/" + config["project"]], pageSize=20, orderBy="timestamp desc",
        filter=(f'timestamp >= "{cutoff}" AND resource.type="cloud_run_job" AND '
                f'resource.labels.location="{M["REGION"]}" AND resource.labels.job_name=~"^{PREFIX}{STAMP}$" AND '
                f'textPayload:"{M["MARKER"].strip()}"'))
    response=q(M["LOGS"],payload,"POST")
    require(not response.get("nextPageToken"),"more-reports")
    rows={}
    for entry in response.get("entries",[]):
        labels=entry["resource"]["labels"]
        match=query_name(labels["job_name"])
        content=entry["textPayload"]
        require(match and labels["location"]==M["REGION"] and match[1] not in rows and
                content.startswith(M["MARKER"]) and len(content)<=5000,"report-identity")
        data=json.loads(content[len(M["MARKER"]):],object_pairs_hook=M["P"]["unique"])
        line=M["summary"](data)
        rows[match[1]]=line.replace("Emlis-9B-READY","Emlis-9B-LOG").replace("Emlis-STOP","Emlis-9B-LOG-FAILED")
    return rows


def resources(q, config):
    project=config["project"]
    root=M["location"](config)
    jobs=q(root+"?pageSize=100&fields=jobs(name,labels),nextPageToken")
    require(not jobs.get("nextPageToken"),"more-jobs")
    stamps=set()
    for row in jobs.get("jobs",[]):
        match=query_name(row["name"].split("/")[-1])
        if match:
            require(row["labels"].get("emlis")=="measure" and
                    row["labels"].get("emlis-stamp")==match[1],"job-labels")
            stamps.add(match[1])
    repos={}
    for row in I["_registry"](project,"repositories","list"):
        match=query_name(row["name"].split("/")[-1])
        if match:
            require(match[1] not in repos and I["_owned"](project,match[1]),"repository-identity")
            repos[match[1]]=row
    return stamps,repos


def stale(value,now):
    stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
    require(stamp.tzinfo and (now-stamp)>=timedelta(hours=1),"wait-one-hour")


def approved_target(q,config,stamp,now):
    require(re.fullmatch(STAMP,stamp),"stamp")
    jobs,repos=resources(q,config)
    require(stamp in jobs or stamp in repos,"nothing-to-remove")
    repo=repos.get(stamp)
    if repo:
        stale(repo["createTime"],now)
        if repo.get("updateTime"):
            stale(repo["updateTime"],now)
    url=M["location"](config)+"/"+PREFIX+stamp
    try:
        doc=q(url)
    except HTTPError as exc:
        if exc.code!=404 or stamp in jobs:
            raise
        return repo,None,None
    require(stamp in jobs,"job-list-drift")
    stale(doc["createTime"],now)
    execution=q(url+"/executions?pageSize=2")
    rows=execution.get("executions",[])
    require(not execution.get("nextPageToken") and len(rows)<=1 and
            len(rows)==doc.get("executionCount",0),"execution-count")
    if rows:
        row,=rows
        require(row.get("completionTime") and not row.get("runningCount") and
                not row.get("reconciling"),"still-running")
        stale(row["completionTime"],now)
    unit=doc["template"]["template"]
    source,=unit["containers"]
    spec=M["job"](config,stamp,source["image"],M["NAMES"])
    if source.get("args") == ["--live", "--cmee"]:
        spec["template"]["template"]["containers"][0]["args"] = ["--live", "--cmee"]
    M["owned"](doc,spec,url,config["number"],None)
    M["ready"]({**doc,"executionCount":0,"latestCreatedExecution":None},spec)
    return repo,doc,spec


def retire(q,config,stamp,now):
    prior=approved_target(q,config,stamp,now)
    require(sys.stdin.isatty() and input("元の処理が停止済みで、この試験だけを片付ける場合は yes を入力してください。\n").strip()=="yes","cancelled")
    repo,doc,spec=prior
    require(approved_target(q,config,stamp,now)==prior,"concurrent-change")
    if doc:
        url=M["location"](config)+"/"+PREFIX+stamp
        M["cleanup"](q,config,spec,url,doc["uid"])
    if repo:
        I["cleanup"](config["project"],stamp)
    jobs,repos=resources(q,config)
    require(stamp not in jobs and stamp not in repos,"review-cleanup")
    print("Emlis-9B-CLEAN",stamp)


def main():
    cli=argparse.ArgumentParser(allow_abbrev=False)
    action=cli.add_mutually_exclusive_group()
    action.add_argument("--inspect",action="store_true")
    action.add_argument("--cleanup",metavar="STAMP")
    args=cli.parse_args()
    if not (args.inspect or args.cleanup):
        print("Emlis-OFFLINE no cloud access")
        return
    config=G["target"]()
    q=M["A"]["connect"](config)
    now=datetime.now(timezone.utc)
    if args.inspect:
        jobs,repos=resources(q,config)
        print("Emlis-9B-RESOURCES",len(jobs),len(repos))
        for stamp in sorted(jobs|set(repos)):
            print("Emlis-9B-REVIEW",stamp,"job" if stamp in jobs else "-","storage" if stamp in repos else "-")
        for stamp,line in reports(q,config,now).items():
            print(line,stamp)
    else:
        retire(q,config,args.cleanup,now)


if __name__=="__main__":
    try:
        main()
    except (KeyboardInterrupt,Exception):
        raise SystemExit("Emlis-STOP check-measurement") from None
