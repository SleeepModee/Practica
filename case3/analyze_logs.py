"""Read all application .log files from nested incident archives; export only aggregates.

python analyze_logs.py --input PATH_TO_CASE --output PATH_TO_RESULTS
Python standard library only. Access logs and their destination addresses are not parsed.
"""
from __future__ import annotations
import argparse
import csv
import hashlib
import io
import json
import re
import zipfile
from collections import Counter,defaultdict,deque
from datetime import datetime
from pathlib import Path

EVENT=re.compile(r'^\[([^\]]+)\]\s+\S+\s+(\d{4}-\d\d-\d\dT[0-9:.]+)\s+\[([A-Z])\]\s+(.*)')

def failure_class(message):
    if 'Failed host lookup' in message:return 'DNS_lookup'
    if re.search(r'HTTP status code:\s*401',message):return 'HTTP_401'
    if 'TimeoutException' in message or 'timed out' in message.lower():return 'timeout'
    if 'HandshakeException' in message:return 'TLS_handshake'
    if 'SocketException' in message:return 'other_socket'
    if 'WebSocketException' in message:return 'other_websocket'
    return 'other'

def save(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path(__file__).resolve().parents[2])
    p.add_argument('--output',type=Path,default=Path(__file__).resolve().parent)
    a=p.parse_args();out=a.output;out.mkdir(parents=True,exist_ok=True)
    totals=Counter();all_users=set();app_users=set();file_hashes=set();event_hashes=set()
    counts=Counter();affected=defaultdict(set);events=defaultdict(list);delays=Counter();attempts=Counter();versions=Counter()
    exceptions=Counter();exception_users=defaultdict(set);date_min=None;date_max=None
    abnormal_delays=Counter();abnormal_versions=Counter();abnormal_users=set()
    with zipfile.ZipFile(a.input/'logs.zip') as outer:
        entries=[x for x in outer.infolist() if x.filename.lower().endswith('.zip')]
        expected_users={x.filename.split('/')[-2] for x in entries}
        assert all(x.isdigit() for x in expected_users), 'Expected account ID parent folders'
        totals['nested_archives']=len(entries)
        for index,entry in enumerate(entries,1):
            uid=entry.filename.split('/')[-2];all_users.add(uid)
            # At most one nested archive is held in memory at a time.
            with zipfile.ZipFile(io.BytesIO(outer.read(entry))) as inner:
                for info in inner.infolist():
                    if not info.filename.lower().endswith('.log'):continue
                    totals['application_files']+=1;totals['application_uncompressed_bytes']+=info.file_size
                    raw=inner.read(info);file_key=(uid,hashlib.sha256(raw).digest())
                    if file_key in file_hashes:totals['duplicate_application_files']+=1;continue
                    file_hashes.add(file_key);totals['unique_application_files']+=1;app_users.add(uid)
                    text=raw.decode('utf-8',errors='replace');current_version='not_recorded_in_file'
                    for line in text.splitlines():
                        m=EVENT.match(line)
                        if not m:continue
                        tag,stamp,level,message=m.groups()
                        kind=None;detail='';extra=None
                        if tag=='WebSocketService' and level=='E' and message.startswith('connect failed:'):
                            kind='WS_connect_failed';detail=failure_class(message)
                        elif tag=='WebSocketClient' and message.startswith('Connected and heartbeat started'):
                            kind='WS_connected'
                        elif tag=='WebSocketService' and message.startswith('network transition ended'):
                            kind='route_transition_ended'
                        elif tag=='WebSocketService' and message.startswith('scheduling reconnect in '):
                            sm=re.search(r'in (\d+)s \(attempt (\d+)\)',message)
                            if sm:kind='WS_reconnect_scheduled';extra=tuple(map(int,sm.groups()))
                        elif tag=='Dio Retry' and 'RetryInterceptor: Retrying' in message:
                            kind='REST_retry'
                        elif tag=='Dio Retry' and level=='E' and 'exception' in message.lower():
                            kind='REST_network_exception'
                        # A single service-level failed event avoids counting the client wrapper twice.
                        ex=set(re.findall(r'\b([A-Za-z]+Exception)\b',message)) if level=='E' else set()
                        version=re.search(r'App version ([0-9.]+)',message)
                        if version:current_version=version.group(1)
                        if not(kind or ex or version):continue
                        key=hashlib.sha256((uid+'\0'+line).encode('utf-8')).digest()
                        if key in event_hashes:totals['duplicate_relevant_events']+=1;continue
                        event_hashes.add(key);totals['unique_relevant_events']+=1
                        for e in ex:exceptions[e]+=1;exception_users[e].add(uid)
                        if version:versions[version.group(1)]+=1
                        if kind:
                            time=datetime.fromisoformat(stamp)
                            date_min=min(date_min,time) if date_min else time;date_max=max(date_max,time) if date_max else time
                            counts[kind]+=1;affected[kind].add(uid)
                            if kind=='WS_connect_failed':counts['WS_failure_'+detail]+=1;affected['WS_failure_'+detail].add(uid)
                            if extra:
                                delays[extra[0]]+=1;attempts[extra[1]]+=1
                                if extra[0]>300:
                                    abnormal_delays[extra]+=1;abnormal_users.add(uid);abnormal_versions[current_version]+=1
                            if kind in {'WS_connect_failed','WS_connected','route_transition_ended'}:events[uid].append((time,kind,detail))
            if index%50==0:print(f'Incident archives processed: {index}/{len(entries)}',flush=True)
    assert all_users==expected_users
    cluster_users=set();clusters=0;route_outcomes=Counter();failure_then_success_users=set();failure_then_success=0
    for uid,items in events.items():
        items.sort();q=deque();active=False;last_failure=None
        for i,(time,kind,detail) in enumerate(items):
            if kind=='WS_connect_failed':
                while q and (time-q[0]).total_seconds()>60:q.popleft()
                q.append(time)
                if len(q)>=3:
                    cluster_users.add(uid)
                    if not active:clusters+=1
                    active=True
                else:active=False
                last_failure=time
            elif kind=='WS_connected':
                q.clear();active=False
                if last_failure and 0<=(time-last_failure).total_seconds()<=300:
                    failure_then_success+=1;failure_then_success_users.add(uid)
                last_failure=None
            elif kind=='route_transition_ended':
                # First observed terminal WS event within 30 seconds; absence is censored/unknown.
                outcome='no_terminal_event_within_30s'
                for nxt,nkind,ndetail in items[i+1:]:
                    if (nxt-time).total_seconds()>30:break
                    if nkind in {'WS_connect_failed','WS_connected'}:
                        outcome=nkind;break
                route_outcomes[outcome]+=1
    error_rows=[{'Event':k,'UniqueEvents':v,'IncidentAccounts':len(affected[k])} for k,v in sorted(counts.items())]
    exception_rows=[{'ExceptionClass':k,'UniqueErrorLinesMentioningClass':v,'IncidentAccounts':len(exception_users[k])} for k,v in exceptions.most_common()]
    result={'scope':dict(totals),'archive_accounts':len(all_users),'accounts_with_application_logs':len(app_users),
        'event_time_min':str(date_min),'event_time_max':str(date_max),'events':error_rows,'exception_classes':exception_rows,
        'reconnect_delay_seconds_counts':dict(sorted(delays.items())),'scheduled_attempt_number_counts':dict(sorted(attempts.items())),
        'at_least_3_ws_failures_within_60seconds_accounts':len(cluster_users),'such_failure_cluster_starts':clusters,
        'failure_followed_by_connection_within_5minutes':failure_then_success,'accounts_with_such_recovery':len(failure_then_success_users),
        'route_transition_first_terminal_ws_event_within_30seconds':dict(route_outcomes),'app_version_start_lines':dict(versions),
        'abnormal_scheduled_delays_over_300seconds':[{'DelaySeconds':d,'Attempt':n,'UniqueEvents':c} for (d,n),c in sorted(abnormal_delays.items())],
        'accounts_with_abnormal_scheduled_delays':len(abnormal_users),'abnormal_delay_app_versions':dict(abnormal_versions),
        'method':'All nested archives, application *.log only. Whole-file deduplication by account and SHA256; relevant lines additionally deduplicated by account and exact line hash, including timestamp. Failure events use WebSocketService connect failed, not duplicate WebSocketClient wrappers. Clusters need >=3 failures in a rolling 60s window without an intervening observed successful connection. Client clocks are not joined to server dates.',
        'limitations':['Incident sample is selected, not the whole active audience. Event counts are not user-session failure rates.',
            'No raw user identifiers, network addresses, tokens or log messages are exported.',
            'Logs do not establish that a user action caused an error. A reconnect interval is an observed sequence only.',
            'Different app versions can log differently. Versions are not ranked by reliability.']}
    (out/'log_metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    save(out/'incident_events.csv',error_rows);save(out/'incident_exceptions.csv',exception_rows)
    print(json.dumps({k:v for k,v in result.items() if k not in ['app_version_start_lines','scheduled_attempt_number_counts']},ensure_ascii=False,indent=2),flush=True)

if __name__=='__main__':main()
