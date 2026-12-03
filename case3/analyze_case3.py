"""Aggregate service data without exporting personal records.

Run against the supplied folder: python analyze_case3.py --input PATH --output PATH
Only Python's standard library is needed. No passwords, tokens, emails or IPs are read into results.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from statistics import median


def dt(value):
    if not value:
        return None
    x=datetime.fromisoformat(value)
    # Naive server dates are treated as UTC; aware trial markers are normalized to UTC.
    # This is checked against paid trial order times in the supplied export.
    if x.tzinfo is not None:
        return x.astimezone(timezone.utc).replace(tzinfo=None)
    return x


def quantile(values, q):
    a=sorted(values)
    if not a:return None
    at=(len(a)-1)*q; lo=int(at); hi=min(lo+1,len(a)-1)
    return a[lo]+(a[hi]-a[lo])*(at-lo)


def dist(values):
    a=list(values)
    return {"n":len(a),"min":min(a) if a else None,"p25":quantile(a,.25),"median":quantile(a,.5),"p75":quantile(a,.75),"p90":quantile(a,.9),"max":max(a) if a else None}


def csv_rows(root, name):
    schema=root/"db_structure"/f"{name}.csv"
    with schema.open(encoding="utf-8-sig",newline="") as f:fields=next(csv.reader(f,delimiter=";"))
    with (root/f"{name}.csv").open(encoding="utf-8-sig",newline="") as f:
        for row in csv.reader(f,delimiter=";"):
            if not row:continue
            if len(row)!=len(fields):raise ValueError(f"Width mismatch in {name}")
            yield dict(zip(fields,row))


def save_table(path,rows,fields=None):
    rows=list(rows);fields=fields or list(rows[0])
    with path.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input",type=Path,default=Path(__file__).resolve().parents[2])
    p.add_argument("--output",type=Path,default=Path(__file__).resolve().parent)
    args=p.parse_args();root=args.input.resolve();out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    result={"definitions":{
        "payment":"orders.status=paid AND amount>0 AND at least one transactions.status=completed for order_id",
        "payment_time":"orders.updated_at, a proxy for payment confirmation, not a transaction timestamp guarantee",
        "full_purchase":"payment AND trial=f; zero-value grants are excluded",
        "cutoff":"maximum orders.updated_at observed in the dump",
        "time_policy":"naive server dates treated as UTC; aware trial markers converted to UTC. The policy is empirically checked against successful trial order times; device-local log times are not joined to server event times.",
    }}
    orders=[];order_status=Counter();order_ids=set();cutoff=None
    for r in csv_rows(root,"orders"):
        x={k:r[k] for k in ["id","user_id","product_id","status","trial","provider_id","period_id","pre_payment"]}
        x.update(amount=Decimal(r["amount"]),created=dt(r["created_at"]),time=dt(r["updated_at"]))
        assert x["id"] not in order_ids;order_ids.add(x["id"])
        assert x["time"]>=x["created"]
        cutoff=max(cutoff,x["time"]) if cutoff else x["time"]
        orders.append(x);order_status[x["status"]]+=1
    print("Orders loaded",len(orders),flush=True)
    tx_states=Counter();tx_success=Counter();tx_times={};tx_bad_fk=0;tx_total=0;tx_created_min=None;tx_updated_max=None
    for r in csv_rows(root,"transactions"):
        tx_total+=1;tx_states[r["status"]]+=1
        if r["order_id"] not in order_ids:tx_bad_fk+=1
        if r["status"]=="completed":
            tx_success[r["order_id"]]+=1
            tx_times[r['order_id']]=max(tx_times.get(r['order_id'],datetime.min),dt(r['updated_at']))
        a,b=r["created_at"],r["updated_at"]
        tx_created_min=min(tx_created_min,a) if tx_created_min else a
        tx_updated_max=max(tx_updated_max,b) if tx_updated_max else b
    paid=[o for o in orders if o["status"]=="paid" and o["amount"]>0 and tx_success[o["id"]]>0]
    missing_confirmation=[o for o in orders if o["status"]=="paid" and o["amount"]>0 and not tx_success[o["id"]]]
    trial=[o for o in paid if o["trial"]=="t"]
    full=[o for o in paid if o["trial"]=="f"]
    first_trial={};first_full={};trial_orders_by_user=Counter();full_by_user=defaultdict(list)
    for o in sorted(trial,key=lambda x:(x["time"],x["id"])):
        first_trial.setdefault(o["user_id"],o);trial_orders_by_user[o["user_id"]]+=1
    for o in sorted(full,key=lambda x:(x["time"],x["id"])):
        first_full.setdefault(o["user_id"],o);full_by_user[o["user_id"]].append(o)
    selected={o["user_id"] for o in orders}
    users={};nusers=0;valid_trial_markers=0;marker_sentinel=0;created_min=None;created_max=None
    for r in csv_rows(root,"users"):
        nusers+=1
        a=r["created_at"];created_min=min(created_min,a) if created_min else a;created_max=max(created_max,a) if created_max else a
        marker=r["trial_used_at"]
        valid=bool(marker and marker[:4]>="2000")
        valid_trial_markers+=valid;marker_sentinel+=bool(marker and not valid)
        if r["id"] in selected:
            users[r["id"]]={"created":dt(a),"trial":dt(marker) if valid else None,"role":r["role"],"guest":r["is_was_guest"]=="t"}
    print("User dates joined",nusers,len(users),flush=True)
    assert set(first_full)<=set(users) and set(first_trial)<=set(users)
    result["sources"]={"users_rows":nusers,"orders_rows":len(orders),"order_status":dict(order_status),"transactions_rows":tx_total,
        "transaction_status":dict(tx_states),"transaction_unknown_order_rows":tx_bad_fk,
        "positive_paid_orders":sum(o['status']=='paid' and o['amount']>0 for o in orders),
        "zero_value_paid_orders":sum(o['status']=='paid' and o['amount']==0 for o in orders),
        "paid_positive_without_completed_transaction":len(missing_confirmation),"completed_transactions_unique_orders":len(tx_success),
        "completed_orders_not_paid":sum(o['status']!='paid' and o['id'] in tx_success for o in orders),
        "users_missing_for_order_accounts":len(selected-set(users)),"valid_trial_used_markers":valid_trial_markers,"sentinel_trial_markers":marker_sentinel,
        "user_created_min":created_min,"user_created_max":created_max,"order_created_min":min(o['created'] for o in orders).isoformat(),
        "cutoff":cutoff.isoformat(),"transaction_created_min":tx_created_min,"transaction_updated_max":tx_updated_max}
    result["payments"]={"confirmed_orders":len(paid),"confirmed_trial_orders":len(trial),"confirmed_full_orders":len(full),
        "unique_trial_accounts":len(first_trial),"unique_full_buyers":len(first_full),"trial_order_counts_per_account":dict(Counter(trial_orders_by_user.values()))}
    # H1: first full purchase does not necessarily have an earlier recorded trial.
    buyer_paths=Counter();reg_intervals=defaultdict(list);negative_registration=0;clean_paths=Counter()
    # A sensitivity cohort excludes inconsistent dates and begins after trials appear in orders.
    clean_start=datetime(2025,6,1)
    for uid,o in first_full.items():
        paid_before=uid in first_trial and first_trial[uid]['time']<=o['time']
        marker=users[uid]['trial'];marked_before=marker is not None and marker<=o['time']
        group='paid_trial_before' if paid_before else ('marker_only_before' if marked_before else 'no_recorded_trial_before')
        buyer_paths[group]+=1
        days=(o['time']-users[uid]['created']).total_seconds()/86400
        if days<0:negative_registration+=1
        else:reg_intervals[group].append(days)
        if days>=0 and users[uid]['created']>=clean_start:clean_paths[group]+=1
    result['buyer_paths']={'counts':dict(buyer_paths),'registration_to_purchase_days':{k:dist(v) for k,v in reg_intervals.items()},'negative_registration_intervals':negative_registration,
        'sensitivity_cohort_start':clean_start.isoformat(),'sensitivity_cohort_counts':dict(clean_paths),
        'sensitivity_definition':'First full payment is not before registration; registration >= 2025-06-01. This checks robustness, not complete lifetime trial history.'}
    # H2: cohort conversion with the same observation horizon for every eligible user.
    eligible={d:[uid for uid,t in first_trial.items() if t['time']<=cutoff-timedelta(days=d) and not(uid in first_full and first_full[uid]['time']<t['time'])] for d in [3,7,30]}
    conv_rows=[];cohorts={}
    for days,ids in eligible.items():
        converted=[]
        for uid in ids:
            t=first_trial[uid]['time']; purchases=[o for o in full_by_user[uid] if t<=o['time']<=t+timedelta(days=days)]
            if purchases:converted.append(uid)
        conv_rows.append({'WindowDays':days,'EligibleAccounts':len(ids),'ConvertedAccounts':len(converted),'Conversion':len(converted)/len(ids) if ids else None})
    for uid in eligible[30]:
        t=first_trial[uid]['time'];m=t.strftime('%Y-%m');c=cohorts.setdefault(m,{'Month':m,'EligibleAccounts':0,'Converted30Days':0})
        c['EligibleAccounts']+=1;c['Converted30Days']+=any(t<=o['time']<=t+timedelta(days=30) for o in full_by_user[uid])
    for c in cohorts.values():c['Conversion30Days']=c['Converted30Days']/c['EligibleAccounts']
    # Uniform mature 30-day cohort also used to locate the conversion time.
    lag=[];lag_bins=Counter();mature_conversion=Counter();prepayment_bins=defaultdict(Counter)
    for uid in eligible[30]:
        t=first_trial[uid]['time'];next_p=[o['time'] for o in full_by_user[uid] if t<=o['time']<=t+timedelta(days=30)]
        for days in [3,7,30]:mature_conversion[days]+=any(t<=o['time']<=t+timedelta(days=days) for o in full_by_user[uid])
        if next_p:
            d=(min(next_p)-t).total_seconds()/86400;lag.append(d)
            bucket='0-<1' if d<1 else '1-<3' if d<3 else '3-<4' if d<4 else '4-<7' if d<7 else '7-30'
            lag_bins[bucket]+=1
            next_order=min((o for o in full_by_user[uid] if o['time'] in next_p),key=lambda o:(o['time'],o['id']))
            prepayment_bins[bucket][next_order['pre_payment']]+=1
    result['trial_conversion']={'windows':conv_rows,'monthly_mature30_cohorts':sorted(cohorts.values(),key=lambda x:x['Month']),
        'mature30_conversion_lag_days':dist(lag),'mature30_lag_bins':dict(lag_bins),'prior_full_buyers_excluded':sum(uid in first_full and first_full[uid]['time']<t['time'] for uid,t in first_trial.items()),
        'trial_order_without_user_marker':sum(users[uid]['trial'] is None for uid in first_trial),
        'trial_markers_matching_first_order_within_one_second':sum(abs((users[uid]['trial']-t['time']).total_seconds())<1 for uid,t in first_trial.items() if users[uid]['trial'] is not None),
        'marker_vs_first_trial_time_days':dist((users[uid]['trial']-t['time']).total_seconds()/86400 for uid,t in first_trial.items() if users[uid]['trial'] is not None),
        'mature30_same_cohort_windows':[{'WindowDays':d,'EligibleAccounts':len(eligible[30]),'ConvertedAccounts':mature_conversion[d],'Conversion':mature_conversion[d]/len(eligible[30])} for d in [3,7,30]],
        'first_full_order_pre_payment_by_lag':{k:dict(v) for k,v in prepayment_bins.items()}}
    save_table(out/'trial_conversion.csv',conv_rows)
    save_table(out/'trial_cohorts.csv',sorted(cohorts.values(),key=lambda x:x['Month']))
    save_table(out/'trial_same_cohort.csv',result['trial_conversion']['mature30_same_cohort_windows'])
    # H3: failed first non-trial order followed by a confirmed purchase, with 7 days observed for everyone.
    first_attempt={}
    for o in sorted((o for o in orders if o['trial']=='f' and o['amount']>0),key=lambda o:(o['created'],o['id'])):first_attempt.setdefault(o['user_id'],o)
    recovery=Counter();recovery_lag=[];provider=defaultdict(Counter);already_paid_before_failure=0
    for uid,o in first_attempt.items():
        start=o['time'] if o['status']=='failed' else o['created']
        if start>cutoff-timedelta(days=7):continue
        if o['status']=='failed' and uid in first_full and first_full[uid]['time']<start:
            already_paid_before_failure+=1
            continue
        success=[p for p in full_by_user[uid] if start<=p['time']<=start+timedelta(days=7)]
        key=o['status'];recovery[(key,'eligible')]+=1;recovery[(key,'converted7')]+=bool(success)
        provider[o['provider_id']]['eligible']+=1;provider[o['provider_id']]['converted7']+=bool(success)
        provider[o['provider_id']]['first_final_failed']+=key=='failed'
        if key=='failed' and success:recovery_lag.append((min(p['time'] for p in success)-start).total_seconds()/86400)
    recovery_rows=[{'FirstOrderFinalStatus':k,'EligibleAccounts':recovery[k,'eligible'],'FullBuyers7Days':recovery[k,'converted7'],
        'Conversion7Days':recovery[k,'converted7']/recovery[k,'eligible']} for k in sorted({k for k,m in recovery})]
    result['payment_recovery']={'mature7_first_order_groups':recovery_rows,'recovery_lag_days':dist(recovery_lag),'by_initial_provider_id':{k:dict(v) for k,v in provider.items()},
        'failed_accounts_already_paid_before_failure_time_excluded':already_paid_before_failure,
        'definition_warning':'First order selected by created_at. For failed orders follow-up starts at updated_at (proxy for final failure time), excludes accounts already fully paid before that time; success must occur after it. Other statuses use created_at. These groups have different time origins and are not an experiment.'}
    save_table(out/'payment_recovery.csv',recovery_rows)
    # H4: same device identifier associated with separate accounts with successful trial payments.
    invalid={'','null','none','undefined','unknown','string','0','00000000-0000-0000-0000-000000000000'}
    trial_device_users=defaultdict(set);n_devices=0;populated=0;invalid_populated=0;trial_devices_total=0;trial_users_covered=set();os_counts=Counter()
    def identifier_shape(value):
        if re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}',value):return 'UUID36'
        return 'other'
    device_shape_rows=Counter();all_accounts_per_identifier=defaultdict(set)
    for r in csv_rows(root,'devices'):
        n_devices+=1;identifier=r['device_identifier'].strip();valid=identifier.lower() not in invalid
        populated+=bool(identifier);invalid_populated+=bool(identifier) and not valid
        if valid:
            device_shape_rows[identifier_shape(identifier)]+=1
            all_accounts_per_identifier[identifier].add(r['user_id'])
        if r['user_id'] in first_trial:
            trial_devices_total+=1
            if valid:trial_device_users[identifier].add(r['user_id']);trial_users_covered.add(r['user_id'])
        os_counts[r['os'].strip().lower() or '(missing)']+=1
    multi={k:v for k,v in trial_device_users.items() if len(v)>=2};multi_accounts=set().union(*multi.values()) if multi else set()
    sequential=0;adjacent72=0;sequential_pairs=0;duplicate_pairs=set();gap_days=[]
    for identifier,uids in multi.items():
        ordered=sorted(uids,key=lambda u:(first_trial[u]['time'],u));has_sequential=False
        for a,b in zip(ordered,ordered[1:]):
            if users[b]['created']>=first_trial[a]['time']:has_sequential=True
            pair=(a,b)
            if pair in duplicate_pairs:continue
            duplicate_pairs.add(pair)
            gap=(first_trial[b]['time']-first_trial[a]['time']).total_seconds()/86400
            gap_days.append(gap)
            if users[b]['created']>=first_trial[a]['time']:
                sequential_pairs+=1;adjacent72+=gap<=3
        sequential+=has_sequential
    result['shared_trial_devices']={'devices_rows':n_devices,'nonempty_device_identifier_rows':populated,'known_placeholder_identifier_rows':invalid_populated,
        'trial_accounts':len(first_trial),'trial_accounts_with_usable_identifier':len(trial_users_covered),'trial_related_device_rows':trial_devices_total,
        'distinct_usable_identifiers_on_trial_accounts':len(trial_device_users),'identifiers_with_at_least_two_trial_accounts':len(multi),
        'distinct_trial_accounts_in_shared_identifiers':len(multi_accounts),'shared_group_size_distribution':dict(Counter(len(v) for v in multi.values())),
        'max_trial_accounts_per_identifier':max(map(len,multi.values()),default=0),'groups_with_new_account_after_previous_trial':sequential,
        'unique_adjacent_account_pairs':len(duplicate_pairs),'new_account_after_previous_trial_pairs':sequential_pairs,'such_pairs_with_trial_gap_at_most_3days':adjacent72,
        'adjacent_trial_gap_days':dist(gap_days),'os_row_counts_normalized':dict(os_counts),
        'limitation':'device_identifier can be shared, reset or attached later; devices has no creation time; a match is not proof of one person or of abuse.'}
    shape_rows=[]
    for shape in ['UUID36','other']:
        groups={k:v for k,v in trial_device_users.items() if identifier_shape(k)==shape}
        shared={k:v for k,v in groups.items() if len(v)>1}
        accounts=set().union(*shared.values()) if shared else set()
        shape_rows.append({'IdentifierFormat':shape,'DeviceRows':device_shape_rows[shape],'IdentifiersWithTrialAccounts':len(groups),
            'SharedTrialIdentifiers':len(shared),'TrialAccountsInSharedIdentifiers':len(accounts),'LargestTrialGroup':max(map(len,shared.values()),default=0),
            'LargestAllAccountGroup':max((len(v) for k,v in all_accounts_per_identifier.items() if identifier_shape(k)==shape),default=0)})
    result['shared_trial_devices']['by_identifier_format']=shape_rows
    result['shared_trial_devices']['largest_all_account_group']=max(map(len,all_accounts_per_identifier.values()),default=0)
    save_table(out/'device_identifier_quality.csv',shape_rows)
    print("Device joins complete",n_devices,flush=True)
    result['quality']={'all_payment_accounts_exist':set(first_full)|set(first_trial)<=set(users),'raw_private_fields_exported':False,
        'source_sizes':{name:(root/f'{name}.csv').stat().st_size for name in ['orders','transactions','users','devices']},
        'orders_sha256':hashlib.sha256((root/'orders.csv').read_bytes()).hexdigest(),
        'order_vs_completed_transaction_updated_seconds':dist((o['time']-tx_times[o['id']]).total_seconds() for o in paid)}
    result['traffic_feasibility']={'connection_table_fields':['id','user_id','node_id','subscribe_id','created_at'],
        'advertising_table_fields':['id','user_id','created_at'],'traffic_bytes_in_these_tables':False,
        'missing_referenced_tables':['sub_limit','proxy_nodes','dashamail_lists'],
        'conclusion':'Connections and ad views do not measure transferred bytes or unserved demand; these tables cannot identify an optimal MB limit.'}
    (out/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,default=lambda x:x.isoformat() if isinstance(x,datetime) else str(x)),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2,default=str),flush=True)


if __name__=='__main__':main()
